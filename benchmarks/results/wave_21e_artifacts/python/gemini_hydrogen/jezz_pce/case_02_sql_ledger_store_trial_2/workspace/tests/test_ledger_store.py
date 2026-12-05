"""Falsification tests for the parameterized SQLite ledger store."""

import sqlite3
from typing import Literal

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

_ERR_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
_SURROGATE_CATEGORIES: tuple[Literal["Cs"]] = ("Cs",)

_SQLI_PAYLOADS = st.one_of(
    st.sampled_from([
        "'; DROP TABLE accounts; --",
        "' OR '1'='1",
        '"); DELETE FROM transfers; --',
        "admin'--",
        "1; UPDATE accounts SET balance_cents=999999;",
        "' UNION SELECT 1, 2 --",
    ]),
    st.text(
        alphabet=st.characters(blacklist_categories=_SURROGATE_CATEGORIES, blacklist_characters="\x00"),
        min_size=1,
        max_size=64,
    ).filter(lambda s: len(s.strip()) > 0),
)


def _assert_balances(
    conn: sqlite3.Connection,
    account_a: str,
    expected_a: int,
    account_b: str,
    expected_b: int,
) -> None:
    """Verify both account balances match expected cent totals."""
    rec_a = get_account(conn, account_a)
    rec_b = get_account(conn, account_b)
    assert isinstance(rec_a, AccountRecord)
    assert isinstance(rec_b, AccountRecord)
    assert rec_a.balance_cents == expected_a
    assert rec_b.balance_cents == expected_b


def _assert_rejected_transfer(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    """Verify an invalid transfer raises an error without changing sender balance."""
    before_sender = get_account(conn, sender_id).balance_cents
    with pytest.raises(_ERR_TYPES):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)
    after_sender = get_account(conn, sender_id).balance_cents
    assert after_sender == before_sender


@settings(max_examples=30)
@given(payload=_SQLI_PAYLOADS)
def test_sql_injection_strings_handled_safely(payload: str) -> None:
    """INV-001: SQL metacharacters in account_id and tx_id execute as literals."""
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        created = create_account(conn, payload, 1_000)
        create_account(conn, "recipient_safe", 500)
        assert created.account_id == payload
        assert created.balance_cents == 1_000

        fetched = get_account(conn, payload)
        assert fetched == created

        tx_id = f"tx_{payload[:200]}"
        receipt = transfer_cents(conn, tx_id, payload, "recipient_safe", 250)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == 250
        _assert_balances(conn, payload, 750, "recipient_safe", 750)
    finally:
        conn.close()


@settings(max_examples=40)
@given(
    initial_a=st.integers(min_value=0, max_value=100_000),
    initial_b=st.integers(min_value=0, max_value=100_000),
    amount=st.integers(min_value=1, max_value=100_000),
)
def test_atomic_transfer_rollback_and_conservation(
    initial_a: int,
    initial_b: int,
    amount: int,
) -> None:
    """INV-002: Failed transfers roll back cleanly and valid ones conserve cents."""
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        create_account(conn, "acct_a", initial_a)
        create_account(conn, "acct_b", initial_b)
        bal_a = initial_a
        bal_b = initial_b

        if amount <= initial_a:
            receipt = transfer_cents(conn, "tx_valid", "acct_a", "acct_b", amount)
            bal_a -= amount
            bal_b += amount
            assert receipt.sender_balance_cents == bal_a
            assert receipt.recipient_balance_cents == bal_b
            assert bal_a + bal_b == initial_a + initial_b
            _assert_rejected_transfer(conn, "tx_valid", "acct_a", "acct_b", 1)
            _assert_balances(conn, "acct_a", bal_a, "acct_b", bal_b)

        _assert_rejected_transfer(conn, "tx_overdraft", "acct_a", "acct_b", bal_a + 1)
        _assert_rejected_transfer(conn, "tx_unknown", "acct_a", "missing_acct", 1)
        _assert_rejected_transfer(conn, "tx_self", "acct_a", "acct_a", 1)
        _assert_rejected_transfer(conn, "tx_zero", "acct_a", "acct_b", 0)
        _assert_rejected_transfer(conn, "tx_neg", "acct_a", "acct_b", -5)
        _assert_balances(conn, "acct_a", bal_a, "acct_b", bal_b)
    finally:
        conn.close()


def test_account_creation_and_lookup_validation() -> None:
    """Reject empty/duplicate/negative accounts and unknown account lookups."""
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        acct = create_account(conn, "alice", 250)
        assert acct.account_id == "alice"
        assert acct.balance_cents == 250

        with pytest.raises(_ERR_TYPES):
            create_account(conn, "", 100)
        with pytest.raises(_ERR_TYPES):
            create_account(conn, "bob", -1)
        with pytest.raises(_ERR_TYPES):
            create_account(conn, "alice", 500)
        with pytest.raises(_ERR_TYPES):
            get_account(conn, "unknown")
    finally:
        conn.close()
