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
 * Allocates a gross cent amount into a basis-point fee and conserved pro-rata
 * net shares using exact bigint arithmetic.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(`grossCents must be non-negative; received ${grossCents}`);
  }
  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Unknown fee tier: ${String(tier)}`);
  }
  if (weights.length === 0) {
    throw new RangeError('weights must contain at least one positive weight');
  }

  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const w: bigint = weights[i];
    if (w <= 0n) {
      throw new RangeError(`weights[${i}] must be positive (> 0n); received ${w}`);
    }
    totalWeight += w;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = new Array<bigint>(weights.length);
  let allocatedBase: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const baseShare: bigint = (netCents * weights[i]) / totalWeight;
    shares[i] = baseShare;
    allocatedBase += baseShare;
  }

  const remainder: bigint = netCents - allocatedBase;
  for (let i: number = 0; BigInt(i) < remainder; i += 1) {
    shares[i] += 1n;
  }

  return Object.freeze({
    feeCents,
    netCents,
    sharesCents: Object.freeze(shares),
  });
}
