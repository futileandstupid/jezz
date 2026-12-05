import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const val of values) {
    total += val;
  }
  return total;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly [FeeTier, bigint][] = [
    ['retail', 35n],
    ['plus', 20n],
    ['prime', 10n],
    ['sovereign', 3n],
    ['internal', 0n],
  ];
  const amounts: readonly bigint[] = [0n, 1n, 99n, 10_000n, 123_456_789_012_345_678_901n];
  const weightSets: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [3n, 5n, 7n],
    [10n, 20n, 30n, 40n],
  ];

  for (const [tier, bps] of tiers) {
    for (const grossCents of amounts) {
      for (const weights of weightSets) {
        const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
        const expectedFee: bigint = (grossCents * bps) / 10_000n;
        const expectedNet: bigint = grossCents - expectedFee;
        assert.equal(result.feeCents, expectedFee);
        assert.equal(result.netCents, expectedNet);
        assert.equal(result.sharesCents.length, weights.length);
        assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
      }
    }
  }

  const remainderCase: SplitAllocation = allocateBpsSplit(100n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(remainderCase.sharesCents, [34n, 33n, 33n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(100n, 'plus', []),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(100n, 'prime', [1n, 0n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(100n, 'sovereign', [2n, -5n]),
    RangeError,
  );
});
