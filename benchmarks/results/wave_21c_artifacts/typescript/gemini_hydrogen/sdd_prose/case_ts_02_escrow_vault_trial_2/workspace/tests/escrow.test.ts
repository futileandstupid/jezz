import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { applyEscrowEvent, openEscrow } from '../src/escrow.ts';
import type { ActionKind, EscrowLedger } from '../src/escrow.ts';

function assertPrincipalConserved(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
}

describe('openEscrow', () => {
  it('initializes a funded escrow ledger with positive principal', () => {
    const ledger = openEscrow(10000n);
    assert.deepEqual(ledger, {
      principalCents: 10000n,
      heldCents: 10000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assertPrincipalConserved(ledger);
  });

  it('throws an Error for zero or negative principal', () => {
    assert.throws(() => openEscrow(0n), Error);
    assert.throws(() => openEscrow(-500n), Error);
  });
});

describe('release and refund disbursements', () => {
  it('handles partial release followed by full refund and auto-closes', () => {
    const initial = openEscrow(1000n);
    const afterRelease = applyEscrowEvent(initial, {
      eventId: 'e1',
      action: 'release',
      amountCents: 400n,
    });

    assert.deepEqual(afterRelease, {
      principalCents: 1000n,
      heldCents: 600n,
      releasedCents: 400n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['e1'],
    });
    assertPrincipalConserved(afterRelease);

    const afterRefund = applyEscrowEvent(afterRelease, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 600n,
    });

    assert.deepEqual(afterRefund, {
      principalCents: 1000n,
      heldCents: 0n,
      releasedCents: 400n,
      refundedCents: 600n,
      state: 'closed',
      appliedEventIds: ['e1', 'e2'],
    });
    assertPrincipalConserved(afterRefund);
  });

  it('handles partial refund followed by full release and auto-closes', () => {
    let ledger = openEscrow(750n);
    ledger = applyEscrowEvent(ledger, {
      eventId: 'rf1',
      action: 'refund',
      amountCents: 250n,
    });
    assert.equal(ledger.state, 'funded');
    assert.equal(ledger.heldCents, 500n);
    assert.equal(ledger.refundedCents, 250n);
    assertPrincipalConserved(ledger);

    ledger = applyEscrowEvent(ledger, {
      eventId: 'rl1',
      action: 'release',
      amountCents: 500n,
    });
    assert.equal(ledger.state, 'closed');
    assert.equal(ledger.heldCents, 0n);
    assert.equal(ledger.releasedCents, 500n);
    assertPrincipalConserved(ledger);
  });
});

describe('freeze and unfreeze lifecycle', () => {
  it('blocks release and refund while frozen and resumes after unfreeze', () => {
    const funded = openEscrow(500n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });

    assert.equal(frozen.state, 'frozen');
    assert.deepEqual(frozen.appliedEventIds, ['f1']);
    assertPrincipalConserved(frozen);

    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'r1',
          action: 'release',
          amountCents: 100n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'rf1',
          action: 'refund',
          amountCents: 100n,
        }),
      Error,
    );

    const unfrozen = applyEscrowEvent(frozen, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.deepEqual(unfrozen.appliedEventIds, ['f1', 'u1']);

    const released = applyEscrowEvent(unfrozen, {
      eventId: 'r2',
      action: 'release',
      amountCents: 500n,
    });
    assert.equal(released.state, 'closed');
    assert.equal(released.heldCents, 0n);
    assert.equal(released.releasedCents, 500n);
    assertPrincipalConserved(released);
  });

  it('rejects invalid source states and non-zero amounts for freeze and unfreeze', () => {
    const funded = openEscrow(500n);
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'u-bad',
          action: 'unfreeze',
          amountCents: 0n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'f-pos',
          action: 'freeze',
          amountCents: 1n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'f-neg',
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
          eventId: 'f-twice',
          action: 'freeze',
          amountCents: 0n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'u-pos',
          action: 'unfreeze',
          amountCents: 1n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'u-neg',
          action: 'unfreeze',
          amountCents: -1n,
        }),
      Error,
    );
  });
});

describe('validation and closed state rejection', () => {
  it('rejects empty eventId', () => {
    const ledger = openEscrow(500n);
    assert.throws(
      () =>
        applyEscrowEvent(ledger, {
          eventId: '',
          action: 'release',
          amountCents: 100n,
        }),
      Error,
    );
  });

  it('rejects out-of-bounds disbursement amounts', () => {
    const ledger = openEscrow(500n);
    for (const action of ['release', 'refund'] as const) {
      for (const amountCents of [0n, -10n, 501n]) {
        assert.throws(
          () =>
            applyEscrowEvent(ledger, {
              eventId: `${action}-${amountCents}`,
              action,
              amountCents,
            }),
          Error,
        );
      }
    }
  });

  it('rejects any new eventId on a closed ledger', () => {
    const closed = applyEscrowEvent(openEscrow(500n), {
      eventId: 'close-1',
      action: 'release',
      amountCents: 500n,
    });
    assert.equal(closed.state, 'closed');

    const actions: readonly ActionKind[] = [
      'release',
      'refund',
      'freeze',
      'unfreeze',
    ];
    for (const action of actions) {
      assert.throws(
        () =>
          applyEscrowEvent(closed, {
            eventId: `new-${action}`,
            action,
            amountCents: action === 'freeze' || action === 'unfreeze' ? 0n : 1n,
          }),
        Error,
      );
    }
  });
});

describe('idempotency and immutability', () => {
  it('returns the exact ledger unchanged for duplicate eventId in funded, frozen, and closed states', () => {
    const funded = applyEscrowEvent(openEscrow(1000n), {
      eventId: 'e1',
      action: 'release',
      amountCents: 200n,
    });
    const fundedReplay = applyEscrowEvent(funded, {
      eventId: 'e1',
      action: 'refund',
      amountCents: 9999n,
    });
    assert.equal(fundedReplay, funded);

    const frozen = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    const frozenReplay = applyEscrowEvent(frozen, {
      eventId: 'e1',
      action: 'release',
      amountCents: 9999n,
    });
    assert.equal(frozenReplay, frozen);

    const unfrozen = applyEscrowEvent(frozen, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed = applyEscrowEvent(unfrozen, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 800n,
    });
    const closedReplay = applyEscrowEvent(closed, {
      eventId: 'e1',
      action: 'freeze',
      amountCents: 500n,
    });
    assert.equal(closedReplay, closed);
  });

  it('never mutates the input ledger or appliedEventIds array', () => {
    const initial = openEscrow(1000n);
    const initialIdsSnapshot = [...initial.appliedEventIds];

    const next = applyEscrowEvent(initial, {
      eventId: 'e1',
      action: 'release',
      amountCents: 300n,
    });

    assert.notEqual(next, initial);
    assert.equal(initial.heldCents, 1000n);
    assert.equal(initial.releasedCents, 0n);
    assert.equal(initial.state, 'funded');
    assert.deepEqual(initial.appliedEventIds, initialIdsSnapshot);
    assert.deepEqual(next.appliedEventIds, ['e1']);
  });
});
