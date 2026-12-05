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
  it('computes standard retail fee and even pro-rata split with prefix remainder', () => {
    const result = allocateBpsSplit(10_000n, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [4_983n, 4_982n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes prefix remainder across equal weights', () => {
    const result = allocateBpsSplit(100n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [34n, 33n, 33n]);
    assert.equal(sumBigInts(result.sharesCents), 100n);
  });

  it('distributes prefix remainder across unequal weights', () => {
    const result = allocateBpsSplit(100n, 'internal', [1n, 2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [17n, 33n, 50n]);
    assert.equal(sumBigInts(result.sharesCents), 100n);
  });

  it('applies exact basis-points fee for all supported tiers', () => {
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    const grossCents: bigint = 100_000n;
    for (const [tier, expectedFee] of expectedFees) {
      const result = allocateBpsSplit(grossCents, tier, [1n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, grossCents - expectedFee);
      assert.deepEqual(result.sharesCents, [grossCents - expectedFee]);
    }
  });

  it('handles zero gross amount', () => {
    const result = allocateBpsSplit(0n, 'plus', [2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('conserves exact cents for large bigint values exceeding MAX_SAFE_INTEGER', () => {
    const grossCents: bigint = 10n ** 24n + 7n;
    const result = allocateBpsSplit(grossCents, 'prime', [3n, 5n, 7n]);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + result.netCents, grossCents);
  });

  it('rejects negative gross cents', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'retail', [1n]),
      (err: unknown) => err instanceof RangeError && /non-negative/i.test(err.message),
    );
  });

  it('rejects empty weights array', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'prime', []),
      (err: unknown) => err instanceof RangeError && /empty/i.test(err.message),
    );
  });

  it('rejects zero or negative weights', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'sovereign', [2n, 0n]),
      (err: unknown) => err instanceof RangeError && /positive/i.test(err.message),
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'sovereign', [2n, -1n]),
      (err: unknown) => err instanceof RangeError && /positive/i.test(err.message),
    );
  });

  it('rejects unknown and prototype-key runtime tiers', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'enterprise' as FeeTier, [1n]),
      (err: unknown) => err instanceof RangeError && /Unknown fee tier/i.test(err.message),
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]),
      (err: unknown) => err instanceof RangeError && /Unknown fee tier/i.test(err.message),
    );
  });
});
