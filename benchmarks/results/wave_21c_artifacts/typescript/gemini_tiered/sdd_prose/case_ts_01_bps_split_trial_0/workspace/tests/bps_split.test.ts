import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  allocateBpsSplit,
  type FeeTier,
  type SplitAllocation,
} from '../src/bps_split.ts';

function sumBigInts(values: readonly bigint[]): bigint {
  let total: bigint = 0n;
  for (let i: number = 0; i < values.length; i += 1) {
    total += values[i];
  }
  return total;
}

function assertConservationInvariants(
  grossCents: bigint,
  allocation: SplitAllocation,
): void {
  assert.ok(allocation.feeCents >= 0n, 'feeCents must be non-negative');
  assert.ok(allocation.netCents >= 0n, 'netCents must be non-negative');
  assert.equal(
    allocation.feeCents + allocation.netCents,
    grossCents,
    'feeCents + netCents must equal grossCents',
  );
  assert.equal(
    sumBigInts(allocation.sharesCents),
    allocation.netCents,
    'sum(sharesCents) must equal netCents',
  );
  assert.equal(
    allocation.feeCents + sumBigInts(allocation.sharesCents),
    grossCents,
    'feeCents + sum(sharesCents) must equal grossCents',
  );
  for (let i: number = 0; i < allocation.sharesCents.length; i += 1) {
    assert.ok(
      allocation.sharesCents[i] >= 0n,
      `share at index ${i} must be non-negative`,
    );
  }
}

describe('allocateBpsSplit', (): void => {
  it('applies exact basis points for all five fee tiers', (): void => {
    const grossCents: bigint = 100_000n;
    const weights: readonly bigint[] = [1n];
    const cases: readonly { tier: FeeTier; feeCents: bigint; netCents: bigint }[] = [
      { tier: 'retail', feeCents: 350n, netCents: 99_650n },
      { tier: 'plus', feeCents: 200n, netCents: 99_800n },
      { tier: 'prime', feeCents: 100n, netCents: 99_900n },
      { tier: 'sovereign', feeCents: 30n, netCents: 99_970n },
      { tier: 'internal', feeCents: 0n, netCents: 100_000n },
    ];

    for (const testCase of cases) {
      const result: SplitAllocation = allocateBpsSplit(
        grossCents,
        testCase.tier,
        weights,
      );
      assert.equal(result.feeCents, testCase.feeCents);
      assert.equal(result.netCents, testCase.netCents);
      assert.deepEqual(result.sharesCents, [testCase.netCents]);
      assertConservationInvariants(grossCents, result);
    }
  });

  it('distributes remainder cents to the leading prefix for equal weights', (): void => {
    const grossCents: bigint = 10_000n;
    const result: SplitAllocation = allocateBpsSplit(
      grossCents,
      'retail',
      [1n, 1n, 1n],
    );

    assert.equal(result.feeCents, 35n);
    assert.equal(result.netCents, 9_965n);
    assert.deepEqual(result.sharesCents, [3_322n, 3_322n, 3_321n]);
    assertConservationInvariants(grossCents, result);
  });

  it('distributes remainder cents to the leading prefix for unequal weights', (): void => {
    const grossCents: bigint = 1_000n;
    const result: SplitAllocation = allocateBpsSplit(
      grossCents,
      'internal',
      [1n, 2n, 4n],
    );

    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 1_000n);
    assert.deepEqual(result.sharesCents, [143n, 286n, 571n]);
    assertConservationInvariants(grossCents, result);
  });

  it('does not mutate the caller weights array', (): void => {
    const weights: bigint[] = [2n, 3n, 5n];
    const snapshot: readonly bigint[] = [...weights];

    const result: SplitAllocation = allocateBpsSplit(50_000n, 'plus', weights);

    assert.deepEqual(weights, snapshot);
    assertConservationInvariants(50_000n, result);
  });

  it('handles zero gross cents', (): void => {
    const result: SplitAllocation = allocateBpsSplit(0n, 'retail', [3n, 7n]);

    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 0n);
    assert.deepEqual(result.sharesCents, [0n, 0n]);
    assertConservationInvariants(0n, result);
  });

  it('truncates integer fee to zero on small gross amounts while conserving cents', (): void => {
    const grossCents: bigint = 100n;
    const result: SplitAllocation = allocateBpsSplit(
      grossCents,
      'retail',
      [1n, 1n, 1n],
    );

    assert.equal(result.feeCents, 0n);
    assert.equal(result.netCents, 100n);
    assert.deepEqual(result.sharesCents, [34n, 33n, 33n]);
    assertConservationInvariants(grossCents, result);
  });

  it('preserves full bigint precision above Number.MAX_SAFE_INTEGER', (): void => {
    const grossCents: bigint = 100_000_000_000_000_000_000_001n;
    const result: SplitAllocation = allocateBpsSplit(
      grossCents,
      'sovereign',
      [1n, 2n, 3n],
    );

    const expectedFee: bigint = (grossCents * 3n) / 10_000n;
    const expectedNet: bigint = grossCents - expectedFee;

    assert.equal(result.feeCents, expectedFee);
    assert.equal(result.netCents, expectedNet);
    assert.equal(result.sharesCents.length, 3);
    assertConservationInvariants(grossCents, result);
  });

  it('throws RangeError for negative grossCents', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(-1n, 'plus', [1n]),
      RangeError,
    );
  });

  it('throws RangeError for empty weights array', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', []),
      RangeError,
    );
  });

  it('throws RangeError for zero or negative weight', (): void => {
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [2n, 0n, 3n]),
      RangeError,
    );
    assert.throws(
      (): SplitAllocation => allocateBpsSplit(1_000n, 'prime', [2n, -1n]),
      RangeError,
    );
  });

  it('throws RangeError for unknown or prototype-key fee tiers at runtime', (): void => {
    assert.throws(
      (): SplitAllocation =>
        allocateBpsSplit(1_000n, 'vip' as FeeTier, [1n]),
      RangeError,
    );
    assert.throws(
      (): SplitAllocation =>
        allocateBpsSplit(1_000n, 'toString' as FeeTier, [1n]),
      RangeError,
    );
  });
});
