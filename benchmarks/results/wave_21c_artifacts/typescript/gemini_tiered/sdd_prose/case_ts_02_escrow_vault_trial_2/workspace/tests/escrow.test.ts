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
}

describe('openEscrow', () => {
  it('initializes a funded ledger for positive bigint principal', () => {
    const ledger: EscrowLedger = openEscrow(10000n);
    assert.equal(ledger.principalCents, 10000n);
    assert.equal(ledger.heldCents, 10000n);
    assert.equal(ledger.releasedCents, 0n);
    assert.equal(ledger.refundedCents, 0n);
    assert.equal(ledger.state, 'funded');
    assert.deepEqual(ledger.appliedEventIds, []);
    assertConserved(ledger);
  });

  it('supports principals larger than Number.MAX_SAFE_INTEGER with exact bigint arithmetic', () => {
    const hugePrincipal: bigint = 9007199254740993123456n;
    const ledger: EscrowLedger = openEscrow(hugePrincipal);
    assert.equal(ledger.principalCents, hugePrincipal);
    assert.equal(ledger.heldCents, hugePrincipal);
    assertConserved(ledger);
  });

  it('rejects 0n and negative principals', () => {
    assert.throws(() => openEscrow(0n), RangeError);
    assert.throws(() => openEscrow(-500n), RangeError);
  });
});

describe('release and refund disbursements', () => {
  it('applies partial release and keeps escrow funded while conserving principal', () => {
    const initial: EscrowLedger = openEscrow(10000n);
    const updated: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4000n,
    });

    assert.equal(updated.heldCents, 6000n);
    assert.equal(updated.releasedCents, 4000n);
    assert.equal(updated.refundedCents, 0n);
    assert.equal(updated.state, 'funded');
    assert.deepEqual(updated.appliedEventIds, ['evt-1']);
    assertConserved(updated);
  });

  it('applies partial refund and closes escrow when heldCents reaches 0n', () => {
    const initial: EscrowLedger = openEscrow(10000n);
    const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4000n,
    });
    const closed: EscrowLedger = applyEscrowEvent(afterRelease, {
      eventId: 'evt-2',
      action: 'refund',
      amountCents: 6000n,
    });

    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 4000n);
    assert.equal(closed.refundedCents, 6000n);
    assert.equal(closed.state, 'closed');
    assert.deepEqual(closed.appliedEventIds, ['evt-1', 'evt-2']);
    assertConserved(closed);
  });

  it('closes escrow on a single full release', () => {
    const initial: EscrowLedger = openEscrow(2500n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-full',
      action: 'release',
      amountCents: 2500n,
    });

    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 2500n);
    assert.equal(closed.state, 'closed');
    assertConserved(closed);
  });

  it('rejects release and refund with out-of-range amounts', () => {
    const ledger: EscrowLedger = openEscrow(1000n);
    for (const action of ['release', 'refund'] as const) {
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `zero-${action}`, action, amountCents: 0n }),
        RangeError,
      );
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `neg-${action}`, action, amountCents: -10n }),
        RangeError,
      );
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `over-${action}`, action, amountCents: 1001n }),
        RangeError,
      );
    }
  });

  it('rejects release and refund while frozen or closed', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-close',
      action: 'release',
      amountCents: 1000n,
    });

    for (const target of [frozen, closed]) {
      assert.throws(
        () => applyEscrowEvent(target, { eventId: 'evt-rel', action: 'release', amountCents: 100n }),
        Error,
      );
      assert.throws(
        () => applyEscrowEvent(target, { eventId: 'evt-ref', action: 'refund', amountCents: 100n }),
        Error,
      );
    }
  });
});

describe('freeze and unfreeze transitions', () => {
  it('transitions funded -> frozen -> funded with 0n amount', () => {
    const funded: EscrowLedger = openEscrow(5000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 5000n);
    assertConserved(frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfreeze',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.equal(unfrozen.heldCents, 5000n);
    assert.deepEqual(unfrozen.appliedEventIds, ['evt-freeze', 'evt-unfreeze']);
    assertConserved(unfrozen);
  });

  it('rejects non-zero amounts for freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(5000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });

    for (const badAmount of [1n, -1n]) {
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `bad-f-${badAmount.toString()}`, action: 'freeze', amountCents: badAmount }),
        RangeError,
      );
      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: `bad-u-${badAmount.toString()}`, action: 'unfreeze', amountCents: badAmount }),
        RangeError,
      );
    }
  });

  it('rejects freeze in frozen/closed states and unfreeze in funded/closed states', () => {
    const funded: EscrowLedger = openEscrow(5000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-close',
      action: 'refund',
      amountCents: 5000n,
    });

    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'evt-f2', action: 'freeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'evt-f3', action: 'freeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'evt-u1', action: 'unfreeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'evt-u2', action: 'unfreeze', amountCents: 0n }),
      Error,
    );
  });
});

describe('idempotency, eventId validation, and immutability', () => {
  it('rejects empty or whitespace-only eventId', () => {
    const ledger: EscrowLedger = openEscrow(1000n);
    for (const badId of ['', '   ', '\t\n']) {
      const event: EscrowEvent = { eventId: badId, action: 'release', amountCents: 100n };
      assert.throws(() => applyEscrowEvent(ledger, event), Error);
    }
  });

  it('returns exact same ledger unchanged for duplicate eventId in funded, frozen, and closed states', () => {
    const initial: EscrowLedger = openEscrow(1000n);
    const evt1: EscrowEvent = { eventId: 'evt-1', action: 'release', amountCents: 400n };
    const funded: EscrowLedger = applyEscrowEvent(initial, evt1);

    const replayInFunded: EscrowLedger = applyEscrowEvent(funded, evt1);
    assert.strictEqual(replayInFunded, funded);

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    const replayInFrozen: EscrowLedger = applyEscrowEvent(frozen, evt1);
    assert.strictEqual(replayInFrozen, frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfreeze',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'evt-close',
      action: 'refund',
      amountCents: 600n,
    });
    const replayInClosed: EscrowLedger = applyEscrowEvent(closed, evt1);
    assert.strictEqual(replayInClosed, closed);
  });

  it('never mutates input ledger objects or appliedEventIds arrays', () => {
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
    assert.notStrictEqual(next, initial);
    assert.notStrictEqual(next.appliedEventIds, initial.appliedEventIds);
  });
});
