import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const val of values) {
    total += val;
  }
  return total;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly FeeTier[] = [
    'retail',
    'plus',
    'prime',
    'sovereign',
    'internal',
  ];
  const grossCases: readonly bigint[] = [
    0n,
    1n,
    99n,
    10_000n,
    12_345n,
    9_007_199_254_740_993n,
  ];
  const weightCases: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [3n, 5n, 2n],
    [100n, 200n, 300n, 400n],
  ];

  for (const tier of tiers) {
    for (const grossCents of grossCases) {
      for (const weights of weightCases) {
        const result: SplitAllocation = allocateBpsSplit(
          grossCents,
          tier,
          weights,
        );
        assert.equal(result.sharesCents.length, weights.length);
        assert.equal(result.feeCents + result.netCents, grossCents);
        assert.equal(sumBigInts(result.sharesCents), result.netCents);
        assert.equal(
          result.feeCents + sumBigInts(result.sharesCents),
          grossCents,
        );
      }
    }
  }

  const remainderCase: SplitAllocation = allocateBpsSplit(10n, 'internal', [
    1n,
    1n,
    1n,
  ]);
  assert.deepEqual(remainderCase.sharesCents, [4n, 3n, 3n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n, 2n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(100n, 'plus', []),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(100n, 'prime', [0n, 1n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(100n, 'sovereign', [2n, -5n]),
    RangeError,
  );
});
