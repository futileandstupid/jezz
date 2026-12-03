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
 * Deducts a tier-based basis-point fee from `grossCents` and allocates
 * the remaining `netCents` pro-rata across `weights` with deterministic
 * `+1n` remainder prefix distribution.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(`grossCents must be non-negative (>= 0n), received ${grossCents}n`);
  }
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  const bps: bigint | undefined = Object.prototype.hasOwnProperty.call(FEE_TIER_BPS, tier)
    ? FEE_TIER_BPS[tier]
    : undefined;
  if (bps === undefined) {
    throw new RangeError(`Unknown fee tier: ${String(tier)}`);
  }

  let totalWeight = 0n;
  for (let i = 0; i < weights.length; i += 1) {
    const w = weights[i];
    if (w === undefined || w <= 0n) {
      throw new RangeError(
        `Every weight must be strictly greater than 0n; invalid weight at index ${i}: ${String(w)}`,
      );
    }
    totalWeight += w;
  }

  const feeCents = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents = grossCents - feeCents;

  let allocatedSum = 0n;
  const baseShares: bigint[] = [];
  for (let i = 0; i < weights.length; i += 1) {
    const w = weights[i]!;
    const share = (netCents * w) / totalWeight;
    baseShares.push(share);
    allocatedSum += share;
  }

  const remainder = netCents - allocatedSum;
  const sharesCents: bigint[] = [];
  for (let i = 0; i < baseShares.length; i += 1) {
    const bonus = BigInt(i) < remainder ? 1n : 0n;
    sharesCents.push(baseShares[i]! + bonus);
  }

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
