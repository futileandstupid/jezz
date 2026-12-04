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

describe('Escrow Ledger', () => {
  describe('openEscrow', () => {
    it('initializes a funded ledger for a positive principal', () => {
      const ledger = openEscrow(10_000n);
      assert.equal(ledger.principalCents, 10_000n);
      assert.equal(ledger.heldCents, 10_000n);
      assert.equal(ledger.releasedCents, 0n);
      assert.equal(ledger.refundedCents, 0n);
      assert.equal(ledger.state, 'funded');
      assert.deepEqual(ledger.appliedEventIds, []);
      assertConserved(ledger);
    });

    it('throws an Error for zero or negative principal', () => {
      assert.throws(() => openEscrow(0n), Error);
      assert.throws(() => openEscrow(-500n), Error);
    });
  });

  describe('release and refund disbursements', () => {
    it('supports partial release followed by remaining refund and closes at 0n held', () => {
      const initial = openEscrow(10_000n);

      const afterRelease = applyEscrowEvent(initial, {
        eventId: 'e1',
        action: 'release',
        amountCents: 6_000n,
      });
      assert.equal(afterRelease.heldCents, 4_000n);
      assert.equal(afterRelease.releasedCents, 6_000n);
      assert.equal(afterRelease.refundedCents, 0n);
      assert.equal(afterRelease.state, 'funded');
      assert.deepEqual(afterRelease.appliedEventIds, ['e1']);
      assertConserved(afterRelease);

      const afterRefund = applyEscrowEvent(afterRelease, {
        eventId: 'e2',
        action: 'refund',
        amountCents: 4_000n,
      });
      assert.equal(afterRefund.heldCents, 0n);
      assert.equal(afterRefund.releasedCents, 6_000n);
      assert.equal(afterRefund.refundedCents, 4_000n);
      assert.equal(afterRefund.state, 'closed');
      assert.deepEqual(afterRefund.appliedEventIds, ['e1', 'e2']);
      assertConserved(afterRefund);
    });

    it('closes immediately on full single release or full single refund', () => {
      const released = applyEscrowEvent(openEscrow(2_500n), {
        eventId: 'full-rel',
        action: 'release',
        amountCents: 2_500n,
      });
      assert.equal(released.state, 'closed');
      assert.equal(released.heldCents, 0n);
      assert.equal(released.releasedCents, 2_500n);
      assertConserved(released);

      const refunded = applyEscrowEvent(openEscrow(2_500n), {
        eventId: 'full-ref',
        action: 'refund',
        amountCents: 2_500n,
      });
      assert.equal(refunded.state, 'closed');
      assert.equal(refunded.heldCents, 0n);
      assert.equal(refunded.refundedCents, 2_500n);
      assertConserved(refunded);
    });

    it('rejects out-of-bounds release and refund amounts', () => {
      const ledger = openEscrow(5_000n);
      for (const action of ['release', 'refund'] as const) {
        assert.throws(
          () => applyEscrowEvent(ledger, { eventId: `${action}-0`, action, amountCents: 0n }),
          Error,
        );
        assert.throws(
          () => applyEscrowEvent(ledger, { eventId: `${action}-neg`, action, amountCents: -1n }),
          Error,
        );
        assert.throws(
          () => applyEscrowEvent(ledger, { eventId: `${action}-over`, action, amountCents: 5_001n }),
          Error,
        );
      }
    });
  });

  describe('freeze and unfreeze controls', () => {
    it('freezes a funded ledger, blocks disbursements, and unfreezes back to funded', () => {
      const funded = openEscrow(5_000n);

      const frozen = applyEscrowEvent(funded, {
        eventId: 'f1',
        action: 'freeze',
        amountCents: 0n,
      });
      assert.equal(frozen.state, 'frozen');
      assert.equal(frozen.heldCents, 5_000n);
      assert.equal(frozen.releasedCents, 0n);
      assert.equal(frozen.refundedCents, 0n);
      assert.deepEqual(frozen.appliedEventIds, ['f1']);
      assertConserved(frozen);

      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: 'r1', action: 'release', amountCents: 1_000n }),
        Error,
      );
      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: 'rf1', action: 'refund', amountCents: 1_000n }),
        Error,
      );
      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: 'f2', action: 'freeze', amountCents: 0n }),
        Error,
      );

      const unfrozen = applyEscrowEvent(frozen, {
        eventId: 'u1',
        action: 'unfreeze',
        amountCents: 0n,
      });
      assert.equal(unfrozen.state, 'funded');
      assert.equal(unfrozen.heldCents, 5_000n);
      assert.deepEqual(unfrozen.appliedEventIds, ['f1', 'u1']);
      assertConserved(unfrozen);
    });

    it('rejects non-zero amounts on freeze and unfreeze', () => {
      const funded = openEscrow(5_000n);
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: 'f-bad', action: 'freeze', amountCents: 1n }),
        Error,
      );

      const frozen = applyEscrowEvent(funded, {
        eventId: 'f1',
        action: 'freeze',
        amountCents: 0n,
      });
      assert.throws(
        () => applyEscrowEvent(frozen, { eventId: 'u-bad', action: 'unfreeze', amountCents: 1n }),
        Error,
      );
    });

    it('rejects unfreeze when funded and all new actions when closed', () => {
      const funded = openEscrow(1_000n);
      assert.throws(
        () => applyEscrowEvent(funded, { eventId: 'u-funded', action: 'unfreeze', amountCents: 0n }),
        Error,
      );

      const closed = applyEscrowEvent(funded, {
        eventId: 'close-1',
        action: 'release',
        amountCents: 1_000n,
      });
      assert.equal(closed.state, 'closed');

      assert.throws(
        () => applyEscrowEvent(closed, { eventId: 'c-rel', action: 'release', amountCents: 1n }),
        Error,
      );
      assert.throws(
        () => applyEscrowEvent(closed, { eventId: 'c-ref', action: 'refund', amountCents: 1n }),
        Error,
      );
      assert.throws(
        () => applyEscrowEvent(closed, { eventId: 'c-frz', action: 'freeze', amountCents: 0n }),
        Error,
      );
      assert.throws(
        () => applyEscrowEvent(closed, { eventId: 'c-ufrz', action: 'unfreeze', amountCents: 0n }),
        Error,
      );
    });
  });

  describe('idempotency and immutability', () => {
    it('returns the exact ledger unchanged for duplicate eventId in funded, frozen, and closed states', () => {
      const funded = openEscrow(10_000n);
      const afterRelease = applyEscrowEvent(funded, {
        eventId: 'e1',
        action: 'release',
        amountCents: 3_000n,
      });

      const replayInFunded = applyEscrowEvent(afterRelease, {
        eventId: 'e1',
        action: 'release',
        amountCents: 999_999n,
      });
      assert.strictEqual(replayInFunded, afterRelease);

      const frozen = applyEscrowEvent(afterRelease, {
        eventId: 'f1',
        action: 'freeze',
        amountCents: 0n,
      });
      const replayInFrozen = applyEscrowEvent(frozen, {
        eventId: 'e1',
        action: 'refund',
        amountCents: 999_999n,
      });
      assert.strictEqual(replayInFrozen, frozen);

      const unfrozen = applyEscrowEvent(frozen, {
        eventId: 'u1',
        action: 'unfreeze',
        amountCents: 0n,
      });
      const closed = applyEscrowEvent(unfrozen, {
        eventId: 'e2',
        action: 'refund',
        amountCents: 7_000n,
      });
      assert.equal(closed.state, 'closed');

      const replayInClosed = applyEscrowEvent(closed, {
        eventId: 'e1',
        action: 'release',
        amountCents: 999_999n,
      });
      assert.strictEqual(replayInClosed, closed);
    });

    it('does not mutate prior ledger instances or appliedEventIds arrays', () => {
      const initial = openEscrow(5_000n);
      const next = applyEscrowEvent(initial, {
        eventId: 'e1',
        action: 'release',
        amountCents: 2_000n,
      });

      assert.equal(initial.heldCents, 5_000n);
      assert.equal(initial.releasedCents, 0n);
      assert.equal(initial.state, 'funded');
      assert.deepEqual(initial.appliedEventIds, []);
      assert.notStrictEqual(next.appliedEventIds, initial.appliedEventIds);
    });
  });
});
