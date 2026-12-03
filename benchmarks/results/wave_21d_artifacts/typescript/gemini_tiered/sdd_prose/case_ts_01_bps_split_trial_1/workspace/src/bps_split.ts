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
 * Resolves the basis-point rate for a fee tier, rejecting unknown or inherited keys.
 */
function resolveTierBps(tier: FeeTier): bigint {
  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Unknown fee tier: ${String(tier)}`);
  }
  return FEE_TIER_BPS[tier];
}

/**
 * Validates that weights is non-empty with strictly positive elements and returns their sum.
 */
function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must contain at least one positive weight');
  }
  let totalWeight: bigint = 0n;
  for (let i: number = 0; i < weights.length; i += 1) {
    const weight: bigint = weights[i];
    if (weight <= 0n) {
      throw new RangeError(
        `weights[${i}] must be greater than 0n, received ${weight.toString()}`,
      );
    }
    totalWeight += weight;
  }
  return totalWeight;
}

/**
 * Computes an exact basis-point fee and pro-rata net cent allocation using bigint arithmetic.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError(
      `grossCents must be non-negative, received ${grossCents.toString()}`,
    );
  }

  const bps: bigint = resolveTierBps(tier);
  const totalWeight: bigint = sumPositiveWeights(weights);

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
  for (let i: number = 0; i < weights.length && BigInt(i) < remainder; i += 1) {
    shares[i] += 1n;
  }

  return {
    feeCents,
    netCents,
    sharesCents: shares,
  };
}
