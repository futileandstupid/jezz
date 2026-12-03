import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type ActionKind,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConserved(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
}

describe('openEscrow', () => {
  it('initializes a funded ledger for a positive principal', () => {
    const ledger = openEscrow(10_000n);

    assert.equal(ledger.principalCents, 10_000n);
    assert.equal(ledger.heldCents, 10_000n);
    assert.equal(ledger.releasedCents, 0n);
    assert.equal(ledger.refundedCents, 0n);
    assert.equal(ledger.state, 'funded');
    assert.deepEqual(ledger.appliedEventIds, []);
    assertConserved(ledger);
  });

  it('throws on zero or negative principal', () => {
    assert.throws(() => openEscrow(0n), RangeError);
    assert.throws(() => openEscrow(-500n), RangeError);
  });
});

describe('release and refund transitions', () => {
  it('supports partial release followed by remaining refund to close escrow', () => {
    const initial = openEscrow(10_000n);
    const afterRelease = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });

    assert.equal(afterRelease.heldCents, 6_000n);
    assert.equal(afterRelease.releasedCents, 4_000n);
    assert.equal(afterRelease.refundedCents, 0n);
    assert.equal(afterRelease.state, 'funded');
    assert.deepEqual(afterRelease.appliedEventIds, ['evt-1']);
    assertConserved(afterRelease);

    const afterRefund = applyEscrowEvent(afterRelease, {
      eventId: 'evt-2',
      action: 'refund',
      amountCents: 6_000n,
    });

    assert.equal(afterRefund.heldCents, 0n);
    assert.equal(afterRefund.releasedCents, 4_000n);
    assert.equal(afterRefund.refundedCents, 6_000n);
    assert.equal(afterRefund.state, 'closed');
    assert.deepEqual(afterRefund.appliedEventIds, ['evt-1', 'evt-2']);
    assertConserved(afterRefund);
  });

  it('supports partial refund and full release closing escrow', () => {
    const initial = openEscrow(5_000n);
    const afterRefund = applyEscrowEvent(initial, {
      eventId: 'r-1',
      action: 'refund',
      amountCents: 1_500n,
    });

    assert.equal(afterRefund.heldCents, 3_500n);
    assert.equal(afterRefund.refundedCents, 1_500n);
    assert.equal(afterRefund.releasedCents, 0n);
    assert.equal(afterRefund.state, 'funded');
    assertConserved(afterRefund);

    const closed = applyEscrowEvent(afterRefund, {
      eventId: 'r-2',
      action: 'release',
      amountCents: 3_500n,
    });

    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 3_500n);
    assert.equal(closed.refundedCents, 1_500n);
    assert.equal(closed.state, 'closed');
    assertConserved(closed);
  });

  it('supports full refund closing escrow directly', () => {
    const initial = openEscrow(2_500n);
    const closed = applyEscrowEvent(initial, {
      eventId: 'full-refund',
      action: 'refund',
      amountCents: 2_500n,
    });

    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.refundedCents, 2_500n);
    assert.equal(closed.state, 'closed');
    assertConserved(closed);
  });

  it('rejects out-of-bounds disbursement amounts', () => {
    const funded = openEscrow(5_000n);

    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'e1', action: 'release', amountCents: 0n }),
      RangeError,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'e2', action: 'refund', amountCents: -10n }),
      RangeError,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'e3', action: 'release', amountCents: 5_001n }),
      RangeError,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'e4', action: 'refund', amountCents: 5_001n }),
      RangeError,
    );
  });

  it('rejects release or refund when closed', () => {
    const closed = applyEscrowEvent(openEscrow(1_000n), {
      eventId: 'close-1',
      action: 'release',
      amountCents: 1_000n,
    });

    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'bad-1', action: 'release', amountCents: 1n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'bad-2', action: 'refund', amountCents: 1n }),
      Error,
    );
  });
});

describe('freeze and unfreeze transitions', () => {
  it('freezes a funded ledger, blocks disbursements, and unfreezes back to funded', () => {
    const funded = openEscrow(8_000n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });

    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 8_000n);
    assert.deepEqual(frozen.appliedEventIds, ['frz-1']);
    assertConserved(frozen);

    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'rel-1', action: 'release', amountCents: 1_000n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'ref-1', action: 'refund', amountCents: 1_000n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'frz-2', action: 'freeze', amountCents: 0n }),
      Error,
    );

    const unfrozen = applyEscrowEvent(frozen, {
      eventId: 'unfrz-1',
      action: 'unfreeze',
      amountCents: 0n,
    });

    assert.equal(unfrozen.state, 'funded');
    assert.equal(unfrozen.heldCents, 8_000n);
    assert.deepEqual(unfrozen.appliedEventIds, ['frz-1', 'unfrz-1']);
    assertConserved(unfrozen);

    const released = applyEscrowEvent(unfrozen, {
      eventId: 'rel-2',
      action: 'release',
      amountCents: 3_000n,
    });
    assert.equal(released.heldCents, 5_000n);
    assert.equal(released.releasedCents, 3_000n);
    assertConserved(released);
  });

  it('rejects non-zero amountCents on freeze or unfreeze', () => {
    const funded = openEscrow(1_000n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });

    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'bad-f', action: 'freeze', amountCents: 1n }),
      RangeError,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'bad-u', action: 'unfreeze', amountCents: 1n }),
      RangeError,
    );
  });

  it('rejects unfreeze when funded and freeze/unfreeze when closed', () => {
    const funded = openEscrow(1_000n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'u-1', action: 'unfreeze', amountCents: 0n }),
      Error,
    );

    const closed = applyEscrowEvent(funded, {
      eventId: 'c-1',
      action: 'release',
      amountCents: 1_000n,
    });
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'f-c', action: 'freeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'u-c', action: 'unfreeze', amountCents: 0n }),
      Error,
    );
  });

  it('rejects unknown runtime action', () => {
    const funded = openEscrow(1_000n);
    const badEvent = {
      eventId: 'bad-action',
      action: 'unknown' as ActionKind,
      amountCents: 0n,
    } satisfies EscrowEvent;

    assert.throws(() => applyEscrowEvent(funded, badEvent), Error);
  });
});

describe('idempotency and immutability', () => {
  it('returns the exact ledger unchanged for duplicate eventId in funded, frozen, and closed states', () => {
    const funded = applyEscrowEvent(openEscrow(5_000n), {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 1_000n,
    });

    const dupInFunded = applyEscrowEvent(funded, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 1_000n,
    });
    assert.equal(dupInFunded, funded);

    const frozen = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    const dupInFrozen = applyEscrowEvent(frozen, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 1_000n,
    });
    assert.equal(dupInFrozen, frozen);

    const unfrozen = applyEscrowEvent(frozen, {
      eventId: 'evt-unfreeze',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed = applyEscrowEvent(unfrozen, {
      eventId: 'evt-close',
      action: 'refund',
      amountCents: 4_000n,
    });
    const dupInClosed = applyEscrowEvent(closed, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(dupInClosed, closed);
  });

  it('does not mutate input ledger or appliedEventIds on valid or failing transitions', () => {
    const initial = openEscrow(3_000n);
    const initialIdsSnapshot = [...initial.appliedEventIds];

    assert.throws(
      () => applyEscrowEvent(initial, { eventId: 'err-1', action: 'release', amountCents: 5_000n }),
      RangeError,
    );
    assert.equal(initial.heldCents, 3_000n);
    assert.deepEqual(initial.appliedEventIds, initialIdsSnapshot);

    const next = applyEscrowEvent(initial, {
      eventId: 'ok-1',
      action: 'release',
      amountCents: 1_000n,
    });

    assert.equal(initial.heldCents, 3_000n);
    assert.equal(initial.releasedCents, 0n);
    assert.equal(initial.state, 'funded');
    assert.deepEqual(initial.appliedEventIds, []);
    assert.deepEqual(next.appliedEventIds, ['ok-1']);
  });
});
