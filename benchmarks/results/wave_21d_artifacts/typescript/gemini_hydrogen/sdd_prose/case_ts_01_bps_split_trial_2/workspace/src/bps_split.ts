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
 * Computes a tier-based basis-point fee from a non-negative gross cent amount
 * and distributes the remaining net cents across weighted recipients using
 * deterministic remainder-prefix allocation.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative (>= 0n)');
  }

  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Invalid fee tier: ${String(tier)}`);
  }

  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  let totalWeight: bigint = 0n;
  for (let i = 0; i < weights.length; i++) {
    const weight: bigint | undefined = weights[i];
    if (weight === undefined || weight <= 0n) {
      throw new RangeError(
        `All weights must be positive (> 0n); received ${String(weight)} at index ${i}`,
      );
    }
    totalWeight += weight;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = new Array<bigint>(weights.length);
  let allocatedCents: bigint = 0n;

  for (let i = 0; i < weights.length; i++) {
    const weight: bigint = weights[i] ?? 0n;
    const base: bigint = (netCents * weight) / totalWeight;
    shares[i] = base;
    allocatedCents += base;
  }

  const remainder: bigint = netCents - allocatedCents;
  for (let i = 0; i < weights.length && BigInt(i) < remainder; i++) {
    const current: bigint = shares[i] ?? 0n;
    shares[i] = current + 1n;
  }

  const frozenShares: readonly bigint[] = Object.freeze(shares);
  return Object.freeze({
    feeCents,
    netCents,
    sharesCents: frozenShares,
  });
}
