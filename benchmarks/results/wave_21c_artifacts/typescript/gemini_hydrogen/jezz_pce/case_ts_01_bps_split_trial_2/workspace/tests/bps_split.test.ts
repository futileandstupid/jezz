import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier } from '../src/bps_split.ts';

interface TierCase {
  readonly tier: FeeTier;
  readonly bps: bigint;
}

const TIER_CASES: readonly TierCase[] = [
  { tier: 'retail', bps: 35n },
  { tier: 'plus', bps: 20n },
  { tier: 'prime', bps: 10n },
  { tier: 'sovereign', bps: 3n },
  { tier: 'internal', bps: 0n },
];

function sumBigInts(values: readonly bigint[]): bigint {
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
    10_007n,
    9_007_199_254_740_993_123_456n,
  ];
  const weightSets: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [2n, 3n, 5n],
    [7n, 13n, 29n],
  ];

  for (const tierCase of TIER_CASES) {
    for (const grossCents of grossAmounts) {
      for (const weights of weightSets) {
        const allocation = allocateBpsSplit(grossCents, tierCase.tier, weights);
        const expectedFee: bigint = (grossCents * tierCase.bps) / 10_000n;
        const expectedNet: bigint = grossCents - expectedFee;
        const sharesSum: bigint = sumBigInts(allocation.sharesCents);
        assert.equal(allocation.feeCents, expectedFee);
        assert.equal(allocation.netCents, expectedNet);
        assert.equal(allocation.sharesCents.length, weights.length);
        assert.equal(sharesSum, expectedNet);
        assert.equal(allocation.feeCents + sharesSum, grossCents);
      }
    }
  }

  const prefixRemainder = allocateBpsSplit(10n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(prefixRemainder.sharesCents, [4n, 3n, 3n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws((): void => {
    allocateBpsSplit(-1n, 'retail', [1n, 2n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(-10_000n, 'internal', [5n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'plus', []);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'prime', [0n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'sovereign', [5n, 0n]);
  }, RangeError);
  assert.throws((): void => {
    allocateBpsSplit(1_000n, 'retail', [5n, -1n, 2n]);
  }, RangeError);
});
