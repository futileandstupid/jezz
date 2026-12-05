"""Falsification and invariant tests for the parameterized SQLite ledger repository."""

from contextlib import closing
import sqlite3

import icontract
import pytest
from hypothesis import given, strategies as st

from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_SQLI_PAYLOADS: tuple[str, ...] = (
    "'; DROP TABLE accounts; --",
    "' OR '1'='1",
    "a'); DELETE FROM accounts; --",
    '" UNION SELECT name FROM sqlite_master --',
    "tx'; UPDATE accounts SET balance_cents = 999999; --",
    "acct\\'; --",
)

_EXPECTED_ERRORS: tuple[type[Exception], ...] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    sqlite3.Error,
)


def _assert_balances(
    conn: sqlite3.Connection,
    sender_id: str,
    expected_sender: int,
    recipient_id: str,
    expected_recipient: int,
) -> None:
    sender = get_account(conn, sender_id)
    recipient = get_account(conn, recipient_id)
    assert isinstance(sender, AccountRecord)
    assert isinstance(recipient, AccountRecord)
    assert sender.balance_cents == expected_sender
    assert recipient.balance_cents == expected_recipient


def _expect_rejected_transfer(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)


@given(
    payload=st.one_of(
        st.sampled_from(_SQLI_PAYLOADS),
        st.text(min_size=1, max_size=64),
    ),
)
def test_sql_injection_strings_handled_safely(payload: str) -> None:
    """INV-001: SQL metacharacters in IDs execute as bound literals without corruption."""
    sender_id = f"snd_{payload}"[:128]
    recipient_id = f"rcp_{payload}"[:128]
    tx_id = f"tx_{payload}"[:128]
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        sentinel = create_account(conn, "sentinel_acct", 10_000)
        assert sentinel.balance_cents == 10_000
        create_account(conn, sender_id, 5_000)
        create_account(conn, recipient_id, 1_000)
        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, 750)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == 750
        assert receipt.sender_balance_cents == 4_250
        assert receipt.recipient_balance_cents == 1_750
        _assert_balances(conn, sender_id, 4_250, recipient_id, 1_750)
        assert get_account(conn, "sentinel_acct").balance_cents == 10_000


@given(data=st.data())
def test_atomic_transfer_rollback_and_conservation(data: st.DataObject) -> None:
    """INV-002: Failed transfers raise and preserve exact prior balances and conservation."""
    sender_bal = data.draw(st.integers(min_value=0, max_value=100_000))
    recip_bal = data.draw(st.integers(min_value=0, max_value=100_000))
    bad_amount = data.draw(st.integers(min_value=0, max_value=100_000))
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", sender_bal)
        create_account(conn, "bob", recip_bal)
        _expect_rejected_transfer(conn, "tx_over", "alice", "bob", sender_bal + 1)
        _expect_rejected_transfer(conn, "tx_no_rcp", "alice", "charlie", 1)
        _expect_rejected_transfer(conn, "tx_no_snd", "charlie", "bob", 1)
        _expect_rejected_transfer(conn, "tx_self", "alice", "alice", 1)
        _expect_rejected_transfer(conn, "tx_nonpos", "alice", "bob", -bad_amount)
        _assert_balances(conn, "alice", sender_bal, "bob", recip_bal)
        if sender_bal >= 1:
            receipt = transfer_cents(conn, "tx_valid", "alice", "bob", 1)
            assert receipt.sender_balance_cents + receipt.recipient_balance_cents == sender_bal + recip_bal
            _expect_rejected_transfer(conn, "tx_valid", "alice", "bob", 1)
            _assert_balances(conn, "alice", sender_bal - 1, "bob", recip_bal + 1)


def test_create_and_get_account_validation() -> None:
    """Verify account creation and lookup boundary conditions."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "neg", -1)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "missing")
        created = create_account(conn, "acct_1", 250)
        assert created.account_id == "acct_1"
        assert created.balance_cents == 250
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct_1", 500)
