/**
 * Supported basis-point fee tiers for exact bigint split allocation.
 */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/**
 * Exact bigint allocation result conserving gross cents across fee and shares.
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

function resolveTierBps(tier: FeeTier): bigint {
  if (!Object.prototype.hasOwnProperty.call(TIER_BPS, tier)) {
    throw new RangeError(`Unsupported fee tier: ${String(tier)}`);
  }
  return TIER_BPS[tier];
}

function sumValidatedWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (weight <= 0n) {
      throw new RangeError('every weight must be > 0n');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

/**
 * Allocate gross cents into an exact fee and weighted shares conserving total cents.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be >= 0n');
  }
  const bps: bigint = resolveTierBps(tier);
  const totalWeight: bigint = sumValidatedWeights(weights);

  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const sharesCents: bigint[] = [];
  let allocatedNet: bigint = 0n;
  for (const weight of weights) {
    const baseShare: bigint = (netCents * weight) / totalWeight;
    sharesCents.push(baseShare);
    allocatedNet += baseShare;
  }

  const remainder: bigint = netCents - allocatedNet;
  for (let idx: number = 0; BigInt(idx) < remainder; idx += 1) {
    const current: bigint | undefined = sharesCents[idx];
    if (current !== undefined) {
      sharesCents[idx] = current + 1n;
    }
  }

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
