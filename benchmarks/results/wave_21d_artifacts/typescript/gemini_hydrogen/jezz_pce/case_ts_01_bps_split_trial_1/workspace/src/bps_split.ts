/**
 * Supported fee tiers for basis-point fee splitting.
 */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/**
 * Exact bigint allocation result of a basis-point fee split.
 */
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

function sumAndValidateWeights(weights: readonly bigint[]): bigint {
  if (!Array.isArray(weights) || weights.length === 0) {
    throw new RangeError('weights must be a non-empty array');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (typeof weight !== 'bigint' || weight <= 0n) {
      throw new RangeError('all weights must be positive bigints');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

function computeShares(
  netCents: bigint,
  weights: readonly bigint[],
  totalWeight: bigint,
): readonly bigint[] {
  if (totalWeight <= 0n) {
    throw new RangeError('totalWeight must be positive');
  }
  const baseShares: bigint[] = [];
  let distributed: bigint = 0n;
  for (const weight of weights) {
    const share: bigint = (netCents * weight) / totalWeight;
    baseShares.push(share);
    distributed += share;
  }
  const remainder: bigint = netCents - distributed;
  const sharesCents: bigint[] = [];
  for (let idx: number = 0; idx < baseShares.length; idx += 1) {
    const bonus: bigint = BigInt(idx) < remainder ? 1n : 0n;
    sharesCents.push(baseShares[idx] + bonus);
  }
  return sharesCents;
}

/**
 * Allocates a basis-point fee and distributes net cents across positive weights.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (typeof grossCents !== 'bigint' || grossCents < 0n) {
    throw new RangeError('grossCents must be a non-negative bigint');
  }
  const bps: bigint | undefined = Object.hasOwn(TIER_BPS, tier) ? TIER_BPS[tier] : undefined;
  if (bps === undefined) {
    throw new RangeError('invalid fee tier');
  }
  const totalWeight: bigint = sumAndValidateWeights(weights);
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const sharesCents: readonly bigint[] = computeShares(netCents, weights, totalWeight);
  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
