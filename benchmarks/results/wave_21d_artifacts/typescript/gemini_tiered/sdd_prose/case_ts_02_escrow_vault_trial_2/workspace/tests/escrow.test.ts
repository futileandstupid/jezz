import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertInvariants(ledger: EscrowLedger): void {
  assert.ok(ledger.principalCents > 0n);
  assert.ok(ledger.heldCents >= 0n);
  assert.ok(ledger.releasedCents >= 0n);
  assert.ok(ledger.refundedCents >= 0n);
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
  assert.equal(ledger.state === 'closed', ledger.heldCents === 0n);
}

describe('openEscrow', () => {
  it('opens a funded ledger for positive bigint principals including values above MAX_SAFE_INTEGER', () => {
    for (const principal of [1n, 10000n, 900719925474099312345n]) {
      const ledger = openEscrow(principal);
      assert.deepEqual(ledger, {
        principalCents: principal,
        heldCents: principal,
        releasedCents: 0n,
        refundedCents: 0n,
        state: 'funded',
        appliedEventIds: [],
      });
      assertInvariants(ledger);
    }
  });

  it('throws a descriptive Error for non-positive principals', () => {
    for (const invalid of [0n, -1n, -500n]) {
      assert.throws(
        () => openEscrow(invalid),
        (err: unknown) =>
          err instanceof Error && err.message.includes('principalCents'),
      );
    }
  });
});

describe('release and refund transitions', () => {
  it('supports partial release while remaining funded', () => {
    const l0 = openEscrow(10000n);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'rel-1',
      action: 'release',
      amountCents: 4000n,
    });
    assert.deepEqual(l1, {
      principalCents: 10000n,
      heldCents: 6000n,
      releasedCents: 4000n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['rel-1'],
    });
    assertInvariants(l1);
  });

  it('closes escrow on full release', () => {
    const l0 = openEscrow(5000n);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'rel-full',
      action: 'release',
      amountCents: 5000n,
    });
    assert.equal(l1.heldCents, 0n);
    assert.equal(l1.releasedCents, 5000n);
    assert.equal(l1.state, 'closed');
    assertInvariants(l1);
  });

  it('supports partial refund and combined partial release plus remaining refund closing escrow', () => {
    const l0 = openEscrow(10000n);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'rel-1',
      action: 'release',
      amountCents: 4000n,
    });
    const l2 = applyEscrowEvent(l1, {
      eventId: 'ref-1',
      action: 'refund',
      amountCents: 1000n,
    });
    assert.equal(l2.state, 'funded');
    assert.equal(l2.heldCents, 5000n);
    assert.equal(l2.refundedCents, 1000n);
    assertInvariants(l2);

    const l3 = applyEscrowEvent(l2, {
      eventId: 'ref-2',
      action: 'refund',
      amountCents: 5000n,
    });
    assert.deepEqual(l3, {
      principalCents: 10000n,
      heldCents: 0n,
      releasedCents: 4000n,
      refundedCents: 6000n,
      state: 'closed',
      appliedEventIds: ['rel-1', 'ref-1', 'ref-2'],
    });
    assertInvariants(l3);
  });

  it('rejects out-of-range release and refund amounts', () => {
    const l0 = openEscrow(5000n);
    for (const action of ['release', 'refund'] as const) {
      for (const amountCents of [0n, -10n, 5001n]) {
        assert.throws(
          () =>
            applyEscrowEvent(l0, {
              eventId: `bad-${action}-${amountCents}`,
              action,
              amountCents,
            }),
          (err: unknown) =>
            err instanceof Error && err.message.includes(action),
        );
      }
    }
  });
});

describe('freeze and unfreeze transitions', () => {
  it('freezes a funded ledger, blocks disbursements, and resumes after unfreeze', () => {
    const l0 = openEscrow(5000n);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(l1.state, 'frozen');
    assert.equal(l1.heldCents, 5000n);
    assert.deepEqual(l1.appliedEventIds, ['frz-1']);
    assertInvariants(l1);

    assert.throws(
      () =>
        applyEscrowEvent(l1, {
          eventId: 'rel-while-frozen',
          action: 'release',
          amountCents: 100n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(l1, {
          eventId: 'ref-while-frozen',
          action: 'refund',
          amountCents: 100n,
        }),
      Error,
    );

    const l2 = applyEscrowEvent(l1, {
      eventId: 'unfrz-1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(l2.state, 'funded');
    assert.deepEqual(l2.appliedEventIds, ['frz-1', 'unfrz-1']);
    assertInvariants(l2);

    const l3 = applyEscrowEvent(l2, {
      eventId: 'rel-after-unfreeze',
      action: 'release',
      amountCents: 5000n,
    });
    assert.equal(l3.state, 'closed');
    assertInvariants(l3);
  });

  it('rejects freeze and unfreeze with non-zero amountCents', () => {
    const funded = openEscrow(1000n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });

    for (const amountCents of [1n, -1n]) {
      assert.throws(
        () =>
          applyEscrowEvent(funded, {
            eventId: `bad-frz-${amountCents}`,
            action: 'freeze',
            amountCents,
          }),
        Error,
      );
      assert.throws(
        () =>
          applyEscrowEvent(frozen, {
            eventId: `bad-unfrz-${amountCents}`,
            action: 'unfreeze',
            amountCents,
          }),
        Error,
      );
    }
  });

  it('rejects invalid state transitions', () => {
    const funded = openEscrow(1000n);
    const frozen = applyEscrowEvent(funded, {
      eventId: 'frz-1',
      action: 'freeze',
      amountCents: 0n,
    });
    const closed = applyEscrowEvent(funded, {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 1000n,
    });

    assert.throws(
      () =>
        applyEscrowEvent(frozen, {
          eventId: 'frz-again',
          action: 'freeze',
          amountCents: 0n,
        }),
      Error,
    );
    assert.throws(
      () =>
        applyEscrowEvent(funded, {
          eventId: 'unfrz-funded',
          action: 'unfreeze',
          amountCents: 0n,
        }),
      Error,
    );

    for (const action of ['release', 'refund', 'freeze', 'unfreeze'] as const) {
      const amountCents = action === 'release' || action === 'refund' ? 1n : 0n;
      assert.throws(
        () =>
          applyEscrowEvent(closed, {
            eventId: `closed-${action}`,
            action,
            amountCents,
          }),
        Error,
      );
    }
  });
});

describe('idempotency, immutability, and conservation', () => {
  it('returns ledger unchanged for duplicate eventId in funded, frozen, and closed states', () => {
    const l0 = openEscrow(1000n);
    const fundedEvt: EscrowEvent = {
      eventId: 'evt-rel',
      action: 'release',
      amountCents: 200n,
    };
    const funded = applyEscrowEvent(l0, fundedEvt);
    assert.strictEqual(applyEscrowEvent(funded, fundedEvt), funded);

    const frzEvt: EscrowEvent = {
      eventId: 'evt-frz',
      action: 'freeze',
      amountCents: 0n,
    };
    const frozen = applyEscrowEvent(funded, frzEvt);
    assert.strictEqual(applyEscrowEvent(frozen, frzEvt), frozen);
    assert.strictEqual(applyEscrowEvent(frozen, fundedEvt), frozen);

    const unfrz = applyEscrowEvent(frozen, {
      eventId: 'evt-unfrz',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closeEvt: EscrowEvent = {
      eventId: 'evt-close',
      action: 'refund',
      amountCents: 800n,
    };
    const closed = applyEscrowEvent(unfrz, closeEvt);
    assert.strictEqual(applyEscrowEvent(closed, closeEvt), closed);
    assert.strictEqual(applyEscrowEvent(closed, frzEvt), closed);
    assert.deepEqual(closed.appliedEventIds, [
      'evt-rel',
      'evt-frz',
      'evt-unfrz',
      'evt-close',
    ]);
  });

  it('preserves immutability of prior snapshots and conserves large bigint principal', () => {
    const principal = 9007199254740993000n;
    const l0 = openEscrow(principal);
    const l1 = applyEscrowEvent(l0, {
      eventId: 'e1',
      action: 'release',
      amountCents: 1000000000000000000n,
    });
    const l2 = applyEscrowEvent(l1, {
      eventId: 'e2',
      action: 'freeze',
      amountCents: 0n,
    });
    const l3 = applyEscrowEvent(l2, {
      eventId: 'e3',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const l4 = applyEscrowEvent(l3, {
      eventId: 'e4',
      action: 'refund',
      amountCents: 8007199254740993000n,
    });

    assert.equal(l0.heldCents, principal);
    assert.equal(l0.releasedCents, 0n);
    assert.deepEqual(l0.appliedEventIds, []);

    assert.equal(l1.state, 'funded');
    assert.deepEqual(l1.appliedEventIds, ['e1']);

    assert.equal(l2.state, 'frozen');
    assert.deepEqual(l2.appliedEventIds, ['e1', 'e2']);

    assert.equal(l3.state, 'funded');
    assert.deepEqual(l3.appliedEventIds, ['e1', 'e2', 'e3']);

    assert.equal(l4.state, 'closed');
    assert.equal(l4.heldCents, 0n);
    assert.deepEqual(l4.appliedEventIds, ['e1', 'e2', 'e3', 'e4']);

    for (const snapshot of [l0, l1, l2, l3, l4]) {
      assertInvariants(snapshot);
    }
  });
});
