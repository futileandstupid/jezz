"""Falsification tests for the parameterized SQLite ledger repository."""

import contextlib
import sqlite3

import icontract
import pytest
from hypothesis import given, strategies as st

from jezz.guards import BudgetExceededError
from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_INJECTION_STRINGS: tuple[str, ...] = (
    "'; DROP TABLE accounts; --",
    '" OR "1"="1',
    "acct'; DELETE FROM transfers; --",
    "tx_1' UNION SELECT 1,2,3--",
    "a\\';--",
)
_INJECTION_ST = st.sampled_from(_INJECTION_STRINGS)
_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_account_balance(
    conn: sqlite3.Connection,
    account_id: str,
    expected_cents: int,
) -> None:
    record = get_account(conn, account_id)
    assert isinstance(record, AccountRecord)
    assert record.account_id == account_id
    assert record.balance_cents == expected_cents


@given(
    sender_suffix=_INJECTION_ST,
    recipient_suffix=_INJECTION_ST,
    tx_id=_INJECTION_ST,
    amount=st.integers(min_value=1, max_value=5_000),
)
def test_sql_injection_strings_handled_safely(
    sender_suffix: str,
    recipient_suffix: str,
    tx_id: str,
    amount: int,
) -> None:
    """INV-001: SQL metacharacters in IDs execute as literal bound values."""
    sender_id = f"s_{sender_suffix}"
    recipient_id = f"r_{recipient_suffix}"
    with contextlib.closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, sender_id, amount + 100)
        create_account(conn, recipient_id, 50)
        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, amount)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == amount
        assert receipt.sender_balance_cents == 100
        assert receipt.recipient_balance_cents == 50 + amount
        _assert_account_balance(conn, sender_id, 100)
        _assert_account_balance(conn, recipient_id, 50 + amount)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "missing' OR '1'='1")


@given(
    sender_bal=st.integers(min_value=0, max_value=10_000),
    recipient_bal=st.integers(min_value=0, max_value=10_000),
    amount=st.integers(min_value=1, max_value=5_000),
)
def test_atomic_transfer_rollback_and_conservation(
    sender_bal: int,
    recipient_bal: int,
    amount: int,
) -> None:
    """INV-002: Failed transfers raise and preserve exact prior balances."""
    with contextlib.closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", sender_bal)
        create_account(conn, "bob", recipient_bal)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx_overdraft", "alice", "bob", sender_bal + 1)
        _assert_account_balance(conn, "alice", sender_bal)
        _assert_account_balance(conn, "bob", recipient_bal)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx_unknown", "alice", "charlie", 1)
        _assert_account_balance(conn, "alice", sender_bal)
        _assert_account_balance(conn, "bob", recipient_bal)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx_zero", "alice", "bob", 0)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx_self", "alice", "alice", 1)
        if sender_bal >= 1:
            valid_amt = min(amount, sender_bal)
            receipt = transfer_cents(conn, "tx_ok", "alice", "bob", valid_amt)
            assert receipt.sender_balance_cents + receipt.recipient_balance_cents == sender_bal + recipient_bal
            with pytest.raises(_EXPECTED_ERRORS):
                transfer_cents(conn, "tx_ok", "alice", "bob", 1)
            _assert_account_balance(conn, "alice", sender_bal - valid_amt)
            _assert_account_balance(conn, "bob", recipient_bal + valid_amt)


def test_account_creation_and_lookup_validation() -> None:
    """Reject empty account_id, negative balance, duplicates, and unknown lookups."""
    with contextlib.closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        created = create_account(conn, "acct_1", 250)
        assert created.account_id == "acct_1"
        assert created.balance_cents == 250
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct_neg", -1)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct_1", 50)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "acct_missing")
