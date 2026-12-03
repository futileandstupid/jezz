import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { allocateBpsSplit, type FeeTier } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

describe('allocateBpsSplit', () => {
  it('computes retail tier fee with exact pro-rata split and prefix remainder', () => {
    const result = allocateBpsSplit(10_000n, 'retail', [1n, 3n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [2_492n, 7_473n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 10_000n);
  });

  it('distributes single-unit remainder to the first recipient', () => {
    const result = allocateBpsSplit(1_000n, 'internal', [1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1_000n);
    assert.deepEqual(result.sharesCents, [334n, 333n, 333n]);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), 1_000n);
  });

  it('distributes multi-unit remainder across the prefix of recipients', () => {
    const result = allocateBpsSplit(1_000n, 'internal', [1n, 1n, 1n, 1n, 1n, 1n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1_000n);
    assert.deepEqual(result.sharesCents, [167n, 167n, 167n, 167n, 166n, 166n]);
    assert.equal(sumBigInts(result.sharesCents), 1_000n);
  });

  it('applies exact basis-point rates for all fee tiers', () => {
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    const grossCents: bigint = 100_000n;
    for (const [tier, expectedFee] of expectedFees) {
      const result = allocateBpsSplit(grossCents, tier, [1n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, grossCents - expectedFee);
      assert.deepEqual(result.sharesCents, [grossCents - expectedFee]);
    }
  });

  it('handles zero gross cents', () => {
    const result = allocateBpsSplit(0n, 'plus', [2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
  });

  it('conserves cents for large bigint values beyond Number.MAX_SAFE_INTEGER', () => {
    const grossCents: bigint = 90_071_992_547_409_931n;
    const result = allocateBpsSplit(grossCents, 'sovereign', [3n, 7n]);
    assert.equal(result.sharesCents.length, 2);
    assert.equal(result.feeCents + sumBigInts(result.sharesCents), grossCents);
    assert.equal(sumBigInts(result.sharesCents), result.netCents);
  });

  it('rejects negative grossCents with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'retail', [1n]),
      RangeError,
    );
  });

  it('rejects empty weights array with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'prime', []),
      RangeError,
    );
  });

  it('rejects zero or negative weights with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'prime', [2n, 0n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'prime', [2n, -5n]),
      RangeError,
    );
  });

  it('rejects invalid runtime tiers including prototype keys with Error', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'vip' as FeeTier, [1n]),
      Error,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]),
      Error,
    );
  });
});
