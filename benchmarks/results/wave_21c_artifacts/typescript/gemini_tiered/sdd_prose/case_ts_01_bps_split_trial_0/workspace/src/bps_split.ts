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

const VALID_FEE_TIERS: string = Object.keys(FEE_TIER_BPS).join(', ');

/**
 * Deducts a tiered basis-point fee from `grossCents` and distributes the net
 * cents pro-rata across `weights` using exact `bigint` arithmetic, assigning
 * any remainder cents (+1n) to the leading prefix of recipients.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(
      `grossCents must be non-negative (>= 0n); received ${grossCents}n.`,
    );
  }

  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(
      `Unknown FeeTier '${String(tier)}'. Expected one of: ${VALID_FEE_TIERS}.`,
    );
  }

  if (weights.length === 0) {
    throw new RangeError('weights must contain at least one recipient weight.');
  }

  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint = weights[i];
    if (weight <= 0n) {
      throw new RangeError(
        `All weights must be strictly positive (> 0n); received ${weight}n at index ${i}.`,
      );
    }
    totalWeight += weight;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = new Array<bigint>(weights.length);
  let allocatedBase: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const share: bigint = (netCents * weights[i]) / totalWeight;
    shares[i] = share;
    allocatedBase += share;
  }

  const remainder: bigint = netCents - allocatedBase;
  for (let i: number = 0; BigInt(i) < remainder; i += 1) {
    shares[i] += 1n;
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
