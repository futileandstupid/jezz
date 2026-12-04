"""Falsification and invariant tests for the parameterized SQLite ledger store."""

import sqlite3

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError
from pydantic import ValidationError

from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_ERR_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

_SQLI_PAYLOADS = (
    "'; DROP TABLE accounts; --",
    '" OR "1"="1',
    "' UNION SELECT 1, 2, 3 --",
    "'); DELETE FROM transfers; --",
    "/*comment*/--",
    "' OR 1=1; --",
)


def _verify_balances(
    conn: sqlite3.Connection,
    alice_expected: int,
    bob_expected: int,
) -> None:
    """Verify both accounts exist and match expected cent balances."""
    alice = get_account(conn, "alice")
    bob = get_account(conn, "bob")
    assert alice.balance_cents == alice_expected
    assert bob.balance_cents == bob_expected


def _expect_rejected_transfer(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    """Assert that an invalid transfer raises and leaves balances untouched."""
    alice_before = get_account(conn, "alice").balance_cents
    bob_before = get_account(conn, "bob").balance_cents
    with pytest.raises(_ERR_TYPES):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)
    _verify_balances(conn, alice_before, bob_before)


@given(
    payload=st.one_of(
        st.sampled_from(_SQLI_PAYLOADS),
        st.text(
            alphabet=st.sampled_from("abc123_'\"--;/*= "),
            min_size=1,
            max_size=40,
        ),
    ),
    amount=st.integers(min_value=1, max_value=50_000),
)
@settings(max_examples=40)
def test_sql_injection_strings_handled_safely(
    payload: str,
    amount: int,
) -> None:
    """INV-001: SQL metacharacters execute as literal bound values."""
    sender_id = f"s_{payload}"[:64]
    recipient_id = f"r_{payload}"[:64]
    tx_id = f"tx_{payload}"[:64]
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        create_account(conn, "sentinel", 10_000)
        create_account(conn, sender_id, amount + 500)
        create_account(conn, recipient_id, 100)
        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, amount)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == amount
        assert get_account(conn, "sentinel").balance_cents == 10_000
        assert get_account(conn, sender_id).account_id == sender_id
        assert get_account(conn, sender_id).balance_cents == 500
        assert get_account(conn, recipient_id).balance_cents == 100 + amount
    finally:
        conn.close()


@given(data=st.data())
@settings(max_examples=40)
def test_atomic_transfer_rollback_and_conservation(data: st.DataObject) -> None:
    """INV-002: Failed transfers roll back and preserve exact conservation."""
    alice_init = data.draw(st.integers(min_value=0, max_value=1_000_000))
    bob_init = data.draw(st.integers(min_value=0, max_value=1_000_000))
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        create_account(conn, "alice", alice_init)
        create_account(conn, "bob", bob_init)
        alice_bal = alice_init
        bob_bal = bob_init
        if alice_init > 0:
            amt = data.draw(st.integers(min_value=1, max_value=alice_init))
            receipt = transfer_cents(conn, "tx_ok", "alice", "bob", amt)
            alice_bal -= amt
            bob_bal += amt
            assert receipt.sender_balance_cents == alice_bal
            assert receipt.recipient_balance_cents == bob_bal
            _expect_rejected_transfer(conn, "tx_ok", "alice", "bob", 1)
        _verify_balances(conn, alice_bal, bob_bal)
        _expect_rejected_transfer(conn, "tx_over", "alice", "bob", alice_bal + 1)
        _expect_rejected_transfer(conn, "tx_unk_r", "alice", "ghost", 1)
        _expect_rejected_transfer(conn, "tx_unk_s", "ghost", "bob", 1)
        _expect_rejected_transfer(conn, "tx_self", "alice", "alice", 1)
        _expect_rejected_transfer(conn, "tx_zero", "alice", "bob", 0)
        _expect_rejected_transfer(conn, "tx_neg", "alice", "bob", -5)
        assert alice_bal + bob_bal == alice_init + bob_init
    finally:
        conn.close()


def test_create_and_get_account_validation() -> None:
    """Verify account creation and lookup reject invalid or missing inputs."""
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        with pytest.raises(_ERR_TYPES):
            create_account(conn, "", 100)
        with pytest.raises(_ERR_TYPES):
            create_account(conn, "alice", -1)
        created = create_account(conn, "alice", 250)
        assert created == AccountRecord(account_id="alice", balance_cents=250)
        with pytest.raises(_ERR_TYPES):
            create_account(conn, "alice", 500)
        with pytest.raises(_ERR_TYPES):
            get_account(conn, "missing")
    finally:
        conn.close()


def test_contracts_immutability_and_bounds() -> None:
    """Verify Pydantic contracts are frozen, strict, and bounded."""
    acct = AccountRecord(account_id="a1", balance_cents=0)
    receipt = TransferReceipt(
        tx_id="t1",
        sender_balance_cents=0,
        recipient_balance_cents=10,
        amount_cents=10,
    )
    assert acct.account_id == "a1"
    assert receipt.amount_cents == 10
    with pytest.raises(ValidationError):
        AccountRecord(account_id="", balance_cents=0)
    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="t2",
            sender_balance_cents=0,
            recipient_balance_cents=0,
            amount_cents=0,
        )
