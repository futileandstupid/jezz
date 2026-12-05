import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('computes exact fees across all five fee tiers', () => {
    const cases: ReadonlyArray<readonly [FeeTier, bigint, bigint]> = [
      ['retail', 35n, 9_965n],
      ['plus', 20n, 9_980n],
      ['prime', 10n, 9_990n],
      ['sovereign', 3n, 9_997n],
      ['internal', 0n, 10_000n],
    ];

    for (const [tier, expectedFee, expectedNet] of cases) {
      const result = allocateBpsSplit(10_000n, tier, [1n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, expectedNet);
      assert.deepEqual(result.sharesCents, [expectedNet]);
      assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
    }
  });

  it('distributes remainder +1n to prefix for equal weights', () => {
    const result = allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [3_322n, 3_322n, 3_321n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes multi-cent remainder +1n to prefix for uneven weights', () => {
    const result = allocateBpsSplit(1_000n, 'internal', [1n, 2n, 4n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1_000n);
    assert.deepEqual(result.sharesCents, [143n, 286n, 571n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 1_000n);
  });

  it('truncates sub-unit fees toward zero', () => {
    const result = allocateBpsSplit(100n, 'retail', [2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [40n, 60n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 100n);
  });

  it('handles zero grossCents cleanly', () => {
    const result = allocateBpsSplit(0n, 'prime', [3n, 7n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('conserves exact cents for large bigint values beyond MAX_SAFE_INTEGER', () => {
    const grossCents = 90_071_992_547_409_931n;
    const weights: readonly bigint[] = [13n, 29n, 47n, 11n];
    const result = allocateBpsSplit(grossCents, 'plus', weights);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
  });

  it('rejects negative grossCents with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'retail', [1n]),
      RangeError,
    );
  });

  it('rejects empty weights with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', []),
      RangeError,
    );
  });

  it('rejects zero or negative weights with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', [2n, 0n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', [2n, -1n]),
      RangeError,
    );
  });

  it('rejects unknown runtime fee tiers with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'unknown' as unknown as FeeTier, [1n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'toString' as unknown as FeeTier, [1n]),
      RangeError,
    );
  });
});
