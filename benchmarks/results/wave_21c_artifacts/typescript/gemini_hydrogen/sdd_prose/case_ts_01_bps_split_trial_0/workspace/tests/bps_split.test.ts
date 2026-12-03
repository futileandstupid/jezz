import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('computes exact fees for all five fee tiers', () => {
    const gross = 10_000n;
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 35n],
      ['plus', 20n],
      ['prime', 10n],
      ['sovereign', 3n],
      ['internal', 0n],
    ];

    for (const [tier, expectedFee] of expectedFees) {
      const result: SplitAllocation = allocateBpsSplit(gross, tier, [1n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, gross - expectedFee);
      assert.deepEqual(result.sharesCents, [gross - expectedFee]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), gross);
    }
  });

  it('truncates sub-cent fee amounts toward zero', () => {
    const result: SplitAllocation = allocateBpsSplit(500n, 'sovereign', [1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 500n);
    assert.deepEqual(result.sharesCents, [500n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 500n);
  });

  it('applies +1n remainder prefix distribution for equal weights', () => {
    const result: SplitAllocation = allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [3_322n, 3_322n, 3_321n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('applies +1n remainder prefix distribution for unequal weights', () => {
    const resultOne: SplitAllocation = allocateBpsSplit(1_000n, 'internal', [1n, 2n, 3n]);
    assert.equal(resultOne.feeCents, 0n);
    assert.equal(resultOne.netCents, 1_000n);
    assert.deepEqual(resultOne.sharesCents, [167n, 333n, 500n]);
    assert.equal(resultOne.feeCents + sumBigInts(resultOne.sharesCents), 1_000n);

    const resultTwo: SplitAllocation = allocateBpsSplit(1_000n, 'internal', [1n, 2n, 4n]);
    assert.equal(resultTwo.feeCents, 0n);
    assert.equal(resultTwo.netCents, 1_000n);
    assert.deepEqual(resultTwo.sharesCents, [143n, 286n, 571n]);
    assert.equal(resultTwo.feeCents + sumBigInts(resultTwo.sharesCents), 1_000n);
  });

  it('handles zero grossCents cleanly', () => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'prime', [2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('preserves exact conservation for large bigint values', () => {
    const gross = 1_000_000_000_000_000_003n;
    const result: SplitAllocation = allocateBpsSplit(gross, 'plus', [3n, 5n, 7n]);
    const expectedFee = (gross * 20n) / 10_000n;
    assert.equal(result.feeCents, expectedFee);
    assert.equal(result.netCents, gross - expectedFee);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), gross);
  });

  it('rejects negative grossCents', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'plus', [1n]),
      RangeError,
    );
  });

  it('rejects empty weights array', () => {
    assert.throws(
      () => allocateBpsSplit(100n, 'plus', []),
      RangeError,
    );
  });

  it('rejects zero or negative weights', () => {
    assert.throws(
      () => allocateBpsSplit(100n, 'retail', [2n, 0n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(100n, 'retail', [2n, -1n]),
      RangeError,
    );
  });

  it('rejects invalid and prototype-polluting fee tiers', () => {
    assert.throws(
      () => allocateBpsSplit(100n, 'vip' as FeeTier, [1n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(100n, 'toString' as FeeTier, [1n]),
      RangeError,
    );
  });
});
