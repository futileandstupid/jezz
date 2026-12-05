export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export const BPS_DENOMINATOR: bigint = 10_000n;

export const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (weight <= 0n) {
      throw new RangeError('all weights must be positive');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

function computeWeightedShares(
  netCents: bigint,
  weights: readonly bigint[],
  totalWeight: bigint,
): readonly bigint[] {
  if (totalWeight <= 0n) {
    throw new RangeError('totalWeight must be positive');
  }
  const shares: bigint[] = [];
  let allocated: bigint = 0n;
  for (const weight of weights) {
    const baseShare: bigint = (netCents * weight) / totalWeight;
    shares.push(baseShare);
    allocated += baseShare;
  }
  let remainder: bigint = netCents - allocated;
  for (let idx: number = 0; idx < shares.length && remainder > 0n; idx += 1) {
    shares[idx] += 1n;
    remainder -= 1n;
  }
  return shares;
}

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative');
  }
  const bps: bigint | undefined = FEE_TIER_BPS[tier];
  if (bps === undefined) {
    throw new RangeError('tier must be a valid FeeTier');
  }
  const totalWeight: bigint = sumPositiveWeights(weights);
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const sharesCents: readonly bigint[] = computeWeightedShares(
    netCents,
    weights,
    totalWeight,
  );
  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
