import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConservesPrincipal(ledger: EscrowLedger): void {
  const total: bigint = ledger.heldCents + ledger.releasedCents + ledger.refundedCents;
  assert.equal(total, ledger.principalCents);
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

test('test_escrow_conserves_principal', (): void => {
  assert.throws((): EscrowLedger => openEscrow(0n), Error);
  assert.throws((): EscrowLedger => openEscrow(-50n), Error);

  const l0: EscrowLedger = openEscrow(1000n);
  assertConservesPrincipal(l0);
  assert.equal(l0.state, 'funded');
  assert.equal(l0.appliedEventIds.length, 0);

  const e1: EscrowEvent = { eventId: 'evt-1', action: 'release', amountCents: 400n };
  const l1: EscrowLedger = applyEscrowEvent(l0, e1);
  assertConservesPrincipal(l1);
  assert.equal(l1.heldCents, 600n);
  assert.equal(l1.releasedCents, 400n);
  assert.equal(l0.heldCents, 1000n);

  const e2: EscrowEvent = { eventId: 'evt-2', action: 'freeze', amountCents: 0n };
  const l2: EscrowLedger = applyEscrowEvent(l1, e2);
  assertConservesPrincipal(l2);
  assert.equal(l2.state, 'frozen');

  const e3: EscrowEvent = { eventId: 'evt-3', action: 'unfreeze', amountCents: 0n };
  const l3: EscrowLedger = applyEscrowEvent(l2, e3);
  assertConservesPrincipal(l3);
  assert.equal(l3.state, 'funded');

  const e4: EscrowEvent = { eventId: 'evt-4', action: 'refund', amountCents: 250n };
  const l4: EscrowLedger = applyEscrowEvent(l3, e4);
  assertConservesPrincipal(l4);
  assert.equal(l4.heldCents, 350n);
  assert.equal(l4.refundedCents, 250n);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(l4, { eventId: 'bad-zero', action: 'release', amountCents: 0n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(l4, { eventId: 'bad-over', action: 'refund', amountCents: 351n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(l4, { eventId: 'bad-freeze', action: 'freeze', amountCents: 1n }),
    Error,
  );

  const e5: EscrowEvent = { eventId: 'evt-5', action: 'release', amountCents: 350n };
  const l5: EscrowLedger = applyEscrowEvent(l4, e5);
  assertConservesPrincipal(l5);
  assert.equal(l5.heldCents, 0n);
  assert.equal(l5.state, 'closed');
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const l0: EscrowLedger = openEscrow(500n);
  const e1: EscrowEvent = { eventId: 'idem-1', action: 'release', amountCents: 200n };
  const l1: EscrowLedger = applyEscrowEvent(l0, e1);
  const l1Replay: EscrowLedger = applyEscrowEvent(l1, e1);
  assert.deepEqual(l1Replay, l1);

  const e2: EscrowEvent = { eventId: 'idem-2', action: 'freeze', amountCents: 0n };
  const l2: EscrowLedger = applyEscrowEvent(l1, e2);
  assert.equal(l2.state, 'frozen');

  const l2ReplayE1: EscrowLedger = applyEscrowEvent(l2, e1);
  assert.deepEqual(l2ReplayE1, l2);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(l2, { eventId: 'frozen-rel', action: 'release', amountCents: 100n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(l2, { eventId: 'frozen-ref', action: 'refund', amountCents: 100n }),
    Error,
  );

  const e3: EscrowEvent = { eventId: 'idem-3', action: 'unfreeze', amountCents: 0n };
  const l3: EscrowLedger = applyEscrowEvent(l2, e3);
  assert.equal(l3.state, 'funded');

  const e4: EscrowEvent = { eventId: 'idem-4', action: 'release', amountCents: 300n };
  const l4: EscrowLedger = applyEscrowEvent(l3, e4);
  assert.equal(l4.state, 'closed');

  const l4ReplayE4: EscrowLedger = applyEscrowEvent(l4, e4);
  assert.deepEqual(l4ReplayE4, l4);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(l4, { eventId: 'closed-rel', action: 'release', amountCents: 1n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(l4, { eventId: 'closed-ref', action: 'refund', amountCents: 1n }),
    Error,
  );
});
