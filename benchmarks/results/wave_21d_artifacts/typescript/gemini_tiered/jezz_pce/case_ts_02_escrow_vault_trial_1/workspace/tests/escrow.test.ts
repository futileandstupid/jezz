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
  assert.throws((): EscrowLedger => openEscrow(-10n), Error);

  const l0: EscrowLedger = openEscrow(1000n);
  assert.equal(l0.state, 'funded');
  assert.equal(l0.heldCents, 1000n);
  assert.equal(l0.releasedCents, 0n);
  assert.equal(l0.refundedCents, 0n);
  assertLedgerInvariants(l0, 1000n);

  const l1: EscrowLedger = applyEscrowEvent(l0, {
    eventId: 'e1',
    action: 'release',
    amountCents: 350n,
  });
  assert.equal(l1.state, 'funded');
  assert.equal(l1.heldCents, 650n);
  assert.equal(l1.releasedCents, 350n);
  assertLedgerInvariants(l1, 1000n);

  const l2: EscrowLedger = applyEscrowEvent(l1, {
    eventId: 'e2',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(l2.state, 'frozen');
  assertLedgerInvariants(l2, 1000n);

  const l3: EscrowLedger = applyEscrowEvent(l2, {
    eventId: 'e3',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assert.equal(l3.state, 'funded');
  assertLedgerInvariants(l3, 1000n);

  const l4: EscrowLedger = applyEscrowEvent(l3, {
    eventId: 'e4',
    action: 'refund',
    amountCents: 250n,
  });
  assert.equal(l4.state, 'funded');
  assert.equal(l4.heldCents, 400n);
  assert.equal(l4.refundedCents, 250n);
  assertLedgerInvariants(l4, 1000n);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'e-bad-zero', action: 'release', amountCents: 0n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'e-bad-over', action: 'refund', amountCents: 401n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'e-bad-freeze', action: 'freeze', amountCents: 1n }),
    Error,
  );

  const l5: EscrowLedger = applyEscrowEvent(l4, {
    eventId: 'e5',
    action: 'release',
    amountCents: 400n,
  });
  assert.equal(l5.state, 'closed');
  assert.equal(l5.heldCents, 0n);
  assert.equal(l5.releasedCents, 750n);
  assert.equal(l5.refundedCents, 250n);
  assertLedgerInvariants(l5, 1000n);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const l0: EscrowLedger = openEscrow(500n);
  const releaseEvt: EscrowEvent = { eventId: 'evt-1', action: 'release', amountCents: 200n };
  const l1: EscrowLedger = applyEscrowEvent(l0, releaseEvt);

  const l1Dup: EscrowLedger = applyEscrowEvent(l1, releaseEvt);
  assert.deepEqual(l1Dup, l1);
  assertLedgerInvariants(l1Dup, 500n);

  const l2: EscrowLedger = applyEscrowEvent(l1, {
    eventId: 'evt-2',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(l2.state, 'frozen');

  const l2Dup: EscrowLedger = applyEscrowEvent(l2, releaseEvt);
  assert.deepEqual(l2Dup, l2);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l2, { eventId: 'evt-3', action: 'release', amountCents: 100n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l2, { eventId: 'evt-4', action: 'refund', amountCents: 100n }),
    Error,
  );

  const l3: EscrowLedger = applyEscrowEvent(l2, {
    eventId: 'evt-5',
    action: 'unfreeze',
    amountCents: 0n,
  });
  const l4: EscrowLedger = applyEscrowEvent(l3, {
    eventId: 'evt-6',
    action: 'release',
    amountCents: 300n,
  });
  assert.equal(l4.state, 'closed');
  assertLedgerInvariants(l4, 500n);

  const l4Dup: EscrowLedger = applyEscrowEvent(l4, {
    eventId: 'evt-6',
    action: 'release',
    amountCents: 300n,
  });
  assert.deepEqual(l4Dup, l4);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'evt-7', action: 'release', amountCents: 1n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'evt-8', action: 'refund', amountCents: 1n }),
    Error,
  );
});
