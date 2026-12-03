import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit } from '../src/bps_split.ts';
import type { FeeTier, SplitAllocation } from '../src/bps_split.ts';

const TIER_BPS_CASES: readonly (readonly [FeeTier, bigint])[] = [
  ['retail', 35n],
  ['plus', 20n],
  ['prime', 10n],
  ['sovereign', 3n],
  ['internal', 0n],
];

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

function assertSplitConservesCents(
  grossCents: bigint,
  tier: FeeTier,
  expectedBps: bigint,
  weights: readonly bigint[],
): void {
  const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
  const expectedFee: bigint = (grossCents * expectedBps) / 10_000n;
  const expectedNet: bigint = grossCents - expectedFee;
  const sharesTotal: bigint = sumBigInts(result.sharesCents);

  assert.equal(result.feeCents, expectedFee);
  assert.equal(result.netCents, expectedNet);
  assert.equal(result.sharesCents.length, weights.length);
  assert.equal(sharesTotal, expectedNet);
  assert.equal(result.feeCents + sharesTotal, grossCents);
}

test('test_bps_split_conserves_cents', (): void => {
  const grossSamples: readonly bigint[] = [
    0n,
    1n,
    9_999n,
    10_000n,
    10_001n,
    9_007_199_254_740_993n * 10_000n + 123n,
    100_000_000_000_000_000_007n,
  ];
  const weightSamples: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 2n, 3n],
    [7n, 11n, 13n, 17n],
  ];

  for (const [tier, expectedBps] of TIER_BPS_CASES) {
    for (const grossCents of grossSamples) {
      for (const weights of weightSamples) {
        assertSplitConservesCents(grossCents, tier, expectedBps, weights);
      }
    }
  }

  const internalEqual: SplitAllocation = allocateBpsSplit(10_000n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(internalEqual.sharesCents, [3_334n, 3_333n, 3_333n]);

  const retailEqual: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n]);
  assert.equal(retailEqual.feeCents, 35n);
  assert.equal(retailEqual.netCents, 9_965n);
  assert.deepEqual(retailEqual.sharesCents, [3_322n, 3_322n, 3_321n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  const invalidCases: readonly (readonly [bigint, FeeTier, readonly bigint[]])[] = [
    [-1n, 'retail', [1n]],
    [-10_000n, 'internal', [2n, 3n]],
    [10_000n, 'plus', []],
    [0n, 'prime', []],
    [10_000n, 'sovereign', [0n]],
    [10_000n, 'retail', [1n, 0n, 2n]],
    [10_000n, 'plus', [-1n]],
    [10_000n, 'internal', [5n, -3n]],
  ];

  for (const [grossCents, tier, weights] of invalidCases) {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(grossCents, tier, weights),
      RangeError,
    );
  }
});
