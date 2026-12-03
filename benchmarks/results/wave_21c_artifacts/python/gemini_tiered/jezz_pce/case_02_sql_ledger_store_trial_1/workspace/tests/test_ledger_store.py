"""Falsification tests for parameterized SQLite ledger store invariants."""

from __future__ import annotations

import sqlite3

import icontract
import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from jezz.guards import BudgetExceededError
from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_EXPECTED_ERRORS: tuple[type[Exception], ...] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
    ValidationError,
)

_SQLI_PAYLOADS: tuple[str, ...] = (
    "'; DROP TABLE accounts; --",
    "' OR '1'='1",
    "a'); DELETE FROM transfers; --",
    "\" UNION SELECT * FROM sqlite_master --",
    "acct' --",
    "tx; VACUUM; --",
    "' OR 1=1; --",
)

_SQLI_AND_TEXT = st.one_of(
    st.sampled_from(_SQLI_PAYLOADS),
    st.text(
        alphabet=st.characters(codec="utf-8", exclude_characters="\x00"),
        min_size=1,
        max_size=64,
    ),
)


def _open_initialized_db() -> sqlite3.Connection:
    """Open an in-memory SQLite database and initialize the ledger schema."""
    conn = sqlite3.connect(":memory:")
    init_ledger_schema(conn)
    return conn


def _assert_balances_conserved(
    conn: sqlite3.Connection,
    sender_id: str,
    expected_sender_cents: int,
    recipient_id: str,
    expected_recipient_cents: int,
) -> None:
    """Verify that both accounts retain their exact expected balances."""
    sender = get_account(conn, sender_id)
    recipient = get_account(conn, recipient_id)
    assert sender.balance_cents == expected_sender_cents
    assert recipient.balance_cents == expected_recipient_cents
    assert sender.balance_cents + recipient.balance_cents == (
        expected_sender_cents + expected_recipient_cents
    )


def _assert_transfer_rejected_preserving_balances(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    """Verify an invalid transfer raises and leaves existing balances untouched."""
    before_sender = get_account(conn, sender_id)
    before_recipient = get_account(conn, recipient_id)
    with pytest.raises(_EXPECTED_ERRORS):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)
    _assert_balances_conserved(
        conn,
        sender_id,
        before_sender.balance_cents,
        recipient_id,
        before_recipient.balance_cents,
    )


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(
    account_payload=_SQLI_AND_TEXT,
    recipient_payload=_SQLI_AND_TEXT,
    tx_payload=_SQLI_AND_TEXT,
    initial_cents=st.integers(min_value=100, max_value=100_000),
    amount_cents=st.integers(min_value=1, max_value=100),
)
def test_sql_injection_strings_handled_safely(
    account_payload: str,
    recipient_payload: str,
    tx_payload: str,
    initial_cents: int,
    amount_cents: int,
) -> None:
    """INV-001: Bound '?' placeholders treat SQL metacharacters as literal data."""
    assume(account_payload != recipient_payload)
    conn = _open_initialized_db()
    try:
        sender = create_account(conn, account_payload, initial_cents)
        recipient = create_account(conn, recipient_payload, initial_cents)
        assert isinstance(sender, AccountRecord)
        assert sender.account_id == account_payload
        assert recipient.account_id == recipient_payload
        receipt = transfer_cents(
            conn, tx_payload, account_payload, recipient_payload, amount_cents
        )
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_payload
        _assert_balances_conserved(
            conn,
            account_payload,
            initial_cents - amount_cents,
            recipient_payload,
            initial_cents + amount_cents,
        )
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "'; DROP TABLE accounts; --unseen")
    finally:
        conn.close()


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(
    sender_initial=st.integers(min_value=0, max_value=100_000),
    recipient_initial=st.integers(min_value=0, max_value=100_000),
    bad_amount=st.integers(min_value=-1_000, max_value=0),
    data=st.data(),
)
def test_atomic_transfer_rollback_and_conservation(
    sender_initial: int,
    recipient_initial: int,
    bad_amount: int,
    data: st.DataObject,
) -> None:
    """INV-002: Failed transfers raise without partial mutations and conserve cents."""
    conn = _open_initialized_db()
    try:
        create_account(conn, "acct_sender", sender_initial)
        create_account(conn, "acct_recipient", recipient_initial)
        _assert_transfer_rejected_preserving_balances(
            conn, "tx_overdraft", "acct_sender", "acct_recipient", sender_initial + 1
        )
        _assert_transfer_rejected_preserving_balances(
            conn, "tx_nonpos", "acct_sender", "acct_recipient", bad_amount
        )
        _assert_transfer_rejected_preserving_balances(
            conn, "tx_self", "acct_sender", "acct_sender", 1
        )
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx_unknown_r", "acct_sender", "acct_missing", 1)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx_unknown_s", "acct_missing", "acct_recipient", 1)
        _assert_balances_conserved(
            conn, "acct_sender", sender_initial, "acct_recipient", recipient_initial
        )
        if sender_initial >= 1:
            valid_amount = data.draw(st.integers(min_value=1, max_value=sender_initial))
            receipt = transfer_cents(
                conn, "tx_valid", "acct_sender", "acct_recipient", valid_amount
            )
            assert receipt.amount_cents == valid_amount
            _assert_transfer_rejected_preserving_balances(
                conn, "tx_valid", "acct_sender", "acct_recipient", 1
            )
    finally:
        conn.close()


def test_create_account_validation_rejects_invalid_inputs() -> None:
    """Verify create_account rejects empty IDs, negative balances, and duplicates."""
    conn = _open_initialized_db()
    try:
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct_neg", -1)
        created = create_account(conn, "acct_dup", 50)
        assert created.balance_cents == 50
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct_dup", 25)
        assert get_account(conn, "acct_dup").balance_cents == 50
    finally:
        conn.close()


def test_get_account_unknown_raises() -> None:
    """Verify get_account raises for an unknown account_id."""
    conn = _open_initialized_db()
    try:
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "acct_nonexistent")
    finally:
        conn.close()
