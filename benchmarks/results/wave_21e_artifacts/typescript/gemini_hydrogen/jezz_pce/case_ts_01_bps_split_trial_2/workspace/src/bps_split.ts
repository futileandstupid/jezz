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

function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }
  let total: bigint = 0n;
  for (const weight of weights) {
    if (typeof weight !== 'bigint' || weight <= 0n) {
      throw new RangeError('each weight must be a positive bigint');
    }
    total += weight;
  }
  return total;
}

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (typeof grossCents !== 'bigint' || grossCents < 0n) {
    throw new RangeError('grossCents must be a non-negative bigint');
  }
  const bps: bigint | undefined = TIER_BPS[tier];
  if (bps === undefined) {
    throw new RangeError('tier must be a valid FeeTier');
  }
  const totalWeight: bigint = sumPositiveWeights(weights);
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const baseShares: bigint[] = [];
  let allocated: bigint = 0n;
  for (const weight of weights) {
    const share: bigint = (netCents * weight) / totalWeight;
    baseShares.push(share);
    allocated += share;
  }
  const remainder: bigint = netCents - allocated;
  const sharesCents: bigint[] = baseShares.map((share: bigint, index: number): bigint =>
    BigInt(index) < remainder ? share + 1n : share,
  );
  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
