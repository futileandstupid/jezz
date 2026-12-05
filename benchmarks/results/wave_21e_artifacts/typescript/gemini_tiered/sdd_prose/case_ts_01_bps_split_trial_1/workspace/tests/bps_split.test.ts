import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (let i: number = 0; i < values.length; i += 1) {
    total += values[i];
  }
  return total;
}

describe('allocateBpsSplit', (): void => {
  it('computes exact basis-point fees across all FeeTier values', (): void => {
    const grossCents: bigint = 100_000n;
    const weights: readonly bigint[] = [1n];
    const cases: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    for (const [tier, expectedFee] of cases) {
      const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
      const expectedNet: bigint = grossCents - expectedFee;
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
    }
  });

  it('distributes remainder +1n to prefix recipients for equal weights', (): void => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [3_322n, 3_322n, 3_321n]);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('handles internal zero fee with weighted unequal split and remainder', (): void => {
    const result: SplitAllocation = allocateBpsSplit(1_000n, 'internal', [1n, 2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1_000n);
    assert.deepEqual(result.sharesCents, [167n, 333n, 500n]);
    assert.equal(sumBigInts(result.sharesCents), 1_000n);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 1_000n);
  });

  it('handles exact division with zero remainder', (): void => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'prime', [1n, 2n, 6n]);
    assert.equal(result.feeCents, 10n);
    assert.equal(result.netCents, 9_990n);
    assert.deepEqual(result.sharesCents, [1_110n, 2_220n, 6_660n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('handles zero grossCents', (): void => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'plus', [5n, 10n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('floors small grossCents fee to 0n while conserving cents', (): void => {
    const result: SplitAllocation = allocateBpsSplit(1n, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1n);
    assert.deepEqual(result.sharesCents, [1n, 0n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 1n);
  });

  it('preserves exact precision for grossCents and weights exceeding Number.MAX_SAFE_INTEGER', (): void => {
    const grossCents: bigint = 100_000_000_000_000_000_007n;
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'sovereign', [3n, 7n, 11n]);
    const expectedFee: bigint = (grossCents * 3n) / 10_000n;
    const expectedNet: bigint = grossCents - expectedFee;

    assert.equal(result.feeCents, expectedFee);
    assert.equal(result.netCents, expectedNet);
    assert.equal(result.sharesCents.length, 3);
    assert.equal(sumBigInts(result.sharesCents), expectedNet);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);

    const largeWeights: readonly bigint[] = [
      9_007_199_254_740_993n,
      18_014_398_509_481_987n,
    ];
    const largeWeightResult: SplitAllocation = allocateBpsSplit(
      9_007_199_254_740_999n,
      'plus',
      largeWeights,
    );
    assert.equal(
      largeWeightResult.feeCents + sumBigInts(largeWeightResult.sharesCents),
      9_007_199_254_740_999n,
    );
  });

  it('throws RangeError for negative grossCents', (): void => {
    assert.throws(
      (): void => {
        allocateBpsSplit(-1n, 'prime', [1n]);
      },
      RangeError,
    );
  });

  it('throws RangeError for empty weights array', (): void => {
    assert.throws(
      (): void => {
        allocateBpsSplit(1_000n, 'retail', []);
      },
      RangeError,
    );
  });

  it('throws RangeError for zero or negative weights', (): void => {
    assert.throws(
      (): void => {
        allocateBpsSplit(1_000n, 'plus', [2n, 0n]);
      },
      RangeError,
    );
    assert.throws(
      (): void => {
        allocateBpsSplit(1_000n, 'plus', [2n, -3n]);
      },
      RangeError,
    );
  });

  it('throws RangeError for invalid runtime fee tier including prototype keys', (): void => {
    assert.throws(
      (): void => {
        allocateBpsSplit(1_000n, 'vip' as unknown as FeeTier, [1n]);
      },
      RangeError,
    );
    assert.throws(
      (): void => {
        allocateBpsSplit(1_000n, 'toString' as unknown as FeeTier, [1n]);
      },
      RangeError,
    );
  });

  it('does not mutate the caller weights array', (): void => {
    const weights: bigint[] = [1n, 2n, 3n];
    const snapshot: readonly bigint[] = [...weights];
    allocateBpsSplit(1_000n, 'retail', weights);
    assert.deepEqual(weights, snapshot);
  });
});
