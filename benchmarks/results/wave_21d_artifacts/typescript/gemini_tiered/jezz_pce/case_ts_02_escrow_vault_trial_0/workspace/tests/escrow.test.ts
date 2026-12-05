import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowLedger,
  type EscrowEvent,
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
  assert.throws((): EscrowLedger => openEscrow(0n), Error);
  assert.throws((): EscrowLedger => openEscrow(-50n), Error);

  const l0: EscrowLedger = openEscrow(1000n);
  assert.equal(l0.principalCents, 1000n);
  assert.equal(l0.heldCents, 1000n);
  assert.equal(l0.releasedCents, 0n);
  assert.equal(l0.refundedCents, 0n);
  assert.equal(l0.state, 'funded');
  assert.deepEqual(l0.appliedEventIds, []);
  assertConservation(l0);

  const l1: EscrowLedger = applyEscrowEvent(l0, makeEvent('e1', 'release', 300n));
  assert.equal(l0.heldCents, 1000n);
  assert.equal(l1.heldCents, 700n);
  assert.equal(l1.releasedCents, 300n);
  assert.equal(l1.state, 'funded');
  assertConservation(l1);

  const l2: EscrowLedger = applyEscrowEvent(l1, makeEvent('e2', 'freeze', 0n));
  assert.equal(l2.state, 'frozen');
  assertConservation(l2);

  const l3: EscrowLedger = applyEscrowEvent(l2, makeEvent('e3', 'unfreeze', 0n));
  assert.equal(l3.state, 'funded');
  assertConservation(l3);

  const l4: EscrowLedger = applyEscrowEvent(l3, makeEvent('e4', 'refund', 200n));
  assert.equal(l4.heldCents, 500n);
  assert.equal(l4.refundedCents, 200n);
  assert.equal(l4.state, 'funded');
  assertConservation(l4);

  assert.throws((): EscrowLedger => applyEscrowEvent(l4, makeEvent('bad-0', 'release', 0n)), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(l4, makeEvent('bad-over', 'refund', 501n)), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(l4, makeEvent('bad-freeze', 'freeze', 1n)), Error);

  const l5: EscrowLedger = applyEscrowEvent(l4, makeEvent('e5', 'release', 500n));
  assert.equal(l5.heldCents, 0n);
  assert.equal(l5.releasedCents, 800n);
  assert.equal(l5.state, 'closed');
  assertConservation(l5);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const l0: EscrowLedger = openEscrow(1000n);
  const l1: EscrowLedger = applyEscrowEvent(l0, makeEvent('evt-1', 'release', 100n));
  const l1Dup: EscrowLedger = applyEscrowEvent(l1, makeEvent('evt-1', 'release', 100n));
  assert.deepEqual(l1Dup, l1);

  const frozen: EscrowLedger = applyEscrowEvent(l1, makeEvent('evt-freeze', 'freeze', 0n));
  assert.equal(frozen.state, 'frozen');
  assert.deepEqual(applyEscrowEvent(frozen, makeEvent('evt-1', 'release', 100n)), frozen);
  assert.deepEqual(applyEscrowEvent(frozen, makeEvent('evt-freeze', 'freeze', 0n)), frozen);

  assert.throws((): EscrowLedger => applyEscrowEvent(frozen, makeEvent('evt-rel-frozen', 'release', 50n)), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(frozen, makeEvent('evt-ref-frozen', 'refund', 50n)), Error);

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, makeEvent('evt-unfreeze', 'unfreeze', 0n));
  const closed: EscrowLedger = applyEscrowEvent(unfrozen, makeEvent('evt-close', 'refund', 900n));
  assert.equal(closed.state, 'closed');

  assert.deepEqual(applyEscrowEvent(closed, makeEvent('evt-1', 'release', 100n)), closed);
  assert.deepEqual(applyEscrowEvent(closed, makeEvent('evt-close', 'refund', 900n)), closed);

  assert.throws((): EscrowLedger => applyEscrowEvent(closed, makeEvent('evt-rel-closed', 'release', 1n)), Error);
  assert.throws((): EscrowLedger => applyEscrowEvent(closed, makeEvent('evt-ref-closed', 'refund', 1n)), Error);
});
