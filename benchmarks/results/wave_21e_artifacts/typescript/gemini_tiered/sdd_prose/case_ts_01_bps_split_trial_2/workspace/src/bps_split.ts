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
 * Resolve the basis-points rate for a fee tier using own-property lookup.
 */
function resolveTierBps(tier: FeeTier): bigint {
  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(
      `Unknown fee tier "${String(tier)}". Expected one of: retail, plus, prime, sovereign, internal.`,
    );
  }
  return FEE_TIER_BPS[tier];
}

/**
 * Deduct a tier-specific basis-points fee from grossCents and split netCents
 * pro-rata across positive weights with +1n prefix remainder conservation.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(`grossCents must be non-negative; received ${grossCents}`);
  }

  const bps: bigint = resolveTierBps(tier);

  if (weights.length === 0) {
    throw new RangeError('weights must be non-empty');
  }

  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint | undefined = weights[i];
    if (weight === undefined || weight <= 0n) {
      throw new RangeError(
        `weights[${i}] must be strictly positive; received ${String(weight)}`,
      );
    }
    totalWeight += weight;
  }

  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const shares: bigint[] = new Array<bigint>(weights.length);
  let allocatedSum: bigint = 0n;

  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint = weights[i] ?? 0n;
    const baseShare: bigint = (netCents * weight) / totalWeight;
    shares[i] = baseShare;
    allocatedSum += baseShare;
  }

  let remainder: bigint = netCents - allocatedSum;
  for (let i: number = 0; i < shares.length && remainder > 0n; i += 1) {
    const current: bigint = shares[i] ?? 0n;
    shares[i] = current + 1n;
    remainder -= 1n;
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
