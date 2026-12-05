import { test } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigints(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const v of values) {
    total += v;
  }
  return total;
}

test('test_bps_split_conserves_cents', (): void => {
  const tiers: readonly FeeTier[] = ['retail', 'plus', 'prime', 'sovereign', 'internal'];
  const expectedBps: Record<FeeTier, bigint> = {
    retail: 35n,
    plus: 20n,
    prime: 10n,
    sovereign: 3n,
    internal: 0n,
  };
  const grossCases: readonly bigint[] = [
    0n,
    1n,
    9999n,
    10_000n,
    123_456_789_012_345_678_901_234n,
  ];
  const weightCases: readonly (readonly bigint[])[] = [
    [1n],
    [1n, 1n, 1n],
    [3n, 5n, 2n],
    [100n, 200n, 300n, 400n],
  ];

  for (const tier of tiers) {
    const bps = expectedBps[tier];
    for (const grossCents of grossCases) {
      for (const weights of weightCases) {
        const result: SplitAllocation = allocateBpsSplit(grossCents, tier, weights);
        const expectedFee = (grossCents * bps) / 10_000n;
        const expectedNet = grossCents - expectedFee;
        assert.equal(result.feeCents, expectedFee);
        assert.equal(result.netCents, expectedNet);
        assert.equal(result.sharesCents.length, weights.length);
        assert.equal(result.feeCents + sumBigints(result.sharesCents), grossCents);
      }
    }
  }

  const remainderSplit: SplitAllocation = allocateBpsSplit(10n, 'internal', [1n, 1n, 1n]);
  assert.deepEqual(remainderSplit.sharesCents, [4n, 3n, 3n]);
});

test('test_bps_split_rejects_invalid_inputs', (): void => {
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(-1n, 'retail', [1n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(-100_000n, 'internal', [2n, 3n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(10_000n, 'plus', []),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(10_000n, 'prime', [0n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(10_000n, 'sovereign', [5n, 0n, 2n]),
    RangeError,
  );
  assert.throws(
    (): SplitAllocation => allocateBpsSplit(10_000n, 'retail', [5n, -3n]),
    RangeError,
  );
});
