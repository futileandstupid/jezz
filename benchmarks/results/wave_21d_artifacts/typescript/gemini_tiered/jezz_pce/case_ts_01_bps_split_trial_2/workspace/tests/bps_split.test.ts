import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  BPS_DENOMINATOR,
  FEE_TIER_BPS,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const v of values) {
    total += v;
  }
  return total;
}

function assertSplitConserves(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation {
  const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
  const expectedFee: bigint = (grossCents * FEE_TIER_BPS[tier]) / BPS_DENOMINATOR;
  assert.equal(result.feeCents, expectedFee);
  assert.equal(result.netCents, grossCents - expectedFee);
  assert.equal(result.sharesCents.length, weights.length);
  assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
  return result;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly FeeTier[] = ['retail', 'plus', 'prime', 'sovereign', 'internal'];
  for (const tier of tiers) {
    assertSplitConserves(0n, tier, [1n]);
    assertSplitConserves(10_000n, tier, [1n, 2n, 3n]);
    assertSplitConserves(9_007_199_254_740_993n, tier, [3n, 5n, 7n]);
    assertSplitConserves(100_000_000_000_000_000_003n, tier, [11n, 13n, 17n]);
  }
  const remainderSplit: SplitAllocation = assertSplitConserves(10n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(remainderSplit.sharesCents, [4n, 3n, 3n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws((): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(-500n, 'internal', [2n, 3n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(1_000n, 'plus', []), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [0n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(1_000n, 'sovereign', [2n, 0n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(1_000n, 'retail', [2n, -1n]), RangeError);
});
