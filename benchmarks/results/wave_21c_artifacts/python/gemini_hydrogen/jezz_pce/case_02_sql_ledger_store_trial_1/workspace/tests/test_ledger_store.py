import sqlite3

import icontract
import pytest
from hypothesis import given, strategies as st

from jezz.guards import BudgetExceededError
from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

_SQLI_PAYLOADS = st.sampled_from(
    (
        "' OR '1'='1",
        "'; DROP TABLE accounts; --",
        "\"; DELETE FROM transfers; --",
        "alice' UNION SELECT 1, 2 --",
        "tx_1'); DROP TABLE accounts; --",
        "a/*comment*/b",
        "1=1; PRAGMA table_info(accounts);",
    )
)

_SAFE_IDS = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=48,
)


def _assert_balances(
    conn: sqlite3.Connection,
    expected: dict[str, int],
) -> None:
    for account_id, expected_cents in expected.items():
        record = get_account(conn, account_id)
        assert isinstance(record, AccountRecord)
        assert record.account_id == account_id
        assert record.balance_cents == expected_cents


@given(payload=_SQLI_PAYLOADS, tx_payload=_SQLI_PAYLOADS, amount=st.integers(min_value=1, max_value=5_000))
def test_sql_injection_strings_handled_safely(
    payload: str,
    tx_payload: str,
    amount: int,
) -> None:
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        sender_id = f"sender_{payload}"
        recipient_id = f"recip_{payload}"
        tx_id = f"tx_{tx_payload}"
        sentinel_id = "sentinel_safe"

        create_account(conn, sentinel_id, 999)
        sender = create_account(conn, sender_id, amount + 100)
        recipient = create_account(conn, recipient_id, 50)
        assert sender.account_id == sender_id
        assert recipient.balance_cents == 50

        receipt = transfer_cents(conn, tx_id, sender_id, recipient_id, amount)
        assert isinstance(receipt, TransferReceipt)
        assert receipt.tx_id == tx_id
        assert receipt.amount_cents == amount
        assert receipt.sender_balance_cents == 100
        assert receipt.recipient_balance_cents == 50 + amount

        _assert_balances(
            conn,
            {
                sentinel_id: 999,
                sender_id: 100,
                recipient_id: 50 + amount,
            },
        )
    finally:
        conn.close()


@given(
    sender_init=st.integers(min_value=0, max_value=10_000),
    recip_init=st.integers(min_value=0, max_value=10_000),
    valid_amount=st.integers(min_value=1, max_value=5_000),
    bad_amount=st.integers(min_value=-5_000, max_value=0),
)
def test_atomic_transfer_rollback_and_conservation(
    sender_init: int,
    recip_init: int,
    valid_amount: int,
    bad_amount: int,
) -> None:
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        create_account(conn, "alice", sender_init + valid_amount)
        create_account(conn, "bob", recip_init)

        receipt = transfer_cents(conn, "tx-ok", "alice", "bob", valid_amount)
        assert receipt.sender_balance_cents == sender_init
        assert receipt.recipient_balance_cents == recip_init + valid_amount

        expected = {"alice": sender_init, "bob": recip_init + valid_amount}

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-overdraft", "alice", "bob", sender_init + 1)
        _assert_balances(conn, expected)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-unknown-recip", "alice", "charlie", 1)
        _assert_balances(conn, expected)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-unknown-sender", "charlie", "bob", 1)
        _assert_balances(conn, expected)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-self", "alice", "alice", 1)
        _assert_balances(conn, expected)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-nonpos", "alice", "bob", bad_amount)
        _assert_balances(conn, expected)

        with pytest.raises(_EXPECTED_ERRORS):
            transfer_cents(conn, "tx-ok", "bob", "alice", 1)
        _assert_balances(conn, expected)
    finally:
        conn.close()


@given(account_id=_SAFE_IDS, initial_cents=st.integers(min_value=0, max_value=100_000))
def test_account_lifecycle_and_validation(
    account_id: str,
    initial_cents: int,
) -> None:
    conn = sqlite3.connect(":memory:")
    try:
        init_ledger_schema(conn)
        created = create_account(conn, account_id, initial_cents)
        assert created.account_id == account_id
        assert created.balance_cents == initial_cents
        assert get_account(conn, account_id) == created

        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, account_id, initial_cents)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "", 0)
        with pytest.raises(_EXPECTED_ERRORS):
            create_account(conn, "neg_acct", -1)
        with pytest.raises(_EXPECTED_ERRORS):
            get_account(conn, f"missing_{account_id}")
    finally:
        conn.close()
