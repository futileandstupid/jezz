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
): SplitAllocation {
  const allocation: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
  const expectedFee: bigint = (grossCents * expectedBps) / 10_000n;
  const expectedNet: bigint = grossCents - expectedFee;
  assert.equal(allocation.feeCents, expectedFee);
  assert.equal(allocation.netCents, expectedNet);
  assert.equal(allocation.sharesCents.length, weights.length);
  assert.equal(sumBigInts(allocation.sharesCents), expectedNet);
  assert.equal(allocation.feeCents + sumBigInts(allocation.sharesCents), grossCents);
  return allocation;
}

test('test_bps_split_conserves_cents', (): void => {
  const largeGross: bigint = 90_071_992_547_409_937n;
  for (const [tier, bps] of TIER_BPS_CASES) {
    assertSplitConservesCents(0n, tier, bps, [1n, 2n, 3n]);
    assertSplitConservesCents(10_000n, tier, bps, [1n, 1n, 1n]);
    assertSplitConservesCents(largeGross, tier, bps, [7n, 11n, 13n]);
  }
  const remainderSplit: SplitAllocation = assertSplitConservesCents(
    10_000n,
    'internal',
    0n,
    [1n, 1n, 1n],
  );
  assert.deepEqual(remainderSplit.sharesCents, [3334n, 3333n, 3333n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws((): void => {
    allocateBpsSplit(-1n, 'retail', [1n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(-10_000n, 'internal', [2n, 3n]);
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
    allocateBpsSplit(10_000n, 'retail', [5n, -3n]);
  }, RangeError);
});
