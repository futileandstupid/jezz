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
  it('initializes a funded ledger for a positive principal', () => {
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

  it('supports large bigint principals exceeding Number.MAX_SAFE_INTEGER', () => {
    const largePrincipal: bigint = 900719925474099300n;
    const ledger: EscrowLedger = openEscrow(largePrincipal);
    assert.equal(ledger.principalCents, largePrincipal);
    assert.equal(ledger.heldCents, largePrincipal);
    assert.equal(ledger.state, 'funded');
    assertConserved(ledger);
  });

  it('rejects zero and negative principals', () => {
    assert.throws(() => openEscrow(0n), RangeError);
    assert.throws(() => openEscrow(-1n), RangeError);
    assert.throws(() => openEscrow(-500n), RangeError);
  });
});

describe('release and refund disbursements', () => {
  it('handles partial release and preserves funded state and conservation', () => {
    const initial: EscrowLedger = openEscrow(10000n);
    const next: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'rel-1',
      action: 'release',
      amountCents: 4000n,
    });

    assert.deepEqual(next, {
      principalCents: 10000n,
      heldCents: 6000n,
      releasedCents: 4000n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['rel-1'],
    });
    assertConserved(next);
    assert.equal(initial.heldCents, 10000n);
    assert.deepEqual(initial.appliedEventIds, []);
  });

  it('handles partial refund followed by remaining release to close escrow', () => {
    const s0: EscrowLedger = openEscrow(10000n);
    const s1: EscrowLedger = applyEscrowEvent(s0, {
      eventId: 'rel-1',
      action: 'release',
      amountCents: 4000n,
    });
    const s2: EscrowLedger = applyEscrowEvent(s1, {
      eventId: 'ref-1',
      action: 'refund',
      amountCents: 2500n,
    });

    assert.equal(s2.heldCents, 3500n);
    assert.equal(s2.refundedCents, 2500n);
    assert.equal(s2.state, 'funded');
    assertConserved(s2);

    const s3: EscrowLedger = applyEscrowEvent(s2, {
      eventId: 'rel-2',
      action: 'release',
      amountCents: 3500n,
    });

    assert.deepEqual(s3, {
      principalCents: 10000n,
      heldCents: 0n,
      releasedCents: 7500n,
      refundedCents: 2500n,
      state: 'closed',
      appliedEventIds: ['rel-1', 'ref-1', 'rel-2'],
    });
    assertConserved(s3);
  });

  it('closes immediately on full single-step refund or release', () => {
    const refundAll: EscrowLedger = applyEscrowEvent(openEscrow(5000n), {
      eventId: 'ref-all',
      action: 'refund',
      amountCents: 5000n,
    });
    assert.equal(refundAll.heldCents, 0n);
    assert.equal(refundAll.refundedCents, 5000n);
    assert.equal(refundAll.releasedCents, 0n);
    assert.equal(refundAll.state, 'closed');
    assertConserved(refundAll);

    const releaseAll: EscrowLedger = applyEscrowEvent(openEscrow(5000n), {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 5000n,
    });
    assert.equal(releaseAll.heldCents, 0n);
    assert.equal(releaseAll.releasedCents, 5000n);
    assert.equal(releaseAll.refundedCents, 0n);
    assert.equal(releaseAll.state, 'closed');
    assertConserved(releaseAll);
  });

  it('preserves exact bigint cent conservation above 2^53', () => {
    const p: bigint = 900719925474099301n;
    const s0: EscrowLedger = openEscrow(p);
    const s1: EscrowLedger = applyEscrowEvent(s0, {
      eventId: 'big-rel',
      action: 'release',
      amountCents: 900719925474099200n,
    });
    assert.equal(s1.heldCents, 101n);
    assert.equal(s1.state, 'funded');
    assertConserved(s1);

    const s2: EscrowLedger = applyEscrowEvent(s1, {
      eventId: 'big-ref',
      action: 'refund',
      amountCents: 101n,
    });
    assert.equal(s2.heldCents, 0n);
    assert.equal(s2.state, 'closed');
    assertConserved(s2);
  });

  it('rejects out-of-range disbursement amounts', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    for (const action of ['release', 'refund'] as const) {
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `${action}-0`, action, amountCents: 0n }),
        RangeError,
      );
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `${action}-neg`, action, amountCents: -10n }),
        RangeError,
      );
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `${action}-over`, action, amountCents: 1001n }),
        RangeError,
      );
    }
  });

  it('rejects release and refund when escrow is frozen or closed', () => {
    const frozen: EscrowLedger = applyEscrowEvent(openEscrow(1000n), {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(openEscrow(1000n), {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 1000n,
    });

    for (const ledger of [frozen, closed]) {
      for (const action of ['release', 'refund'] as const) {
        assert.throws(
          () => applyEscrowEvent(ledger, { eventId: `bad-${action}`, action, amountCents: 100n }),
          Error,
        );
      }
    }
  });
});

describe('freeze and unfreeze transitions', () => {
  it('freezes a funded escrow and unfreezes back to funded allowing disbursements', () => {
    const s0: EscrowLedger = openEscrow(10000n);
    const s1: EscrowLedger = applyEscrowEvent(s0, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(s1.state, 'frozen');
    assert.equal(s1.heldCents, 10000n);
    assert.deepEqual(s1.appliedEventIds, ['frz-1']);

    const s2: EscrowLedger = applyEscrowEvent(s1, {
      eventId: 'unfrz-1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(s2.state, 'funded');
    assert.equal(s2.heldCents, 10000n);
    assert.deepEqual(s2.appliedEventIds, ['frz-1', 'unfrz-1']);

    const s3: EscrowLedger = applyEscrowEvent(s2, {
      eventId: 'rel-after-unfreeze',
      action: 'release',
      amountCents: 2500n,
    });
    assert.equal(s3.heldCents, 7500n);
    assert.equal(s3.releasedCents, 2500n);
    assertConserved(s3);
  });

  it('rejects non-zero amountCents for freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });

    for (const amountCents of [1n, -1n]) {
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `frz-${amountCents}`, action: 'freeze', amountCents }),
        RangeError,
      );
      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: `unfrz-${amountCents}`, action: 'unfreeze', amountCents }),
        RangeError,
      );
    }
  });

  it('rejects illegal state transitions for freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(1000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 1000n,
    });

    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'frz-again', action: 'freeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'unfrz-funded', action: 'unfreeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'frz-closed', action: 'freeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'unfrz-closed', action: 'unfreeze', amountCents: 0n }),
      Error,
    );
  });
});

describe('idempotency and immutability', () => {
  it('returns the exact ledger reference unchanged on duplicate eventId across all states', () => {
    const funded: EscrowLedger = applyEscrowEvent(openEscrow(5000n), {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 1000n,
    });
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-2',
      action: 'freeze',
      amountCents: 0n,
    });
    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-3',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'evt-4',
      action: 'refund',
      amountCents: 4000n,
    });

    const replayFunded: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-1',
      action: 'refund',
      amountCents: 99999n,
    });
    assert.strictEqual(replayFunded, funded);

    const replayFrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 500n,
    });
    assert.strictEqual(replayFrozen, frozen);

    const replayClosed: EscrowLedger = applyEscrowEvent(closed, {
      eventId: 'evt-2',
      action: 'freeze',
      amountCents: 123n,
    });
    assert.strictEqual(replayClosed, closed);
  });

  it('does not mutate input ledger or appliedEventIds on valid or failing calls', () => {
    const initial: EscrowLedger = openEscrow(2000n);
    const initialIdsSnapshot: readonly string[] = [...initial.appliedEventIds];

    const afterValid: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'rel-1',
      action: 'release',
      amountCents: 500n,
    });

    assert.equal(initial.heldCents, 2000n);
    assert.equal(initial.releasedCents, 0n);
    assert.deepEqual(initial.appliedEventIds, initialIdsSnapshot);
    assert.notStrictEqual(afterValid.appliedEventIds, initial.appliedEventIds);

    const badEvent: EscrowEvent = {
      eventId: 'bad-over',
      action: 'release',
      amountCents: 5000n,
    };
    assert.throws(() => applyEscrowEvent(afterValid, badEvent), RangeError);
    assert.equal(afterValid.heldCents, 1500n);
    assert.deepEqual(afterValid.appliedEventIds, ['rel-1']);
  });
});
