"""Falsification tests for the parameterized SQLite ledger repository."""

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

_EXPECTED_ERRORS = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)

_SQLI_PAYLOADS = (
    "'; DROP TABLE accounts; --",
    "' OR '1'='1",
    "a'); DELETE FROM transfers; --",
    "\" UNION SELECT sql FROM sqlite_master --",
)


def _assert_balances(
    conn: sqlite3.Connection,
    expected: tuple[tuple[str, int], ...],
) -> None:
    for account_id, expected_cents in expected:
        record = get_account(conn, account_id)
        assert record.account_id == account_id
        assert record.balance_cents == expected_cents


def _verify_failed_transfer(
    conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: int,
    expected: tuple[tuple[str, int], ...],
) -> None:
    with pytest.raises((*_EXPECTED_ERRORS, sqlite3.Error)):
        transfer_cents(conn, tx_id, sender_id, recipient_id, amount_cents)
    _assert_balances(conn, expected)


@given(
    payload=st.sampled_from(_SQLI_PAYLOADS),
    suffix=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126),
        min_size=1,
        max_size=16,
    ),
)
def test_sql_injection_strings_handled_safely(
    payload: str,
    suffix: str,
) -> None:
    """Verify SQL metacharacters in IDs execute as literal bound parameters."""
    malicious_acct = f"{payload}{suffix}"
    malicious_tx = f"tx{payload}{suffix}"
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        baseline = create_account(conn, "baseline", 500)
        injected = create_account(conn, malicious_acct, 250)
        assert isinstance(baseline, AccountRecord)
        assert injected.account_id == malicious_acct
        assert injected.balance_cents == 250
        receipt = transfer_cents(conn, malicious_tx, malicious_acct, "baseline", 100)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == malicious_tx
        assert receipt.amount_cents == 100
        _assert_balances(conn, (("baseline", 600), (malicious_acct, 150)))


@given(
    initial_a=st.integers(min_value=0, max_value=100_000),
    initial_b=st.integers(min_value=0, max_value=100_000),
    amount=st.integers(min_value=1, max_value=50_000),
)
def test_atomic_transfer_rollback_and_conservation(
    initial_a: int,
    initial_b: int,
    amount: int,
) -> None:
    """Verify failed transfers roll back cleanly and valid transfers conserve cents."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "acct-a", initial_a)
        create_account(conn, "acct-b", initial_b)
        baseline = (("acct-a", initial_a), ("acct-b", initial_b))
        _verify_failed_transfer(conn, "tx-over", "acct-a", "acct-b", initial_a + 1, baseline)
        _verify_failed_transfer(conn, "tx-no-rcpt", "acct-a", "missing", 1, baseline)
        _verify_failed_transfer(conn, "tx-no-send", "missing", "acct-b", 1, baseline)
        _verify_failed_transfer(conn, "tx-self", "acct-a", "acct-a", 1, baseline)
        _verify_failed_transfer(conn, "tx-zero", "acct-a", "acct-b", 0, baseline)
        _verify_failed_transfer(conn, "tx-neg", "acct-a", "acct-b", -5, baseline)
        if initial_a >= amount:
            receipt = transfer_cents(conn, "tx-ok", "acct-a", "acct-b", amount)
            assert receipt.sender_balance_cents + receipt.recipient_balance_cents == initial_a + initial_b
            after_ok = (("acct-a", initial_a - amount), ("acct-b", initial_b + amount))
            _assert_balances(conn, after_ok)
            _verify_failed_transfer(conn, "tx-ok", "acct-a", "acct-b", 1, after_ok)


def test_create_and_get_account_validation() -> None:
    """Verify account creation and lookup reject invalid or missing inputs."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "acct-1", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "acct-neg", -1)
        with pytest.raises((*_EXPECTED_ERRORS, sqlite3.Error)):
            create_account(conn, "acct-1", 50)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, "does-not-exist")
