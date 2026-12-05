"""Falsification and invariant test suite for ledger_store."""

from contextlib import closing
import sqlite3

from hypothesis import given, settings, strategies as st
import icontract
import pytest

from jezz.guards import BudgetExceededError
from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_SQL_METACHAR_STRATEGY = st.from_regex(r"[A-Za-z0-9_';\"\- ]{1,32}", fullmatch=True).filter(
    lambda value: len(value.strip()) > 0
)


def _assert_balances_conserved(
    conn: sqlite3.Connection,
    sender_id: str,
    recipient_id: str,
    expected_sender: int,
    expected_recipient: int,
) -> None:
    """Verify both account balances match expected values and total is conserved."""
    sender = get_account(conn, sender_id)
    recipient = get_account(conn, recipient_id)
    assert sender.balance_cents == expected_sender
    assert recipient.balance_cents == expected_recipient


@settings(max_examples=25, deadline=None)
@given(
    inj_a=_SQL_METACHAR_STRATEGY,
    inj_b=_SQL_METACHAR_STRATEGY,
    inj_tx=_SQL_METACHAR_STRATEGY,
    initial_a=st.integers(min_value=200, max_value=100_000),
    initial_b=st.integers(min_value=0, max_value=100_000),
    amount=st.integers(min_value=1, max_value=200),
)
def test_sql_injection_strings_handled_safely(
    inj_a: str,
    inj_b: str,
    inj_tx: str,
    initial_a: int,
    initial_b: int,
    amount: int,
) -> None:
    """INV-001: SQL metacharacters in IDs execute as literal bound values."""
    sender_id = f"{inj_a}'; DROP TABLE accounts; --"
    recipient_id = f"{inj_b}' OR '1'='1"
    tx_id = f"{inj_tx}'; DELETE FROM transfers; --"
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        sentinel = create_account(conn, "sentinel_acct", 500)
        assert isinstance(sentinel, AccountRecord)
        create_account(conn, sender_id, initial_a)
        create_account(conn, recipient_id, initial_b)
        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, amount)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.amount_cents == amount
        _assert_balances_conserved(
            conn,
            sender_id,
            recipient_id,
            initial_a - amount,
            initial_b + amount,
        )
        assert get_account(conn, "sentinel_acct").balance_cents == 500


@settings(max_examples=25, deadline=None)
@given(
    initial_a=st.integers(min_value=0, max_value=500_000),
    initial_b=st.integers(min_value=0, max_value=500_000),
    valid_amt=st.integers(min_value=1, max_value=250_000),
    extra_overdraft=st.integers(min_value=1, max_value=100_000),
)
def test_atomic_transfer_rollback_and_conservation(
    initial_a: int,
    initial_b: int,
    valid_amt: int,
    extra_overdraft: int,
) -> None:
    """INV-002: Failed transfers raise and preserve exact prior account balances."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", initial_a)
        create_account(conn, "bob", initial_b)
        cur_a = initial_a
        cur_b = initial_b
        if cur_a >= valid_amt:
            receipt = transfer_cents(conn, "tx-valid", "alice", "bob", valid_amt)
            cur_a -= valid_amt
            cur_b += valid_amt
            assert receipt.sender_balance_cents == cur_a
            assert receipt.recipient_balance_cents == cur_b
            assert cur_a + cur_b == initial_a + initial_b
            with pytest.raises(_EXPECTED_ERRORS):
                transfer_cents(conn, "tx-valid", "alice", "bob", 1)
            _assert_balances_conserved(conn, "alice", "bob", cur_a, cur_b)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-overdraft", "alice", "bob", cur_a + extra_overdraft)
        _assert_balances_conserved(conn, "alice", "bob", cur_a, cur_b)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-unknown", "alice", "unknown_acct", 1)
        _assert_balances_conserved(conn, "alice", "bob", cur_a, cur_b)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-self", "alice", "alice", 1)
        _assert_balances_conserved(conn, "alice", "bob", cur_a, cur_b)


def test_create_and_get_account_validation() -> None:
    """Reject empty, negative, duplicate, or unknown accounts."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "acct-1", 0)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct-neg", -1)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct-1", 50)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "missing-acct")


def test_transfer_non_positive_amount_rejected() -> None:
    """Reject zero or negative transfer amounts without partial mutation."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", 1000)
        create_account(conn, "bob", 500)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-zero", "alice", "bob", 0)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-neg", "alice", "bob", -25)
        _assert_balances_conserved(conn, "alice", "bob", 1000, 500)
