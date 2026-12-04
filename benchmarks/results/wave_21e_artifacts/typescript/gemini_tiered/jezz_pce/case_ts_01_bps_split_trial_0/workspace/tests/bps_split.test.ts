import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

function sumBigints(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly FeeTier[] = ['retail', 'plus', 'prime', 'sovereign', 'internal'];
  const expectedBps: Readonly<Record<FeeTier, bigint>> = {
    retail: 35n,
    plus: 20n,
    prime: 10n,
    sovereign: 3n,
    internal: 0n,
  };
  const amounts: readonly bigint[] = [
    0n,
    1n,
    999n,
    10_000n,
    10_001n,
    9_007_199_254_740_995n,
  ];
  const weightSets: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [3n, 2n, 5n],
  ];

  for (const tier of tiers) {
    for (const grossCents of amounts) {
      for (const weights of weightSets) {
        const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
        const expectedFee: bigint = (grossCents * expectedBps[tier]) / 10_000n;
        assert.equal(result.feeCents, expectedFee);
        assert.equal(result.netCents, grossCents - expectedFee);
        assert.equal(result.sharesCents.length, weights.length);
        assert.equal(sumBigints(result.sharesCents), result.netCents);
        assert.equal(result.feeCents + sumBigints(result.sharesCents), grossCents);
      }
    }
  }

  const remainderCheck: SplitAllocation = allocateBpsSplit(10n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(remainderCheck.sharesCents, [4n, 3n, 3n]);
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
    (): SplitAllocation => allocateBpsSplit(100n, 'prime', [1n, 0n, 2n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(100n, 'sovereign', [2n, -5n]),
    RangeError,
  );
});
