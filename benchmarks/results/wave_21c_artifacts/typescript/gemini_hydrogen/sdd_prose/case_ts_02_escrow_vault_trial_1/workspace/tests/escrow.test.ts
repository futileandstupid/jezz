import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { openEscrow, applyEscrowEvent } from '../src/escrow.ts';
import type { EscrowLedger } from '../src/escrow.ts';

function assertConserved(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
}

describe('openEscrow (REQ-1)', () => {
  it('initializes a funded ledger with a positive bigint principal', () => {
    const ledger = openEscrow(10000n);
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

  it('throws Error when principalCents is 0n or negative', () => {
    assert.throws(() => openEscrow(0n), Error);
    assert.throws(() => openEscrow(-1n), Error);
    assert.throws(() => openEscrow(-500n), Error);
  });
});

describe('idempotent event replay (REQ-2)', () => {
  it('returns the exact ledger unchanged for duplicate eventId in funded, frozen, and closed states', () => {
    const l0 = openEscrow(1000n);

    // Funded state replay
    const l1 = applyEscrowEvent(l0, {
      eventId: 'e1',
      action: 'release',
      amountCents: 300n,
    });
    const replayFunded = applyEscrowEvent(l1, {
      eventId: 'e1',
      action: 'release',
      amountCents: 300n,
    });
    assert.strictEqual(replayFunded, l1);

    // Frozen state replay (replaying both settlement e1 and freeze f1)
    const l2 = applyEscrowEvent(l1, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(l2.state, 'frozen');
    const replayFrozenE1 = applyEscrowEvent(l2, {
      eventId: 'e1',
      action: 'release',
      amountCents: 300n,
    });
    const replayFrozenF1 = applyEscrowEvent(l2, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.strictEqual(replayFrozenE1, l2);
    assert.strictEqual(replayFrozenF1, l2);

    // Unfreeze then close, then replay in closed state
    const l3 = applyEscrowEvent(l2, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const l4 = applyEscrowEvent(l3, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 700n,
    });
    assert.equal(l4.state, 'closed');
    const replayClosed = applyEscrowEvent(l4, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 700n,
    });
    assert.strictEqual(replayClosed, l4);
  });
});

describe('freeze and unfreeze transitions (REQ-3)', () => {
  it('transitions funded -> frozen -> funded with 0n and preserves balances', () => {
    const l0 = openEscrow(500n);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(l1.state, 'frozen');
    assert.equal(l1.heldCents, 500n);
    assert.equal(l1.releasedCents, 0n);
    assert.equal(l1.refundedCents, 0n);
    assert.deepEqual(l1.appliedEventIds, ['f1']);
    assertConserved(l1);

    const l2 = applyEscrowEvent(l1, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(l2.state, 'funded');
    assert.equal(l2.heldCents, 500n);
    assert.deepEqual(l2.appliedEventIds, ['f1', 'u1']);
    assertConserved(l2);
  });

  it('rejects freeze or unfreeze with non-zero amountCents', () => {
    const funded = openEscrow(500n);
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'f-bad-pos',
          action: 'freeze',
          amountCents: 1n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'f-bad-neg',
          action: 'freeze',
          amountCents: -1n,
        }),
      Error,
    );

    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'u-bad-pos',
          action: 'unfreeze',
          amountCents: 1n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'u-bad-neg',
          action: 'unfreeze',
          amountCents: -1n,
        }),
      Error,
    );
  });

  it('rejects freeze when not funded and unfreeze when not frozen', () => {
    const funded = openEscrow(500n);
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'u-funded',
          action: 'unfreeze',
          amountCents: 0n,
        }),
      Error,
    );

    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'f-frozen',
          action: 'freeze',
          amountCents: 0n,
        }),
      Error,
    );

    const closed = applyEscrowEvent(funded, {
      eventId: 'r-close',
      action: 'release',
      amountCents: 500n,
    });
    assert.equal(closed.state, 'closed');
    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'f-closed',
          action: 'freeze',
          amountCents: 0n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'u-closed',
          action: 'unfreeze',
          amountCents: 0n,
        }),
      Error,
    );
  });
});

describe('release and refund settlements (REQ-4)', () => {
  it('applies partial release, partial refund, and closes when heldCents reaches 0n', () => {
    const l0 = openEscrow(1000n);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'e1',
      action: 'release',
      amountCents: 400n,
    });
    assert.equal(l1.heldCents, 600n);
    assert.equal(l1.releasedCents, 400n);
    assert.equal(l1.refundedCents, 0n);
    assert.equal(l1.state, 'funded');
    assertConserved(l1);

    const l2 = applyEscrowEvent(l1, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 250n,
    });
    assert.equal(l2.heldCents, 350n);
    assert.equal(l2.releasedCents, 400n);
    assert.equal(l2.refundedCents, 250n);
    assert.equal(l2.state, 'funded');
    assertConserved(l2);

    const l3 = applyEscrowEvent(l2, {
      eventId: 'e3',
      action: 'release',
      amountCents: 350n,
    });
    assert.equal(l3.heldCents, 0n);
    assert.equal(l3.releasedCents, 750n);
    assert.equal(l3.refundedCents, 250n);
    assert.equal(l3.state, 'closed');
    assert.deepEqual(l3.appliedEventIds, ['e1', 'e2', 'e3']);
    assertConserved(l3);
  });

  it('closes when full remaining heldCents is refunded', () => {
    const l0 = openEscrow(250n);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'ref-all',
      action: 'refund',
      amountCents: 250n,
    });
    assert.equal(l1.heldCents, 0n);
    assert.equal(l1.refundedCents, 250n);
    assert.equal(l1.state, 'closed');
    assertConserved(l1);
  });

  it('rejects release and refund while frozen or closed', () => {
    const funded = openEscrow(500n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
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

    const closed = applyEscrowEvent(funded, {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 500n,
    });
    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'rel-closed',
          action: 'release',
          amountCents: 1n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(closed, {
          eventId: 'ref-closed',
          action: 'refund',
          amountCents: 1n,
        }),
      Error,
    );
  });

  it('rejects release and refund with amountCents < 1n or > heldCents', () => {
    const funded = openEscrow(500n);
    for (const amountCents of [0n, -10n, 501n]) {
      assert.throws(
        () =>
          applyEscrowEvent(funded, {
            eventId: `rel-bad-${amountCents}`,
            action: 'release',
            amountCents,
          }),
        Error,
      );
      assert.throws(
        () =>
          applyEscrowEvent(funded, {
            eventId: `ref-bad-${amountCents}`,
            action: 'refund',
            amountCents,
          }),
        Error,
      );
    }
  });
});

describe('conservation and immutability (REQ-5)', () => {
  it('does not mutate input ledger or appliedEventIds array', () => {
    const l0 = openEscrow(1000n);
    const l0IdsSnapshot = [...l0.appliedEventIds];

    const l1 = applyEscrowEvent(l0, {
      eventId: 'e1',
      action: 'release',
      amountCents: 250n,
    });

    assert.equal(l0.heldCents, 1000n);
    assert.equal(l0.releasedCents, 0n);
    assert.equal(l0.state, 'funded');
    assert.deepEqual(l0.appliedEventIds, l0IdsSnapshot);
    assert.notStrictEqual(l1.appliedEventIds, l0.appliedEventIds);
    assertConserved(l0);
    assertConserved(l1);
  });
});
