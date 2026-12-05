import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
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
  assert.throws((): EscrowLedger => openEscrow(0n), Error);
  assert.throws((): EscrowLedger => openEscrow(-50n), Error);

  const initial: EscrowLedger = openEscrow(1000n);
  assert.equal(initial.state, 'funded');
  assert.equal(initial.heldCents, 1000n);
  assert.equal(initial.releasedCents, 0n);
  assert.equal(initial.refundedCents, 0n);
  assert.deepEqual(initial.appliedEventIds, []);
  assertLedgerInvariants(initial);

  const events: readonly EscrowEvent[] = [
    { eventId: 'evt-1', action: 'release', amountCents: 300n },
    { eventId: 'evt-2', action: 'freeze', amountCents: 0n },
    { eventId: 'evt-3', action: 'unfreeze', amountCents: 0n },
    { eventId: 'evt-4', action: 'refund', amountCents: 250n },
    { eventId: 'evt-5', action: 'release', amountCents: 450n },
  ];

  let current: EscrowLedger = initial;
  for (const evt of events) {
    current = applyEscrowEvent(current, evt);
    assertLedgerInvariants(current);
  }

  assert.equal(current.state, 'closed');
  assert.equal(current.heldCents, 0n);
  assert.equal(current.releasedCents, 750n);
  assert.equal(current.refundedCents, 250n);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const funded: EscrowLedger = openEscrow(500n);
  const afterRelease: EscrowLedger = applyEscrowEvent(funded, {
    eventId: 'dup-1',
    action: 'release',
    amountCents: 200n,
  });
  assertLedgerInvariants(afterRelease);

  const replayedFunded: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'dup-1',
    action: 'release',
    amountCents: 999n,
  });
  assert.deepEqual(replayedFunded, afterRelease);

  const frozen: EscrowLedger = applyEscrowEvent(afterRelease, {
    eventId: 'freeze-1',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(frozen.state, 'frozen');
  assertLedgerInvariants(frozen);

  const replayedInFrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'dup-1',
    action: 'refund',
    amountCents: 300n,
  });
  assert.deepEqual(replayedInFrozen, frozen);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'pay-while-frozen-1',
        action: 'release',
        amountCents: 100n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'pay-while-frozen-2',
        action: 'refund',
        amountCents: 100n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(frozen, {
        eventId: 'freeze-bad-amt',
        action: 'freeze',
        amountCents: 1n,
      }),
    Error,
  );

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'unfreeze-1',
    action: 'unfreeze',
    amountCents: 0n,
  });
  assert.equal(unfrozen.state, 'funded');

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(unfrozen, {
        eventId: 'overdraw-1',
        action: 'release',
        amountCents: 301n,
      }),
    Error,
  );
  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(unfrozen, {
        eventId: 'zero-payout',
        action: 'refund',
        amountCents: 0n,
      }),
    Error,
  );

  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'close-1',
    action: 'refund',
    amountCents: 300n,
  });
  assert.equal(closed.state, 'closed');
  assertLedgerInvariants(closed);

  const replayedInClosed: EscrowLedger = applyEscrowEvent(closed, {
    eventId: 'close-1',
    action: 'refund',
    amountCents: 300n,
  });
  assert.deepEqual(replayedInClosed, closed);

  assert.throws(
    (): EscrowLedger =>
      applyEscrowEvent(closed, {
        eventId: 'pay-while-closed',
        action: 'release',
        amountCents: 1n,
      }),
    Error,
  );
});
