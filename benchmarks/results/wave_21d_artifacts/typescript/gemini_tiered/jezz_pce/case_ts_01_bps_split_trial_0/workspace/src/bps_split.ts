/**
 * Basis-point fee tiers for exact bigint fee-split allocation.
 */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/**
 * Exact basis-point denominator (10,000 bps = 100%).
 */
export const BPS_DENOMINATOR: bigint = 10_000n;

/**
 * Basis-point fee schedule per tier (35n, 20n, 10n, 3n, 0n bps).
 */
export const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

/**
 * Result of an exact bigint basis-point fee split allocation.
 */
export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

function sumValidatedWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (weight <= 0n) {
      throw new RangeError('all weights must be positive bigints');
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
  return baseShares.map((share: bigint): bigint => {
    if (remainder > 0n) {
      remainder -= 1n;
      return share + 1n;
    }
    return share;
  });
}

/**
 * Allocates grossCents into an exact basis-point fee and weighted net shares.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative');
  }
  const bps: bigint | undefined = FEE_TIER_BPS[tier];
  if (bps === undefined) {
    throw new RangeError('tier must be a valid FeeTier');
  }
  const totalWeight: bigint = sumValidatedWeights(weights);
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const sharesCents: readonly bigint[] = distributeNetCents(netCents, weights, totalWeight);
  return { feeCents, netCents, sharesCents };
}
