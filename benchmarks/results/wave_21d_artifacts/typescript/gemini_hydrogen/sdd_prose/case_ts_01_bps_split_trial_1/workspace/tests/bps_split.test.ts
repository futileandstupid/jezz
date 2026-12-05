import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { allocateBpsSplit, type FeeTier } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('applies exact bps rates for all supported fee tiers', () => {
    const expectedByTier: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    const grossCents = 100_000n;
    for (const [tier, expectedFee] of expectedByTier) {
      const result = allocateBpsSplit(grossCents, tier, [1n]);
      const expectedNet = grossCents - expectedFee;
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
    }
  });

  it('computes retail tier fee and even pro-rata split with zero remainder', () => {
    const result = allocateBpsSplit(10_000n, 'retail', [1n, 4n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [1_993n, 7_972n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes remainder as +1n to the first r shares', () => {
    const result = allocateBpsSplit(10_000n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 10_000n);
    assert.deepEqual(result.sharesCents, [3_334n, 3_333n, 3_333n]);
    assert.equal(sumBigInts(result.sharesCents), 10_000n);
  });

  it('handles zero grossCents cleanly', () => {
    const result = allocateBpsSplit(0n, 'prime', [2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('preserves exactness and conservation for large bigint values', () => {
    const grossCents = 10_000_000_000_000_003n;
    const result = allocateBpsSplit(grossCents, 'sovereign', [3n, 5n, 7n]);
    const expectedFee = (grossCents * 3n) / 10_000n;
    assert.equal(result.feeCents, expectedFee);
    assert.equal(result.netCents, grossCents - expectedFee);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
  });

  it('throws RangeError for negative grossCents', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'retail', [1n]),
      RangeError,
    );
  });

  it('throws RangeError for empty weights', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'plus', []),
      RangeError,
    );
  });

  it('throws RangeError for zero or negative weights', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'plus', [2n, 0n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'plus', [2n, -3n]),
      RangeError,
    );
  });

  it('throws RangeError for unsupported runtime tier values', () => {
    const invalidTier = 'platinum' as unknown as FeeTier;
    assert.throws(
      () => allocateBpsSplit(1_000n, invalidTier, [1n]),
      RangeError,
    );
  });
});
