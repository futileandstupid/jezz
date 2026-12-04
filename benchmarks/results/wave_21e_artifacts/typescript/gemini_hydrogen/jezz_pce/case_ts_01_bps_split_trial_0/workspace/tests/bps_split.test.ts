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

test('test_bps_split_conserves_cents', () => {
  const tierBps: ReadonlyArray<readonly [FeeTier, bigint]> = [
    ['retail', 35n],
    ['plus', 20n],
    ['prime', 10n],
    ['sovereign', 3n],
    ['internal', 0n],
  ];
  const gross: bigint = 9_007_199_254_740_993_123n;
  const weights: readonly bigint[] = [3n, 5n, 7n];

  for (const [tier, bps] of tierBps) {
    const result: SplitAllocation = allocateBpsSplit(gross, tier, weights);
    const expectedFee: bigint = (gross * bps) / 10_000n;
    const expectedNet: bigint = gross - expectedFee;
    assert.equal(result.feeCents, expectedFee);
    assert.equal(result.netCents, expectedNet);
    assert.equal(result.sharesCents.length, weights.length);
    assert.equal(sumBigints(result.sharesCents), expectedNet);
    assert.equal(result.feeCents + sumBigints(result.sharesCents), gross);
  }

  const zeroResult: SplitAllocation = allocateBpsSplit(0n, 'retail', [1n, 2n]);
  assert.equal(zeroResult.feeCents, 0n);
  assert.equal(zeroResult.netCents, 0n);
  assert.deepEqual(zeroResult.sharesCents, [0n, 0n]);

  const remResult: SplitAllocation = allocateBpsSplit(10_000n, 'internal', [1n, 1n, 1n]);
  assert.equal(remResult.feeCents, 0n);
  assert.equal(remResult.netCents, 10_000n);
  assert.deepEqual(remResult.sharesCents, [3_334n, 3_333n, 3_333n]);
  assert.equal(remResult.feeCents + sumBigints(remResult.sharesCents), 10_000n);
});

test('test_bps_split_rejects_invalid_inputs', () => {
  assert.throws((): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'plus', []), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'prime', [1n, 0n]), RangeError);
  assert.throws((): SplitAllocation => allocateBpsSplit(100n, 'sovereign', [-5n, 2n]), RangeError);
});
