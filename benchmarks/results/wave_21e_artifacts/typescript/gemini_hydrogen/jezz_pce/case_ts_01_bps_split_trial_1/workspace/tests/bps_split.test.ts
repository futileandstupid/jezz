import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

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
): void {
  const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
  const expectedFee: bigint = (grossCents * TIER_BPS[tier]) / 10_000n;
  const expectedNet: bigint = grossCents - expectedFee;
  assert.equal(result.feeCents, expectedFee);
  assert.equal(result.netCents, expectedNet);
  assert.equal(result.sharesCents.length, weights.length);
  assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly FeeTier[] = ['retail', 'plus', 'prime', 'sovereign', 'internal'];
  const grossCases: readonly bigint[] = [
    0n,
    1n,
    999n,
    10_000n,
    10_007n,
    1_000_000_000_000_000_037n,
  ];
  const weightCases: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [2n, 3n, 5n],
    [7n, 11n, 13n, 17n],
  ];
  for (const tier of tiers) {
    for (const grossCents of grossCases) {
      for (const weights of weightCases) {
        assertSplitConserves(grossCents, tier, weights);
      }
    }
  }
  const remainderSplit: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n]);
  assert.deepEqual(remainderSplit.sharesCents, [3322n, 3322n, 3321n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws((): void => {
    allocateBpsSplit(-1n, 'retail', [1n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(-500n, 'internal', [2n, 3n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(10_000n, 'plus', []);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(10_000n, 'prime', [0n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(10_000n, 'sovereign', [1n, 0n, 2n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(10_000n, 'retail', [3n, -1n]);
  }, RangeError);
});
