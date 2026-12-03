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

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

_SQLI_PAYLOADS = (
    "alice'; DROP TABLE accounts; --",
    "bob' OR '1'='1",
    "tx'; DELETE FROM transfers; --",
    "\" OR 1=1 --",
    "a'); INSERT INTO accounts VALUES ('hack', 999999); --",
    "admin' UNION SELECT 1, 2 --",
)

_SQLI_STRATEGY = st.one_of(
    st.sampled_from(_SQLI_PAYLOADS),
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs", "Cc")),
        min_size=1,
        max_size=64,
    ).filter(lambda value: value.strip() != ""),
)


def _assert_balances(
    conn: sqlite3.Connection,
    sender_id: str,
    expected_sender: int,
    recipient_id: str,
    expected_recipient: int,
) -> None:
    """Verify that sender and recipient balances match expected values."""
    sender = get_account(conn, sender_id)
    recipient = get_account(conn, recipient_id)
    assert sender.balance_cents == expected_sender
    assert recipient.balance_cents == expected_recipient


def _assert_transfer_rejected(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
) -> None:
    """Verify that an invalid transfer raises an expected domain or contract error."""
    with pytest.raises(_EXPECTED_ERRORS):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)


@given(
    sender_id=_SQLI_STRATEGY,
    recipient_id=_SQLI_STRATEGY,
    tx_id=_SQLI_STRATEGY,
    initial_sender=st.integers(min_value=1, max_value=1_000_000),
    amount_cents=st.integers(min_value=1, max_value=1_000_000),
)
def test_sql_injection_strings_handled_safely(
    sender_id: str,
    recipient_id: str,
    tx_id: str,
    initial_sender: int,
    amount_cents: int,
) -> None:
    """INV-001: SQL metacharacters in identifiers execute literally without corruption."""
    safe_recipient = f"{recipient_id}_rcpt"
    if sender_id == safe_recipient:
        safe_recipient = f"{safe_recipient}_alt"
    sentinel_id = "sentinel_account_untouched"
    if sender_id == sentinel_id or safe_recipient == sentinel_id:
        return
    transfer_amount = min(amount_cents, initial_sender)
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, sentinel_id, 5_000)
        created_sender = create_account(conn, sender_id, initial_sender)
        created_recipient = create_account(conn, safe_recipient, 0)
        assert isinstance(created_sender, AccountRecord)
        assert created_sender.account_id == sender_id
        assert created_recipient.account_id == safe_recipient
        receipt = transfer_cents(conn, tx_id, sender_id, safe_recipient, transfer_amount)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == transfer_amount
        _assert_balances(
            conn,
            sender_id,
            initial_sender - transfer_amount,
            safe_recipient,
            transfer_amount,
        )
        assert get_account(conn, sentinel_id).balance_cents == 5_000


@given(
    initial_a=st.integers(min_value=1, max_value=1_000_000),
    initial_b=st.integers(min_value=1, max_value=1_000_000),
    raw_transfer=st.integers(min_value=1, max_value=1_000_000),
    bad_amount=st.integers(min_value=-1_000, max_value=0),
)
def test_atomic_transfer_rollback_and_conservation(
    initial_a: int,
    initial_b: int,
    raw_transfer: int,
    bad_amount: int,
) -> None:
    """INV-002: Failed transfers raise and preserve exact prior balances and conservation."""
    amount = min(raw_transfer, initial_a)
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "acct_a", initial_a)
        create_account(conn, "acct_b", initial_b)
        receipt = transfer_cents(conn, "tx_valid", "acct_a", "acct_b", amount)
        expected_a = initial_a - amount
        expected_b = initial_b + amount
        assert receipt.sender_balance_cents == expected_a
        assert receipt.recipient_balance_cents == expected_b
        assert expected_a + expected_b == initial_a + initial_b
        _assert_balances(conn, "acct_a", expected_a, "acct_b", expected_b)
        _assert_transfer_rejected(conn, "tx_overdraft", "acct_a", "acct_b", expected_a + 1)
        _assert_transfer_rejected(conn, "tx_unknown_rcpt", "acct_a", "missing_rcpt", 1)
        _assert_transfer_rejected(conn, "tx_unknown_snd", "missing_snd", "acct_b", 1)
        _assert_transfer_rejected(conn, "tx_valid", "acct_b", "acct_a", 1)
        _assert_transfer_rejected(conn, "tx_self", "acct_b", "acct_b", 1)
        _assert_transfer_rejected(conn, "tx_nonpos", "acct_a", "acct_b", bad_amount)
        _assert_balances(conn, "acct_a", expected_a, "acct_b", expected_b)


def test_account_creation_and_lookup_validation() -> None:
    """Verify account creation and lookup reject empty, negative, duplicate, or missing inputs."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        acct = create_account(conn, "acct_main", 250)
        assert acct.account_id == "acct_main"
        assert acct.balance_cents == 250
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct_neg", -1)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct_main", 500)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "acct_nonexistent")
