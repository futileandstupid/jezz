import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConserved(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
  assert.ok(ledger.heldCents >= 0n);
  assert.ok(ledger.releasedCents >= 0n);
  assert.ok(ledger.refundedCents >= 0n);
}

describe('openEscrow', () => {
  it('initializes a funded ledger for positive principalCents (REQ-002, REQ-003)', () => {
    const ledger: EscrowLedger = openEscrow(10000n);
    assert.deepEqual(ledger, {
      principalCents: 10000n,
      heldCents: 10000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assertConserved(ledger);
  });

  it('throws descriptive Error for zero or negative principalCents (REQ-001)', () => {
    assert.throws(() => openEscrow(0n), /Error|greater than 0n/);
    assert.throws(() => openEscrow(-500n), /Error|greater than 0n/);
  });
});

describe('release and refund transitions', () => {
  it('supports partial release followed by remaining refund and auto-closes (REQ-003, REQ-012, REQ-013)', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'e1',
      action: 'release',
      amountCents: 400n,
    });

    assert.equal(afterRelease.heldCents, 600n);
    assert.equal(afterRelease.releasedCents, 400n);
    assert.equal(afterRelease.refundedCents, 0n);
    assert.equal(afterRelease.state, 'funded');
    assert.deepEqual(afterRelease.appliedEventIds, ['e1']);
    assertConserved(afterRelease);

    const afterRefund: EscrowLedger = applyEscrowEvent(afterRelease, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 600n,
    });

    assert.equal(afterRefund.heldCents, 0n);
    assert.equal(afterRefund.releasedCents, 400n);
    assert.equal(afterRefund.refundedCents, 600n);
    assert.equal(afterRefund.state, 'closed');
    assert.deepEqual(afterRefund.appliedEventIds, ['e1', 'e2']);
    assertConserved(afterRefund);
  });

  it('supports full single release closing the escrow (REQ-012)', () => {
    const initial: EscrowLedger = openEscrow(250n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'rel-full',
      action: 'release',
      amountCents: 250n,
    });
    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 250n);
    assert.equal(closed.state, 'closed');
    assertConserved(closed);
  });

  it('rejects out-of-range release or refund amounts (REQ-011)', () => {
    const ledger: EscrowLedger = openEscrow(500n);
    const invalidAmounts: readonly bigint[] = [0n, -10n, 501n];

    for (const amountCents of invalidAmounts) {
      assert.throws(
        () =>
          applyEscrowEvent(ledger, {
            eventId: `bad-rel-${amountCents}`,
            action: 'release',
            amountCents,
          }),
        /Invalid release amount/,
      );
      assert.throws(
        () =>
          applyEscrowEvent(ledger, {
            eventId: `bad-ref-${amountCents}`,
            action: 'refund',
            amountCents,
          }),
        /Invalid refund amount/,
      );
    }
  });

  it('rejects release or refund on a closed escrow (REQ-010)', () => {
    const closed: EscrowLedger = applyEscrowEvent(openEscrow(500n), {
      eventId: 'e1',
      action: 'refund',
      amountCents: 500n,
    });
    assert.equal(closed.state, 'closed');

    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'e2',
          action: 'release',
          amountCents: 1n,
        }),
      /closed/,
    );
    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'e3',
          action: 'refund',
          amountCents: 1n,
        }),
      /closed/,
    );
  });
});

describe('freeze and unfreeze transitions', () => {
  it('freezes a funded escrow, blocks disbursements, unfreezes, and allows final release (REQ-006, REQ-008, REQ-010)', () => {
    const funded: EscrowLedger = openEscrow(500n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });

    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 500n);
    assert.deepEqual(frozen.appliedEventIds, ['f1']);
    assertConserved(frozen);

    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'r-blocked',
          action: 'release',
          amountCents: 100n,
        }),
      /frozen/,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'ref-blocked',
          action: 'refund',
          amountCents: 100n,
        }),
      /frozen/,
    );

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.deepEqual(unfrozen.appliedEventIds, ['f1', 'u1']);
    assertConserved(unfrozen);

    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'r1',
      action: 'release',
      amountCents: 500n,
    });
    assert.equal(closed.state, 'closed');
    assert.equal(closed.releasedCents, 500n);
    assertConserved(closed);
  });

  it('rejects freeze or unfreeze with non-zero amountCents (REQ-005)', () => {
    const funded: EscrowLedger = openEscrow(500n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });

    for (const amountCents of [100n, -1n]) {
      assert.throws(
        () =>
          applyEscrowEvent(funded, {
            eventId: `bad-f-${amountCents}`,
            action: 'freeze',
            amountCents,
          }),
        /must be 0n/,
      );
      assert.throws(
        () =>
          applyEscrowEvent(frozen, {
            eventId: `bad-u-${amountCents}`,
            action: 'unfreeze',
            amountCents,
          }),
        /must be 0n/,
      );
    }
  });

  it('rejects freeze when not funded and unfreeze when not frozen (REQ-007, REQ-009)', () => {
    const funded: EscrowLedger = openEscrow(500n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'r1',
      action: 'release',
      amountCents: 500n,
    });

    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'f2',
          action: 'freeze',
          amountCents: 0n,
        }),
      /frozen/,
    );
    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'f3',
          action: 'freeze',
          amountCents: 0n,
        }),
      /closed/,
    );
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'u-funded',
          action: 'unfreeze',
          amountCents: 0n,
        }),
      /funded/,
    );
    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'u-closed',
          action: 'unfreeze',
          amountCents: 0n,
        }),
      /closed/,
    );
  });
});

describe('idempotency and immutability', () => {
  it('returns ledger unchanged for duplicate eventId in funded, frozen, and closed states (REQ-004)', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const evt1: EscrowEvent = { eventId: 'e1', action: 'release', amountCents: 300n };
    const funded: EscrowLedger = applyEscrowEvent(initial, evt1);

    assert.strictEqual(applyEscrowEvent(funded, evt1), funded);

    const freezeEvt: EscrowEvent = { eventId: 'f1', action: 'freeze', amountCents: 0n };
    const frozen: EscrowLedger = applyEscrowEvent(funded, freezeEvt);
    assert.strictEqual(applyEscrowEvent(frozen, evt1), frozen);
    assert.strictEqual(applyEscrowEvent(frozen, freezeEvt), frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 700n,
    });
    assert.equal(closed.state, 'closed');
    assert.strictEqual(applyEscrowEvent(closed, evt1), closed);
    assert.strictEqual(applyEscrowEvent(closed, freezeEvt), closed);
  });

  it('does not mutate input ledger or appliedEventIds (REQ-014)', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const initialIdsRef: readonly string[] = initial.appliedEventIds;

    const next: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'e1',
      action: 'release',
      amountCents: 250n,
    });

    assert.notStrictEqual(next, initial);
    assert.notStrictEqual(next.appliedEventIds, initialIdsRef);
    assert.equal(initial.heldCents, 1000n);
    assert.equal(initial.releasedCents, 0n);
    assert.equal(initial.state, 'funded');
    assert.deepEqual(initial.appliedEventIds, []);
    assert.deepEqual(next.appliedEventIds, ['e1']);
  });
});
