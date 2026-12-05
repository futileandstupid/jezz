"""Falsification tests for parameterized SQLite ledger repository invariants."""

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

_REJECTED_ERRORS = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
    sqlite3.Error,
)

_SQL_INJECTION_PAYLOADS = (
    "'; DROP TABLE accounts; --",
    "alice' OR '1'='1",
    "bob\"; DELETE FROM transfers; --",
    "acct' UNION SELECT 1, 999999 --",
    "tx'); INSERT INTO accounts VALUES ('hacker', 999999); --",
)


def _assert_balances(
    conn: sqlite3.Connection,
    expected: tuple[tuple[str, int], ...],
) -> None:
    """Verify each account in expected holds its exact cent balance."""
    for account_id, expected_cents in expected:
        record = get_account(conn, account_id)
        assert isinstance(record, AccountRecord)
        assert record.account_id == account_id
        assert record.balance_cents == expected_cents


def _assert_transfer_rejected(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    """Assert that an invalid transfer raises an expected domain or SQL error."""
    with pytest.raises(_REJECTED_ERRORS):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)


@given(
    payload=st.sampled_from(_SQL_INJECTION_PAYLOADS),
    tx_payload=st.sampled_from(_SQL_INJECTION_PAYLOADS),
    initial_cents=st.integers(min_value=100, max_value=100_000),
    amount_cents=st.integers(min_value=1, max_value=100),
)
def test_sql_injection_strings_handled_safely(
    payload: str,
    tx_payload: str,
    initial_cents: int,
    amount_cents: int,
) -> None:
    """INV-001: SQL metacharacters in IDs execute as literal bound values."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        canary = create_account(conn, "canary_acct", 500)
        assert canary.balance_cents == 500

        sender = create_account(conn, payload, initial_cents)
        recipient = create_account(conn, "safe_recipient", 0)
        assert sender.account_id == payload
        assert sender.balance_cents == initial_cents

        receipt = transfer_cents(conn, tx_payload, payload, "safe_recipient", amount_cents)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_payload
        assert receipt.amount_cents == amount_cents
        _assert_balances(
            conn,
            (
                ("canary_acct", 500),
                (payload, initial_cents - amount_cents),
                ("safe_recipient", amount_cents),
            ),
        )


@given(
    sender_init=st.integers(min_value=1, max_value=1_000_000),
    recipient_init=st.integers(min_value=0, max_value=1_000_000),
    amount=st.integers(min_value=1, max_value=1_000_000),
    overdraft_extra=st.integers(min_value=1, max_value=10_000),
)
def test_atomic_transfer_rollback_and_conservation(
    sender_init: int,
    recipient_init: int,
    amount: int,
    overdraft_extra: int,
) -> None:
    """INV-002: Failed transfers roll back and valid transfers conserve total cents."""
    transfer_amount = min(amount, sender_init)
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "sender", sender_init)
        create_account(conn, "recipient", recipient_init)

        receipt = transfer_cents(conn, "tx-valid", "sender", "recipient", transfer_amount)
        expected_sender = sender_init - transfer_amount
        expected_recipient = recipient_init + transfer_amount
        assert receipt.sender_balance_cents == expected_sender
        assert receipt.recipient_balance_cents == expected_recipient
        assert expected_sender + expected_recipient == sender_init + recipient_init

        _assert_transfer_rejected(conn, "tx-overdraft", "sender", "recipient", expected_sender + overdraft_extra)
        _assert_transfer_rejected(conn, "tx-missing-rcpt", "sender", "unknown_rcpt", 1)
        _assert_transfer_rejected(conn, "tx-missing-snd", "unknown_snd", "recipient", 1)
        _assert_transfer_rejected(conn, "tx-valid", "sender", "recipient", 1)
        _assert_balances(
            conn,
            (("sender", expected_sender), ("recipient", expected_recipient)),
        )


def test_account_and_transfer_validation_guards() -> None:
    """Verify rejection of empty IDs, negative balances, duplicates, and self-transfers."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "neg_acct", -1)
        with pytest.raises(_REJECTED_ERRORS):
            get_account(conn, "missing_acct")

        create_account(conn, "alice", 250)
        with pytest.raises(_REJECTED_ERRORS):
            create_account(conn, "alice", 100)

        _assert_transfer_rejected(conn, "tx-self", "alice", "alice", 50)
        _assert_transfer_rejected(conn, "tx-zero", "alice", "alice", 0)
        _assert_transfer_rejected(conn, "tx-neg", "alice", "missing", -10)
        _assert_balances(conn, (("alice", 250),))
