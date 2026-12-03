"""Falsification tests for the parameterized SQLite ledger store."""

import sqlite3

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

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
    icontract.ViolationError,
    BudgetExceededError,
)

_SQL_METACHAR_ALPHABET = (
    "abcdefghijklmnopqrstuvwxyz0123456789_'\";-*/=() "
)


def _open_ledger() -> sqlite3.Connection:
    """Create an isolated in-memory SQLite connection with schema."""
    conn = sqlite3.connect(":memory:")
    init_ledger_schema(conn)
    return conn


def _assert_account_state(
    conn: sqlite3.Connection,
    account_id: str,
    expected_cents: int,
) -> None:
    """Verify that an account exists with the exact expected balance."""
    record = get_account(conn, account_id)
    assert isinstance(record, AccountRecord)
    assert record.account_id == account_id
    assert record.balance_cents == expected_cents


def _expect_rejected_transfer(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    """Assert that an invalid transfer raises a contracted error."""
    with pytest.raises(_REJECTED_ERRORS):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)


@settings(max_examples=50)
@given(
    sender_suffix=st.text(
        alphabet=_SQL_METACHAR_ALPHABET, min_size=1, max_size=40
    ),
    recipient_suffix=st.text(
        alphabet=_SQL_METACHAR_ALPHABET, min_size=1, max_size=40
    ),
    tx_suffix=st.text(
        alphabet=_SQL_METACHAR_ALPHABET, min_size=1, max_size=40
    ),
    initial_cents=st.integers(min_value=100, max_value=100_000),
    amount_cents=st.integers(min_value=1, max_value=100),
)
def test_sql_injection_strings_handled_safely(
    sender_suffix: str,
    recipient_suffix: str,
    tx_suffix: str,
    initial_cents: int,
    amount_cents: int,
) -> None:
    """INV-001: SQL metacharacters in IDs execute as literal bound values."""
    sender_id = f"s'; DROP TABLE accounts; -- {sender_suffix}"
    recipient_id = f"r' OR '1'='1 -- {recipient_suffix}"
    tx_id = f"tx'); DELETE FROM accounts; -- {tx_suffix}"
    conn = _open_ledger()
    try:
        created_s = create_account(conn, sender_id, initial_cents)
        created_r = create_account(conn, recipient_id, 0)
        assert created_s.balance_cents == initial_cents
        assert created_r.balance_cents == 0
        receipt = transfer_cents(
            conn, tx_id, sender_id, recipient_id, amount_cents
        )
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == amount_cents
        _assert_account_state(conn, sender_id, initial_cents - amount_cents)
        _assert_account_state(conn, recipient_id, amount_cents)
    finally:
        conn.close()


@settings(max_examples=50)
@given(
    sender_initial=st.integers(min_value=10, max_value=50_000),
    recipient_initial=st.integers(min_value=0, max_value=50_000),
    valid_amount=st.integers(min_value=1, max_value=10),
    overdraft_extra=st.integers(min_value=1, max_value=1_000),
    bad_amount=st.integers(min_value=-100, max_value=0),
)
def test_atomic_transfer_rollback_and_conservation(
    sender_initial: int,
    recipient_initial: int,
    valid_amount: int,
    overdraft_extra: int,
    bad_amount: int,
) -> None:
    """INV-002: Failed transfers roll back and conserve total balances."""
    conn = _open_ledger()
    try:
        create_account(conn, "alice", sender_initial)
        create_account(conn, "bob", recipient_initial)
        receipt = transfer_cents(conn, "tx-valid", "alice", "bob", valid_amount)
        alice_bal = sender_initial - valid_amount
        bob_bal = recipient_initial + valid_amount
        assert receipt.sender_balance_cents == alice_bal
        assert receipt.recipient_balance_cents == bob_bal
        _expect_rejected_transfer(
            conn, "tx-overdraft", "alice", "bob", alice_bal + overdraft_extra
        )
        _expect_rejected_transfer(
            conn, "tx-unknown-rec", "alice", "charlie", 1
        )
        _expect_rejected_transfer(
            conn, "tx-unknown-snd", "charlie", "bob", 1
        )
        _expect_rejected_transfer(conn, "tx-valid", "alice", "bob", 1)
        _expect_rejected_transfer(conn, "tx-self", "alice", "alice", 1)
        _expect_rejected_transfer(conn, "tx-bad-amt", "alice", "bob", bad_amount)
        _assert_account_state(conn, "alice", alice_bal)
        _assert_account_state(conn, "bob", bob_bal)
        assert alice_bal + bob_bal == sender_initial + recipient_initial
    finally:
        conn.close()


def test_account_creation_and_lookup_validation() -> None:
    """Verify create_account and get_account boundary rejections."""
    conn = _open_ledger()
    try:
        create_account(conn, "acct-1", 500)
        _assert_account_state(conn, "acct-1", 500)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "acct-neg", -1)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "acct-1", 200)
        with pytest.raises(_REJECTED_ERRORS):
            get_account(conn, "missing-acct")
    finally:
        conn.close()
