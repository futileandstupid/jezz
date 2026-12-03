import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowLedger,
  type EscrowEvent,
} from '../src/escrow.ts';

function assertLedgerInvariants(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

test('test_escrow_conserves_principal', () => {
  assert.throws(() => openEscrow(0n));
  assert.throws(() => openEscrow(-500n));

  const initial: EscrowLedger = openEscrow(1000n);
  assertLedgerInvariants(initial);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.releasedCents, 0n);
  assert.equal(initial.refundedCents, 0n);

  const afterPartialRelease: EscrowLedger = applyEscrowEvent(initial, {
    eventId: 'evt-1',
    action: 'release',
    amountCents: 400n,
  });
  assertLedgerInvariants(afterPartialRelease);
  assert.equal(afterPartialRelease.state, 'funded');
  assert.equal(afterPartialRelease.heldCents, 600n);
  assert.equal(afterPartialRelease.releasedCents, 400n);

  const afterPartialRefund: EscrowLedger = applyEscrowEvent(afterPartialRelease, {
    eventId: 'evt-2',
    action: 'refund',
    amountCents: 250n,
  });
  assertLedgerInvariants(afterPartialRefund);
  assert.equal(afterPartialRefund.state, 'funded');
  assert.equal(afterPartialRefund.heldCents, 350n);
  assert.equal(afterPartialRefund.refundedCents, 250n);

  assert.throws(() =>
    applyEscrowEvent(afterPartialRefund, {
      eventId: 'evt-over',
      action: 'release',
      amountCents: 351n,
    }),
  );
  assert.throws(() =>
    applyEscrowEvent(afterPartialRefund, {
      eventId: 'evt-zero',
      action: 'refund',
      amountCents: 0n,
    }),
  );

  const closedLedger: EscrowLedger = applyEscrowEvent(afterPartialRefund, {
    eventId: 'evt-3',
    action: 'release',
    amountCents: 350n,
  });
  assertLedgerInvariants(closedLedger);
  assert.equal(closedLedger.state, 'closed');
  assert.equal(closedLedger.heldCents, 0n);
  assert.equal(closedLedger.releasedCents, 750n);
  assert.equal(closedLedger.refundedCents, 250n);
});

test('test_escrow_idempotency_and_frozen_guard', () => {
  const initial: EscrowLedger = openEscrow(500n);
  const releaseEvt: EscrowEvent = {
    eventId: 'evt-rel-1',
    action: 'release',
    amountCents: 200n,
  };
  const released: EscrowLedger = applyEscrowEvent(initial, releaseEvt);
  const replayed: EscrowLedger = applyEscrowEvent(released, releaseEvt);
  assert.deepEqual(replayed, released);

  const frozen: EscrowLedger = applyEscrowEvent(released, {
    eventId: 'evt-freeze',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(frozen.state, 'frozen');
  assert.deepEqual(applyEscrowEvent(frozen, releaseEvt), frozen);

  assert.throws(() =>
    applyEscrowEvent(frozen, {
      eventId: 'evt-frozen-release',
      action: 'release',
      amountCents: 100n,
    }),
  );
  assert.throws(() =>
    applyEscrowEvent(frozen, {
      eventId: 'evt-frozen-refund',
      action: 'refund',
      amountCents: 100n,
    }),
  );
  assert.throws(() =>
    applyEscrowEvent(frozen, {
      eventId: 'evt-bad-unfreeze',
      action: 'unfreeze',
      amountCents: 1n,
    }),
  );

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-unfreeze',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assert.equal(unfrozen.state, 'funded');

  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'evt-close',
    action: 'refund',
    amountCents: 300n,
  });
  assert.equal(closed.state, 'closed');
  assert.deepEqual(applyEscrowEvent(closed, releaseEvt), closed);

  assert.throws(() =>
    applyEscrowEvent(closed, {
      eventId: 'evt-closed-release',
      action: 'release',
      amountCents: 1n,
    }),
  );
  assert.throws(() =>
    applyEscrowEvent(closed, {
      eventId: 'evt-closed-refund',
      action: 'refund',
      amountCents: 1n,
    }),
  );
});
