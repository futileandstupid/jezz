import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  applyEscrowEvent,
  openEscrow,
  type ActionKind,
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
  it('opens a funded escrow with positive principal including 1n and > MAX_SAFE_INTEGER', () => {
    const minLedger: EscrowLedger = openEscrow(1n);
    assert.deepEqual(minLedger, {
      principalCents: 1n,
      heldCents: 1n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assertConserved(minLedger);

    const largePrincipal: bigint = 900719925474099312345n;
    const largeLedger: EscrowLedger = openEscrow(largePrincipal);
    assert.equal(largeLedger.principalCents, largePrincipal);
    assert.equal(largeLedger.heldCents, largePrincipal);
    assert.equal(largeLedger.state, 'funded');
    assertConserved(largeLedger);
  });

  it('rejects zero or negative principal', () => {
    assert.throws(() => openEscrow(0n), /principalCents/);
    assert.throws(() => openEscrow(-500n), /principalCents/);
  });
});

describe('release and refund transitions', () => {
  it('handles partial release followed by final refund closing the ledger', () => {
    const initial: EscrowLedger = openEscrow(10_000n);
    const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });

    assert.deepEqual(afterRelease, {
      principalCents: 10_000n,
      heldCents: 6_000n,
      releasedCents: 4_000n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['evt-1'],
    });
    assertConserved(afterRelease);

    const afterRefund: EscrowLedger = applyEscrowEvent(afterRelease, {
      eventId: 'evt-2',
      action: 'refund',
      amountCents: 6_000n,
    });

    assert.deepEqual(afterRefund, {
      principalCents: 10_000n,
      heldCents: 0n,
      releasedCents: 4_000n,
      refundedCents: 6_000n,
      state: 'closed',
      appliedEventIds: ['evt-1', 'evt-2'],
    });
    assertConserved(afterRefund);
  });

  it('handles partial refund and full single release/refund closure', () => {
    const base: EscrowLedger = openEscrow(5_000n);
    const partialRefund: EscrowLedger = applyEscrowEvent(base, {
      eventId: 'r-1',
      action: 'refund',
      amountCents: 2_000n,
    });
    assert.equal(partialRefund.heldCents, 3_000n);
    assert.equal(partialRefund.refundedCents, 2_000n);
    assert.equal(partialRefund.state, 'funded');
    assertConserved(partialRefund);

    const fullRelease: EscrowLedger = applyEscrowEvent(openEscrow(2_500n), {
      eventId: 'rel-full',
      action: 'release',
      amountCents: 2_500n,
    });
    assert.equal(fullRelease.heldCents, 0n);
    assert.equal(fullRelease.releasedCents, 2_500n);
    assert.equal(fullRelease.state, 'closed');
    assertConserved(fullRelease);

    const fullRefund: EscrowLedger = applyEscrowEvent(openEscrow(2_500n), {
      eventId: 'ref-full',
      action: 'refund',
      amountCents: 2_500n,
    });
    assert.equal(fullRefund.heldCents, 0n);
    assert.equal(fullRefund.refundedCents, 2_500n);
    assert.equal(fullRefund.state, 'closed');
    assertConserved(fullRefund);
  });

  it('rejects out-of-range release and refund amounts', () => {
    const ledger: EscrowLedger = openEscrow(1_000n);
    for (const action of ['release', 'refund'] as const) {
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `${action}-0`, action, amountCents: 0n }),
        /Invalid/,
      );
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `${action}-neg`, action, amountCents: -10n }),
        /Invalid/,
      );
      assert.throws(
        () => applyEscrowEvent(ledger, { eventId: `${action}-over`, action, amountCents: 1_001n }),
        /Invalid/,
      );
    }
  });
});

describe('freeze and unfreeze lifecycle', () => {
  it('freezes, unfreezes, and then allows disbursement to closed', () => {
    const funded: EscrowLedger = openEscrow(5_000n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 5_000n);
    assert.deepEqual(frozen.appliedEventIds, ['evt-freeze']);
    assertConserved(frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfreeze',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.equal(unfrozen.heldCents, 5_000n);
    assert.deepEqual(unfrozen.appliedEventIds, ['evt-freeze', 'evt-unfreeze']);
    assertConserved(unfrozen);

    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'evt-close',
      action: 'release',
      amountCents: 5_000n,
    });
    assert.equal(closed.state, 'closed');
    assert.equal(closed.heldCents, 0n);
    assertConserved(closed);
  });

  it('rejects non-zero amounts on freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(5_000n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'f-1', action: 'freeze', amountCents: 1n }),
      /Freeze amount/,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'f-neg', action: 'freeze', amountCents: -1n }),
      /Freeze amount/,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f-ok',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'u-1', action: 'unfreeze', amountCents: 1n }),
      /Unfreeze amount/,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'u-neg', action: 'unfreeze', amountCents: -1n }),
      /Unfreeze amount/,
    );
  });

  it('rejects invalid state transitions for freeze, unfreeze, release, and refund', () => {
    const funded: EscrowLedger = openEscrow(5_000n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'u-funded', action: 'unfreeze', amountCents: 0n }),
      /Cannot unfreeze/,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f-ok',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'f-again', action: 'freeze', amountCents: 0n }),
      /Cannot freeze/,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'rel-frozen', action: 'release', amountCents: 100n }),
      /Cannot release/,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'ref-frozen', action: 'refund', amountCents: 100n }),
      /Cannot refund/,
    );

    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'close-ok',
      action: 'release',
      amountCents: 5_000n,
    });
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'f-closed', action: 'freeze', amountCents: 0n }),
      /Cannot freeze/,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'u-closed', action: 'unfreeze', amountCents: 0n }),
      /Cannot unfreeze/,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'rel-closed', action: 'release', amountCents: 1n }),
      /Cannot release/,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'ref-closed', action: 'refund', amountCents: 1n }),
      /Cannot refund/,
    );
  });
});

describe('idempotency, validation, and immutability', () => {
  it('treats duplicate eventId as idempotent across funded, frozen, and closed states', () => {
    const funded: EscrowLedger = applyEscrowEvent(openEscrow(10_000n), {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });
    const replayedFunded: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });
    assert.strictEqual(replayedFunded, funded);
    assert.deepEqual(replayedFunded.appliedEventIds, ['evt-1']);

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'evt-freeze',
      action: 'freeze',
      amountCents: 0n,
    });
    const replayedFrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });
    assert.strictEqual(replayedFrozen, frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'evt-unfreeze',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'evt-close',
      action: 'refund',
      amountCents: 6_000n,
    });
    const replayedClosed: EscrowLedger = applyEscrowEvent(closed, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 4_000n,
    });
    assert.strictEqual(replayedClosed, closed);
  });

  it('rejects empty/whitespace eventId and unknown or prototype-key actions', () => {
    const ledger: EscrowLedger = openEscrow(1_000n);
    assert.throws(
      () => applyEscrowEvent(ledger, { eventId: '', action: 'release', amountCents: 100n }),
      /eventId/,
    );
    assert.throws(
      () => applyEscrowEvent(ledger, { eventId: '   \t\n ', action: 'release', amountCents: 100n }),
      /eventId/,
    );

    const unknownEvent: EscrowEvent = {
      eventId: 'evt-bad-action',
      action: 'chargeback' as unknown as ActionKind,
      amountCents: 100n,
    };
    assert.throws(() => applyEscrowEvent(ledger, unknownEvent), /Unknown escrow action/);

    const protoEvent: EscrowEvent = {
      eventId: 'evt-proto',
      action: 'toString' as unknown as ActionKind,
      amountCents: 0n,
    };
    assert.throws(() => applyEscrowEvent(ledger, protoEvent), /Unknown escrow action/);
  });

  it('never mutates input ledger or appliedEventIds on success or failure', () => {
    const initial: EscrowLedger = openEscrow(5_000n);
    const initialIdsRef: readonly string[] = initial.appliedEventIds;

    const next: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'evt-1',
      action: 'release',
      amountCents: 1_000n,
    });

    assert.equal(initial.heldCents, 5_000n);
    assert.equal(initial.releasedCents, 0n);
    assert.deepEqual(initialIdsRef, []);
    assert.notStrictEqual(next.appliedEventIds, initialIdsRef);

    assert.throws(() =>
      applyEscrowEvent(next, {
        eventId: 'evt-fail',
        action: 'release',
        amountCents: 9_999n,
      }),
    );
    assert.equal(next.heldCents, 4_000n);
    assert.deepEqual(next.appliedEventIds, ['evt-1']);
  });
});
