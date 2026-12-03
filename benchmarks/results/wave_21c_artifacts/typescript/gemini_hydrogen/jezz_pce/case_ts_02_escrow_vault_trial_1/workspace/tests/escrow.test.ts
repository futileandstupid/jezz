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
  assert.throws((): EscrowLedger => openEscrow(0n));
  assert.throws((): EscrowLedger => openEscrow(-50n));

  const l0 = openEscrow(1000n);
  assert.equal(l0.principalCents, 1000n);
  assert.equal(l0.heldCents, 1000n);
  assert.equal(l0.releasedCents, 0n);
  assert.equal(l0.refundedCents, 0n);
  assert.equal(l0.state, 'funded');
  assert.equal(l0.appliedEventIds.length, 0);
  assertLedgerInvariants(l0);

  const l1 = applyEscrowEvent(l0, { eventId: 'e1', action: 'release', amountCents: 400n });
  assert.equal(l0.heldCents, 1000n);
  assert.equal(l1.heldCents, 600n);
  assert.equal(l1.releasedCents, 400n);
  assert.equal(l1.state, 'funded');
  assertLedgerInvariants(l1);

  const l2 = applyEscrowEvent(l1, { eventId: 'e2', action: 'freeze', amountCents: 0n });
  assert.equal(l2.state, 'frozen');
  assertLedgerInvariants(l2);

  const l3 = applyEscrowEvent(l2, { eventId: 'e3', action: 'unfreeze', amountCents: 0n });
  assert.equal(l3.state, 'funded');
  assertLedgerInvariants(l3);

  const l4 = applyEscrowEvent(l3, { eventId: 'e4', action: 'refund', amountCents: 250n });
  assert.equal(l4.heldCents, 350n);
  assert.equal(l4.refundedCents, 250n);
  assert.equal(l4.state, 'funded');
  assertLedgerInvariants(l4);

  const l5 = applyEscrowEvent(l4, { eventId: 'e5', action: 'release', amountCents: 350n });
  assert.equal(l5.heldCents, 0n);
  assert.equal(l5.releasedCents, 750n);
  assert.equal(l5.state, 'closed');
  assertLedgerInvariants(l5);

  const fullRefund = applyEscrowEvent(openEscrow(500n), {
    eventId: 'r1',
    action: 'refund',
    amountCents: 500n,
  });
  assert.equal(fullRefund.state, 'closed');
  assertLedgerInvariants(fullRefund);
});

test('test_escrow_idempotency_and_frozen_guard', (): void => {
  const l0 = openEscrow(1000n);
  const l1 = applyEscrowEvent(l0, { eventId: 'e1', action: 'release', amountCents: 300n });
  const l1Replay = applyEscrowEvent(l1, { eventId: 'e1', action: 'release', amountCents: 300n });
  assert.deepStrictEqual(l1Replay, l1);

  assert.throws((): EscrowLedger =>
    applyEscrowEvent(l1, { eventId: 'bad-amt-zero', action: 'release', amountCents: 0n }),
  );
  assert.throws((): EscrowLedger =>
    applyEscrowEvent(l1, { eventId: 'bad-amt-over', action: 'refund', amountCents: 701n }),
  );
  assert.throws((): EscrowLedger =>
    applyEscrowEvent(l1, { eventId: 'bad-freeze', action: 'freeze', amountCents: 1n }),
  );

  const frozen = applyEscrowEvent(l1, { eventId: 'f1', action: 'freeze', amountCents: 0n });
  assert.equal(frozen.state, 'frozen');
  assert.deepStrictEqual(
    applyEscrowEvent(frozen, { eventId: 'e1', action: 'release', amountCents: 300n }),
    frozen,
  );

  assert.throws((): EscrowLedger =>
    applyEscrowEvent(frozen, { eventId: 'rel-frozen', action: 'release', amountCents: 100n }),
  );
  assert.throws((): EscrowLedger =>
    applyEscrowEvent(frozen, { eventId: 'ref-frozen', action: 'refund', amountCents: 100n }),
  );

  const unfrozen = applyEscrowEvent(frozen, { eventId: 'u1', action: 'unfreeze', amountCents: 0n });
  const closed = applyEscrowEvent(unfrozen, { eventId: 'c1', action: 'refund', amountCents: 700n });
  assert.equal(closed.state, 'closed');
  assert.deepStrictEqual(
    applyEscrowEvent(closed, { eventId: 'c1', action: 'refund', amountCents: 700n }),
    closed,
  );
  assert.throws((): EscrowLedger =>
    applyEscrowEvent(closed, { eventId: 'rel-closed', action: 'release', amountCents: 1n }),
  );
  assert.throws((): EscrowLedger =>
    applyEscrowEvent(closed, { eventId: 'ref-closed', action: 'refund', amountCents: 1n }),
  );
});
