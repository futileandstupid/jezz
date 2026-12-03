import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  applyEscrowEvent,
  openEscrow,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConserved(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

describe('openEscrow', () => {
  it('opens a funded escrow with positive principal', () => {
    const ledger = openEscrow(10_000n);
    assert.deepEqual(ledger, {
      principalCents: 10_000n,
      heldCents: 10_000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assertConserved(ledger);
  });

  it('handles large bigint principals exceeding Number.MAX_SAFE_INTEGER', () => {
    const hugePrincipal = 9_007_199_254_740_993n;
    const ledger = openEscrow(hugePrincipal);
    assert.equal(ledger.principalCents, hugePrincipal);
    assert.equal(ledger.heldCents, hugePrincipal);
    const released = applyEscrowEvent(ledger, {
      eventId: 'huge-1',
      action: 'release',
      amountCents: 1n,
    });
    assert.equal(released.heldCents, 9_007_199_254_740_992n);
    assert.equal(released.releasedCents, 1n);
    assertConserved(released);
  });

  it('rejects zero and negative principals with RangeError', () => {
    assert.throws(() => openEscrow(0n), RangeError);
    assert.throws(() => openEscrow(-1n), RangeError);
    assert.throws(() => openEscrow(-500n), RangeError);
  });
});

describe('release and refund disbursements', () => {
  it('applies partial release then partial refund and closes at zero held', () => {
    const initial = openEscrow(1_000n);
    const afterRelease = applyEscrowEvent(initial, {
      eventId: 'e1',
      action: 'release',
      amountCents: 600n,
    });
    assert.equal(afterRelease.heldCents, 400n);
    assert.equal(afterRelease.releasedCents, 600n);
    assert.equal(afterRelease.refundedCents, 0n);
    assert.equal(afterRelease.state, 'funded');
    assert.deepEqual(afterRelease.appliedEventIds, ['e1']);
    assertConserved(afterRelease);

    const afterRefund = applyEscrowEvent(afterRelease, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 400n,
    });
    assert.equal(afterRefund.heldCents, 0n);
    assert.equal(afterRefund.releasedCents, 600n);
    assert.equal(afterRefund.refundedCents, 400n);
    assert.equal(afterRefund.state, 'closed');
    assert.deepEqual(afterRefund.appliedEventIds, ['e1', 'e2']);
    assertConserved(afterRefund);
  });

  it('closes immediately on full single-step release or refund', () => {
    const fullRelease = applyEscrowEvent(openEscrow(500n), {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 500n,
    });
    assert.equal(fullRelease.state, 'closed');
    assert.equal(fullRelease.heldCents, 0n);
    assert.equal(fullRelease.releasedCents, 500n);
    assertConserved(fullRelease);

    const fullRefund = applyEscrowEvent(openEscrow(500n), {
      eventId: 'ref-all',
      action: 'refund',
      amountCents: 500n,
    });
    assert.equal(fullRefund.state, 'closed');
    assert.equal(fullRefund.heldCents, 0n);
    assert.equal(fullRefund.refundedCents, 500n);
    assertConserved(fullRefund);
  });

  it('rejects out-of-bounds release and refund amounts with RangeError', () => {
    const ledger = openEscrow(500n);
    for (const action of ['release', 'refund'] as const) {
      for (const amountCents of [0n, -1n, 501n]) {
        assert.throws(
          () =>
            applyEscrowEvent(ledger, {
              eventId: `bad-${action}-${amountCents.toString()}`,
              action,
              amountCents,
            }),
          RangeError,
        );
      }
    }
  });
});

describe('freeze and unfreeze lifecycle', () => {
  it('freezes and unfreezes a funded escrow with 0n and allows subsequent disbursement', () => {
    const initial = openEscrow(1_000n);
    const frozen = applyEscrowEvent(initial, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 1_000n);
    assert.equal(frozen.releasedCents, 0n);
    assert.equal(frozen.refundedCents, 0n);
    assert.deepEqual(frozen.appliedEventIds, ['f1']);
    assertConserved(frozen);

    const unfrozen = applyEscrowEvent(frozen, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.equal(unfrozen.heldCents, 1_000n);
    assert.deepEqual(unfrozen.appliedEventIds, ['f1', 'u1']);
    assertConserved(unfrozen);

    const released = applyEscrowEvent(unfrozen, {
      eventId: 'r1',
      action: 'release',
      amountCents: 250n,
    });
    assert.equal(released.state, 'funded');
    assert.equal(released.heldCents, 750n);
    assert.equal(released.releasedCents, 250n);
    assertConserved(released);
  });

  it('rejects non-zero amounts for freeze and unfreeze with RangeError', () => {
    const funded = openEscrow(1_000n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });

    for (const amountCents of [1n, -1n]) {
      assert.throws(
        () =>
          applyEscrowEvent(funded, {
            eventId: `bad-freeze-${amountCents.toString()}`,
            action: 'freeze',
            amountCents,
          }),
        RangeError,
      );
      assert.throws(
        () =>
          applyEscrowEvent(frozen, {
            eventId: `bad-unfreeze-${amountCents.toString()}`,
            action: 'unfreeze',
            amountCents,
          }),
        RangeError,
      );
    }
  });

  it('rejects invalid state transitions across funded, frozen, and closed states', () => {
    const funded = openEscrow(1_000n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed = applyEscrowEvent(funded, {
      eventId: 'r-all',
      action: 'release',
      amountCents: 1_000n,
    });

    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'u-funded',
          action: 'unfreeze',
          amountCents: 0n,
        }),
      Error,
    );

    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'f-frozen',
          action: 'freeze',
          amountCents: 0n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'rel-frozen',
          action: 'release',
          amountCents: 100n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'ref-frozen',
          action: 'refund',
          amountCents: 100n,
        }),
      Error,
    );

    const closedActions: readonly EscrowEvent[] = [
      { eventId: 'c1', action: 'release', amountCents: 1n },
      { eventId: 'c2', action: 'refund', amountCents: 1n },
      { eventId: 'c3', action: 'freeze', amountCents: 0n },
      { eventId: 'c4', action: 'unfreeze', amountCents: 0n },
    ];
    for (const evt of closedActions) {
      assert.throws(() => applyEscrowEvent(closed, evt), Error);
    }
  });
});

describe('idempotency and immutability', () => {
  it('returns ledger unchanged for duplicate eventId in funded, frozen, and closed states', () => {
    const funded = applyEscrowEvent(openEscrow(1_000n), {
      eventId: 'e1',
      action: 'release',
      amountCents: 200n,
    });
    const replayFunded = applyEscrowEvent(funded, {
      eventId: 'e1',
      action: 'release',
      amountCents: 999_999n,
    });
    assert.strictEqual(replayFunded, funded);

    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    const replayFrozen = applyEscrowEvent(frozen, {
      eventId: 'e1',
      action: 'release',
      amountCents: 999_999n,
    });
    assert.strictEqual(replayFrozen, frozen);

    const closed = applyEscrowEvent(openEscrow(300n), {
      eventId: 'close-1',
      action: 'refund',
      amountCents: 300n,
    });
    const replayClosed = applyEscrowEvent(closed, {
      eventId: 'close-1',
      action: 'release',
      amountCents: 999_999n,
    });
    assert.strictEqual(replayClosed, closed);
  });

  it('does not mutate input ledger or appliedEventIds on success or failure', () => {
    const initial = openEscrow(1_000n);
    const initialIdsSnapshot = [...initial.appliedEventIds];

    const next = applyEscrowEvent(initial, {
      eventId: 'e1',
      action: 'release',
      amountCents: 300n,
    });
    assert.notStrictEqual(next, initial);
    assert.equal(initial.heldCents, 1_000n);
    assert.equal(initial.releasedCents, 0n);
    assert.equal(initial.state, 'funded');
    assert.deepEqual(initial.appliedEventIds, initialIdsSnapshot);

    assert.throws(() =>
      applyEscrowEvent(next, {
        eventId: 'bad',
        action: 'release',
        amountCents: 5_000n,
      }),
    );
    assert.equal(next.heldCents, 700n);
    assert.deepEqual(next.appliedEventIds, ['e1']);
  });
});
