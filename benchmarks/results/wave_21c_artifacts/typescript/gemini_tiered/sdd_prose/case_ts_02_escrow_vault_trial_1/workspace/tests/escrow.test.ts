import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  applyEscrowEvent,
  openEscrow,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertLedgerInvariants(ledger: EscrowLedger): void {
  assert.ok(ledger.principalCents > 0n, 'principalCents must be > 0n');
  assert.ok(ledger.heldCents >= 0n, 'heldCents must be >= 0n');
  assert.ok(ledger.releasedCents >= 0n, 'releasedCents must be >= 0n');
  assert.ok(ledger.refundedCents >= 0n, 'refundedCents must be >= 0n');
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
    'principalCents must be conserved',
  );
  assert.equal(
    ledger.state === 'closed',
    ledger.heldCents === 0n,
    'closed state must hold iff heldCents === 0n',
  );
}

describe('openEscrow', () => {
  it('opens a funded ledger with a positive bigint principal', () => {
    const ledger: EscrowLedger = openEscrow(10000n);
    assert.deepEqual(ledger, {
      principalCents: 10000n,
      heldCents: 10000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assertLedgerInvariants(ledger);
  });

  it('preserves exact bigint precision above Number.MAX_SAFE_INTEGER', () => {
    const largePrincipal: bigint = 9_007_199_254_740_993n;
    const ledger: EscrowLedger = openEscrow(largePrincipal);
    assert.equal(ledger.principalCents, largePrincipal);
    assert.equal(ledger.heldCents, largePrincipal);
    assertLedgerInvariants(ledger);
  });

  it('rejects zero and negative principals', () => {
    assert.throws(() => openEscrow(0n), /greater than 0n/);
    assert.throws(() => openEscrow(-1n), /greater than 0n/);
    assert.throws(() => openEscrow(-500n), /greater than 0n/);
  });
});

describe('release and refund transitions', () => {
  it('handles partial release while keeping ledger funded', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const next: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 400n,
    });
    assert.deepEqual(next, {
      principalCents: 1000n,
      heldCents: 600n,
      releasedCents: 400n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['evt-1'],
    });
    assertLedgerInvariants(next);
  });

  it('handles partial refund followed by remaining release to close ledger', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const afterRefund: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'refund',
      amountCents: 300n,
    });
    assertLedgerInvariants(afterRefund);
    assert.equal(afterRefund.state, 'funded');

    const closed: EscrowLedger = applyEscrowEvent(afterRefund, {
      eventId: 'evt-2',
      action: 'release',
      amountCents: 700n,
    });
    assert.deepEqual(closed, {
      principalCents: 1000n,
      heldCents: 0n,
      releasedCents: 700n,
      refundedCents: 300n,
      state: 'closed',
      appliedEventIds: ['evt-1', 'evt-2'],
    });
    assertLedgerInvariants(closed);
  });

  it('closes ledger immediately on full refund', () => {
    const initial: EscrowLedger = openEscrow(500n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-refund-all',
      action: 'refund',
      amountCents: 500n,
    });
    assert.deepEqual(closed, {
      principalCents: 500n,
      heldCents: 0n,
      releasedCents: 0n,
      refundedCents: 500n,
      state: 'closed',
      appliedEventIds: ['evt-refund-all'],
    });
    assertLedgerInvariants(closed);
  });

  it('rejects out-of-range amounts for release and refund', () => {
    const ledger: EscrowLedger = openEscrow(500n);
    for (const action of ['release', 'refund'] as const) {
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `${action}-0`, action, amountCents: 0n }),
        /amountCents >= 1n/,
      );
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `${action}-neg`, action, amountCents: -1n }),
        /amountCents >= 1n/,
      );
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `${action}-over`, action, amountCents: 501n }),
        /exceeds held balance/,
      );
    }
  });

  it('rejects release and refund in frozen and closed states', () => {
    const frozen: EscrowLedger = applyEscrowEvent(openEscrow(500n), {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(openEscrow(500n), {
      eventId: 'evt-close',
      action: 'release',
      amountCents: 500n,
    });

    for (const action of ['release', 'refund'] as const) {
      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: `frozen-${action}`, action, amountCents: 100n }),
        /expected 'funded'/,
      );
      assert.throws(
        () => applyEscrowEvent(closed, { eventId: `closed-${action}`, action, amountCents: 100n }),
        /expected 'funded'/,
      );
    }
  });
});

describe('freeze and unfreeze transitions', () => {
  it('freezes a funded ledger and unfreezes it back to funded', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const frozen: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.deepEqual(frozen, {
      principalCents: 1000n,
      heldCents: 1000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'frozen',
      appliedEventIds: ['evt-f1'],
    });
    assertLedgerInvariants(frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.deepEqual(unfrozen, {
      principalCents: 1000n,
      heldCents: 1000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['evt-f1', 'evt-u1'],
    });
    assertLedgerInvariants(unfrozen);
  });

  it('rejects non-zero amounts on freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-f1',
      action: 'freeze',
      amountCents: 0n,
    });

    for (const amountCents of [1n, -1n]) {
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `f-${amountCents.toString()}`, action: 'freeze', amountCents }),
        /requires amountCents to be 0n/,
      );
      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: `u-${amountCents.toString()}`, action: 'unfreeze', amountCents }),
        /requires amountCents to be 0n/,
      );
    }
  });

  it('rejects invalid state transitions for freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-f1',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-close',
      action: 'release',
      amountCents: 1000n,
    });

    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'evt-f2', action: 'freeze', amountCents: 0n }),
      /expected 'funded'/,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'evt-f3', action: 'freeze', amountCents: 0n }),
      /expected 'funded'/,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'evt-u1', action: 'unfreeze', amountCents: 0n }),
      /expected 'frozen'/,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'evt-u2', action: 'unfreeze', amountCents: 0n }),
      /expected 'frozen'/,
    );
  });
});

describe('idempotency and immutability', () => {
  it('returns the exact ledger unchanged on duplicate eventId in funded, frozen, and closed states', () => {
    const initial: EscrowLedger = openEscrow(1000n);

    const funded: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 200n,
    });
    const replayFunded: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 200n,
    });
    assert.strictEqual(replayFunded, funded);

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-2',
      action: 'freeze',
      amountCents: 0n,
    });
    const replayFrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 200n,
    });
    assert.strictEqual(replayFrozen, frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-3',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'evt-4',
      action: 'refund',
      amountCents: 800n,
    });
    const replayClosed: EscrowLedger = applyEscrowEvent(closed, {
      eventId: 'evt-4',
      action: 'refund',
      amountCents: 800n,
    });
    assert.strictEqual(replayClosed, closed);
    assertLedgerInvariants(closed);
  });

  it('rejects empty eventId', () => {
    const ledger: EscrowLedger = openEscrow(500n);
    assert.throws(
      () => applyEscrowEvent(ledger, { eventId: '', action: 'release', amountCents: 100n }),
      /non-empty string/,
    );
  });

  it('does not mutate prior ledger instances or appliedEventIds arrays', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const first: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 250n,
    });
    const second: EscrowLedger = applyEscrowEvent(first, {
      eventId: 'evt-2',
      action: 'refund',
      amountCents: 250n,
    });

    assert.deepEqual(initial.appliedEventIds, []);
    assert.equal(initial.heldCents, 1000n);
    assert.deepEqual(first.appliedEventIds, ['evt-1']);
    assert.equal(first.heldCents, 750n);
    assert.deepEqual(second.appliedEventIds, ['evt-1', 'evt-2']);
    assert.equal(second.heldCents, 500n);
    assertLedgerInvariants(initial);
    assertLedgerInvariants(first);
    assertLedgerInvariants(second);
  });
});
