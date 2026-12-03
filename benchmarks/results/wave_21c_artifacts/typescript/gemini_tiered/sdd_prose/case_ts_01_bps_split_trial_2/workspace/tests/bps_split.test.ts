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

describe('allocateBpsSplit', () => {
  it('computes exact fees and net proceeds for all five fee tiers', () => {
    const cases: readonly (readonly [FeeTier, bigint, bigint])[] = [
      ['retail', 350n, 99_650n],
      ['plus', 200n, 99_800n],
      ['prime', 100n, 99_900n],
      ['sovereign', 30n, 99_970n],
      ['internal', 0n, 100_000n],
    ];

    for (const [tier, expectedFee, expectedNet] of cases) {
      const result: SplitAllocation = allocateBpsSplit(100_000n, tier, [1n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), 100_000n);
    }
  });

  it('handles retail tier even split with +1n remainder prefix', () => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [4_983n, 4_982n]);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes multi-cent remainder as a +1n prefix across equal weights', () => {
    const result: SplitAllocation = allocateBpsSplit(
      10n,
      'internal',
      [1n, 1n, 1n, 1n],
    );
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 10n);
    assert.deepEqual(result.sharesCents, [3n, 3n, 2n, 2n]);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10n);
  });

  it('handles weighted uneven split with remainder conservation', () => {
    const result: SplitAllocation = allocateBpsSplit(
      1_000n,
      'plus',
      [1n, 2n, 4n],
    );
    assert.equal(result.feeCents, 2n);
    assert.equal(result.netCents, 998n);
    assert.deepEqual(result.sharesCents, [143n, 285n, 570n]);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 1_000n);
  });

  it('handles zero grossCents', () => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'retail', [3n, 5n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('preserves exact conservation for arbitrary-precision bigint values', () => {
    const grossCents: bigint = 10n ** 24n + 7n;
    const result: SplitAllocation = allocateBpsSplit(
      grossCents,
      'sovereign',
      [3n, 7n, 11n],
    );
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
  });

  it('does not mutate input weights and returns frozen output objects', () => {
    const weights: bigint[] = [2n, 3n, 5n];
    const result: SplitAllocation = allocateBpsSplit(1_000n, 'prime', weights);
    assert.deepEqual(weights, [2n, 3n, 5n]);
    assert.equal(Object.isFrozen(result), true);
    assert.equal(Object.isFrozen(result.sharesCents), true);
  });

  it('rejects negative grossCents', () => {
    assert.throws(() => {
      allocateBpsSplit(-1n, 'prime', [1n]);
    }, RangeError);
  });

  it('rejects empty weights array', () => {
    assert.throws(() => {
      allocateBpsSplit(1_000n, 'prime', []);
    }, RangeError);
  });

  it('rejects zero or negative weights', () => {
    assert.throws(() => {
      allocateBpsSplit(1_000n, 'prime', [2n, 0n]);
    }, RangeError);
    assert.throws(() => {
      allocateBpsSplit(1_000n, 'prime', [2n, -3n]);
    }, RangeError);
  });

  it('rejects unrecognized fee tiers and prototype property names', () => {
    assert.throws(() => {
      allocateBpsSplit(1_000n, 'vip' as FeeTier, [1n]);
    }, RangeError);
    assert.throws(() => {
      allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]);
    }, RangeError);
  });
});
