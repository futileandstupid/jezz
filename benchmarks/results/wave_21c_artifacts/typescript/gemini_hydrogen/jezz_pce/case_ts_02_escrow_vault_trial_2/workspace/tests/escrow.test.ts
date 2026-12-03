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
  assert.throws((): EscrowLedger => openEscrow(0n), Error);
  assert.throws((): EscrowLedger => openEscrow(-50n), Error);

  const initial: EscrowLedger = openEscrow(1000n);
  assertLedgerInvariants(initial);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.releasedCents, 0n);
  assert.equal(initial.refundedCents, 0n);

  const ev1: EscrowEvent = { eventId: 'evt-1', action: 'release', amountCents: 300n };
  const afterRelease: EscrowLedger = applyEscrowEvent(initial, ev1);
  assertLedgerInvariants(afterRelease);
  assert.equal(afterRelease.heldCents, 700n);
  assert.equal(afterRelease.releasedCents, 300n);
  assert.equal(initial.heldCents, 1000n);

  const ev2: EscrowEvent = { eventId: 'evt-2', action: 'refund', amountCents: 200n };
  const afterRefund: EscrowLedger = applyEscrowEvent(afterRelease, ev2);
  assertLedgerInvariants(afterRefund);
  assert.equal(afterRefund.heldCents, 500n);
  assert.equal(afterRefund.refundedCents, 200n);

  const ev3: EscrowEvent = { eventId: 'evt-3', action: 'freeze', amountCents: 0n };
  const afterFreeze: EscrowLedger = applyEscrowEvent(afterRefund, ev3);
  assertLedgerInvariants(afterFreeze);
  assert.equal(afterFreeze.state, 'frozen');

  const ev4: EscrowEvent = { eventId: 'evt-4', action: 'unfreeze', amountCents: 0n };
  const afterUnfreeze: EscrowLedger = applyEscrowEvent(afterFreeze, ev4);
  assertLedgerInvariants(afterUnfreeze);
  assert.equal(afterUnfreeze.state, 'funded');

  const ev5: EscrowEvent = { eventId: 'evt-5', action: 'release', amountCents: 500n };
  const closed: EscrowLedger = applyEscrowEvent(afterUnfreeze, ev5);
  assertLedgerInvariants(closed);
  assert.equal(closed.state, 'closed');
  assert.equal(closed.heldCents, 0n);
  assert.equal(closed.releasedCents, 800n);
  assert.equal(closed.refundedCents, 200n);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const initial: EscrowLedger = openEscrow(500n);
  const releaseEvt: EscrowEvent = { eventId: 'e-rel', action: 'release', amountCents: 200n };
  const afterRelease: EscrowLedger = applyEscrowEvent(initial, releaseEvt);

  const replayFunded: EscrowLedger = applyEscrowEvent(afterRelease, releaseEvt);
  assert.deepEqual(replayFunded, afterRelease);
  assert.equal(replayFunded.heldCents, 300n);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(afterRelease, { eventId: 'e-bad-freeze', action: 'freeze', amountCents: 1n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(afterRelease, { eventId: 'e-bad-rel', action: 'release', amountCents: 0n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(afterRelease, { eventId: 'e-over-rel', action: 'release', amountCents: 301n }),
    Error,
  );

  const freezeEvt: EscrowEvent = { eventId: 'e-frz', action: 'freeze', amountCents: 0n };
  const frozen: EscrowLedger = applyEscrowEvent(afterRelease, freezeEvt);
  assert.equal(frozen.state, 'frozen');

  const replayFrozen: EscrowLedger = applyEscrowEvent(frozen, releaseEvt);
  assert.deepEqual(replayFrozen, frozen);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(frozen, { eventId: 'e-frz-rel', action: 'release', amountCents: 100n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(frozen, { eventId: 'e-frz-ref', action: 'refund', amountCents: 100n }),
    Error,
  );

  const unfreezeEvt: EscrowEvent = { eventId: 'e-unfrz', action: 'unfreeze', amountCents: 0n };
  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, unfreezeEvt);
  const closed: EscrowLedger = applyEscrowEvent(unfrozen, { eventId: 'e-close', action: 'refund', amountCents: 300n });
  assert.equal(closed.state, 'closed');

  const replayClosed: EscrowLedger = applyEscrowEvent(closed, freezeEvt);
  assert.deepEqual(replayClosed, closed);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(closed, { eventId: 'e-cls-rel', action: 'release', amountCents: 1n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(closed, { eventId: 'e-cls-ref', action: 'refund', amountCents: 1n }),
    Error,
  );
});
