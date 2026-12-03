export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR: bigint = 10_000n;

const TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
});

/**
 * Allocates a gross cent amount into a tier-based basis-point fee and
 * cent-conserving pro-rata shares across strictly positive weights.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(
      `grossCents must be non-negative (>= 0n), received ${grossCents}n`,
    );
  }

  if (!Object.hasOwn(TIER_BPS, tier)) {
    throw new RangeError(`Unrecognized fee tier: "${String(tier)}"`);
  }

  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint | undefined = weights[i];
    if (weight === undefined || weight <= 0n) {
      throw new RangeError(
        `weights[${i}] must be strictly positive (> 0n), received ${String(weight)}`,
      );
    }
    totalWeight += weight;
  }

  const bps: bigint = TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = [];
  let allocatedBase: bigint = 0n;

  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint | undefined = weights[i];
    if (weight === undefined) {
      throw new RangeError(`Missing weight at index ${i}`);
    }
    const baseShare: bigint = (netCents * weight) / totalWeight;
    shares.push(baseShare);
    allocatedBase += baseShare;
  }

  const remainder: bigint = netCents - allocatedBase;
  for (let i: number = 0; i < shares.length; i += 1) {
    if (BigInt(i) < remainder) {
      const current: bigint | undefined = shares[i];
      if (current !== undefined) {
        shares[i] = current + 1n;
      }
    }
  }

  Object.freeze(shares);

  return Object.freeze({
    feeCents,
    netCents,
    sharesCents: shares,
  });
}
