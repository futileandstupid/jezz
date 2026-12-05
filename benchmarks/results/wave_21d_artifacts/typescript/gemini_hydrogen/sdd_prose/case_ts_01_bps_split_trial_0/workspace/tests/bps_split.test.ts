import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

function assertConservation(
  grossCents: bigint,
  allocation: SplitAllocation,
  expectedWeightCount: number,
): void {
  assert.equal(allocation.sharesCents.length, expectedWeightCount);
  for (const share of allocation.sharesCents) {
    assert.ok(share >= 0n, `Expected non-negative share, got ${share}`);
  }
  const sharesSum = sumBigInts(allocation.sharesCents);
  assert.equal(sharesSum, allocation.netCents);
  assert.equal(allocation.feeCents + sharesSum, grossCents);
}

describe('allocateBpsSplit', () => {
  it('deducts retail fee and distributes even split with remainder prefix', () => {
    const result = allocateBpsSplit(10_000n, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [4_983n, 4_982n]);
    assertConservation(10_000n, result, 2);
  });

  it('distributes remainder prefix deterministically across multiple recipients', () => {
    const res100 = allocateBpsSplit(100n, 'internal', [1n, 1n, 1n]);
    assert.equal(res100.feeCents, 0n);
    assert.equal(res100.netCents, 100n);
    assert.deepEqual(res100.sharesCents, [34n, 33n, 33n]);
    assertConservation(100n, res100, 3);

    const res101 = allocateBpsSplit(101n, 'internal', [1n, 1n, 1n]);
    assert.equal(res101.feeCents, 0n);
    assert.equal(res101.netCents, 101n);
    assert.deepEqual(res101.sharesCents, [34n, 34n, 33n]);
    assertConservation(101n, res101, 3);

    const res1000 = allocateBpsSplit(1_000n, 'internal', [1n, 1n, 1n]);
    assert.deepEqual(res1000.sharesCents, [334n, 333n, 333n]);
    assertConservation(1_000n, res1000, 3);
  });

  it('handles asymmetric weights while conserving total cents', () => {
    const result = allocateBpsSplit(1_000n, 'prime', [1n, 2n, 3n]);
    assert.equal(result.feeCents, 1n);
    assert.equal(result.netCents, 999n);
    // 999 * 1 / 6 = 166, 999 * 2 / 6 = 333, 999 * 3 / 6 = 499; sum = 998, rem = 1
    assert.deepEqual(result.sharesCents, [167n, 333n, 499n]);
    assertConservation(1_000n, result, 3);
  });

  it('maps all five fee tiers to exact basis points', () => {
    const expectedFees: ReadonlyArray<readonly [FeeTier, bigint]> = [
      ['retail', 350n],
      ['plus', 200n],
      ['prime', 100n],
      ['sovereign', 30n],
      ['internal', 0n],
    ];

    for (const [tier, expectedFee] of expectedFees) {
      const result = allocateBpsSplit(100_000n, tier, [1n]);
      assert.equal(result.feeCents, expectedFee);
      assert.equal(result.netCents, 100_000n - expectedFee);
      assert.deepEqual(result.sharesCents, [result.netCents]);
      assertConservation(100_000n, result, 1);
    }
  });

  it('handles zero gross cents', () => {
    const result = allocateBpsSplit(0n, 'plus', [2n, 3n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
    assertConservation(0n, result, 2);
  });

  it('preserves exact precision for large bigint values beyond Number.MAX_SAFE_INTEGER', () => {
    const gross = 10_000_000_000_000_000_007n;
    const result = allocateBpsSplit(gross, 'sovereign', [3n, 7n, 11n]);
    assert.equal(result.feeCents, (gross * 3n) / 10_000n);
    assertConservation(gross, result, 3);
  });

  it('rejects negative grossCents', () => {
    assert.throws(() => allocateBpsSplit(-1n, 'retail', [1n]), RangeError);
  });

  it('rejects empty weights array', () => {
    assert.throws(() => allocateBpsSplit(1_000n, 'retail', []), RangeError);
  });

  it('rejects zero and negative weights', () => {
    assert.throws(() => allocateBpsSplit(1_000n, 'retail', [2n, 0n]), RangeError);
    assert.throws(() => allocateBpsSplit(1_000n, 'retail', [2n, -5n]), RangeError);
  });

  it('rejects unknown and prototype-property fee tiers', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'vip' as FeeTier, [1n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, '__proto__' as FeeTier, [1n]),
      RangeError,
    );
  });
});
