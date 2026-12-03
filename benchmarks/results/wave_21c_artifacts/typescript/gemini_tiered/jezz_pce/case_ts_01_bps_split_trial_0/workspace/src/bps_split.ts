/**
 * Phase III data and type contracts for exact bigint basis-point fee splitting.
 */

export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export const BPS_DENOMINATOR: bigint = 10_000n;

export const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must be non-empty');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (weight <= 0n) {
      throw new RangeError('all weights must be positive');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

/**
 * Allocate grossCents across a fee tier and positive integer weights with exact bigint conservation.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative');
  }
  if (!Object.prototype.hasOwnProperty.call(FEE_TIER_BPS, tier)) {
    throw new RangeError('tier must be a valid FeeTier');
  }
  const totalWeight: bigint = sumPositiveWeights(weights);
  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const baseShares: bigint[] = [];
  let allocatedNet: bigint = 0n;
  for (const weight of weights) {
    const baseShare: bigint = (netCents * weight) / totalWeight;
    baseShares.push(baseShare);
    allocatedNet += baseShare;
  }

  const remainder: bigint = netCents - allocatedNet;
  const sharesCents: bigint[] = [];
  for (let i: number = 0; i < baseShares.length; i += 1) {
    const share: bigint = baseShares[i] ?? 0n;
    sharesCents.push(BigInt(i) < remainder ? share + 1n : share);
  }

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
