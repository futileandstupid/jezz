import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertLedgerInvariants(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

test('test_escrow_conserves_principal', (): void => {
  assert.throws((): void => {
    openEscrow(0n);
  }, Error);
  assert.throws((): void => {
    openEscrow(-500n);
  }, Error);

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
  assert.equal(afterRelease.state, 'funded');
  assert.equal(afterRelease.heldCents, 600n);
  assert.equal(afterRelease.releasedCents, 400n);

  const afterRefund: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'evt-2',
    action: 'refund',
    amountCents: 600n,
  });
  assertLedgerInvariants(afterRefund);
  assert.equal(afterRefund.state, 'closed');
  assert.equal(afterRefund.heldCents, 0n);
  assert.equal(afterRefund.refundedCents, 600n);

  assert.throws((): void => {
    applyEscrowEvent(initial, {
      eventId: 'evt-bad-zero',
      action: 'release',
      amountCents: 0n,
    });
  }, Error);
  assert.throws((): void => {
    applyEscrowEvent(initial, {
      eventId: 'evt-bad-over',
      action: 'refund',
      amountCents: 1001n,
    });
  }, Error);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const initial: EscrowLedger = openEscrow(500n);
  const frozen: EscrowLedger = applyEscrowEvent(initial, {
    eventId: 'evt-freeze',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(frozen.state, 'frozen');
  assertLedgerInvariants(frozen);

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
      eventId: 'evt-freeze-nonzero',
      action: 'freeze',
      amountCents: 1n,
    });
  }, Error);

  const dupFrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-freeze',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.deepEqual(dupFrozen, frozen);

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'evt-unfreeze',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assert.equal(unfrozen.state, 'funded');

  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'evt-close',
    action: 'release',
    amountCents: 500n,
  });
  assert.equal(closed.state, 'closed');

  const dupClosed: EscrowLedger = applyEscrowEvent(closed, {
    eventId: 'evt-close',
    action: 'release',
    amountCents: 500n,
  });
  assert.deepEqual(dupClosed, closed);

  assert.throws((): void => {
    applyEscrowEvent(closed, {
      eventId: 'evt-rel-closed',
      action: 'release',
      amountCents: 1n,
    });
  }, Error);
});
