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

test('test_escrow_conserves_principal', () => {
  assert.throws(() => openEscrow(0n));
  assert.throws(() => openEscrow(-50n));

  let ledger: EscrowLedger = openEscrow(1000n);
  assertLedgerInvariants(ledger);
  assert.equal(ledger.state, 'funded');
  assert.equal(ledger.heldCents, 1000n);
  assert.deepEqual(ledger.appliedEventIds, []);

  const events: readonly EscrowEvent[] = [
    { eventId: 'ev-1', action: 'release', amountCents: 400n },
    { eventId: 'ev-2', action: 'freeze', amountCents: 0n },
    { eventId: 'ev-3', action: 'unfreeze', amountCents: 0n },
    { eventId: 'ev-4', action: 'refund', amountCents: 250n },
    { eventId: 'ev-5', action: 'release', amountCents: 350n },
  ];

  for (const ev of events) {
    ledger = applyEscrowEvent(ledger, ev);
    assertLedgerInvariants(ledger);
  }

  assert.equal(ledger.state, 'closed');
  assert.equal(ledger.heldCents, 0n);
  assert.equal(ledger.releasedCents, 750n);
  assert.equal(ledger.refundedCents, 250n);
});

test('test_escrow_idempotency_and_frozen_guard', () => {
  const initial: EscrowLedger = openEscrow(500n);
  const partial: EscrowLedger = applyEscrowEvent(initial, {
    eventId: 'ev-release-1',
    action: 'release',
    amountCents: 200n,
  });

  const duplicateOnFunded: EscrowLedger = applyEscrowEvent(partial, {
    eventId: 'ev-release-1',
    action: 'release',
    amountCents: 999n,
  });
  assert.deepEqual(duplicateOnFunded, partial);

  const frozen: EscrowLedger = applyEscrowEvent(partial, {
    eventId: 'ev-freeze-1',
    action: 'freeze',
    amountCents: 0n,
  });
  assert.equal(frozen.state, 'frozen');

  assert.throws(() =>
    applyEscrowEvent(frozen, {
      eventId: 'ev-frozen-release',
      action: 'release',
      amountCents: 100n,
    }),
  );
  assert.throws(() =>
    applyEscrowEvent(frozen, {
      eventId: 'ev-frozen-refund',
      action: 'refund',
      amountCents: 100n,
    }),
  );

  const duplicateOnFrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'ev-release-1',
    action: 'release',
    amountCents: 200n,
  });
  assert.deepEqual(duplicateOnFrozen, frozen);

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
    eventId: 'ev-unfreeze-1',
    action: 'unfreeze',
    amountCents: 0n,
  });
  const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
    eventId: 'ev-close-1',
    action: 'refund',
    amountCents: 300n,
  });
  assert.equal(closed.state, 'closed');

  assert.throws(() =>
    applyEscrowEvent(closed, {
      eventId: 'ev-closed-release',
      action: 'release',
      amountCents: 1n,
    }),
  );
  assert.throws(() =>
    applyEscrowEvent(closed, {
      eventId: 'ev-closed-refund',
      action: 'refund',
      amountCents: 1n,
    }),
  );

  const duplicateOnClosed: EscrowLedger = applyEscrowEvent(closed, {
    eventId: 'ev-close-1',
    action: 'refund',
    amountCents: 300n,
  });
  assert.deepEqual(duplicateOnClosed, closed);
});
