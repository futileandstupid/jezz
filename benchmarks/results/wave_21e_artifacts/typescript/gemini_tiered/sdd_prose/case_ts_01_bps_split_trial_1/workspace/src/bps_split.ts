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

/**
 * Computes an exact basis-point fee and deterministic pro-rata bigint cent
 * allocation across weighted recipients.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(`grossCents must be non-negative (>= 0n), received ${grossCents}`);
  }

  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Unsupported FeeTier: ${String(tier)}`);
  }

  if (weights.length === 0) {
    throw new RangeError('weights must contain at least one element');
  }

  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint = weights[i];
    if (weight <= 0n) {
      throw new RangeError(
        `All weights must be strictly positive (> 0n); invalid weight at index ${i}: ${weight}`,
      );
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
  for (let i: number = 0; i < shares.length && remainder > 0n; i += 1) {
    shares[i] += 1n;
    remainder -= 1n;
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
