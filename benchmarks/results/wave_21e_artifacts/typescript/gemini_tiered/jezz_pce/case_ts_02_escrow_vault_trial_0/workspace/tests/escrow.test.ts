import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertLedgerInvariants(ledger: EscrowLedger): void {
  const total: bigint =
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  assert.equal(total, ledger.principalCents);
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

test('test_escrow_conserves_principal', (): void => {
  assert.throws((): void => {
    openEscrow(0n);
  }, Error);
  assert.throws((): void => {
    openEscrow(-50n);
  }, Error);

  const initial: EscrowLedger = openEscrow(1000n);
  assertLedgerInvariants(initial);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);

  const events: readonly EscrowEvent[] = [
    { eventId: 'evt-1', action: 'release', amountCents: 300n },
    { eventId: 'evt-2', action: 'freeze', amountCents: 0n },
    { eventId: 'evt-3', action: 'unfreeze', amountCents: 0n },
    { eventId: 'evt-4', action: 'refund', amountCents: 200n },
    { eventId: 'evt-5', action: 'release', amountCents: 500n },
  ];

  let current: EscrowLedger = initial;
  for (const evt of events) {
    current = applyEscrowEvent(current, evt);
    assertLedgerInvariants(current);
  }

  assert.equal(current.state, 'closed');
  assert.equal(current.heldCents, 0n);
  assert.equal(current.releasedCents, 800n);
  assert.equal(current.refundedCents, 200n);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const initial: EscrowLedger = openEscrow(500n);
  const ev1: EscrowEvent = {
    eventId: 'evt-rel-1',
    action: 'release',
    amountCents: 200n,
  };
  const afterRel: EscrowLedger = applyEscrowEvent(initial, ev1);
  const replayRel: EscrowLedger = applyEscrowEvent(afterRel, ev1);
  assert.deepEqual(replayRel, afterRel);

  const freezeEv: EscrowEvent = {
    eventId: 'evt-frz-1',
    action: 'freeze',
    amountCents: 0n,
  };
  const frozen: EscrowLedger = applyEscrowEvent(afterRel, freezeEv);
  assert.equal(frozen.state, 'frozen');
  assert.deepEqual(applyEscrowEvent(frozen, ev1), frozen);

  assert.throws((): void => {
    applyEscrowEvent(frozen, {
      eventId: 'evt-rel-frozen',
      action: 'release',
      amountCents: 100n,
    });
  }, Error);

  assert.throws((): void => {
    applyEscrowEvent(frozen, {
      eventId: 'evt-ref-frozen',
      action: 'refund',
      amountCents: 100n,
    });
  }, Error);

  assert.throws((): void => {
    applyEscrowEvent(initial, {
      eventId: 'evt-bad-freeze',
      action: 'freeze',
      amountCents: 1n,
    });
  }, Error);

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-unfrz-1',
    action: 'unfreeze',
    amountCents: 0n,
  });
  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'evt-close',
    action: 'refund',
    amountCents: 300n,
  });
  assert.equal(closed.state, 'closed');
  assert.deepEqual(applyEscrowEvent(closed, ev1), closed);

  assert.throws((): void => {
    applyEscrowEvent(closed, {
      eventId: 'evt-rel-closed',
      action: 'release',
      amountCents: 1n,
    });
  }, Error);
});
