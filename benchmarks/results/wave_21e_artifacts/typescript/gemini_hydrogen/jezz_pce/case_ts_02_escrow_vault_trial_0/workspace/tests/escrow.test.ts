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
  assert.throws((): void => {
    openEscrow(0n);
  }, Error);
  assert.throws((): void => {
    openEscrow(-100n);
  }, Error);

  const initial: EscrowLedger = openEscrow(1000n);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.releasedCents, 0n);
  assert.equal(initial.refundedCents, 0n);
  assert.equal(initial.appliedEventIds.length, 0);
  assertLedgerInvariants(initial);

  const releasePart: EscrowEvent = {
    eventId: 'evt-release-1',
    action: 'release',
    amountCents: 300n,
  };
  const afterRelease: EscrowLedger = applyEscrowEvent(initial, releasePart);
  assert.equal(afterRelease.state, 'funded');
  assert.equal(afterRelease.heldCents, 700n);
  assert.equal(afterRelease.releasedCents, 300n);
  assertLedgerInvariants(afterRelease);

  const afterFreeze: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'evt-freeze-1',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(afterFreeze.state, 'frozen');
  assertLedgerInvariants(afterFreeze);

  const afterUnfreeze: EscrowLedger = applyEscrowEvent(afterFreeze, {
    eventId: 'evt-unfreeze-1',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assert.equal(afterUnfreeze.state, 'funded');
  assertLedgerInvariants(afterUnfreeze);

  const afterRefund: EscrowLedger = applyEscrowEvent(afterUnfreeze, {
    eventId: 'evt-refund-1',
    action: 'refund',
    amountCents: 200n,
  });
  assert.equal(afterRefund.state, 'funded');
  assert.equal(afterRefund.heldCents, 500n);
  assert.equal(afterRefund.refundedCents, 200n);
  assertLedgerInvariants(afterRefund);

  assert.throws((): void => {
    applyEscrowEvent(afterRefund, {
      eventId: 'evt-bad-freeze',
      action: 'freeze',
      amountCents: 1n,
    });
  }, Error);
  assert.throws((): void => {
    applyEscrowEvent(afterRefund, {
      eventId: 'evt-bad-overdraft',
      action: 'release',
      amountCents: 501n,
    });
  }, Error);
  assert.throws((): void => {
    applyEscrowEvent(afterRefund, {
      eventId: 'evt-bad-zero-refund',
      action: 'refund',
      amountCents: 0n,
    });
  }, Error);

  const closed: EscrowLedger = applyEscrowEvent(afterRefund, {
    eventId: 'evt-release-final',
    action: 'release',
    amountCents: 500n,
  });
  assert.equal(closed.state, 'closed');
  assert.equal(closed.heldCents, 0n);
  assert.equal(closed.releasedCents, 800n);
  assertLedgerInvariants(closed);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const initial: EscrowLedger = openEscrow(500n);
  const releaseEvt: EscrowEvent = {
    eventId: 'evt-1',
    action: 'release',
    amountCents: 200n,
  };
  const afterRelease: EscrowLedger = applyEscrowEvent(initial, releaseEvt);
  const replayedInFunded: EscrowLedger = applyEscrowEvent(afterRelease, releaseEvt);
  assert.deepEqual(replayedInFunded, afterRelease);
  assertLedgerInvariants(replayedInFunded);

  const frozen: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'evt-freeze',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(frozen.state, 'frozen');

  const replayedInFrozen: EscrowLedger = applyEscrowEvent(frozen, releaseEvt);
  assert.deepEqual(replayedInFrozen, frozen);

  assert.throws((): void => {
    applyEscrowEvent(frozen, {
      eventId: 'evt-release-while-frozen',
      action: 'release',
      amountCents: 100n,
    });
  }, Error);
  assert.throws((): void => {
    applyEscrowEvent(frozen, {
      eventId: 'evt-refund-while-frozen',
      action: 'refund',
      amountCents: 100n,
    });
  }, Error);

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-unfreeze',
    action: 'unfreeze',
    amountCents: 0n,
  });
  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'evt-close',
    action: 'refund',
    amountCents: 300n,
  });
  assert.equal(closed.state, 'closed');
  assertLedgerInvariants(closed);

  const replayedInClosed: EscrowLedger = applyEscrowEvent(closed, releaseEvt);
  assert.deepEqual(replayedInClosed, closed);

  assert.throws((): void => {
    applyEscrowEvent(closed, {
      eventId: 'evt-release-while-closed',
      action: 'release',
      amountCents: 1n,
    });
  }, Error);
  assert.throws((): void => {
    applyEscrowEvent(closed, {
      eventId: 'evt-refund-while-closed',
      action: 'refund',
      amountCents: 1n,
    });
  }, Error);
});
