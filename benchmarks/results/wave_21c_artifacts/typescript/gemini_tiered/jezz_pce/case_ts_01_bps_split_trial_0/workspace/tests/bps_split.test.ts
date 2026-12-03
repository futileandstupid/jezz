import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

const TIER_BPS_CASES: readonly (readonly [FeeTier, bigint])[] = [
  ['retail', 35n],
  ['plus', 20n],
  ['prime', 10n],
  ['sovereign', 3n],
  ['internal', 0n],
];

function sumBigints(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

test('test_bps_split_conserves_cents', (): void => {
  const grossAmounts: readonly bigint[] = [
    0n,
    1n,
    99n,
    10_000n,
    10_001n,
    9_007_199_254_740_993n,
    123_456_789_012_345_678_901n,
  ];
  const weightSets: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [3n, 5n, 7n],
    [9_007_199_254_740_995n, 1n, 2n],
  ];

  for (const [tier, bps] of TIER_BPS_CASES) {
    for (const grossCents of grossAmounts) {
      for (const weights of weightSets) {
        const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
        const expectedFee: bigint = (grossCents * bps) / 10_000n;
        const expectedNet: bigint = grossCents - expectedFee;
        const sharesTotal: bigint = sumBigints(result.sharesCents);
        assert.equal(result.feeCents, expectedFee);
        assert.equal(result.netCents, expectedNet);
        assert.equal(result.sharesCents.length, weights.length);
        assert.equal(sharesTotal, expectedNet);
        assert.equal(result.feeCents + sharesTotal, grossCents);
      }
    }
  }

  const prefixSplit: SplitAllocation = allocateBpsSplit(10_000n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(prefixSplit.sharesCents, [3_334n, 3_333n, 3_333n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  const invalidCases: readonly (readonly [bigint, FeeTier, readonly bigint[]])[] = [
    [-1n, 'retail', [1n]],
    [-10_000n, 'internal', [2n, 3n]],
    [100n, 'plus', []],
    [100n, 'prime', [0n]],
    [100n, 'sovereign', [1n, 0n]],
    [100n, 'retail', [-1n]],
    [100n, 'internal', [2n, -5n, 3n]],
  ];

  for (const [grossCents, tier, weights] of invalidCases) {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(grossCents, tier, weights),
      RangeError,
    );
  }
});
