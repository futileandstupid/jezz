import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  allocateBpsSplit,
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
    10_001n,
    9_007_199_254_740_993n,
    123_456_789_012_345_678_901n,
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
        const result: SplitAllocation = allocateBpsSplit(
          grossCents,
          tier,
          weights,
        );
        const totalShares: bigint = sumBigInts(result.sharesCents);
        assert.equal(result.sharesCents.length, weights.length);
        assert.equal(result.feeCents + result.netCents, grossCents);
        assert.equal(totalShares, result.netCents);
        assert.equal(result.feeCents + totalShares, grossCents);
      }
    }
  }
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
    (): SplitAllocation => allocateBpsSplit(100n, 'sovereign', [2n, -3n]),
    RangeError,
  );
});
