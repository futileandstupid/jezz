/**
 * Supported fee tiers for exact basis-point fee calculation.
 */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/**
 * Exact bigint fee and weighted share split allocation in cents.
 */
export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR: bigint = 10_000n;

const TIER_BPS_TABLE: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

function resolveTierBps(tier: FeeTier): bigint {
  if (!Object.prototype.hasOwnProperty.call(TIER_BPS_TABLE, tier)) {
    throw new RangeError(`Unsupported fee tier: ${String(tier)}`);
  }
  return TIER_BPS_TABLE[tier];
}

function validateAndSumWeights(weights: readonly bigint[]): bigint {
  if (!Array.isArray(weights) || weights.length === 0) {
    throw new RangeError('weights must be a non-empty array');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (typeof weight !== 'bigint' || weight <= 0n) {
      throw new RangeError('every weight must be a positive bigint');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

/**
 * Allocates gross cents across a fee tier and positive integer weights with exact bigint conservation.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (typeof grossCents !== 'bigint' || grossCents < 0n) {
    throw new RangeError('grossCents must be a non-negative bigint');
  }
  const bps: bigint = resolveTierBps(tier);
  const totalWeight: bigint = validateAndSumWeights(weights);

  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const baseShares: bigint[] = [];
  let allocatedCents: bigint = 0n;
  for (const weight of weights) {
    const share: bigint = (netCents * weight) / totalWeight;
    baseShares.push(share);
    allocatedCents += share;
  }

  let remainder: bigint = netCents - allocatedCents;
  const sharesCents: bigint[] = baseShares.map((share: bigint): bigint => {
    if (remainder > 0n) {
      remainder -= 1n;
      return share + 1n;
    }
    return share;
  });

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
