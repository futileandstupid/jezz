import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openEscrow, applyEscrowEvent, type EscrowEvent, type EscrowLedger } from '../src/escrow.ts';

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

  const initial: EscrowLedger = openEscrow(1000n);
  assertLedgerInvariants(initial, 1000n);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);

  const steps: readonly EscrowEvent[] = [
    { eventId: 'evt-1', action: 'release', amountCents: 300n },
    { eventId: 'evt-2', action: 'freeze', amountCents: 0n },
    { eventId: 'evt-3', action: 'unfreeze', amountCents: 0n },
    { eventId: 'evt-4', action: 'refund', amountCents: 200n },
    { eventId: 'evt-5', action: 'release', amountCents: 500n },
  ];

  let current: EscrowLedger = initial;
  for (const evt of steps) {
    current = applyEscrowEvent(current, evt);
    assertLedgerInvariants(current, 1000n);
  }

  assert.equal(current.state, 'closed');
  assert.equal(current.heldCents, 0n);
  assert.equal(current.releasedCents, 800n);
  assert.equal(current.refundedCents, 200n);

  const fullRefundStart: EscrowLedger = openEscrow(500n);
  const fullRefundEnd: EscrowLedger = applyEscrowEvent(fullRefundStart, {
    eventId: 'evt-full-refund',
    action: 'refund',
    amountCents: 500n,
  });
  assertLedgerInvariants(fullRefundEnd, 500n);
  assert.equal(fullRefundEnd.state, 'closed');
  assert.equal(fullRefundEnd.refundedCents, 500n);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(initial, { eventId: 'bad-zero', action: 'release', amountCents: 0n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(initial, { eventId: 'bad-over', action: 'refund', amountCents: 1001n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(initial, { eventId: 'bad-freeze', action: 'freeze', amountCents: 1n }),
    Error,
  );
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const funded: EscrowLedger = openEscrow(600n);
  const releaseEvt: EscrowEvent = { eventId: 'rel-1', action: 'release', amountCents: 200n };
  const afterRelease: EscrowLedger = applyEscrowEvent(funded, releaseEvt);

  const replayInFunded: EscrowLedger = applyEscrowEvent(afterRelease, releaseEvt);
  assert.deepEqual(replayInFunded, afterRelease);

  const freezeEvt: EscrowEvent = { eventId: 'frz-1', action: 'freeze', amountCents: 0n };
  const frozen: EscrowLedger = applyEscrowEvent(afterRelease, freezeEvt);
  assert.equal(frozen.state, 'frozen');

  const replayInFrozen: EscrowLedger = applyEscrowEvent(frozen, releaseEvt);
  assert.deepEqual(replayInFrozen, frozen);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(frozen, { eventId: 'rel-frozen', action: 'release', amountCents: 100n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(frozen, { eventId: 'ref-frozen', action: 'refund', amountCents: 100n }),
    Error,
  );

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, { eventId: 'unfrz-1', action: 'unfreeze', amountCents: 0n });
  assert.equal(unfrozen.state, 'funded');

  const closed: EscrowLedger = applyEscrowEvent(unfrozen, { eventId: 'rel-final', action: 'release', amountCents: 400n });
  assert.equal(closed.state, 'closed');

  const replayInClosed: EscrowLedger = applyEscrowEvent(closed, freezeEvt);
  assert.deepEqual(replayInClosed, closed);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(closed, { eventId: 'rel-closed', action: 'release', amountCents: 1n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(closed, { eventId: 'ref-closed', action: 'refund', amountCents: 1n }),
    Error,
  );
});
