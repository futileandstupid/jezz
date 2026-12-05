/**
 * Basis-point fee tiers supported by the exact bigint fee-split allocator.
 */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/**
 * Exact bigint fee-split allocation result in integer cents.
 */
export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

/**
 * Basis-point fee rates per tier (parts per 10,000).
 */
export const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

/**
 * Denominator for basis-point arithmetic (100% = 10,000 bps).
 */
export const BPS_DENOMINATOR: bigint = 10_000n;

function validateAndSumWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must be non-empty');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (weight <= 0n) {
      throw new RangeError('all weights must be > 0n');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

/**
 * Allocate grossCents into a basis-point fee and weight-proportional net shares.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be >= 0n');
  }
  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError('tier must be a valid FeeTier');
  }
  const totalWeight: bigint = validateAndSumWeights(weights);
  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const baseShares: bigint[] = [];
  let allocatedBase: bigint = 0n;
  for (const weight of weights) {
    const baseShare: bigint = (netCents * weight) / totalWeight;
    baseShares.push(baseShare);
    allocatedBase += baseShare;
  }

  let remainder: bigint = netCents - allocatedBase;
  const sharesCents: bigint[] = [];
  for (const baseShare of baseShares) {
    if (remainder > 0n) {
      sharesCents.push(baseShare + 1n);
      remainder -= 1n;
    } else {
      sharesCents.push(baseShare);
    }
  }

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
