import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', (): void => {
  it('computes retail tier fee and pro-rata split with remainder prefix', (): void => {
    const weights: readonly bigint[] = [1n, 1n, 1n];
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'retail', weights);

    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [3_322n, 3_322n, 3_321n]);
    assert.equal(result.sharesCents.length, weights.length);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('applies exact basis-point rates for all five fee tiers', (): void => {
    const expectedFees: readonly (readonly [FeeTier, bigint])[] = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];
    const grossCents: bigint = 100_000n;

    for (const [tier, expectedFee] of expectedFees) {
      const result: SplitAllocation = allocateBpsSplit(grossCents, tier, [1n]);
      const expectedNet: bigint = grossCents - expectedFee;

      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
    }
  });

  it('conserves remainder with non-uniform weights', (): void => {
    const result: SplitAllocation = allocateBpsSplit(100n, 'internal', [1n, 2n, 3n]);

    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [17n, 33n, 50n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 100n);
  });

  it('handles zero gross amount', (): void => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'plus', [2n, 5n]);

    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 0n);
  });

  it('preserves exact bigint precision beyond Number.MAX_SAFE_INTEGER without mutating weights', (): void => {
    const grossCents: bigint = 10_000_000_000_000_000_000_001n;
    const weights: bigint[] = [1n, 2n, 4n];
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'sovereign', weights);

    assert.equal(result.feeCents, (grossCents * 3n) / 10_000n);
    assert.equal(result.netCents, grossCents - result.feeCents);
    assert.equal(result.sharesCents.length, weights.length);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
    assert.deepEqual(weights, [1n, 2n, 4n]);
  });

  it('rejects negative grossCents with RangeError', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]),
      RangeError,
    );
  });

  it('rejects empty weights array with RangeError', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', []),
      RangeError,
    );
  });

  it('rejects zero weight with RangeError', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [1n, 0n]),
      RangeError,
    );
  });

  it('rejects negative weight with RangeError', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [1n, -5n]),
      RangeError,
    );
  });

  it('rejects unrecognized runtime fee tier with RangeError', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'enterprise' as FeeTier, [1n]),
      RangeError,
    );
  });

  it('rejects inherited Object.prototype key as fee tier with RangeError', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]),
      RangeError,
    );
  });
});
