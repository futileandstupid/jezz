import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConservation(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

test('test_escrow_conserves_principal', (): void => {
  assert.throws((): EscrowLedger => openEscrow(0n), Error);
  assert.throws((): EscrowLedger => openEscrow(-100n), Error);

  const initial: EscrowLedger = openEscrow(1000n);
  assert.equal(initial.principalCents, 1000n);
  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.releasedCents, 0n);
  assert.equal(initial.refundedCents, 0n);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.appliedEventIds.length, 0);
  assertConservation(initial);

  const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
    eventId: 'evt-1',
    action: 'release',
    amountCents: 300n,
  });
  assert.equal(afterRelease.heldCents, 700n);
  assert.equal(afterRelease.releasedCents, 300n);
  assert.equal(afterRelease.state, 'funded');
  assertConservation(afterRelease);

  const afterFreeze: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'evt-2',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(afterFreeze.state, 'frozen');
  assertConservation(afterFreeze);

  const afterUnfreeze: EscrowLedger = applyEscrowEvent(afterFreeze, {
    eventId: 'evt-3',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assert.equal(afterUnfreeze.state, 'funded');
  assertConservation(afterUnfreeze);

  const afterRefund: EscrowLedger = applyEscrowEvent(afterUnfreeze, {
    eventId: 'evt-4',
    action: 'refund',
    amountCents: 200n,
  });
  assert.equal(afterRefund.heldCents, 500n);
  assert.equal(afterRefund.refundedCents, 200n);
  assert.equal(afterRefund.state, 'funded');
  assertConservation(afterRefund);

  const closed: EscrowLedger = applyEscrowEvent(afterRefund, {
    eventId: 'evt-5',
    action: 'release',
    amountCents: 500n,
  });
  assert.equal(closed.heldCents, 0n);
  assert.equal(closed.releasedCents, 800n);
  assert.equal(closed.refundedCents, 200n);
  assert.equal(closed.state, 'closed');
  assertConservation(closed);

  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.appliedEventIds.length, 0);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(afterRefund, {
        eventId: 'evt-bad-zero',
        action: 'release',
        amountCents: 0n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(afterRefund, {
        eventId: 'evt-bad-over',
        action: 'refund',
        amountCents: 501n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(afterRefund, {
        eventId: 'evt-bad-freeze',
        action: 'freeze',
        amountCents: 1n,
      }),
    Error,
  );
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const ledger0: EscrowLedger = openEscrow(500n);
  const rel1: EscrowEvent = {
    eventId: 'evt-rel-1',
    action: 'release',
    amountCents: 200n,
  };
  const ledger1: EscrowLedger = applyEscrowEvent(ledger0, rel1);
  const replayed1: EscrowLedger = applyEscrowEvent(ledger1, rel1);
  assert.deepStrictEqual(replayed1, ledger1);

  const freezeEvt: EscrowEvent = {
    eventId: 'evt-frz',
    action: 'freeze',
    amountCents: 0n,
  };
  const frozen: EscrowLedger = applyEscrowEvent(ledger1, freezeEvt);
  assert.equal(frozen.state, 'frozen');
  assert.deepStrictEqual(applyEscrowEvent(frozen, rel1), frozen);
  assert.deepStrictEqual(applyEscrowEvent(frozen, freezeEvt), frozen);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'evt-rel-2',
        action: 'release',
        amountCents: 100n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'evt-ref-1',
        action: 'refund',
        amountCents: 100n,
      }),
    Error,
  );

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-unfrz',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assert.equal(unfrozen.state, 'funded');

  const closeEvt: EscrowEvent = {
    eventId: 'evt-rel-3',
    action: 'release',
    amountCents: 300n,
  };
  const closed: EscrowLedger = applyEscrowEvent(unfrozen, closeEvt);
  assert.equal(closed.state, 'closed');
  assert.deepStrictEqual(applyEscrowEvent(closed, closeEvt), closed);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(closed, {
        eventId: 'evt-rel-4',
        action: 'release',
        amountCents: 1n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(closed, {
        eventId: 'evt-ref-2',
        action: 'refund',
        amountCents: 1n,
      }),
    Error,
  );
});
