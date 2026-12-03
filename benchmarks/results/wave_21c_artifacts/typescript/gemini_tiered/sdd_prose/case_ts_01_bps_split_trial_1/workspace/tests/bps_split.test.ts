import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit } from '../src/bps_split.ts';
import type { FeeTier, SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('computes retail tier fee and exact even split', () => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [4_983n, 4_982n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('resolves exact basis points for all five fee tiers', () => {
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    const grossCents = 100_000n;
    for (const [tier, expectedFee] of expectedFees) {
      const result: SplitAllocation = allocateBpsSplit(grossCents, tier, [1n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, grossCents - expectedFee);
      assert.deepEqual(result.sharesCents, [grossCents - expectedFee]);
    }
  });

  it('distributes 1-cent remainder to prefix for equal weights', () => {
    const result: SplitAllocation = allocateBpsSplit(100n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [34n, 33n, 33n]);
    assert.equal(sumBigInts(result.sharesCents), 100n);
  });

  it('distributes multi-cent remainder to prefix for equal weights', () => {
    const result: SplitAllocation = allocateBpsSplit(101n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 101n);
    assert.deepEqual(result.sharesCents, [34n, 34n, 33n]);
    assert.equal(sumBigInts(result.sharesCents), 101n);
  });

  it('distributes remainder to prefix for unequal weights', () => {
    const result: SplitAllocation = allocateBpsSplit(10n, 'internal', [1n, 2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 10n);
    assert.deepEqual(result.sharesCents, [2n, 3n, 5n]);
    assert.equal(sumBigInts(result.sharesCents), 10n);
  });

  it('handles zero gross cents', () => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'retail', [2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('maintains exact bigint precision above Number.MAX_SAFE_INTEGER', () => {
    const grossCents = 10_000_000_000_000_000_001n;
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'sovereign', [1n, 2n, 4n]);
    const expectedFee = (grossCents * 3n) / 10_000n;
    const expectedNet = grossCents - expectedFee;

    assert.equal(result.feeCents, expectedFee);
    assert.equal(result.netCents, expectedNet);
    assert.equal(sumBigInts(result.sharesCents), expectedNet);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
    for (const share of result.sharesCents) {
      assert.ok(share >= 0n);
    }
  });

  it('does not mutate caller weights array', () => {
    const weights: bigint[] = [3n, 5n, 7n];
    Object.freeze(weights);
    const result: SplitAllocation = allocateBpsSplit(1_234n, 'plus', weights);
    assert.deepEqual(weights, [3n, 5n, 7n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 1_234n);
  });

  it('throws RangeError for negative gross cents', () => {
    assert.throws(() => allocateBpsSplit(-1n, 'plus', [1n]), RangeError);
  });

  it('throws RangeError for empty weights', () => {
    assert.throws(() => allocateBpsSplit(1_000n, 'prime', []), RangeError);
  });

  it('throws RangeError for zero or negative weight', () => {
    assert.throws(() => allocateBpsSplit(1_000n, 'prime', [2n, 0n]), RangeError);
    assert.throws(() => allocateBpsSplit(1_000n, 'prime', [2n, -3n]), RangeError);
  });

  it('throws RangeError for unknown or prototype-key fee tiers at runtime', () => {
    assert.throws(() => allocateBpsSplit(1_000n, 'vip' as FeeTier, [1n]), RangeError);
    assert.throws(() => allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]), RangeError);
  });
});
