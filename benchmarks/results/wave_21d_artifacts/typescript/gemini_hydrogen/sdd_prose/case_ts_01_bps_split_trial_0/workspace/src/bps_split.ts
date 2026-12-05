export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

/**
 * Deducts a tier-based basis-point fee from `grossCents` and distributes the
 * resulting `netCents` pro-rata across `weights` with deterministic `+1n`
 * remainder prefix distribution.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative');
  }

  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Unknown fee tier: ${String(tier)}`);
  }

  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  let totalWeight = 0n;
  for (const [index, weight] of weights.entries()) {
    if (weight <= 0n) {
      throw new RangeError(
        `All weights must be positive; received ${weight} at index ${index}`,
      );
    }
    totalWeight += weight;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = [];
  let allocatedSum = 0n;
  for (const weight of weights) {
    const baseShare: bigint = (netCents * weight) / totalWeight;
    shares.push(baseShare);
    allocatedSum += baseShare;
  }

  let remainder: bigint = netCents - allocatedSum;
  for (let i = 0; remainder > 0n && i < shares.length; i += 1) {
    const current = shares[i];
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
