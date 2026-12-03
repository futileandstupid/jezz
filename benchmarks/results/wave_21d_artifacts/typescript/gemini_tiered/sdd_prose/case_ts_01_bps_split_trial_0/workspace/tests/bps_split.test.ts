import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', (): void => {
  it('applies exact basis-point rates for all five fee tiers', (): void => {
    const expectedFees: readonly (readonly [FeeTier, bigint])[] = [
      ['retail', 35n],
      ['plus', 20n],
      ['prime', 10n],
      ['sovereign', 3n],
      ['internal', 0n],
    ];

    for (const [tier, expectedFee] of expectedFees) {
      const result: SplitAllocation = allocateBpsSplit(10_000n, tier, [1n]);
      assert.strictEqual(result.feeCents, expectedFee);
      assert.strictEqual(result.netCents, 10_000n - expectedFee);
      assert.deepStrictEqual(result.sharesCents, [10_000n - expectedFee]);
    }
  });

  it('computes retail tier split with single-cent prefix remainder', (): void => {
    const result: SplitAllocation = allocateBpsSplit(100_000n, 'retail', [1n, 3n]);
    assert.strictEqual(result.feeCents, 350n);
    assert.strictEqual(result.netCents, 99_650n);
    assert.deepStrictEqual(result.sharesCents, [24_913n, 74_737n]);
    assert.strictEqual(result.feeCents + sumBigInts(result.sharesCents), 100_000n);
  });

  it('distributes 1-cent remainder across equal weights to leading share', (): void => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'internal', [1n, 1n, 1n]);
    assert.strictEqual(result.feeCents, 0n);
    assert.strictEqual(result.netCents, 10_000n);
    assert.deepStrictEqual(result.sharesCents, [3_334n, 3_333n, 3_333n]);
    assert.strictEqual(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes multiple remainder cents to the leading prefix', (): void => {
    const result: SplitAllocation = allocateBpsSplit(10n, 'internal', [1n, 1n, 1n, 1n]);
    assert.strictEqual(result.feeCents, 0n);
    assert.strictEqual(result.netCents, 10n);
    assert.deepStrictEqual(result.sharesCents, [3n, 3n, 2n, 2n]);
    assert.strictEqual(sumBigInts(result.sharesCents), 10n);
  });

  it('handles zero grossCents by returning zero fee, net, and shares', (): void => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'prime', [2n, 5n, 3n]);
    assert.strictEqual(result.feeCents, 0n);
    assert.strictEqual(result.netCents, 0n);
    assert.deepStrictEqual(result.sharesCents, [0n, 0n, 0n]);
  });

  it('preserves exact bigint precision beyond Number.MAX_SAFE_INTEGER', (): void => {
    const grossCents: bigint = 10_000_000_000_000_000_000_001n;
    const weights: readonly bigint[] = [1n, 2n, 4n];
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'sovereign', weights);

    assert.strictEqual(result.sharesCents.length, weights.length);
    assert.strictEqual(sumBigInts(result.sharesCents), result.netCents);
    assert.strictEqual(result.feeCents + sumBigInts(result.sharesCents), grossCents);
  });

  it('does not mutate the caller-supplied weights array', (): void => {
    const weights: bigint[] = [2n, 3n, 5n];
    const snapshot: readonly bigint[] = [...weights];
    allocateBpsSplit(12_345n, 'plus', weights);
    assert.deepStrictEqual(weights, snapshot);
  });

  it('throws RangeError for negative grossCents', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(-1n, 'plus', [1n]),
      (err: unknown): boolean => err instanceof RangeError && /non-negative/.test(err.message),
    );
  });

  it('throws RangeError for empty weights array', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'retail', []),
      (err: unknown): boolean => err instanceof RangeError && /at least one/.test(err.message),
    );
  });

  it('throws RangeError for zero or negative weight', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'retail', [2n, 0n, 3n]),
      (err: unknown): boolean => err instanceof RangeError && /weights\[1\]/.test(err.message),
    );
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'retail', [2n, -5n]),
      (err: unknown): boolean => err instanceof RangeError && /weights\[1\]/.test(err.message),
    );
  });

  it('throws RangeError for unknown runtime tier or prototype-chain key', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'enterprise' as unknown as FeeTier, [1n]),
      (err: unknown): boolean => err instanceof RangeError && /Unknown fee tier/.test(err.message),
    );
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'toString' as unknown as FeeTier, [1n]),
      (err: unknown): boolean => err instanceof RangeError && /Unknown fee tier/.test(err.message),
    );
  });
});
