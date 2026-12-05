import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  openEscrow,
  applyEscrowEvent,
  type EscrowLedger,
} from '../src/escrow.ts';

function assertConserved(ledger: EscrowLedger): void {
  assert.equal(
    ledger.heldCents + ledger.releasedCents + ledger.refundedCents,
    ledger.principalCents,
  );
}

describe('openEscrow', () => {
  it('initializes a funded ledger for valid positive principals', () => {
    const ledger100: EscrowLedger = openEscrow(10000n);
    assert.deepEqual(ledger100, {
      principalCents: 10000n,
      heldCents: 10000n,
      releasedCents: 0n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: [],
    });
    assertConserved(ledger100);

    const ledger1: EscrowLedger = openEscrow(1n);
    assert.equal(ledger1.principalCents, 1n);
    assert.equal(ledger1.heldCents, 1n);
    assert.equal(ledger1.state, 'funded');
    assertConserved(ledger1);
  });

  it('rejects zero and negative principals', () => {
    assert.throws(() => openEscrow(0n), Error);
    assert.throws(() => openEscrow(-500n), Error);
  });
});

describe('release and refund transitions', () => {
  it('handles partial release followed by partial refund to close escrow', () => {
    const initial: EscrowLedger = openEscrow(1000n);

    const afterRelease: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'e1',
      action: 'release',
      amountCents: 600n,
    });
    assert.deepEqual(afterRelease, {
      principalCents: 1000n,
      heldCents: 400n,
      releasedCents: 600n,
      refundedCents: 0n,
      state: 'funded',
      appliedEventIds: ['e1'],
    });
    assertConserved(afterRelease);

    const afterRefund: EscrowLedger = applyEscrowEvent(afterRelease, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 400n,
    });
    assert.deepEqual(afterRefund, {
      principalCents: 1000n,
      heldCents: 0n,
      releasedCents: 600n,
      refundedCents: 400n,
      state: 'closed',
      appliedEventIds: ['e1', 'e2'],
    });
    assertConserved(afterRefund);
  });

  it('closes escrow on full release in a single step', () => {
    const initial: EscrowLedger = openEscrow(500n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'rel-all',
      action: 'release',
      amountCents: 500n,
    });
    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 500n);
    assert.equal(closed.refundedCents, 0n);
    assert.equal(closed.state, 'closed');
    assertConserved(closed);
  });

  it('closes escrow on full refund in a single step', () => {
    const initial: EscrowLedger = openEscrow(500n);
    const closed: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'ref-all',
      action: 'refund',
      amountCents: 500n,
    });
    assert.equal(closed.heldCents, 0n);
    assert.equal(closed.releasedCents, 0n);
    assert.equal(closed.refundedCents, 500n);
    assert.equal(closed.state, 'closed');
    assertConserved(closed);
  });
});

describe('freeze and unfreeze transitions', () => {
  it('transitions funded -> frozen -> funded with 0n amount', () => {
    const initial: EscrowLedger = openEscrow(500n);
    const frozen: EscrowLedger = applyEscrowEvent(initial, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.equal(frozen.state, 'frozen');
    assert.equal(frozen.heldCents, 500n);
    assert.deepEqual(frozen.appliedEventIds, ['f1']);
    assertConserved(frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    assert.equal(unfrozen.state, 'funded');
    assert.equal(unfrozen.heldCents, 500n);
    assert.deepEqual(unfrozen.appliedEventIds, ['f1', 'u1']);
    assertConserved(unfrozen);
  });

  it('rejects non-zero amount on freeze and unfreeze', () => {
    const funded: EscrowLedger = openEscrow(500n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'f-bad', action: 'freeze', amountCents: 1n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'f-neg', action: 'freeze', amountCents: -1n }),
      Error,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'u-bad', action: 'unfreeze', amountCents: 1n }),
      Error,
    );
  });

  it('rejects freeze/unfreeze from invalid states', () => {
    const funded: EscrowLedger = openEscrow(500n);
    assert.throws(
      () => applyEscrowEvent(funded, { eventId: 'u-bad', action: 'unfreeze', amountCents: 0n }),
      Error,
    );

    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'f2', action: 'freeze', amountCents: 0n }),
      Error,
    );

    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'c1',
      action: 'release',
      amountCents: 500n,
    });
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'f3', action: 'freeze', amountCents: 0n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'u2', action: 'unfreeze', amountCents: 0n }),
      Error,
    );
  });
});

describe('invalid disbursement rejections', () => {
  it('rejects release and refund when frozen or closed', () => {
    const funded: EscrowLedger = openEscrow(500n);
    const frozen: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'r1', action: 'release', amountCents: 100n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(frozen, { eventId: 'rf1', action: 'refund', amountCents: 100n }),
      Error,
    );

    const closed: EscrowLedger = applyEscrowEvent(funded, {
      eventId: 'c1',
      action: 'release',
      amountCents: 500n,
    });
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'r2', action: 'release', amountCents: 1n }),
      Error,
    );
    assert.throws(
      () => applyEscrowEvent(closed, { eventId: 'rf2', action: 'refund', amountCents: 1n }),
      Error,
    );
  });

  it('rejects out-of-bounds amounts in funded state', () => {
    const funded: EscrowLedger = openEscrow(500n);
    for (const amount of [0n, -10n, 501n]) {
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `rel-${amount.toString()}`, action: 'release', amountCents: amount }),
        Error,
      );
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: `ref-${amount.toString()}`, action: 'refund', amountCents: amount }),
        Error,
      );
    }
  });
});

describe('idempotency and immutability', () => {
  it('returns ledger unchanged for duplicate eventId in any state', () => {
    const funded0: EscrowLedger = openEscrow(1000n);
    const funded1: EscrowLedger = applyEscrowEvent(funded0, {
      eventId: 'e1',
      action: 'release',
      amountCents: 400n,
    });

    const replayFunded: EscrowLedger = applyEscrowEvent(funded1, {
      eventId: 'e1',
      action: 'refund',
      amountCents: 999999n,
    });
    assert.equal(replayFunded, funded1);

    const frozen: EscrowLedger = applyEscrowEvent(funded1, {
      eventId: 'f1',
      action: 'freeze',
      amountCents: 0n,
    });
    const replayFrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'e1',
      action: 'release',
      amountCents: 999999n,
    });
    assert.equal(replayFrozen, frozen);

    const unfrozen: EscrowLedger = applyEscrowEvent(frozen, {
      eventId: 'u1',
      action: 'unfreeze',
      amountCents: 0n,
    });
    const closed: EscrowLedger = applyEscrowEvent(unfrozen, {
      eventId: 'e2',
      action: 'refund',
      amountCents: 600n,
    });
    const replayClosed: EscrowLedger = applyEscrowEvent(closed, {
      eventId: 'f1',
      action: 'release',
      amountCents: 100n,
    });
    assert.equal(replayClosed, closed);
  });

  it('does not mutate prior EscrowLedger snapshots or appliedEventIds', () => {
    const s0: EscrowLedger = openEscrow(1000n);
    const s1: EscrowLedger = applyEscrowEvent(s0, {
      eventId: 'e1',
      action: 'release',
      amountCents: 250n,
    });
    const s2: EscrowLedger = applyEscrowEvent(s1, {
      eventId: 'e2',
      action: 'freeze',
      amountCents: 0n,
    });

    assert.deepEqual(s0.appliedEventIds, []);
    assert.equal(s0.heldCents, 1000n);
    assert.equal(s0.state, 'funded');

    assert.deepEqual(s1.appliedEventIds, ['e1']);
    assert.equal(s1.heldCents, 750n);
    assert.equal(s1.releasedCents, 250n);
    assert.equal(s1.state, 'funded');

    assert.deepEqual(s2.appliedEventIds, ['e1', 'e2']);
    assert.equal(s2.state, 'frozen');
  });
});
