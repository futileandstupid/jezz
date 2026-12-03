import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('computes even split with retail fee tier', () => {
    const result = allocateBpsSplit(10_000n, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [4_983n, 4_982n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes remainder across prefix recipients for internal tier', () => {
    const result = allocateBpsSplit(1_000n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1_000n);
    assert.deepEqual(result.sharesCents, [334n, 333n, 333n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 1_000n);
  });

  it('computes exact truncated bigint fees across all five tiers', () => {
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    for (const [tier, expectedFee] of expectedFees) {
      const result = allocateBpsSplit(100_000n, tier, [3n, 7n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, 100_000n - expectedFee);
      assert.equal(sumBigInts(result.sharesCents), result.netCents);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), 100_000n);
    }
  });

  it('handles zero gross cents', () => {
    const result = allocateBpsSplit(0n, 'plus', [2n, 5n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('rejects negative gross cents with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'prime', [1n]),
      RangeError,
    );
  });

  it('rejects empty weights array with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(5_000n, 'sovereign', []),
      RangeError,
    );
  });

  it('rejects zero or negative weights with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(5_000n, 'retail', [2n, 0n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(5_000n, 'retail', [2n, -3n]),
      RangeError,
    );
  });

  it('rejects unknown runtime fee tier with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(5_000n, 'unknown' as FeeTier, [1n]),
      RangeError,
    );
  });

  it('allocates 100% of netCents to a single recipient', () => {
    const result = allocateBpsSplit(10_000n, 'prime', [5n]);
    assert.equal(result.feeCents, 10n);
    assert.equal(result.netCents, 9_990n);
    assert.deepEqual(result.sharesCents, [9_990n]);
  });

  it('truncates small fees to zero when grossCents * bps < 10_000n', () => {
    const result = allocateBpsSplit(100n, 'retail', [1n, 2n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [34n, 66n]);
  });

  it('conserves total cents for large bigint values exceeding MAX_SAFE_INTEGER', () => {
    const largeGross: bigint = 10_000_000_000_000_000_000n;
    const result = allocateBpsSplit(largeGross, 'sovereign', [1n, 2n, 4n]);
    assert.equal(result.feeCents, 3_000_000_000_000_000n);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), largeGross);
  });

  it('returns frozen allocation object and shares array', () => {
    const result = allocateBpsSplit(1_000n, 'retail', [1n, 1n]);
    assert.equal(Object.isFrozen(result), true);
    assert.equal(Object.isFrozen(result.sharesCents), true);
  });
});
