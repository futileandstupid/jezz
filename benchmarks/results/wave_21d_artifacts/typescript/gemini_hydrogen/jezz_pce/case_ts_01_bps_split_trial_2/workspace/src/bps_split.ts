export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR: bigint = 10_000n;

const TIER_BPS: Record<FeeTier, bigint> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

function resolveTierBps(tier: FeeTier): bigint {
  switch (tier) {
    case 'retail':
    case 'plus':
    case 'prime':
    case 'sovereign':
    case 'internal':
      return TIER_BPS[tier];
    default:
      throw new RangeError('Invalid fee tier');
  }
}

function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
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

function distributeNetCents(
  netCents: bigint,
  weights: readonly bigint[],
  totalWeight: bigint,
): readonly bigint[] {
  if (totalWeight <= 0n) {
    throw new RangeError('totalWeight must be > 0n');
  }
  const shares: bigint[] = [];
  let allocated: bigint = 0n;
  for (const weight of weights) {
    const baseShare: bigint = (netCents * weight) / totalWeight;
    shares.push(baseShare);
    allocated += baseShare;
  }
  const remainder: bigint = netCents - allocated;
  for (let idx: number = 0; idx < shares.length; idx += 1) {
    if (BigInt(idx) >= remainder) {
      break;
    }
    shares[idx] += 1n;
  }
  return shares;
}

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be >= 0n');
  }
  const bps: bigint = resolveTierBps(tier);
  const totalWeight: bigint = sumPositiveWeights(weights);
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const sharesCents: readonly bigint[] = distributeNetCents(netCents, weights, totalWeight);
  return { feeCents, netCents, sharesCents };
}
