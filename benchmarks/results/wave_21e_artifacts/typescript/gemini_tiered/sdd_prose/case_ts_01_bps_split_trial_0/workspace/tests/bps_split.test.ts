import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('applies exact basis-point rates for all five fee tiers', () => {
    const grossCents = 100_000n;
    const weights: readonly bigint[] = [1n];
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    for (const [tier, expectedFee] of expectedFees) {
      const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
      const expectedNet = grossCents - expectedFee;
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
    }
  });

  it('distributes remainder +1n to the leading prefix for equal weights', () => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [3_322n, 3_322n, 3_321n]);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes remainder +1n to the leading prefix for unequal weights', () => {
    const result: SplitAllocation = allocateBpsSplit(103n, 'internal', [1n, 2n, 3n, 4n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 103n);
    assert.deepEqual(result.sharesCents, [11n, 21n, 30n, 41n]);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 103n);
  });

  it('returns all-zero allocation for zero grossCents', () => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'retail', [5n, 10n]);
    assert.deepEqual(result, {
      feeCents: 0n,
      netCents: 0n,
      sharesCents: [0n, 0n],
    });
  });

  it('handles small grossCents where floor fee is zero', () => {
    const result: SplitAllocation = allocateBpsSplit(100n, 'sovereign', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [34n, 33n, 33n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 100n);
  });

  it('conserves every cent for large bigint values beyond Number.MAX_SAFE_INTEGER', () => {
    const grossCents = 10n ** 24n + 7n;
    const weights: readonly bigint[] = [3n, 5n, 7n];
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'plus', weights);
    const expectedFee = (grossCents * 20n) / 10_000n;
    const expectedNet = grossCents - expectedFee;

    assert.equal(result.feeCents, expectedFee);
    assert.equal(result.netCents, expectedNet);
    assert.equal(result.sharesCents.length, 3);
    assert.equal(sumBigInts(result.sharesCents), expectedNet);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
  });

  it('does not mutate the caller weights array', () => {
    const weights: bigint[] = [2n, 5n, 3n];
    allocateBpsSplit(1_000n, 'prime', weights);
    assert.deepEqual(weights, [2n, 5n, 3n]);
  });

  it('throws RangeError for negative grossCents', () => {
    assert.throws(() => allocateBpsSplit(-1n, 'retail', [1n]), RangeError);
  });

  it('throws RangeError for empty weights', () => {
    assert.throws(() => allocateBpsSplit(1_000n, 'prime', []), RangeError);
  });

  it('throws RangeError for zero or negative weights', () => {
    assert.throws(() => allocateBpsSplit(1_000n, 'plus', [2n, 0n, 3n]), RangeError);
    assert.throws(() => allocateBpsSplit(1_000n, 'plus', [2n, -1n]), RangeError);
  });

  it('throws RangeError for unknown or inherited runtime fee tiers', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'vip' as unknown as FeeTier, [1n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'toString' as unknown as FeeTier, [1n]),
      RangeError,
    );
  });
});
