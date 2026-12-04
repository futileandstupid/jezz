"""Falsification tests for the parameterized SQLite ledger repository."""

from contextlib import closing
import sqlite3
from typing import Final

import icontract
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from jezz.guards import BudgetExceededError
from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_EXPECTED_ERRORS: Final = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
    sqlite3.Error,
)

_SQLI_PAYLOADS: Final[tuple[str, ...]] = (
    "'; DROP TABLE accounts; --",
    "'; DROP TABLE transfers; --",
    "' OR '1'='1",
    '" OR "1"="1',
    "alice'; UPDATE accounts SET balance_cents = 999999; --",
    "tx1'); DELETE FROM accounts; --",
    "acct/*comment*/1",
    "acct--comment",
)

_SQL_CHARS: Final[str] = "abcdefghijklmnopqrstuvwxyz0123456789'\"`;--/*=()"

_SQLI_TEXT: Final[st.SearchStrategy[str]] = st.one_of(
    st.sampled_from(_SQLI_PAYLOADS),
    st.text(alphabet=_SQL_CHARS, min_size=1, max_size=48).map(lambda s: f"id_{s}"),
)


def _assert_balances(
    conn: sqlite3.Connection,
    expected_sender: int,
    expected_recipient: int,
) -> None:
    """Verify exact sender and recipient balances in the ledger."""
    sender = get_account(conn, "sender")
    recipient = get_account(conn, "recipient")
    assert sender.balance_cents == expected_sender
    assert recipient.balance_cents == expected_recipient


@settings(max_examples=40, deadline=None)
@given(payload=_SQLI_TEXT, tx_payload=_SQLI_TEXT)
def test_sql_injection_strings_handled_safely(
    payload: str,
    tx_payload: str,
) -> None:
    """INV-001: SQL metacharacters in IDs execute as literal values without corruption."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        sentinel = create_account(conn, "sentinel_account", 1000)
        assert sentinel.balance_cents == 1000

        sender_id = payload
        recipient_id = f"rcpt_{payload}"
        tx_id = f"tx_{tx_payload}"

        acc_a = create_account(conn, sender_id, 500)
        acc_b = create_account(conn, recipient_id, 100)
        assert isinstance(acc_a, AccountRecord)
        assert isinstance(acc_b, AccountRecord)
        assert acc_a.account_id == sender_id
        assert acc_b.account_id == recipient_id

        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, 200)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.sender_balance_cents == 300
        assert receipt.recipient_balance_cents == 300
        assert receipt.amount_cents == 200

        assert get_account(conn, sender_id).balance_cents == 300
        assert get_account(conn, recipient_id).balance_cents == 300
        assert get_account(conn, "sentinel_account").balance_cents == 1000


@settings(max_examples=40, deadline=None)
@given(data=st.data())
def test_atomic_transfer_rollback_and_conservation(data: st.DataObject) -> None:
    """INV-002: Failed transfers raise an error and preserve exact prior balances."""
    sender_init = data.draw(st.integers(min_value=1, max_value=100_000))
    recipient_init = data.draw(st.integers(min_value=0, max_value=100_000))
    valid_amt = data.draw(st.integers(min_value=1, max_value=sender_init))
    overdraft_extra = data.draw(st.integers(min_value=1, max_value=10_000))

    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "sender", sender_init)
        create_account(conn, "recipient", recipient_init)

        receipt = transfer_cents(conn, "tx-valid", "sender", "recipient", valid_amt)
        expected_sender = sender_init - valid_amt
        expected_recipient = recipient_init + valid_amt
        assert receipt.sender_balance_cents + receipt.recipient_balance_cents == (
            sender_init + recipient_init
        )
        _assert_balances(conn, expected_sender, expected_recipient)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(
                conn,
                "tx-overdraft",
                "sender",
                "recipient",
                expected_sender + overdraft_extra,
            )
        _assert_balances(conn, expected_sender, expected_recipient)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-unknown-rcpt", "sender", "missing-acct", 1)
        _assert_balances(conn, expected_sender, expected_recipient)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-valid", "sender", "recipient", 1)
        _assert_balances(conn, expected_sender, expected_recipient)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-self", "sender", "sender", 1)
        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-zero", "sender", "recipient", 0)
        _assert_balances(conn, expected_sender, expected_recipient)


def test_account_creation_and_lookup_validation() -> None:
    """Verify create_account and get_account boundary validation."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "neg_acct", -1)

        created = create_account(conn, "alice", 250)
        assert created.account_id == "alice"
        assert created.balance_cents == 250

        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "alice", 500)

        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "unknown_acct")
