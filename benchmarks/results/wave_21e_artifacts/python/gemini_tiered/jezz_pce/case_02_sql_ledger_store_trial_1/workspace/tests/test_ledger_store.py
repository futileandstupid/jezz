"""Falsification tests for the parameterized SQLite ledger store."""

from contextlib import closing
import sqlite3

import icontract
from hypothesis import given
from hypothesis import strategies as st
import pytest

from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_SQL_INJECTION_PAYLOADS: tuple[str, ...] = (
    "alice'; DROP TABLE accounts; --",
    "tx' OR '1'='1",
    'bob"); DELETE FROM transfers; --',
    "charlie' UNION SELECT 1, 2; --",
    "acc'/*comment*/--",
)

_PRINTABLE_IDENTIFIERS = st.one_of(
    st.sampled_from(_SQL_INJECTION_PAYLOADS),
    st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126),
        min_size=1,
        max_size=48,
    ),
)


def _assert_balances(
    conn: sqlite3.Connection,
    first_id: str,
    first_expected: int,
    second_id: str,
    second_expected: int,
) -> None:
    """Verify exact balances and total conservation for two ledger accounts."""
    first = get_account(conn, first_id)
    second = get_account(conn, second_id)
    assert first.balance_cents == first_expected
    assert second.balance_cents == second_expected
    assert first.balance_cents + second.balance_cents == first_expected + second_expected


@given(
    sender_id=_PRINTABLE_IDENTIFIERS,
    recipient_raw=_PRINTABLE_IDENTIFIERS,
    tx_id=_PRINTABLE_IDENTIFIERS,
)
def test_sql_injection_strings_handled_safely(
    sender_id: str,
    recipient_raw: str,
    tx_id: str,
) -> None:
    """INV-001: Bound SQL parameters treat metacharacters as literal identifiers."""
    recipient_id = f"{recipient_raw}_rcpt"
    if recipient_id == sender_id:
        recipient_id = f"{recipient_id}_alt"
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        alice = create_account(conn, sender_id, 500)
        bob = create_account(conn, recipient_id, 200)
        assert alice == AccountRecord(account_id=sender_id, balance_cents=500)
        assert bob == AccountRecord(account_id=recipient_id, balance_cents=200)
        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, 150)
        assert receipt == TransferReceipt(
            tx_id=tx_id,
            sender_balance_cents=350,
            recipient_balance_cents=350,
            amount_cents=150,
        )
        _assert_balances(conn, sender_id, 350, recipient_id, 350)


@given(
    sender_initial=st.integers(min_value=0, max_value=100_000),
    recipient_initial=st.integers(min_value=0, max_value=100_000),
    valid_amount=st.integers(min_value=1, max_value=50_000),
)
def test_atomic_transfer_rollback_and_conservation(
    sender_initial: int,
    recipient_initial: int,
    valid_amount: int,
) -> None:
    """INV-002: Failed transfers raise an error and preserve exact prior balances."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", sender_initial)
        create_account(conn, "bob", recipient_initial)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-overdraft", "alice", "bob", sender_initial + 1)
        _assert_balances(conn, "alice", sender_initial, "bob", recipient_initial)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-unknown-rcpt", "alice", "charlie", 1)
        _assert_balances(conn, "alice", sender_initial, "bob", recipient_initial)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-unknown-snd", "charlie", "bob", 1)
        _assert_balances(conn, "alice", sender_initial, "bob", recipient_initial)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-self", "alice", "alice", 1)
        _assert_balances(conn, "alice", sender_initial, "bob", recipient_initial)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-zero", "alice", "bob", 0)
        _assert_balances(conn, "alice", sender_initial, "bob", recipient_initial)
        if sender_initial >= 1:
            amt = min(valid_amount, sender_initial)
            receipt = transfer_cents(conn, "tx-ok", "alice", "bob", amt)
            assert receipt.amount_cents == amt
            _assert_balances(conn, "alice", sender_initial - amt, "bob", recipient_initial + amt)
            with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
                transfer_cents(conn, "tx-ok", "alice", "bob", 1)
            _assert_balances(conn, "alice", sender_initial - amt, "bob", recipient_initial + amt)


def test_create_and_get_account_validation() -> None:
    """Verify account creation and lookup reject invalid or duplicate inputs."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        init_ledger_schema(conn)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            create_account(conn, "", 100)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            create_account(conn, "alice", -1)
        created = create_account(conn, "alice", 100)
        assert created == AccountRecord(account_id="alice", balance_cents=100)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            create_account(conn, "alice", 200)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            get_account(conn, "missing")
