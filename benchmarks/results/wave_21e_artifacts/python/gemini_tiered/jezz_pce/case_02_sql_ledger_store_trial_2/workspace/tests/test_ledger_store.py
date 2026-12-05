"""Falsification tests for the parameterized SQLite ledger store."""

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

_SQL_METACHAR_IDS = st.sampled_from(
    (
        "'; DROP TABLE accounts; --",
        "' OR '1'='1",
        "a'; DELETE FROM transfers; --",
        '" UNION SELECT 1, 2 --',
        "acct); INSERT INTO accounts VALUES ('evil', 999999); --",
        "tx'/**/OR/**/1=1",
        "user\\';--",
        "%s_%d_?;'",
    )
)

_SAFE_IDS = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=64,
)


def _assert_balances(
    conn: sqlite3.Connection,
    sender_id: str,
    expected_sender: int,
    recipient_id: str,
    expected_recipient: int,
) -> None:
    """Verify that both accounts exist and match expected cent balances."""
    sender = get_account(conn, sender_id)
    recipient = get_account(conn, recipient_id)
    assert sender.account_id == sender_id
    assert sender.balance_cents == expected_sender
    assert recipient.account_id == recipient_id
    assert recipient.balance_cents == expected_recipient


@settings(max_examples=25, deadline=None)
@given(data=st.data())
def test_sql_injection_strings_handled_safely(data: st.DataObject) -> None:
    """INV-001: SQL metacharacters in IDs execute as literals without corruption."""
    sender_id = data.draw(st.one_of(_SQL_METACHAR_IDS, _SAFE_IDS))
    recipient_id = data.draw(
        st.one_of(_SQL_METACHAR_IDS, _SAFE_IDS).filter(lambda s: s != sender_id)
    )
    tx_id = data.draw(st.one_of(_SQL_METACHAR_IDS, _SAFE_IDS))
    initial_sender = data.draw(st.integers(min_value=100, max_value=100_000))
    initial_recipient = data.draw(st.integers(min_value=0, max_value=100_000))
    amount = data.draw(st.integers(min_value=1, max_value=initial_sender))

    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        acc_a = create_account(conn, sender_id, initial_sender)
        acc_b = create_account(conn, recipient_id, initial_recipient)
        assert isinstance(acc_a, AccountRecord)
        assert isinstance(acc_b, AccountRecord)
        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, amount)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        _assert_balances(
            conn,
            sender_id,
            initial_sender - amount,
            recipient_id,
            initial_recipient + amount,
        )


@settings(max_examples=25, deadline=None)
@given(data=st.data())
def test_atomic_transfer_rollback_and_conservation(data: st.DataObject) -> None:
    """INV-002: Failed transfers raise and preserve exact prior balances."""
    sender_balance = data.draw(st.integers(min_value=0, max_value=50_000))
    recipient_balance = data.draw(st.integers(min_value=0, max_value=50_000))
    overdraft_amount = sender_balance + data.draw(st.integers(min_value=1, max_value=10_000))

    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", sender_balance)
        create_account(conn, "bob", recipient_balance)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-overdraft", "alice", "bob", overdraft_amount)
        _assert_balances(conn, "alice", sender_balance, "bob", recipient_balance)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-missing", "alice", "nobody", 1)
        _assert_balances(conn, "alice", sender_balance, "bob", recipient_balance)

        if sender_balance >= 1:
            amount = data.draw(st.integers(min_value=1, max_value=sender_balance))
            receipt = transfer_cents(conn, "tx-ok", "alice", "bob", amount)
            assert receipt.sender_balance_cents + receipt.recipient_balance_cents == (
                sender_balance + recipient_balance
            )
            with pytest.raises(_EXPECTED_ERRORS):
                transfer_cents(conn, "tx-ok", "alice", "bob", 1)
            _assert_balances(
                conn,
                "alice",
                sender_balance - amount,
                "bob",
                recipient_balance + amount,
            )


def test_account_validation_and_unknown_lookup() -> None:
    """Verify account creation bounds, duplicate rejection, and unknown lookup."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "alice", -1)
        created = create_account(conn, "alice", 250)
        assert created.balance_cents == 250
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "alice", 250)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "unknown")


def test_transfer_rejects_self_and_non_positive_amounts() -> None:
    """Verify self-transfers and non-positive amounts fail without mutation."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", 500)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-self", "alice", "alice", 10)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-zero", "alice", "alice", 0)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-neg", "alice", "alice", -5)
        assert get_account(conn, "alice").balance_cents == 500
