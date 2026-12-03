import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  applyEscrowEvent,
  openEscrow,
  type ActionKind,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertPrincipalConserved(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
}

describe('openEscrow', () => {
  it('initializes a funded ledger for positive principal', () => {
    const ledger: EscrowLedger = openEscrow(10000n);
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

  it('rejects zero and negative principal amounts', () => {
    assert.throws(() => openEscrow(0n), Error);
    assert.throws(() => openEscrow(-500n), Error);
  });
});

describe('applyEscrowEvent idempotency', () => {
  it('returns ledger unchanged for duplicate eventId across funded, frozen, and closed states', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const fundedAfterRelease: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 400n,
    });

    const dupInFunded: EscrowLedger = applyEscrowEvent(fundedAfterRelease, {
      eventId: 'evt-1',
      action: 'refund',
      amountCents: 999999n,
    });
    assert.strictEqual(dupInFunded, fundedAfterRelease);

    const frozen: EscrowLedger = applyEscrowEvent(fundedAfterRelease, {
      eventId: 'evt-frz',
      action: 'freeze',
      amountCents: 0n,
    });
    const dupInFrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 100n,
    });
    assert.strictEqual(dupInFrozen, frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfrz',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'evt-close',
      action: 'refund',
      amountCents: 600n,
    });
    assert.equal(closed.state, 'closed');

    const dupInClosed: EscrowLedger = applyEscrowEvent(closed, {
      eventId: 'evt-frz',
      action: 'freeze',
      amountCents: 50n,
    });
    assert.strictEqual(dupInClosed, closed);
  });
});

describe('freeze and unfreeze transitions', () => {
  it('transitions funded -> frozen -> funded with zero amount', () => {
    const initial: EscrowLedger = openEscrow(5000n);
    const frozen: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-frz',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 5000n);
    assert.deepEqual(frozen.appliedEventIds, ['evt-frz']);
    assertPrincipalConserved(frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfrz',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.equal(unfrozen.heldCents, 5000n);
    assert.deepEqual(unfrozen.appliedEventIds, ['evt-frz', 'evt-unfrz']);
    assertPrincipalConserved(unfrozen);
  });

  it('throws on non-zero amount for freeze or unfreeze', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'e1', action: 'freeze', amountCents: 10n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'e2', action: 'freeze', amountCents: -1n }),
      Error,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'e-frz',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'e3', action: 'unfreeze', amountCents: 10n }),
      Error,
    );
  });

  it('throws on freeze or unfreeze from invalid states', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'e1', action: 'unfreeze', amountCents: 0n }),
      Error,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'e2',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'e3', action: 'freeze', amountCents: 0n }),
      Error,
    );

    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'e4',
      action: 'release',
      amountCents: 1000n,
    });
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'e5', action: 'freeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'e6', action: 'unfreeze', amountCents: 0n }),
      Error,
    );
  });
});

describe('release and refund operations', () => {
  it('supports partial release and full refund to closed with principal conservation', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-rel-1',
      action: 'release',
      amountCents: 400n,
    });
    assert.deepEqual(afterRelease, {
      principalCents: 1000n,
      heldCents: 600n,
      releasedCents: 400n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['evt-rel-1'],
    });
    assertPrincipalConserved(afterRelease);

    const afterRefund: EscrowLedger = applyEscrowEvent(afterRelease, {
      eventId: 'evt-ref-1',
      action: 'refund',
      amountCents: 600n,
    });
    assert.deepEqual(afterRefund, {
      principalCents: 1000n,
      heldCents: 0n,
      releasedCents: 400n,
      refundedCents: 600n,
      state: 'closed',
      appliedEventIds: ['evt-rel-1', 'evt-ref-1'],
    });
    assertPrincipalConserved(afterRefund);
  });

  it('transitions to closed on full release', () => {
    const initial: EscrowLedger = openEscrow(250n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-rel-full',
      action: 'release',
      amountCents: 250n,
    });
    assert.equal(closed.state, 'closed');
    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 250n);
    assertPrincipalConserved(closed);
  });

  it('throws on release or refund in frozen or closed states', () => {
    const funded: EscrowLedger = openEscrow(500n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'e-frz',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'e1', action: 'release', amountCents: 100n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'e2', action: 'refund', amountCents: 100n }),
      Error,
    );

    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'e-close',
      action: 'refund',
      amountCents: 500n,
    });
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'e3', action: 'release', amountCents: 1n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'e4', action: 'refund', amountCents: 1n }),
      Error,
    );
  });

  it('throws on out-of-range release or refund amounts', () => {
    const funded: EscrowLedger = openEscrow(500n);
    const badAmounts: readonly bigint[] = [0n, -1n, 501n];
    const actions: readonly ActionKind[] = ['release', 'refund'];
    let idx = 0;
    for (const action of actions) {
      for (const amountCents of badAmounts) {
        idx += 1;
        const event: EscrowEvent = { eventId: `bad-${idx}`, action, amountCents };
        assert.throws(() => applyEscrowEvent(funded, event), Error);
      }
    }
  });
});

describe('immutability and unknown action handling', () => {
  it('does not mutate input ledger or appliedEventIds', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const next: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 250n,
    });
    assert.equal(initial.heldCents, 1000n);
    assert.equal(initial.releasedCents, 0n);
    assert.equal(initial.state, 'funded');
    assert.deepEqual(initial.appliedEventIds, []);
    assert.notStrictEqual(next.appliedEventIds, initial.appliedEventIds);
  });
});
