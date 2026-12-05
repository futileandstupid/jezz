"""Falsification tests for the parameterized SQLite ledger store."""

from contextlib import closing
import sqlite3

import icontract
from hypothesis import example, given, strategies as st
from pydantic import ValidationError
import pytest

from ledger_store.contracts import AccountRecord, TransferReceipt
from ledger_store.repository import (
    create_account,
    get_account,
    init_ledger_schema,
    transfer_cents,
)

_EXPECTED_ERROR_TYPES: tuple[type[BaseException], ...] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
)


def _assert_balances(
    conn: sqlite3.Connection,
    alice_expected: int,
    bob_expected: int,
) -> None:
    """Verify both account balances match expected cent totals."""
    assert get_account(conn, "alice").balance_cents == alice_expected
    assert get_account(conn, "bob").balance_cents == bob_expected


@given(payload=st.text(min_size=1, max_size=64).filter(lambda s: s != "safe_baseline"))
@example("a'); DROP TABLE accounts; --")
@example("' OR '1'='1")
@example("tx'; DELETE FROM transfers; --")
def test_sql_injection_strings_handled_safely(payload: str) -> None:
    """INV-001: SQL metacharacters in account_id or tx_id execute as literal values."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "safe_baseline", 1_000)
        created = create_account(conn, payload, 500)
        assert created == AccountRecord(account_id=payload, balance_cents=500)
        fetched = get_account(conn, payload)
        assert fetched == created
        receipt = transfer_cents(conn, payload, payload, "safe_baseline", 100)
        assert receipt == TransferReceipt(
            tx_id=payload,
            sender_balance_cents=400,
            recipient_balance_cents=1_100,
            amount_cents=100,
        )
        assert get_account(conn, "safe_baseline").balance_cents == 1_100
        assert get_account(conn, payload).balance_cents == 400


@given(data=st.data())
def test_atomic_transfer_rollback_and_conservation(data: st.DataObject) -> None:
    """INV-002: Failed transfers roll back atomically and conserve total cents."""
    alice_init = data.draw(st.integers(min_value=0, max_value=100_000))
    bob_init = data.draw(st.integers(min_value=0, max_value=100_000))
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        create_account(conn, "alice", alice_init)
        create_account(conn, "bob", bob_init)
        alice_now = alice_init
        bob_now = bob_init
        if alice_init >= 1:
            amt = data.draw(st.integers(min_value=1, max_value=alice_init))
            receipt = transfer_cents(conn, "tx_ok", "alice", "bob", amt)
            alice_now -= amt
            bob_now += amt
            assert receipt.sender_balance_cents == alice_now
            assert receipt.recipient_balance_cents == bob_now
            assert alice_now + bob_now == alice_init + bob_init
            with pytest.raises(_EXPECTED_ERROR_TYPES):
                transfer_cents(conn, "tx_ok", "alice", "bob", 1)
            _assert_balances(conn, alice_now, bob_now)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            transfer_cents(conn, "tx_overdraft", "alice", "bob", alice_now + 1)
        _assert_balances(conn, alice_now, bob_now)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            transfer_cents(conn, "tx_no_rec", "alice", "ghost", 1)
        _assert_balances(conn, alice_now, bob_now)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            transfer_cents(conn, "tx_no_snd", "ghost", "bob", 1)
        _assert_balances(conn, alice_now, bob_now)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            transfer_cents(conn, "tx_self", "alice", "alice", 1)
        _assert_balances(conn, alice_now, bob_now)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            transfer_cents(conn, "tx_zero", "alice", "bob", 0)
        _assert_balances(conn, alice_now, bob_now)


def test_create_and_get_account_validation() -> None:
    """Verify account creation rejects invalid inputs and unknown lookups raise ValueError."""
    with closing(sqlite3.connect(":memory:")) as conn:
        init_ledger_schema(conn)
        zero_acc = create_account(conn, "zero", 0)
        assert zero_acc == AccountRecord(account_id="zero", balance_cents=0)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            create_account(conn, "", 100)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            create_account(conn, "neg", -1)
        with pytest.raises(_EXPECTED_ERROR_TYPES):
            create_account(conn, "zero", 50)
        with pytest.raises(ValueError):
            get_account(conn, "missing")


def test_contracts_strict_frozen_models() -> None:
    """Verify AccountRecord and TransferReceipt enforce frozen, strict, bounded schemas."""
    acc = AccountRecord(account_id="a1", balance_cents=0)
    receipt = TransferReceipt(
        tx_id="t1",
        sender_balance_cents=0,
        recipient_balance_cents=10,
        amount_cents=10,
    )
    with pytest.raises(ValidationError):
        acc.balance_cents = 5  # frozen
    with pytest.raises(ValidationError):
        AccountRecord(account_id="", balance_cents=0)
    with pytest.raises(ValidationError):
        TransferReceipt(
            tx_id="t2",
            sender_balance_cents=0,
            recipient_balance_cents=0,
            amount_cents=0,
        )
    assert receipt.amount_cents == 10
