/**
 * Fee tier identifiers for basis-point fee calculation.
 */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/**
 * Exact bigint allocation result of a basis-point fee split.
 */
export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR: bigint = 10_000n;

const TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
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

function distributeNetCents(
  netCents: bigint,
  weights: readonly bigint[],
  totalWeight: bigint,
): readonly bigint[] {
  if (totalWeight <= 0n) {
    throw new RangeError('totalWeight must be positive');
  }
  const baseShares: bigint[] = [];
  let allocated: bigint = 0n;
  for (const weight of weights) {
    const share: bigint = (netCents * weight) / totalWeight;
    baseShares.push(share);
    allocated += share;
  }
  let remainder: bigint = netCents - allocated;
  const finalShares: bigint[] = [];
  for (const share of baseShares) {
    if (remainder > 0n) {
      finalShares.push(share + 1n);
      remainder -= 1n;
    } else {
      finalShares.push(share);
    }
  }
  return finalShares;
}

/**
 * Allocate grossCents across a basis-point fee tier and positive integer weights.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative');
  }
  if (!Object.hasOwn(TIER_BPS, tier)) {
    throw new RangeError('unknown fee tier');
  }
  const totalWeight: bigint = sumPositiveWeights(weights);
  const feeCents: bigint = (grossCents * TIER_BPS[tier]) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const sharesCents: readonly bigint[] = distributeNetCents(netCents, weights, totalWeight);
  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
