import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  FEE_TIER_BPS,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly FeeTier[] = ['retail', 'plus', 'prime', 'sovereign', 'internal'];
  const amounts: readonly bigint[] = [0n, 1n, 999n, 10_000n, 1_000_003n, 9_007_199_254_740_993n];
  const weightSets: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n],
    [1n, 2n, 3n],
    [17n, 29n, 43n, 11n],
  ];

  for (const tier of tiers) {
    for (const grossCents of amounts) {
      for (const weights of weightSets) {
        const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
        const expectedFee: bigint = (grossCents * FEE_TIER_BPS[tier]) / 10_000n;
        const expectedNet: bigint = grossCents - expectedFee;
        assert.equal(result.feeCents, expectedFee);
        assert.equal(result.netCents, expectedNet);
        assert.equal(result.sharesCents.length, weights.length);
        assert.equal(sumBigInts(result.sharesCents), expectedNet);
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
    (): SplitAllocation => allocateBpsSplit(1_000n, 'plus', []),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [1n, 0n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(1_000n, 'sovereign', [2n, -3n]),
    RangeError,
  );
});
