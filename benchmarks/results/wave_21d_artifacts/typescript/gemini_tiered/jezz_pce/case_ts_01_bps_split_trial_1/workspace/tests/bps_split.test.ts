import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigints(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

function assertSplitConserves(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
  const sharesSum: bigint = sumBigints(result.sharesCents);
  assert.equal(result.sharesCents.length, weights.length);
  assert.equal(sharesSum, result.netCents);
  assert.equal(result.feeCents + sharesSum, grossCents);
  return result;
}

test('test_bps_split_conserves_cents', () => {
  const tiers: readonly FeeTier[] = ['retail', 'plus', 'prime', 'sovereign', 'internal'];
  const grossSamples: readonly bigint[] = [
    0n,
    1n,
    99n,
    10_000n,
    10_007n,
    9_007_199_254_740_993n,
    123_456_789_012_345_678_901n,
  ];
  const weightSamples: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [1n, 2n, 3n, 5n],
  ];

  for (const tier of tiers) {
    for (const grossCents of grossSamples) {
      for (const weights of weightSamples) {
        assertSplitConserves(grossCents, tier, weights);
      }
    }
  }

  const retailExact: SplitAllocation = assertSplitConserves(10_000n, 'retail', [1n, 1n]);
  assert.equal(retailExact.feeCents, 35n);
  assert.equal(retailExact.netCents, 9_965n);
  assert.deepEqual(retailExact.sharesCents, [4_983n, 4_982n]);

  const internalExact: SplitAllocation = assertSplitConserves(100n, 'internal', [1n, 2n]);
  assert.equal(internalExact.feeCents, 0n);
  assert.equal(internalExact.netCents, 100n);
  assert.deepEqual(internalExact.sharesCents, [34n, 66n]);
});

test('test_bps_split_rejects_invalid_inputs', () => {
  assert.throws(
    () => allocateBpsSplit(-1n, 'retail', [1n]),
    RangeError,
  );
  assert.throws(
    () => allocateBpsSplit(-10_000n, 'internal', [1n, 2n]),
    RangeError,
  );
  assert.throws(
    () => allocateBpsSplit(10_000n, 'plus', []),
    RangeError,
  );
  assert.throws(
    () => allocateBpsSplit(10_000n, 'prime', [0n]),
    RangeError,
  );
  assert.throws(
    () => allocateBpsSplit(10_000n, 'sovereign', [1n, 0n]),
    RangeError,
  );
  assert.throws(
    () => allocateBpsSplit(10_000n, 'retail', [-1n]),
    RangeError,
  );
  assert.throws(
    () => allocateBpsSplit(10_000n, 'retail', [2n, -5n, 3n]),
    RangeError,
  );
});
