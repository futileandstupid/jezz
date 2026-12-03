import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

const ALL_TIERS: readonly FeeTier[] = [
  'retail',
  'plus',
  'prime',
  'sovereign',
  'internal',
];

const TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

function sumBigints(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const val of values) {
    total += val;
  }
  return total;
}

function assertSplitInvariants(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): void {
  const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
  const expectedFee: bigint = (grossCents * TIER_BPS[tier]) / 10_000n;
  const expectedNet: bigint = grossCents - expectedFee;
  assert.equal(result.feeCents, expectedFee);
  assert.equal(result.netCents, expectedNet);
  assert.equal(result.sharesCents.length, weights.length);
  assert.equal(sumBigints(result.sharesCents), expectedNet);
  assert.equal(result.feeCents + sumBigints(result.sharesCents), grossCents);
}

test('test_bps_split_conserves_cents', (): void => {
  const grossCases: readonly bigint[] = [
    0n,
    1n,
    9_999n,
    10_000n,
    10_007n,
    9_007_199_254_740_993n * 1_000_003n + 777n,
  ];
  const weightCases: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [3n, 5n, 2n],
    [100_000_000_000_001n, 200_000_000_000_003n, 300_000_000_000_007n],
  ];
  for (const tier of ALL_TIERS) {
    for (const gross of grossCases) {
      for (const weights of weightCases) {
        assertSplitInvariants(gross, tier, weights);
      }
    }
  }
  const remCheck: SplitAllocation = allocateBpsSplit(10n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(remCheck.sharesCents, [4n, 3n, 3n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws((): void => {
    allocateBpsSplit(-1n, 'retail', [1n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(-10_000n, 'internal', [2n, 3n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'plus', []);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'prime', [0n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'sovereign', [2n, 0n, 3n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'retail', [2n, -1n]);
  }, RangeError);
});
