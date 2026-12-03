export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR: bigint = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
});

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(`grossCents must be non-negative, received ${grossCents}`);
  }

  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Invalid fee tier: ${String(tier)}`);
  }

  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint = weights[i];
    if (weight <= 0n) {
      throw new RangeError(`weights[${i}] must be strictly positive, received ${weight}`);
    }
    totalWeight += weight;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = new Array<bigint>(weights.length);
  let allocatedSum: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const baseShare: bigint = (netCents * weights[i]) / totalWeight;
    shares[i] = baseShare;
    allocatedSum += baseShare;
  }

  let remainder: bigint = netCents - allocatedSum;
  for (let i: number = 0; remainder > 0n; i += 1) {
    shares[i] += 1n;
    remainder -= 1n;
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
