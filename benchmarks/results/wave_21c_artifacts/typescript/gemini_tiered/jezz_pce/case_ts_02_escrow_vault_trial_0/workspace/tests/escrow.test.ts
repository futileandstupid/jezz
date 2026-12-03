import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertLedgerInvariants(ledger: EscrowLedger): void {
  const total: bigint = ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  assert.equal(total, ledger.principalCents);
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

test('test_escrow_conserves_principal', (): void => {
  assert.throws((): EscrowLedger => openEscrow(0n), Error);
  assert.throws((): EscrowLedger => openEscrow(-50n), Error);

  const initial: EscrowLedger = openEscrow(1000n);
  assertLedgerInvariants(initial);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);

  const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
    eventId: 'evt-1',
    action: 'release',
    amountCents: 400n,
  });
  assertLedgerInvariants(afterRelease);
  assert.equal(afterRelease.releasedCents, 400n);
  assert.equal(afterRelease.heldCents, 600n);

  const afterFreeze: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'evt-2',
    action: 'freeze',
    amountCents: 0n,
  });
  assertLedgerInvariants(afterFreeze);
  assert.equal(afterFreeze.state, 'frozen');

  const afterUnfreeze: EscrowLedger = applyEscrowEvent(afterFreeze, {
    eventId: 'evt-3',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assertLedgerInvariants(afterUnfreeze);
  assert.equal(afterUnfreeze.state, 'funded');

  const afterRefund: EscrowLedger = applyEscrowEvent(afterUnfreeze, {
    eventId: 'evt-4',
    action: 'refund',
    amountCents: 350n,
  });
  assertLedgerInvariants(afterRefund);
  assert.equal(afterRefund.refundedCents, 350n);
  assert.equal(afterRefund.heldCents, 250n);

  assert.throws((): EscrowLedger => applyEscrowEvent(afterRefund, {
    eventId: 'evt-bad-zero',
    action: 'release',
    amountCents: 0n,
  }), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(afterRefund, {
    eventId: 'evt-bad-over',
    action: 'refund',
    amountCents: 251n,
  }), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(afterRefund, {
    eventId: 'evt-bad-freeze',
    action: 'freeze',
    amountCents: 1n,
  }), Error);

  const closed: EscrowLedger = applyEscrowEvent(afterRefund, {
    eventId: 'evt-5',
    action: 'release',
    amountCents: 250n,
  });
  assertLedgerInvariants(closed);
  assert.equal(closed.state, 'closed');
  assert.equal(closed.heldCents, 0n);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const initial: EscrowLedger = openEscrow(500n);
  const releaseEvt: EscrowEvent = { eventId: 'evt-rel-1', action: 'release', amountCents: 200n };
  const afterRelease: EscrowLedger = applyEscrowEvent(initial, releaseEvt);
  const replayRelease: EscrowLedger = applyEscrowEvent(afterRelease, releaseEvt);
  assert.deepEqual(replayRelease, afterRelease);
  assertLedgerInvariants(replayRelease);

  const freezeEvt: EscrowEvent = { eventId: 'evt-frz-1', action: 'freeze', amountCents: 0n };
  const frozen: EscrowLedger = applyEscrowEvent(afterRelease, freezeEvt);
  assert.equal(frozen.state, 'frozen');
  const replayInFrozen: EscrowLedger = applyEscrowEvent(frozen, releaseEvt);
  assert.deepEqual(replayInFrozen, frozen);

  assert.throws((): EscrowLedger => applyEscrowEvent(frozen, {
    eventId: 'evt-frz-rel',
    action: 'release',
    amountCents: 100n,
  }), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(frozen, {
    eventId: 'evt-frz-ref',
    action: 'refund',
    amountCents: 100n,
  }), Error);

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-unfrz-1',
    action: 'unfreeze',
    amountCents: 0n,
  });
  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'evt-close-1',
    action: 'refund',
    amountCents: 300n,
  });
  assert.equal(closed.state, 'closed');
  assertLedgerInvariants(closed);

  const replayInClosed: EscrowLedger = applyEscrowEvent(closed, freezeEvt);
  assert.deepEqual(replayInClosed, closed);

  assert.throws((): EscrowLedger => applyEscrowEvent(closed, {
    eventId: 'evt-cls-rel',
    action: 'release',
    amountCents: 1n,
  }), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(closed, {
    eventId: 'evt-cls-ref',
    action: 'refund',
    amountCents: 1n,
  }), Error);
});
