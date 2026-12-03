export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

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

/**
 * Deducts a tier-based basis-point fee from grossCents and splits netCents
 * pro-rata across weights with prefix remainder distribution.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(`grossCents must be non-negative, received ${grossCents}`);
  }
  if (!Object.hasOwn(TIER_BPS, tier)) {
    throw new Error(`Invalid fee tier: ${String(tier)}`);
  }
  if (weights.length === 0) {
    throw new RangeError('weights must be non-empty');
  }

  let totalWeight: bigint = 0n;
  for (let i = 0; i < weights.length; i += 1) {
    const w: bigint | undefined = weights[i];
    if (w === undefined || w <= 0n) {
      throw new RangeError(`weights[${i}] must be positive, received ${String(w)}`);
    }
    totalWeight += w;
  }

  const bps: bigint = TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = [];
  let allocatedBase: bigint = 0n;
  for (const w of weights) {
    const base: bigint = (netCents * w) / totalWeight;
    shares.push(base);
    allocatedBase += base;
  }

  const remainder: bigint = netCents - allocatedBase;
  for (let i = 0; BigInt(i) < remainder; i += 1) {
    const current: bigint | undefined = shares[i];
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
