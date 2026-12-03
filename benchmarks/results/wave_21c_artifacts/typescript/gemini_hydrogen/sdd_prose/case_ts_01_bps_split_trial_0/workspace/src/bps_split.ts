export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR: bigint = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

/**
 * Computes an exact basis-point platform fee and distributes the remaining net
 * cents pro-rata across positive weights using deterministic +1n prefix rounding.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative (>= 0n).');
  }
  if (typeof tier !== 'string' || !Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Unsupported fee tier: ${String(tier)}.`);
  }
  if (weights.length === 0) {
    throw new RangeError('weights must contain at least one element.');
  }

  let totalWeight = 0n;
  for (let i = 0; i < weights.length; i += 1) {
    const weight: bigint = weights[i];
    if (weight <= 0n) {
      throw new RangeError(`weights[${i}] must be strictly positive (> 0n), received ${weight}.`);
    }
    totalWeight += weight;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = [];
  let distributed = 0n;
  for (let i = 0; i < weights.length; i += 1) {
    const baseShare: bigint = (netCents * weights[i]) / totalWeight;
    shares.push(baseShare);
    distributed += baseShare;
  }

  const remainder: bigint = netCents - distributed;
  const remainderCount: number = Number(remainder);
  for (let i = 0; i < remainderCount; i += 1) {
    shares[i] += 1n;
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
