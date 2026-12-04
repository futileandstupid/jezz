from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from pydantic import ValidationError

from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)


@pytest.fixture
def ledger_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    init_ledger_schema(conn)
    return conn


def test_init_ledger_schema_is_idempotent() -> None:
    conn = sqlite3.connect(":memory:")
    init_ledger_schema(conn)
    init_ledger_schema(conn)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {"accounts", "transfers"} <= tables


def test_create_and_get_account(ledger_conn: sqlite3.Connection) -> None:
    created = create_account(ledger_conn, "acct-1", 500)
    assert created == AccountRecord(account_id="acct-1", balance_cents=500)
    assert get_account(ledger_conn, "acct-1") == created

    zero_acct = create_account(ledger_conn, "acct-zero", 0)
    assert zero_acct == AccountRecord(account_id="acct-zero", balance_cents=0)
    assert get_account(ledger_conn, "acct-zero") == zero_acct


@pytest.mark.parametrize(
    ("account_id", "initial_cents"),
    [
        ("", 100),
        ("   ", 100),
        ("acct-neg", -1),
        ("acct-float", 10.5),
        ("acct-bool", True),
    ],
)
def test_create_account_rejects_invalid_inputs(
    ledger_conn: sqlite3.Connection,
    account_id: str,
    initial_cents: Any,
) -> None:
    create_account(ledger_conn, "acct-1", 500)

    with pytest.raises(ValueError):
        create_account(ledger_conn, account_id, initial_cents)

    assert get_account(ledger_conn, "acct-1") == AccountRecord(
        account_id="acct-1", balance_cents=500
    )


def test_create_account_rejects_duplicate(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "acct-1", 500)

    with pytest.raises(ValueError, match="already exists"):
        create_account(ledger_conn, "acct-1", 900)

    assert get_account(ledger_conn, "acct-1").balance_cents == 500


def test_get_account_rejects_unknown_or_empty(ledger_conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="not found"):
        get_account(ledger_conn, "nonexistent")

    with pytest.raises(ValueError):
        get_account(ledger_conn, "")

    with pytest.raises(ValueError):
        get_account(ledger_conn, "   ")


def test_transfer_cents_atomic_and_conserves_total(ledger_conn: sqlite3.Connection) -> None:
    create_account(ledger_conn, "sender", 1000)
    create_account(ledger_conn, "recipient", 250)

    receipt = transfer_cents(ledger_conn, "tx-001", "sender", "recipient", 400)
    assert receipt == TransferReceipt(
        tx_id="tx-001",
        sender_balance_cents=600,
        recipient_balance_cents=650,
        amount_cents=400,
    )

    sender = get_account(ledger_conn, "sender")
    recipient = get_account(ledger_conn, "recipient")
    assert sender.balance_cents == 600
    assert recipient.balance_cents == 650
    assert sender.balance_cents + recipient.balance_cents == 1250


@pytest.mark.parametrize(
    ("tx_id", "sender_id", "recipient_id", "amount_cents"),
    [
        ("", "sender", "recipient", 50),
        ("   ", "sender", "recipient", 50),
        ("tx-zero", "sender", "recipient", 0),
        ("tx-neg", "sender", "recipient", -10),
        ("tx-float", "sender", "recipient", 12.5),
        ("tx-bool", "sender", "recipient", True),
        ("tx-self", "sender", "sender", 50),
        ("tx-no-sender", "missing", "recipient", 50),
        ("tx-no-recipient", "sender", "missing", 50),
        ("tx-overdraft", "sender", "recipient", 301),
        ("tx-001", "sender", "recipient", 50),
    ],
)
def test_transfer_cents_rejects_invalid_and_rolls_back(
    ledger_conn: sqlite3.Connection,
    tx_id: str,
    sender_id: str,
    recipient_id: str,
    amount_cents: Any,
) -> None:
    create_account(ledger_conn, "sender", 300)
    create_account(ledger_conn, "recipient", 200)
    transfer_cents(ledger_conn, "tx-001", "sender", "recipient", 100)
    transfer_cents(ledger_conn, "tx-000", "recipient", "sender", 100)

    with pytest.raises(ValueError):
        transfer_cents(ledger_conn, tx_id, sender_id, recipient_id, amount_cents)

    assert get_account(ledger_conn, "sender").balance_cents == 300
    assert get_account(ledger_conn, "recipient").balance_cents == 200


def test_transfer_cents_works_in_autocommit_mode() -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    init_ledger_schema(conn)
    create_account(conn, "a", 500)
    create_account(conn, "b", 100)

    receipt = transfer_cents(conn, "tx-auto-1", "a", "b", 200)
    assert receipt.sender_balance_cents == 300
    assert receipt.recipient_balance_cents == 300

    with pytest.raises(ValueError):
        transfer_cents(conn, "tx-auto-2", "a", "b", 400)

    assert get_account(conn, "a").balance_cents == 300
    assert get_account(conn, "b").balance_cents == 300


def test_contracts_reject_extra_fields_and_non_strict_types() -> None:
    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct-1", balance_cents=100, unexpected=True)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct-1", balance_cents=100.0)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        AccountRecord(account_id="acct-1", balance_cents=True)

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=100,
            recipient_balance_cents=200,
            amount_cents=50,
            extra_field="nope",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=100,
            recipient_balance_cents=200,
            amount_cents=50.0,  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="tx-1",
            sender_balance_cents=100,
            recipient_balance_cents=200,
            amount_cents=0,
        )
