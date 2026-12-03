"""Falsification and invariant tests for the parameterized SQLite ledger store."""

from contextlib import closing
import sqlite3

from hypothesis import given, strategies as st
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

_SQL_INJECTION_PAYLOADS: tuple[str, ...] = (
    "'; DROP TABLE accounts; --",
    "alice' OR '1'='1",
    "tx'; DELETE FROM transfers; --",
    'bob"; VACUUM; --',
    "a' UNION SELECT 1, 2 --",
)

_EXPECTED_ERRORS = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
    sqlite3.IntegrityError,
)


def _assert_balances(
    conn: sqlite3.Connection,
    sender_id: str,
    recipient_id: str,
    expected_sender: int,
    expected_recipient: int,
) -> None:
    """Verify that both accounts exist with exact expected balances."""
    sender = get_account(conn, sender_id)
    recipient = get_account(conn, recipient_id)
    assert sender.balance_cents == expected_sender
    assert recipient.balance_cents == expected_recipient
    assert sender.balance_cents + recipient.balance_cents == (
        expected_sender + expected_recipient
    )


def _assert_failed_transfer_preserves_state(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    """Assert that a failing transfer raises an error without mutating balances."""
    before_sender = get_account(conn, sender_id).balance_cents
    before_recipient = get_account(conn, recipient_id).balance_cents
    with pytest.raises(_EXPECTED_ERRORS):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)
    _assert_balances(
        conn,
        sender_id,
        recipient_id,
        before_sender,
        before_recipient,
    )


@given(
    raw_id=st.sampled_from(_SQL_INJECTION_PAYLOADS),
    raw_tx=st.sampled_from(_SQL_INJECTION_PAYLOADS),
    initial_cents=st.integers(min_value=100, max_value=10_000),
    amount_cents=st.integers(min_value=1, max_value=100),
)
def test_sql_injection_strings_handled_safely(
    raw_id: str,
    raw_tx: str,
    initial_cents: int,
    amount_cents: int,
) -> None:
    """INV-001: SQL metacharacters in identifiers execute as literal bound values."""
    sender_id = f"{raw_id}-sender"
    recipient_id = f"{raw_id}-recipient"
    tx_id = f"{raw_tx}-tx"
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        created = create_account(conn, sender_id, initial_cents)
        create_account(conn, recipient_id, 0)
        assert isinstance(created, AccountRecord)
        assert created.account_id == sender_id
        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == amount_cents
        _assert_balances(
            conn,
            sender_id,
            recipient_id,
            initial_cents - amount_cents,
            amount_cents,
        )


@given(data=st.data())
def test_atomic_transfer_rollback_and_conservation(data: st.DataObject) -> None:
    """INV-002: Failed transfers roll back atomically and conserve total balances."""
    initial_sender = data.draw(st.integers(min_value=10, max_value=50_000))
    initial_recipient = data.draw(st.integers(min_value=0, max_value=50_000))
    valid_amount = data.draw(st.integers(min_value=1, max_value=initial_sender))
    bad_amount = data.draw(st.integers(min_value=-100, max_value=0))
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "acct-sender", initial_sender)
        create_account(conn, "acct-recipient", initial_recipient)
        receipt = transfer_cents(
            conn, "tx-ok", "acct-sender", "acct-recipient", valid_amount
        )
        expected_sender = initial_sender - valid_amount
        expected_recipient = initial_recipient + valid_amount
        assert receipt.sender_balance_cents == expected_sender
        assert receipt.recipient_balance_cents == expected_recipient
        _assert_balances(
            conn, "acct-sender", "acct-recipient", expected_sender, expected_recipient
        )
        _assert_failed_transfer_preserves_state(
            conn, "tx-overdraft", "acct-sender", "acct-recipient", expected_sender + 1
        )
        _assert_failed_transfer_preserves_state(
            conn, "tx-ok", "acct-sender", "acct-recipient", 1
        )
        _assert_failed_transfer_preserves_state(
            conn, "tx-nonpos", "acct-sender", "acct-recipient", bad_amount
        )
        _assert_failed_transfer_preserves_state(
            conn, "tx-self", "acct-sender", "acct-sender", 1
        )
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-unknown", "acct-sender", "acct-missing", 1)
        _assert_balances(
            conn, "acct-sender", "acct-recipient", expected_sender, expected_recipient
        )


def test_account_creation_validation_and_lookup() -> None:
    """Verify account creation guards and unknown-account lookup error."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "acct-1", 500)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct-neg", -1)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct-1", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "acct-does-not-exist")
