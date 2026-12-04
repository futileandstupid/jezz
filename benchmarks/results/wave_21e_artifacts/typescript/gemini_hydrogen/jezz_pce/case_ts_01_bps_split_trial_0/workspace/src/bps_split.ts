/** Supported fee tier identifiers for basis-point fee calculation. */
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

/** Exact bigint allocation of gross cents into fee, net, and weighted shares. */
export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR: bigint = 10_000n;

const TIER_BPS_MAP: ReadonlyMap<FeeTier, bigint> = new Map<FeeTier, bigint>([
  ['retail', 35n],
  ['plus', 20n],
  ['prime', 10n],
  ['sovereign', 3n],
  ['internal', 0n],
]);

function resolveTierBps(tier: FeeTier): bigint {
  const bps: bigint | undefined = TIER_BPS_MAP.get(tier);
  if (bps === undefined) {
    throw new RangeError('tier must be a supported FeeTier');
  }
  return bps;
}

function sumPositiveWeights(weights: readonly bigint[]): bigint {
  if (!Array.isArray(weights) || weights.length === 0) {
    throw new RangeError('weights must be a non-empty array');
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

function distributeRemainder(
  baseShares: readonly bigint[],
  remainder: bigint,
): readonly bigint[] {
  let remaining: bigint = remainder;
  const finalShares: bigint[] = [];
  for (const base of baseShares) {
    if (remaining > 0n) {
      finalShares.push(base + 1n);
      remaining -= 1n;
      continue;
    }
    finalShares.push(base);
  }
  return finalShares;
}

/**
 * Allocates grossCents into an exact basis-point fee, net amount, and weighted shares.
 * Conserves cents without floating-point loss by distributing any division remainder
 * as +1n across the prefix of shares.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (typeof grossCents !== 'bigint' || grossCents < 0n) {
    throw new RangeError('grossCents must be a non-negative bigint');
  }
  const bps: bigint = resolveTierBps(tier);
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
  const sharesCents: readonly bigint[] = distributeRemainder(baseShares, netCents - allocated);
  return { feeCents, netCents, sharesCents };
}
