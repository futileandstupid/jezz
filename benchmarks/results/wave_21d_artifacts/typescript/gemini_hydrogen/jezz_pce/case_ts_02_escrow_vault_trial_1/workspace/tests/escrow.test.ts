import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  applyEscrowEvent,
  openEscrow,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConservation(ledger: EscrowLedger): void {
  const total: bigint = ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  assert.equal(total, ledger.principalCents);
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

function makeEvent(eventId: string, action: EscrowEvent['action'], amountCents: bigint): EscrowEvent {
  return { eventId, action, amountCents };
}

test('test_escrow_conserves_principal', (): void => {
  assert.throws((): EscrowLedger => openEscrow(0n));
  assert.throws((): EscrowLedger => openEscrow(-100n));

  const initial: EscrowLedger = openEscrow(1000n);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.appliedEventIds.length, 0);
  assertConservation(initial);

  const afterRelease: EscrowLedger = applyEscrowEvent(initial, makeEvent('evt-1', 'release', 400n));
  assert.equal(afterRelease.heldCents, 600n);
  assert.equal(afterRelease.releasedCents, 400n);
  assert.equal(afterRelease.state, 'funded');
  assert.equal(initial.heldCents, 1000n);
  assertConservation(afterRelease);

  const afterRefund: EscrowLedger = applyEscrowEvent(afterRelease, makeEvent('evt-2', 'refund', 250n));
  assert.equal(afterRefund.heldCents, 350n);
  assert.equal(afterRefund.refundedCents, 250n);
  assert.equal(afterRefund.state, 'funded');
  assertConservation(afterRefund);

  assert.throws((): EscrowLedger => applyEscrowEvent(afterRefund, makeEvent('evt-bad-0', 'release', 0n)));
  assert.throws((): EscrowLedger => applyEscrowEvent(afterRefund, makeEvent('evt-bad-over', 'refund', 351n)));
  assert.throws((): EscrowLedger => applyEscrowEvent(afterRefund, makeEvent('evt-bad-frz', 'freeze', 1n)));

  const frozen: EscrowLedger = applyEscrowEvent(afterRefund, makeEvent('evt-3', 'freeze', 0n));
  assert.equal(frozen.state, 'frozen');
  assertConservation(frozen);

  assert.throws((): EscrowLedger => applyEscrowEvent(frozen, makeEvent('evt-bad-unfrz', 'unfreeze', 1n)));

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, makeEvent('evt-4', 'unfreeze', 0n));
  assert.equal(unfrozen.state, 'funded');
  assertConservation(unfrozen);

  const closed: EscrowLedger = applyEscrowEvent(unfrozen, makeEvent('evt-5', 'release', 350n));
  assert.equal(closed.heldCents, 0n);
  assert.equal(closed.releasedCents, 750n);
  assert.equal(closed.refundedCents, 250n);
  assert.equal(closed.state, 'closed');
  assertConservation(closed);

  const fullRefundStart: EscrowLedger = openEscrow(500n);
  const fullRefundClosed: EscrowLedger = applyEscrowEvent(fullRefundStart, makeEvent('evt-full-ref', 'refund', 500n));
  assert.equal(fullRefundClosed.state, 'closed');
  assertConservation(fullRefundClosed);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const s0: EscrowLedger = openEscrow(500n);
  const s1: EscrowLedger = applyEscrowEvent(s0, makeEvent('e1', 'release', 200n));
  const s1Replay: EscrowLedger = applyEscrowEvent(s1, makeEvent('e1', 'release', 200n));
  assert.deepEqual(s1Replay, s1);

  const s2: EscrowLedger = applyEscrowEvent(s1, makeEvent('e2', 'freeze', 0n));
  assert.equal(s2.state, 'frozen');

  const s2ReplayOld: EscrowLedger = applyEscrowEvent(s2, makeEvent('e1', 'release', 200n));
  assert.deepEqual(s2ReplayOld, s2);

  const s2ReplayFreeze: EscrowLedger = applyEscrowEvent(s2, makeEvent('e2', 'freeze', 0n));
  assert.deepEqual(s2ReplayFreeze, s2);

  assert.throws((): EscrowLedger => applyEscrowEvent(s2, makeEvent('e3', 'release', 100n)));
  assert.throws((): EscrowLedger => applyEscrowEvent(s2, makeEvent('e4', 'refund', 100n)));

  const s3: EscrowLedger = applyEscrowEvent(s2, makeEvent('e5', 'unfreeze', 0n));
  const s4: EscrowLedger = applyEscrowEvent(s3, makeEvent('e6', 'refund', 300n));
  assert.equal(s4.state, 'closed');

  const s4Replay: EscrowLedger = applyEscrowEvent(s4, makeEvent('e6', 'refund', 300n));
  assert.deepEqual(s4Replay, s4);

  assert.throws((): EscrowLedger => applyEscrowEvent(s4, makeEvent('e7', 'release', 1n)));
  assert.throws((): EscrowLedger => applyEscrowEvent(s4, makeEvent('e8', 'refund', 1n)));
});
