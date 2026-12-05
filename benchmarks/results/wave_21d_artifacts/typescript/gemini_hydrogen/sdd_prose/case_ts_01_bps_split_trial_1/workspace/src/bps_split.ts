export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR = 10_000n;

const FEE_BPS_BY_TIER: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};

/**
 * Validates inputs for BPS split allocation and returns the total weight.
 */
function validateInputs(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): bigint {
  if (grossCents < 0n) {
    throw new RangeError(
      `grossCents must be non-negative, received ${grossCents}`,
    );
  }
  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }
  if (!Object.hasOwn(FEE_BPS_BY_TIER, tier)) {
    throw new RangeError(`Unsupported fee tier: ${String(tier)}`);
  }

  let totalWeight = 0n;
  for (let i = 0; i < weights.length; i += 1) {
    const w = weights[i];
    if (w === undefined || w <= 0n) {
      throw new RangeError(`weights[${i}] must be positive, received ${w}`);
    }
    totalWeight += w;
  }
  return totalWeight;
}

/**
 * Deducts a tier-based basis-point fee from grossCents and distributes
 * the remaining netCents pro-rata across positive weights with +1n prefix
 * remainder allocation so that feeCents + sum(sharesCents) === grossCents.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  const totalWeight = validateInputs(grossCents, tier, weights);
  const bps = FEE_BPS_BY_TIER[tier];
  const feeCents = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents = grossCents - feeCents;

  const baseShares: bigint[] = [];
  let allocatedCents = 0n;
  for (const w of weights) {
    const baseShare = (netCents * w) / totalWeight;
    baseShares.push(baseShare);
    allocatedCents += baseShare;
  }

  const remainder = netCents - allocatedCents;
  const sharesCents: bigint[] = [];
  for (const [i, baseShare] of baseShares.entries()) {
    sharesCents.push(BigInt(i) < remainder ? baseShare + 1n : baseShare);
  }

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
