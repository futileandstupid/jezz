/**
 * Supported fee tiers for exact bigint basis-point fee splitting.
 */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/**
 * Basis-point denominator (100% = 10,000 bps) used for exact integer division.
 */
export const BPS_DENOMINATOR: bigint = 10_000n;

/**
 * Basis-point fee rates mapped by tier.
 */
export const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

/**
 * Exact bigint allocation result conserving grossCents across fee and weighted shares.
 */
export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

function sumAndValidateWeights(weights: readonly bigint[]): bigint {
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

function resolveTierBps(tier: FeeTier): bigint {
  if (!Object.prototype.hasOwnProperty.call(FEE_TIER_BPS, tier)) {
    throw new RangeError('unsupported fee tier');
  }
  return FEE_TIER_BPS[tier];
}

/**
 * Allocates grossCents into an exact bigint fee and weighted net shares,
 * distributing any integer-division remainder (+1n) across the prefix shares.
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
  const totalWeight: bigint = sumAndValidateWeights(weights);

  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = [];
  let distributed: bigint = 0n;
  for (const weight of weights) {
    const share: bigint = (netCents * weight) / totalWeight;
    shares.push(share);
    distributed += share;
  }

  let remainder: bigint = netCents - distributed;
  for (let i: number = 0; i < shares.length && remainder > 0n; i += 1) {
    const current: bigint | undefined = shares[i];
    if (current !== undefined) {
      shares[i] = current + 1n;
      remainder -= 1n;
    }
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
