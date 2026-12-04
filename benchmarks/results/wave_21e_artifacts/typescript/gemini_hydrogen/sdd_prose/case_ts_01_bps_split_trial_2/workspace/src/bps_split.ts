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

/** Resolve the basis-point fee rate for a given tier, rejecting unknown runtime values. */
function resolveFeeBps(tier: FeeTier): bigint {
  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Unsupported fee tier: ${String(tier)}`);
  }
  return FEE_TIER_BPS[tier];
}

/** Validate grossCents and weights, returning the positive total weight. */
function validateInputs(grossCents: bigint, weights: readonly bigint[]): bigint {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative');
  }
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  let totalWeight: bigint = 0n;
  for (const weight of weights) {
    if (weight <= 0n) {
      throw new RangeError('all weights must be strictly positive (> 0n)');
    }
    totalWeight += weight;
  }
  return totalWeight;
}

/** Distribute netCents pro-rata using floor division and a +1n remainder prefix. */
function distributeNetCents(
  netCents: bigint,
  weights: readonly bigint[],
  totalWeight: bigint,
): readonly bigint[] {
  const shares: bigint[] = [];
  let baseSum: bigint = 0n;

  for (const weight of weights) {
    const baseShare: bigint = (netCents * weight) / totalWeight;
    shares.push(baseShare);
    baseSum += baseShare;
  }

  const remainder: bigint = netCents - baseSum;
  for (let i: number = 0; BigInt(i) < remainder; i += 1) {
    shares[i] += 1n;
  }

  return shares;
}

/** Deduct a tier-based basis-point fee from grossCents and split netCents pro-rata. */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  const totalWeight: bigint = validateInputs(grossCents, weights);
  const bps: bigint = resolveFeeBps(tier);
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;
  const sharesCents: readonly bigint[] = distributeNetCents(netCents, weights, totalWeight);

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
