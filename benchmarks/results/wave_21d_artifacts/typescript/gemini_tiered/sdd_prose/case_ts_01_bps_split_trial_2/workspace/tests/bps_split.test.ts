import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  return values.reduce((acc: bigint, value: bigint): bigint => acc + value, 0n);
}

describe('allocateBpsSplit', (): void => {
  describe('fee tier calculations', (): void => {
    it('computes exact fee and net cents across all five tiers', (): void => {
      const grossCents: bigint = 100_000n;
      const expectedByTier: readonly (readonly [FeeTier, bigint, bigint])[] = [
        ['retail', 350n, 99_650n],
        ['plus', 200n, 99_800n],
        ['prime', 100n, 99_900n],
        ['sovereign', 30n, 99_970n],
        ['internal', 0n, 100_000n],
      ];

      for (const [tier, expectedFee, expectedNet] of expectedByTier) {
        const result: SplitAllocation = allocateBpsSplit(grossCents, tier, [1n]);
        assert.equal(result.feeCents, expectedFee);
        assert.equal(result.netCents, expectedNet);
        assert.deepEqual(result.sharesCents, [expectedNet]);
      }
    });

    it('truncates integer division toward zero for prime and sovereign tiers', (): void => {
      const primeResult: SplitAllocation = allocateBpsSplit(5_000n, 'prime', [1n]);
      assert.deepEqual(primeResult, {
        feeCents: 5n,
        netCents: 4_995n,
        sharesCents: [4_995n],
      });

      const sovereignResult: SplitAllocation = allocateBpsSplit(5_000n, 'sovereign', [1n]);
      assert.deepEqual(sovereignResult, {
        feeCents: 1n,
        netCents: 4_999n,
        sharesCents: [4_999n],
      });
    });
  });

  describe('pro-rata splits and remainder prefix distribution', (): void => {
    it('splits retail tier evenly when divisible', (): void => {
      const result: SplitAllocation = allocateBpsSplit(100_000n, 'retail', [1n, 1n]);
      assert.deepEqual(result, {
        feeCents: 350n,
        netCents: 99_650n,
        sharesCents: [49_825n, 49_825n],
      });
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), 100_000n);
    });

    it('distributes a single-cent remainder to the prefix', (): void => {
      const result: SplitAllocation = allocateBpsSplit(100n, 'internal', [1n, 1n, 1n]);
      assert.deepEqual(result, {
        feeCents: 0n,
        netCents: 100n,
        sharesCents: [34n, 33n, 33n],
      });
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), 100n);
    });

    it('distributes multi-cent remainder as +1n prefix with asymmetric weights', (): void => {
      const result: SplitAllocation = allocateBpsSplit(10_000n, 'plus', [1n, 2n, 4n]);
      assert.deepEqual(result, {
        feeCents: 20n,
        netCents: 9_980n,
        sharesCents: [1_426n, 2_852n, 5_702n],
      });
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
    });

    it('allocates full netCents to a single recipient regardless of weight magnitude', (): void => {
      const result: SplitAllocation = allocateBpsSplit(12_345n, 'prime', [42n]);
      assert.deepEqual(result, {
        feeCents: 12n,
        netCents: 12_333n,
        sharesCents: [12_333n],
      });
    });
  });

  describe('boundaries, conservation, and immutability', (): void => {
    it('handles zero grossCents across multiple weights', (): void => {
      const result: SplitAllocation = allocateBpsSplit(0n, 'retail', [3n, 7n]);
      assert.deepEqual(result, {
        feeCents: 0n,
        netCents: 0n,
        sharesCents: [0n, 0n],
      });
    });

    it('handles grossCents = 1n across multiple weights', (): void => {
      const result: SplitAllocation = allocateBpsSplit(1n, 'internal', [1n, 1n, 1n]);
      assert.deepEqual(result, {
        feeCents: 0n,
        netCents: 1n,
        sharesCents: [1n, 0n, 0n],
      });
    });

    it('conserves exact cents for values exceeding Number.MAX_SAFE_INTEGER', (): void => {
      const grossCents: bigint = 10_000_000_000_000_000_000_001n;
      const weights: readonly bigint[] = [1n, 3n, 5n];
      const result: SplitAllocation = allocateBpsSplit(grossCents, 'sovereign', weights);

      assert.equal(result.sharesCents.length, weights.length);
      assert.equal(result.feeCents + result.netCents, grossCents);
      assert.equal(sumBigInts(result.sharesCents), result.netCents);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
      for (const share of result.sharesCents) {
        assert.ok(share >= 0n);
      }
    });

    it('does not mutate caller-supplied weights', (): void => {
      const weights: readonly bigint[] = Object.freeze([2n, 3n, 5n]);
      const result: SplitAllocation = allocateBpsSplit(999n, 'plus', weights);

      assert.deepEqual(weights, [2n, 3n, 5n]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), 999n);
    });
  });

  describe('input validation', (): void => {
    it('throws RangeError for negative grossCents', (): void => {
      assert.throws(
        (): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]),
        (err: unknown): boolean =>
          err instanceof RangeError && err.message.includes('grossCents must be non-negative'),
      );
      assert.throws(
        (): SplitAllocation => allocateBpsSplit(-100_000n, 'internal', [1n]),
        (err: unknown): boolean => err instanceof RangeError,
      );
    });

    it('throws RangeError for empty weights', (): void => {
      assert.throws(
        (): SplitAllocation => allocateBpsSplit(1_000n, 'plus', []),
        (err: unknown): boolean =>
          err instanceof RangeError && err.message.includes('weights must not be empty'),
      );
    });

    it('throws RangeError for zero or negative weights', (): void => {
      assert.throws(
        (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [2n, 0n, 3n]),
        (err: unknown): boolean =>
          err instanceof RangeError && err.message.includes('must be strictly positive'),
      );
      assert.throws(
        (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [2n, -1n]),
        (err: unknown): boolean =>
          err instanceof RangeError && err.message.includes('must be strictly positive'),
      );
    });

    it('throws RangeError for unrecognized runtime fee tier or prototype key', (): void => {
      assert.throws(
        (): SplitAllocation =>
          allocateBpsSplit(1_000n, 'enterprise' as unknown as FeeTier, [1n]),
        (err: unknown): boolean =>
          err instanceof RangeError && err.message.includes('Invalid fee tier'),
      );
      assert.throws(
        (): SplitAllocation =>
          allocateBpsSplit(1_000n, 'toString' as unknown as FeeTier, [1n]),
        (err: unknown): boolean =>
          err instanceof RangeError && err.message.includes('Invalid fee tier'),
      );
    });
  });
});
