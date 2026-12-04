import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { allocateBpsSplit, type FeeTier, type SplitAllocation } from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (const value of values) {
    total += value;
  }
  return total;
}

function assertConserved(grossCents: bigint, result: SplitAllocation): void {
  const sharesTotal: bigint = sumBigInts(result.sharesCents);
  assert.equal(sharesTotal, result.netCents);
  assert.equal(result.feeCents + sharesTotal, grossCents);
}

describe('allocateBpsSplit', () => {
  it('computes exact fee and net cents across all five FeeTier values', () => {
    const cases: readonly { readonly tier: FeeTier; readonly expectedFee: bigint }[] = [
      { tier: 'retail', expectedFee: 3_500n },
      { tier: 'plus', expectedFee: 2_000n },
      { tier: 'prime', expectedFee: 1_000n },
      { tier: 'sovereign', expectedFee: 300n },
      { tier: 'internal', expectedFee: 0n },
    ];

    const grossCents: bigint = 1_000_000n;
    for (const testCase of cases) {
      const result: SplitAllocation = allocateBpsSplit(grossCents, testCase.tier, [1n]);
      assert.equal(result.feeCents, testCase.expectedFee);
      assert.equal(result.netCents, grossCents - testCase.expectedFee);
      assert.deepEqual(result.sharesCents, [grossCents - testCase.expectedFee]);
      assertConserved(grossCents, result);
    }
  });

  it('distributes +1n remainder prefix for retail even weights with odd net cents', () => {
    const grossCents: bigint = 10_000n;
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'retail', [1n, 1n]);
    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [4_983n, 4_982n]);
    assertConserved(grossCents, result);
  });

  it('distributes +1n remainder prefix across three equal weights', () => {
    const resultOneRem: SplitAllocation = allocateBpsSplit(100n, 'internal', [1n, 1n, 1n]);
    assert.equal(resultOneRem.feeCents, 0n);
    assert.equal(resultOneRem.netCents, 100n);
    assert.deepEqual(resultOneRem.sharesCents, [34n, 33n, 33n]);
    assertConserved(100n, resultOneRem);

    const resultTwoRem: SplitAllocation = allocateBpsSplit(101n, 'internal', [1n, 1n, 1n]);
    assert.equal(resultTwoRem.feeCents, 0n);
    assert.equal(resultTwoRem.netCents, 101n);
    assert.deepEqual(resultTwoRem.sharesCents, [34n, 34n, 33n]);
    assertConserved(101n, resultTwoRem);
  });

  it('distributes multi-cent remainder across unequal weights', () => {
    const grossCents: bigint = 100n;
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'internal', [1n, 1n, 2n, 3n]);
    assert.deepEqual(result.sharesCents, [15n, 15n, 28n, 42n]);
    assertConserved(grossCents, result);
  });

  it('handles zero grossCents', () => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'plus', [3n, 7n]);
    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
    assertConserved(0n, result);
  });

  it('preserves exact precision for large bigint values beyond Number.MAX_SAFE_INTEGER', () => {
    const grossCents: bigint = 10n ** 24n + 7n;
    const result: SplitAllocation = allocateBpsSplit(grossCents, 'sovereign', [3n, 5n, 11n]);
    assertConserved(grossCents, result);
    assert.equal(result.sharesCents.length, 3);
  });

  it('rejects negative grossCents with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(-1n, 'retail', [1n]),
      RangeError,
    );
  });

  it('rejects empty weights array with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', []),
      RangeError,
    );
  });

  it('rejects zero or negative weights in any position with RangeError', () => {
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', [2n, 0n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', [0n, 2n]),
      RangeError,
    );
    assert.throws(
      () => allocateBpsSplit(1_000n, 'retail', [2n, -5n]),
      RangeError,
    );
  });

  it('rejects unknown runtime fee tier with RangeError', () => {
    const invalidTier: FeeTier = 'gold' as unknown as FeeTier;
    assert.throws(
      () => allocateBpsSplit(1_000n, invalidTier, [1n]),
      RangeError,
    );
  });
});
