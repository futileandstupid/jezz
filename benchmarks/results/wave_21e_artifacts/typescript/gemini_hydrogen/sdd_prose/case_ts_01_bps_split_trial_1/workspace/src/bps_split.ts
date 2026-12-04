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
 * Deducts a tier-based basis-points fee from grossCents and distributes netCents
 * across weighted recipients using exact bigint arithmetic with prefix remainder allocation.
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
    throw new RangeError(`Unknown fee tier: ${String(tier)}`);
  }
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const w: bigint = weights[i]!;
    if (w <= 0n) {
      throw new RangeError(`weights[${i}] must be strictly positive (> 0n), received ${w}`);
    }
    totalWeight += w;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const baseShares: bigint[] = new Array<bigint>(weights.length);
  let allocatedBase: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const base: bigint = (netCents * weights[i]!) / totalWeight;
    baseShares[i] = base;
    allocatedBase += base;
  }

  let remainder: bigint = netCents - allocatedBase;
  const sharesCents: bigint[] = new Array<bigint>(weights.length);
  for (let i: number = 0; i < weights.length; i += 1) {
    if (remainder > 0n) {
      sharesCents[i] = baseShares[i]! + 1n;
      remainder -= 1n;
    } else {
      sharesCents[i] = baseShares[i]!;
    }
  }

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
