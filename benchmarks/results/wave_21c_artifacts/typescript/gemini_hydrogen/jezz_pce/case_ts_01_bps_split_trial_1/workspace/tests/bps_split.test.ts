import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit } from '../src/bps_split.ts';
import type { FeeTier, SplitAllocation } from '../src/bps_split.ts';

function sumBigints(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const v of values) {
    total += v;
  }
  return total;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly (readonly [FeeTier, bigint])[] = [
    ['retail', 35n],
    ['plus', 20n],
    ['prime', 10n],
    ['sovereign', 3n],
    ['internal', 0n],
  ];
  const grossCases: readonly bigint[] = [
    0n,
    1n,
    999n,
    10_000n,
    100_001n,
    9_007_199_254_740_993n,
    123_456_789_012_345_678_901n,
  ];
  const weightCases: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [1n, 2n, 3n],
    [7n, 13n, 29n, 51n],
  ];

  for (const [tier, bps] of tiers) {
    for (const grossCents of grossCases) {
      const expectedFee: bigint = (grossCents * bps) / 10_000n;
      const expectedNet: bigint = grossCents - expectedFee;
      for (const weights of weightCases) {
        const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
        assert.equal(result.feeCents, expectedFee);
        assert.equal(result.netCents, expectedNet);
        assert.equal(result.sharesCents.length, weights.length);
        const sharesSum: bigint = sumBigints(result.sharesCents);
        assert.equal(sharesSum, result.netCents);
        assert.equal(result.feeCents + sharesSum, grossCents);
      }
    }
  }

  const remainderSplit: SplitAllocation = allocateBpsSplit(10n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(remainderSplit.sharesCents, [4n, 3n, 3n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws((): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(-10_000n, 'internal', [2n, 3n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'plus', []), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'prime', [0n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'sovereign', [1n, 0n, 2n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'retail', [-5n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'retail', [3n, -1n]), RangeError);
});
