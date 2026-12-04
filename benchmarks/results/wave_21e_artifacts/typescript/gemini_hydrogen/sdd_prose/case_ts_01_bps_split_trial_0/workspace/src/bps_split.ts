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
  for (let i = 0; i < weights.length; i += 1) {
    const weight = weights[i];
    if (weight === undefined || weight <= 0n) {
      throw new RangeError(`weights[${i}] must be positive`);
    }
    totalWeight += weight;
  }

  const bps = FEE_TIER_BPS[tier];
  const feeCents = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents = grossCents - feeCents;

  const shares: bigint[] = [];
  let allocatedCents = 0n;
  for (const weight of weights) {
    const baseShare = (netCents * weight) / totalWeight;
    shares.push(baseShare);
    allocatedCents += baseShare;
  }

  const remainder = Number(netCents - allocatedCents);
  for (let i = 0; i < remainder; i += 1) {
    const current = shares[i];
    if (current !== undefined) {
      shares[i] = current + 1n;
    }
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
