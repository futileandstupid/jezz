import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  applyEscrowEvent,
  openEscrow,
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
  assert.throws((): EscrowLedger => openEscrow(-50n), Error);

  const l0: EscrowLedger = openEscrow(1000n);
  assert.equal(l0.state, 'funded');
  assert.equal(l0.heldCents, 1000n);
  assert.equal(l0.releasedCents, 0n);
  assert.equal(l0.refundedCents, 0n);
  assert.equal(l0.appliedEventIds.length, 0);
  assertLedgerInvariants(l0, 1000n);

  const e1: EscrowEvent = { eventId: 'evt-1', action: 'release', amountCents: 300n };
  const l1: EscrowLedger = applyEscrowEvent(l0, e1);
  assert.equal(l1.state, 'funded');
  assert.equal(l1.heldCents, 700n);
  assert.equal(l1.releasedCents, 300n);
  assertLedgerInvariants(l1, 1000n);

  const e2: EscrowEvent = { eventId: 'evt-2', action: 'freeze', amountCents: 0n };
  const l2: EscrowLedger = applyEscrowEvent(l1, e2);
  assert.equal(l2.state, 'frozen');
  assertLedgerInvariants(l2, 1000n);

  const e3: EscrowEvent = { eventId: 'evt-3', action: 'unfreeze', amountCents: 0n };
  const l3: EscrowLedger = applyEscrowEvent(l2, e3);
  assert.equal(l3.state, 'funded');
  assertLedgerInvariants(l3, 1000n);

  const e4: EscrowEvent = { eventId: 'evt-4', action: 'refund', amountCents: 200n };
  const l4: EscrowLedger = applyEscrowEvent(l3, e4);
  assert.equal(l4.state, 'funded');
  assert.equal(l4.heldCents, 500n);
  assert.equal(l4.refundedCents, 200n);
  assertLedgerInvariants(l4, 1000n);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'evt-bad-1', action: 'release', amountCents: 0n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'evt-bad-2', action: 'refund', amountCents: 501n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'evt-bad-3', action: 'freeze', amountCents: 1n }),
    Error,
  );

  const e5: EscrowEvent = { eventId: 'evt-5', action: 'release', amountCents: 500n };
  const l5: EscrowLedger = applyEscrowEvent(l4, e5);
  assert.equal(l5.state, 'closed');
  assert.equal(l5.heldCents, 0n);
  assert.equal(l5.releasedCents, 800n);
  assert.equal(l5.refundedCents, 200n);
  assertLedgerInvariants(l5, 1000n);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const l0: EscrowLedger = openEscrow(500n);
  const releaseEvt: EscrowEvent = { eventId: 'evt-rel-1', action: 'release', amountCents: 200n };
  const l1: EscrowLedger = applyEscrowEvent(l0, releaseEvt);
  const replayFunded: EscrowLedger = applyEscrowEvent(l1, releaseEvt);
  assert.deepEqual(replayFunded, l1);

  const freezeEvt: EscrowEvent = { eventId: 'evt-frz-1', action: 'freeze', amountCents: 0n };
  const l2: EscrowLedger = applyEscrowEvent(l1, freezeEvt);
  assert.equal(l2.state, 'frozen');

  const replayFrozen: EscrowLedger = applyEscrowEvent(l2, releaseEvt);
  assert.deepEqual(replayFrozen, l2);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l2, { eventId: 'evt-frz-rel', action: 'release', amountCents: 100n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l2, { eventId: 'evt-frz-ref', action: 'refund', amountCents: 100n }),
    Error,
  );

  const unfreezeEvt: EscrowEvent = { eventId: 'evt-unfrz-1', action: 'unfreeze', amountCents: 0n };
  const l3: EscrowLedger = applyEscrowEvent(l2, unfreezeEvt);
  assert.equal(l3.state, 'funded');

  const closeEvt: EscrowEvent = { eventId: 'evt-close-1', action: 'release', amountCents: 300n };
  const l4: EscrowLedger = applyEscrowEvent(l3, closeEvt);
  assert.equal(l4.state, 'closed');

  const replayClosed: EscrowLedger = applyEscrowEvent(l4, closeEvt);
  assert.deepEqual(replayClosed, l4);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'evt-cls-rel', action: 'release', amountCents: 1n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(l4, { eventId: 'evt-cls-ref', action: 'refund', amountCents: 1n }),
    Error,
  );
});
