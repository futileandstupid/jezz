import { describe, it } from 'node:test';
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

function assertConservation(
  grossCents: bigint,
  allocation: SplitAllocation,
  expectedLength: number,
): void {
  assert.equal(allocation.sharesCents.length, expectedLength);
  assert.equal(sumBigInts(allocation.sharesCents), allocation.netCents);
  assert.equal(allocation.feeCents + allocation.netCents, grossCents);
  assert.equal(
    allocation.feeCents + sumBigInts(allocation.sharesCents),
    grossCents,
  );
}

describe('allocateBpsSplit', () => {
  it('applies exact basis points for all five fee tiers', () => {
    const grossCents: bigint = 1_000_000n;
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 3_500n],
      ['plus', 2_000n],
      ['prime', 1_000n],
      ['sovereign', 300n],
      ['internal', 0n],
    ];

    for (const [tier, expectedFee] of expectedFees) {
      const result: SplitAllocation = allocateBpsSplit(grossCents, tier, [1n]);
      const expectedNet: bigint = grossCents - expectedFee;
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assertConservation(grossCents, result, 1);
    }
  });

  it('truncates sub-basis-point fees using floor division', () => {
    const result: SplitAllocation = allocateBpsSplit(100n, 'retail', [1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [100n]);
    assertConservation(100n, result, 1);
  });

  it('splits retail tier evenly with 1n remainder on prefix', () => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [4_983n, 4_982n]);
    assertConservation(10_000n, result, 2);
  });

  it('distributes single-cent remainder across prefix', () => {
    const result: SplitAllocation = allocateBpsSplit(100n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [34n, 33n, 33n]);
    assertConservation(100n, result, 3);
  });

  it('distributes multi-cent remainder across prefix', () => {
    const result: SplitAllocation = allocateBpsSplit(101n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 101n);
    assert.deepEqual(result.sharesCents, [34n, 34n, 33n]);
    assertConservation(101n, result, 3);
  });

  it('preserves exact conservation with non-uniform weights', () => {
    const result: SplitAllocation = allocateBpsSplit(123_456n, 'prime', [5n, 3n, 2n]);
    assert.equal(result.feeCents, 123n);
    assert.equal(result.netCents, 123_333n);
    assert.deepEqual(result.sharesCents, [61_667n, 37_000n, 24_666n]);
    assertConservation(123_456n, result, 3);
  });

  it('returns all-zero allocation when grossCents is 0n', () => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'plus', [2n, 5n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
    assertConservation(0n, result, 2);
  });

  it('maintains exact precision for bigint values beyond Number.MAX_SAFE_INTEGER', () => {
    const grossCents: bigint = 90_071_992_547_409_930_001n;
    const weights: readonly bigint[] = [7n, 11n, 13n];
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'sovereign', weights);
    assertConservation(grossCents, result, 3);
  });

  it('does not mutate frozen caller weights array', () => {
    const weights: readonly bigint[] = Object.freeze([1n, 2n, 3n]);
    const result: SplitAllocation = allocateBpsSplit(1_000n, 'retail', weights);
    assert.deepEqual(weights, [1n, 2n, 3n]);
    assertConservation(1_000n, result, 3);
  });

  it('throws RangeError for negative grossCents', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'retail', [1n]),
      (err: unknown): boolean =>
        err instanceof RangeError && err.message.includes('non-negative'),
    );
  });

  it('throws RangeError for empty weights array', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', []),
      (err: unknown): boolean =>
        err instanceof RangeError && err.message.includes('non-empty'),
    );
  });

  it('throws RangeError for zero or negative weight', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'plus', [2n, 0n, 3n]),
      (err: unknown): boolean =>
        err instanceof RangeError && err.message.includes('strictly positive'),
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'plus', [2n, -1n]),
      (err: unknown): boolean =>
        err instanceof RangeError && err.message.includes('strictly positive'),
    );
  });

  it('throws RangeError for unknown tier or Object.prototype key at runtime', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'enterprise' as FeeTier, [1n]),
      (err: unknown): boolean =>
        err instanceof RangeError && err.message.includes('Unknown fee tier'),
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]),
      (err: unknown): boolean =>
        err instanceof RangeError && err.message.includes('Unknown fee tier'),
    );
  });
});
