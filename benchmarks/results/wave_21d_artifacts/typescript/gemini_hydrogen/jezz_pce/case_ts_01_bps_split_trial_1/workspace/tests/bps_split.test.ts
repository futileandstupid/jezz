import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

const TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const val of values) {
    total += val;
  }
  return total;
}

function assertSplitConserves(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
  const expectedFee: bigint = (grossCents * TIER_BPS[tier]) / 10_000n;
  const expectedNet: bigint = grossCents - expectedFee;
  assert.equal(result.feeCents, expectedFee);
  assert.equal(result.netCents, expectedNet);
  assert.equal(result.sharesCents.length, weights.length);
  assert.equal(sumBigInts(result.sharesCents), expectedNet);
  assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
  return result;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly FeeTier[] = ['retail', 'plus', 'prime', 'sovereign', 'internal'];
  const amounts: readonly bigint[] = [0n, 1n, 100n, 10_000n, 10_000_000_000_000_000_003n];
  const weightCases: readonly (readonly bigint[])[] = [[1n], [1n, 1n, 1n], [3n, 5n, 2n]];

  for (const tier of tiers) {
    for (const grossCents of amounts) {
      for (const weights of weightCases) {
        assertSplitConserves(grossCents, tier, weights);
      }
    }
  }

  const prefixRemainder: SplitAllocation = assertSplitConserves(100n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(prefixRemainder.sharesCents, [34n, 33n, 33n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws((): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(-10_000n, 'internal', [2n, 3n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'plus', []), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'prime', [0n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'sovereign', [1n, 0n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'retail', [-5n, 10n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'internal', [10n, -1n]), RangeError);
});
