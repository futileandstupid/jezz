import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertLedgerInvariants(ledger: EscrowLedger, expectedPrincipal: bigint): void {
  assert.equal(ledger.principalCents, expectedPrincipal);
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
  assertLedgerInvariants(initial, 1000n);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.releasedCents, 0n);
  assert.equal(initial.refundedCents, 0n);
  assert.deepEqual(initial.appliedEventIds, []);

  const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
    eventId: 'evt-1',
    action: 'release',
    amountCents: 400n,
  });
  assertLedgerInvariants(afterRelease, 1000n);
  assert.equal(afterRelease.state, 'funded');
  assert.equal(afterRelease.heldCents, 600n);
  assert.equal(afterRelease.releasedCents, 400n);
  assert.equal(afterRelease.refundedCents, 0n);

  const afterFreeze: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'evt-2',
    action: 'freeze',
    amountCents: 0n,
  });
  assertLedgerInvariants(afterFreeze, 1000n);
  assert.equal(afterFreeze.state, 'frozen');

  const afterUnfreeze: EscrowLedger = applyEscrowEvent(afterFreeze, {
    eventId: 'evt-3',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assertLedgerInvariants(afterUnfreeze, 1000n);
  assert.equal(afterUnfreeze.state, 'funded');

  const afterRefund: EscrowLedger = applyEscrowEvent(afterUnfreeze, {
    eventId: 'evt-4',
    action: 'refund',
    amountCents: 600n,
  });
  assertLedgerInvariants(afterRefund, 1000n);
  assert.equal(afterRefund.state, 'closed');
  assert.equal(afterRefund.heldCents, 0n);
  assert.equal(afterRefund.refundedCents, 600n);

  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.appliedEventIds.length, 0);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const initial: EscrowLedger = openEscrow(500n);
  const releaseEvent: EscrowEvent = {
    eventId: 'evt-rel-1',
    action: 'release',
    amountCents: 200n,
  };

  const once: EscrowLedger = applyEscrowEvent(initial, releaseEvent);
  const duplicateFunded: EscrowLedger = applyEscrowEvent(once, releaseEvent);
  assert.deepEqual(duplicateFunded, once);

  const frozen: EscrowLedger = applyEscrowEvent(once, {
    eventId: 'evt-freeze-1',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(frozen.state, 'frozen');

  const duplicateInFrozen: EscrowLedger = applyEscrowEvent(frozen, releaseEvent);
  assert.deepEqual(duplicateInFrozen, frozen);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'evt-rel-frozen',
        action: 'release',
        amountCents: 100n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'evt-ref-frozen',
        action: 'refund',
        amountCents: 100n,
      }),
    Error,
  );

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'evt-bad-unfreeze',
        action: 'unfreeze',
        amountCents: 1n,
      }),
    Error,
  );

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-unfreeze-1',
    action: 'unfreeze',
    amountCents: 0n,
  });

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(unfrozen, {
        eventId: 'evt-zero-rel',
        action: 'release',
        amountCents: 0n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(unfrozen, {
        eventId: 'evt-over-rel',
        action: 'release',
        amountCents: 301n,
      }),
    Error,
  );

  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'evt-close',
    action: 'refund',
    amountCents: 300n,
  });
  assert.equal(closed.state, 'closed');

  const duplicateInClosed: EscrowLedger = applyEscrowEvent(closed, releaseEvent);
  assert.deepEqual(duplicateInClosed, closed);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(closed, {
        eventId: 'evt-rel-closed',
        action: 'release',
        amountCents: 1n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(closed, {
        eventId: 'evt-ref-closed',
        action: 'refund',
        amountCents: 1n,
      }),
    Error,
  );
});
