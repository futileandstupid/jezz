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
  assert.throws((): EscrowLedger => openEscrow(-500n), Error);

  const principal: bigint = 1000n;
  const opened: EscrowLedger = openEscrow(principal);
  assertLedgerInvariants(opened, principal);
  assert.equal(opened.state, 'funded');
  assert.equal(opened.heldCents, 1000n);
  assert.equal(opened.releasedCents, 0n);
  assert.equal(opened.refundedCents, 0n);
  assert.deepEqual(opened.appliedEventIds, []);

  const events: readonly EscrowEvent[] = [
    { eventId: 'evt-1', action: 'release', amountCents: 400n },
    { eventId: 'evt-2', action: 'freeze', amountCents: 0n },
    { eventId: 'evt-3', action: 'unfreeze', amountCents: 0n },
    { eventId: 'evt-4', action: 'refund', amountCents: 250n },
    { eventId: 'evt-5', action: 'release', amountCents: 350n },
  ];

  let current: EscrowLedger = opened;
  for (const event of events) {
    current = applyEscrowEvent(current, event);
    assertLedgerInvariants(current, principal);
  }

  assert.equal(current.state, 'closed');
  assert.equal(current.heldCents, 0n);
  assert.equal(current.releasedCents, 750n);
  assert.equal(current.refundedCents, 250n);
  assert.deepEqual(current.appliedEventIds, ['evt-1', 'evt-2', 'evt-3', 'evt-4', 'evt-5']);

  assert.equal(opened.heldCents, 1000n);
  assert.equal(opened.state, 'funded');
  assert.deepEqual(opened.appliedEventIds, []);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const initial: EscrowLedger = openEscrow(500n);
  const releaseEvent: EscrowEvent = { eventId: 'e-rel-1', action: 'release', amountCents: 200n };
  const afterRelease: EscrowLedger = applyEscrowEvent(initial, releaseEvent);

  const replayFunded: EscrowLedger = applyEscrowEvent(afterRelease, releaseEvent);
  assert.deepEqual(replayFunded, afterRelease);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(afterRelease, { eventId: 'e-bad-freeze', action: 'freeze', amountCents: 1n }),
    Error,
  );

  const freezeEvent: EscrowEvent = { eventId: 'e-freeze', action: 'freeze', amountCents: 0n };
  const frozen: EscrowLedger = applyEscrowEvent(afterRelease, freezeEvent);
  assert.equal(frozen.state, 'frozen');

  const replayFrozen: EscrowLedger = applyEscrowEvent(frozen, releaseEvent);
  assert.deepEqual(replayFrozen, frozen);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(frozen, { eventId: 'e-rel-frozen', action: 'release', amountCents: 100n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(frozen, { eventId: 'e-ref-frozen', action: 'refund', amountCents: 100n }),
    Error,
  );

  const unfrozen: EscrowLedger = applyEscrowEvent(frozen, { eventId: 'e-unfreeze', action: 'unfreeze', amountCents: 0n });
  assert.equal(unfrozen.state, 'funded');

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(unfrozen, { eventId: 'e-zero-rel', action: 'release', amountCents: 0n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(unfrozen, { eventId: 'e-over-ref', action: 'refund', amountCents: 301n }),
    Error,
  );

  const closed: EscrowLedger = applyEscrowEvent(unfrozen, { eventId: 'e-close', action: 'refund', amountCents: 300n });
  assert.equal(closed.state, 'closed');

  const replayClosed: EscrowLedger = applyEscrowEvent(closed, freezeEvent);
  assert.deepEqual(replayClosed, closed);

  assert.throws(
    (): EscrowLedger => applyEscrowEvent(closed, { eventId: 'e-rel-closed', action: 'release', amountCents: 1n }),
    Error,
  );
  assert.throws(
    (): EscrowLedger => applyEscrowEvent(closed, { eventId: 'e-ref-closed', action: 'refund', amountCents: 1n }),
    Error,
  );
});
