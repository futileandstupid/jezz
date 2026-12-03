"""Falsification tests for the parameterized SQLite ledger store."""

import contextlib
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
    "alice'; DROP TABLE accounts; --",
    'bob" OR "1"="1',
    "carol'); DELETE FROM transfers; --",
    "dave' UNION SELECT 1, 2 --",
)


def _verify_balances(
    conn: sqlite3.Connection,
    sender_id: str,
    recipient_id: str,
    expected_sender: int,
    expected_recipient: int,
) -> None:
    """Verify both accounts exist with exact expected balances and conserved sum."""
    sender = get_account(conn, sender_id)
    recipient = get_account(conn, recipient_id)
    assert isinstance(sender, AccountRecord)
    assert isinstance(recipient, AccountRecord)
    assert sender.balance_cents == expected_sender
    assert recipient.balance_cents == expected_recipient
    assert sender.balance_cents + recipient.balance_cents == expected_sender + expected_recipient


@given(payload=st.sampled_from(_SQLI_PAYLOADS))
def test_sql_injection_strings_handled_safely(payload: str) -> None:
    """INV-001: SQL metacharacters in identifiers execute as literal bound values."""
    with contextlib.closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        sender = create_account(conn, payload, 500)
        recipient = create_account(conn, "safe_recipient", 100)
        assert sender.account_id == payload
        assert recipient.account_id == "safe_recipient"
        receipt = transfer_cents(conn, payload, payload, "safe_recipient", 200)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == payload
        _verify_balances(conn, payload, "safe_recipient", 300, 300)


@given(
    sender_init=st.integers(min_value=0, max_value=1_000_000),
    recipient_init=st.integers(min_value=0, max_value=1_000_000),
    amount=st.integers(min_value=1, max_value=1_000_000),
)
def test_atomic_transfer_rollback_and_conservation(
    sender_init: int,
    recipient_init: int,
    amount: int,
) -> None:
    """INV-002: Transfers conserve total cents and roll back completely on failure."""
    with contextlib.closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", sender_init)
        create_account(conn, "bob", recipient_init)
        if amount <= sender_init:
            receipt = transfer_cents(conn, "tx-valid", "alice", "bob", amount)
            assert receipt.sender_balance_cents == sender_init - amount
            assert receipt.recipient_balance_cents == recipient_init + amount
            _verify_balances(conn, "alice", "bob", sender_init - amount, recipient_init + amount)
            with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
                transfer_cents(conn, "tx-valid", "alice", "bob", 1)
            _verify_balances(conn, "alice", "bob", sender_init - amount, recipient_init + amount)
            return
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-overdraft", "alice", "bob", amount)
        _verify_balances(conn, "alice", "bob", sender_init, recipient_init)


def test_invalid_operations_rejected_without_mutation() -> None:
    """Reject invalid account creations, lookups, self-transfers, and non-positive amounts."""
    with contextlib.closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", 250)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            create_account(conn, "", 100)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            create_account(conn, "neg", -1)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            create_account(conn, "alice", 100)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            get_account(conn, "missing")
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-self", "alice", "alice", 50)
        with pytest.raises((ValueError, TypeError, icontract.ViolationError)):
            transfer_cents(conn, "tx-zero", "alice", "missing", 0)
        assert get_account(conn, "alice").balance_cents == 250
