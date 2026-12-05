export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

const BPS_DENOMINATOR = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
});

/**
 * Computes an exact bigint basis-point fee and distributes the remaining net
 * cents pro-rata across positive weights, allocating any remainder +1n to the
 * leading prefix of recipients so that feeCents + sum(sharesCents) === grossCents.
 */
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation {
  if (grossCents < 0n) {
    throw new RangeError('grossCents must be non-negative');
  }

  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(`Unsupported fee tier: ${String(tier)}`);
  }

  if (weights.length === 0) {
    throw new RangeError('weights must not be empty');
  }

  let totalWeight = 0n;
  for (let i = 0; i < weights.length; i += 1) {
    const weight = weights[i];
    if (weight === undefined || weight <= 0n) {
      throw new RangeError(`weights[${i}] must be strictly greater than 0n`);
    }
    totalWeight += weight;
  }

  const bps: bigint = FEE_TIER_BPS[tier];
  const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
  const netCents: bigint = grossCents - feeCents;

  const sharesCents: bigint[] = new Array<bigint>(weights.length);
  let allocatedBase = 0n;
  for (let i = 0; i < weights.length; i += 1) {
    const weight = weights[i] ?? 0n;
    const share: bigint = (netCents * weight) / totalWeight;
    sharesCents[i] = share;
    allocatedBase += share;
  }

  const remainder: bigint = netCents - allocatedBase;
  for (let i = 0; i < weights.length; i += 1) {
    if (BigInt(i) < remainder) {
      sharesCents[i] = (sharesCents[i] ?? 0n) + 1n;
    }
  }

  return {
    feeCents,
    netCents,
    sharesCents,
  };
}
