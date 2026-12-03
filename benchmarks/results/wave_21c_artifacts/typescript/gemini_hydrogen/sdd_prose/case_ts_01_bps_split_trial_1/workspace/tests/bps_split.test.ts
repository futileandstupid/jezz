import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier } from '../src/bps_split.ts';

function sumBigInt(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const v of values) {
    total += v;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('computes exact pro-rata split with zero remainder', () => {
    const result = allocateBpsSplit(10_000n, 'retail', [1n, 2n, 2n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [1_993n, 3_986n, 3_986n]);
    assert.equal(result.feeCents + sumBigInt(result.sharesCents), 10_000n);
  });

  it('distributes remainder +1n to the first N shares', () => {
    const result = allocateBpsSplit(1_000n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1_000n);
    assert.deepEqual(result.sharesCents, [334n, 333n, 333n]);
    assert.equal(result.feeCents + sumBigInt(result.sharesCents), 1_000n);
  });

  it('applies correct basis-point fee across all FeeTier values', () => {
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    const grossCents = 100_000n;
    for (const [tier, expectedFee] of expectedFees) {
      const result = allocateBpsSplit(grossCents, tier, [1n]);
      const expectedNet = grossCents - expectedFee;
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assert.equal(result.feeCents + sumBigInt(result.sharesCents), grossCents);
    }
  });

  it('handles zero grossCents cleanly', () => {
    const result = allocateBpsSplit(0n, 'plus', [3n, 7n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('preserves exact bigint precision and conservation for large values', () => {
    const grossCents = 10_000_000_000_000_000_003n;
    const result = allocateBpsSplit(grossCents, 'sovereign', [1n, 3n, 5n]);
    assert.equal(result.feeCents + result.netCents, grossCents);
    assert.equal(sumBigInt(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInt(result.sharesCents), grossCents);
  });

  it('rejects negative grossCents with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'retail', [1n]),
      (err: unknown) => err instanceof RangeError && /non-negative/i.test(err.message),
    );
  });

  it('rejects empty weights array with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'prime', []),
      (err: unknown) => err instanceof RangeError && /empty/i.test(err.message),
    );
  });

  it('rejects zero or negative weights with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'prime', [2n, 0n, 3n]),
      (err: unknown) => err instanceof RangeError && /0n/.test(err.message),
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'prime', [2n, -1n]),
      (err: unknown) => err instanceof RangeError && /0n/.test(err.message),
    );
  });
});
