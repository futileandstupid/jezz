import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  applyEscrowEvent,
  openEscrow,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConservesPrincipal(ledger: EscrowLedger): void {
  assert.ok(ledger.heldCents >= 0n, 'heldCents must be non-negative');
  assert.ok(ledger.releasedCents >= 0n, 'releasedCents must be non-negative');
  assert.ok(ledger.refundedCents >= 0n, 'refundedCents must be non-negative');
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
    'principal cents must be strictly conserved',
  );
}

describe('openEscrow', () => {
  it('opens a funded escrow ledger with positive principal', () => {
    const ledger: EscrowLedger = openEscrow(10_000n);
    assert.deepEqual(ledger, {
      principalCents: 10_000n,
      heldCents: 10_000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assertConservesPrincipal(ledger);
  });

  it('supports arbitrarily large bigint principals without precision loss', () => {
    const hugePrincipal: bigint = 9_007_199_254_740_993_123n;
    const ledger: EscrowLedger = openEscrow(hugePrincipal);
    assert.equal(ledger.principalCents, hugePrincipal);
    assert.equal(ledger.heldCents, hugePrincipal);
    assertConservesPrincipal(ledger);
  });

  it('rejects zero and negative principal amounts', () => {
    assert.throws(() => openEscrow(0n), Error);
    assert.throws(() => openEscrow(-500n), Error);
  });
});

describe('applyEscrowEvent - disbursements and auto-close', () => {
  it('handles partial release while staying funded and conserving principal', () => {
    const initial: EscrowLedger = openEscrow(10_000n);
    const next: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });

    assert.deepEqual(next, {
      principalCents: 10_000n,
      heldCents: 6_000n,
      releasedCents: 4_000n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['evt-1'],
    });
    assertConservesPrincipal(next);
  });

  it('closes escrow when partial refund and release exhaust heldCents', () => {
    let ledger: EscrowLedger = openEscrow(10_000n);
    ledger = applyEscrowEvent(ledger, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });
    assertConservesPrincipal(ledger);

    ledger = applyEscrowEvent(ledger, {
      eventId: 'evt-2',
      action: 'refund',
      amountCents: 2_500n,
    });
    assert.equal(ledger.state, 'funded');
    assertConservesPrincipal(ledger);

    ledger = applyEscrowEvent(ledger, {
      eventId: 'evt-3',
      action: 'release',
      amountCents: 3_500n,
    });
    assert.deepEqual(ledger, {
      principalCents: 10_000n,
      heldCents: 0n,
      releasedCents: 7_500n,
      refundedCents: 2_500n,
      state: 'closed',
      appliedEventIds: ['evt-1', 'evt-2', 'evt-3'],
    });
    assertConservesPrincipal(ledger);
  });

  it('closes immediately on full release', () => {
    const initial: EscrowLedger = openEscrow(5_000n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-release-all',
      action: 'release',
      amountCents: 5_000n,
    });

    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 5_000n);
    assert.equal(closed.refundedCents, 0n);
    assert.equal(closed.state, 'closed');
    assertConservesPrincipal(closed);
  });

  it('closes immediately on full refund', () => {
    const initial: EscrowLedger = openEscrow(5_000n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-refund-all',
      action: 'refund',
      amountCents: 5_000n,
    });

    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 0n);
    assert.equal(closed.refundedCents, 5_000n);
    assert.equal(closed.state, 'closed');
    assert.deepEqual(closed.appliedEventIds, ['evt-refund-all']);
    assertConservesPrincipal(closed);
  });
});

describe('applyEscrowEvent - freeze and unfreeze lifecycle', () => {
  it('freezes a funded escrow, blocks disbursements, unfreezes, and resumes', () => {
    const initial: EscrowLedger = openEscrow(10_000n);
    const frozen: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });

    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 10_000n);
    assert.deepEqual(frozen.appliedEventIds, ['evt-freeze']);
    assertConservesPrincipal(frozen);

    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'evt-rel-while-frozen',
          action: 'release',
          amountCents: 1_000n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'evt-ref-while-frozen',
          action: 'refund',
          amountCents: 1_000n,
        }),
      Error,
    );

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfreeze',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.equal(unfrozen.heldCents, 10_000n);
    assert.deepEqual(unfrozen.appliedEventIds, ['evt-freeze', 'evt-unfreeze']);

    const released: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'evt-rel-after',
      action: 'release',
      amountCents: 2_000n,
    });
    assert.equal(released.heldCents, 8_000n);
    assert.equal(released.releasedCents, 2_000n);
    assertConservesPrincipal(released);
  });

  it('rejects non-zero amounts on freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(10_000n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'f-pos', action: 'freeze', amountCents: 1n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'f-neg', action: 'freeze', amountCents: -1n }),
      Error,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f-ok',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'u-pos', action: 'unfreeze', amountCents: 1n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'u-neg', action: 'unfreeze', amountCents: -1n }),
      Error,
    );
  });

  it('rejects invalid freeze/unfreeze state transitions and any new event when closed', () => {
    const funded: EscrowLedger = openEscrow(5_000n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'u-funded', action: 'unfreeze', amountCents: 0n }),
      Error,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f-1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'f-2', action: 'freeze', amountCents: 0n }),
      Error,
    );

    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 5_000n,
    });
    const newEvents: readonly EscrowEvent[] = [
      { eventId: 'c-1', action: 'release', amountCents: 1n },
      { eventId: 'c-2', action: 'refund', amountCents: 1n },
      { eventId: 'c-3', action: 'freeze', amountCents: 0n },
      { eventId: 'c-4', action: 'unfreeze', amountCents: 0n },
    ];
    for (const evt of newEvents) {
      assert.throws(() => applyEscrowEvent(closed, evt), Error);
    }
  });
});

describe('applyEscrowEvent - out-of-range disbursement amounts', () => {
  it('rejects zero, negative, and excessive release/refund amounts', () => {
    const ledger: EscrowLedger = openEscrow(5_000n);
    const badAmounts: readonly bigint[] = [0n, -100n, 5_001n];

    for (const amountCents of badAmounts) {
      assert.throws(
        () =>
          applyEscrowEvent(ledger, {
            eventId: `rel-${amountCents.toString()}`,
            action: 'release',
            amountCents,
          }),
        Error,
      );
      assert.throws(
        () =>
          applyEscrowEvent(ledger, {
            eventId: `ref-${amountCents.toString()}`,
            action: 'refund',
            amountCents,
          }),
        Error,
      );
    }
  });
});

describe('applyEscrowEvent - idempotency and immutability', () => {
  it('returns ledger unchanged for duplicate eventId across funded, frozen, and closed states', () => {
    const initial: EscrowLedger = openEscrow(5_000n);
    const fundedEvent: EscrowEvent = {
      eventId: 'evt-dup-funded',
      action: 'release',
      amountCents: 1_000n,
    };
    const fundedAfter: EscrowLedger = applyEscrowEvent(initial, fundedEvent);
    const fundedReplay: EscrowLedger = applyEscrowEvent(fundedAfter, fundedEvent);
    assert.strictEqual(fundedReplay, fundedAfter);

    const freezeEvent: EscrowEvent = {
      eventId: 'evt-dup-freeze',
      action: 'freeze',
      amountCents: 0n,
    };
    const frozen: EscrowLedger = applyEscrowEvent(fundedAfter, freezeEvent);
    const frozenReplay: EscrowLedger = applyEscrowEvent(frozen, freezeEvent);
    assert.strictEqual(frozenReplay, frozen);
    assert.strictEqual(applyEscrowEvent(frozen, fundedEvent), frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfreeze',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closeEvent: EscrowEvent = {
      eventId: 'evt-dup-close',
      action: 'refund',
      amountCents: 4_000n,
    };
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, closeEvent);
    const closedReplay: EscrowLedger = applyEscrowEvent(closed, closeEvent);
    assert.strictEqual(closedReplay, closed);
    assert.strictEqual(applyEscrowEvent(closed, fundedEvent), closed);
  });

  it('does not mutate prior ledger snapshots or appliedEventIds arrays', () => {
    const s0: EscrowLedger = openEscrow(10_000n);
    const s1: EscrowLedger = applyEscrowEvent(s0, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 3_000n,
    });

    assert.throws(
      () =>
        applyEscrowEvent(s1, {
          eventId: 'evt-bad',
          action: 'release',
          amountCents: 8_000n,
        }),
      Error,
    );

    assert.deepEqual(s0, {
      principalCents: 10_000n,
      heldCents: 10_000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assert.deepEqual(s1, {
      principalCents: 10_000n,
      heldCents: 7_000n,
      releasedCents: 3_000n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['evt-1'],
    });
    assert.notStrictEqual(s0.appliedEventIds, s1.appliedEventIds);
  });
});
