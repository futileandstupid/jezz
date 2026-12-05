export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export const BPS_DENOMINATOR: bigint = 10_000n;

export const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
});

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must be non-empty');
  }
  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (weight <= 0n) {
      throw new RangeError('each weight must be > 0n');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be >= 0n');
  }
  if (!Object.prototype.hasOwnProperty.call(FEE_TIER_BPS, tier)) {
    throw new RangeError('invalid fee tier');
  }
  const totalWeight: bigint = sumPositiveWeights(weights);
  const feeCents: bigint = (grossCents * FEE_TIER_BPS[tier]) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const shares: bigint[] = [];
  let allocated: bigint = 0n;
  for (const weight of weights) {
    const share: bigint = (netCents * weight) / totalWeight;
    shares.push(share);
    allocated += share;
  }
  let remaining: bigint = netCents - allocated;
  for (let i: number = 0; i < shares.length && remaining > 0n; i += 1) {
    const current: bigint | undefined = shares[i];
    if (current !== undefined) {
      shares[i] = current + 1n;
      remaining -= 1n;
    }
  }
  return {
    feeCents,
    netCents,
    sharesCents: Object.freeze(shares),
  };
}
