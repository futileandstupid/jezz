"""Falsification tests for the SQLite ledger store."""

from contextlib import closing
import sqlite3

import icontract
import pytest
from hypothesis import given, settings, strategies as st

from jezz.guards import BudgetExceededError
from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_REJECTED_ERRORS = (
    ValueError,
    TypeError,
    sqlite3.Error,
    icontract.ViolationError,
    BudgetExceededError,
)

_SQLI_PAYLOADS = st.sampled_from([
    "alice'; DROP TABLE accounts; --",
    'bob" OR "1"="1', 
    "tx'; DELETE FROM transfers; --",
    "acct' UNION SELECT 1, 2 --",
    "x'; UPDATE accounts SET balance_cents = 999999; --",
])


def _assert_transfer_rejected_and_preserved(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
    expected_balances: tuple[tuple[str, int], ...],
) -> None:
    """Verify failed transfer raises and leaves all account balances unchanged."""
    with pytest.raises(_REJECTED_ERRORS):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)
    for acct_id, expected_cents in expected_balances:
        record = get_account(conn, acct_id)
        assert record.balance_cents == expected_cents


@settings(max_examples=25)
@given(
    sender_payload=_SQLI_PAYLOADS,
    recipient_payload=_SQLI_PAYLOADS,
    tx_payload=_SQLI_PAYLOADS,
)
def test_sql_injection_strings_handled_safely(
    sender_payload: str,
    recipient_payload: str,
    tx_payload: str,
) -> None:
    """Verify SQL metacharacters in IDs execute as literal bound parameters."""
    sender_id = f"s-{sender_payload}"
    recipient_id = f"r-{recipient_payload}"
    tx_id = f"t-{tx_payload}"
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        sender = create_account(conn, sender_id, 500)
        recipient = create_account(conn, recipient_id, 200)
        assert isinstance(sender, AccountRecord)
        assert sender.account_id == sender_id
        assert recipient.account_id == recipient_id

        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, 150)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert get_account(conn, sender_id).balance_cents == 350
        assert get_account(conn, recipient_id).balance_cents == 350
        with pytest.raises(ValueError):
            get_account(conn, f"missing-{sender_payload}")


@settings(max_examples=30)
@given(
    alice_init=st.integers(min_value=1, max_value=100_000),
    bob_init=st.integers(min_value=0, max_value=100_000),
    amount=st.integers(min_value=1, max_value=50_000),
)
def test_atomic_transfer_rollback_and_conservation(
    alice_init: int,
    bob_init: int,
    amount: int,
) -> None:
    """Verify failed transfers roll back atomically and conserve total cents."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", alice_init)
        create_account(conn, "bob", bob_init)
        transfer_amt = min(amount, alice_init)
        receipt = transfer_cents(conn, "tx-valid", "alice", "bob", transfer_amt)
        alice_now = alice_init - transfer_amt
        bob_now = bob_init + transfer_amt
        assert receipt.sender_balance_cents == alice_now
        assert receipt.recipient_balance_cents == bob_now
        assert alice_now + bob_now == alice_init + bob_init

        expected = (("alice", alice_now), ("bob", bob_now))
        _assert_transfer_rejected_and_preserved(
            conn, "tx-valid", "alice", "bob", 1, expected,
        )
        _assert_transfer_rejected_and_preserved(
            conn, "tx-overdraft", "alice", "bob", alice_now + 1, expected,
        )
        _assert_transfer_rejected_and_preserved(
            conn, "tx-unknown-rcpt", "alice", "ghost", 1, expected,
        )
        _assert_transfer_rejected_and_preserved(
            conn, "tx-unknown-snd", "ghost", "bob", 1, expected,
        )
        _assert_transfer_rejected_and_preserved(
            conn, "tx-self", "alice", "alice", 1, expected,
        )
        _assert_transfer_rejected_and_preserved(
            conn, "tx-zero", "alice", "bob", 0, expected,
        )
        _assert_transfer_rejected_and_preserved(
            conn, "tx-neg", "alice", "bob", -5, expected,
        )


def test_account_creation_and_lookup_validation() -> None:
    """Verify create_account and get_account reject invalid or missing inputs."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        acct = create_account(conn, "acct-1", 0)
        assert acct.account_id == "acct-1"
        assert acct.balance_cents == 0
        assert get_account(conn, "acct-1") == acct
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "acct-neg", -1)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "acct-1", 50)
        with pytest.raises(ValueError):
            get_account(conn, "nonexistent")
