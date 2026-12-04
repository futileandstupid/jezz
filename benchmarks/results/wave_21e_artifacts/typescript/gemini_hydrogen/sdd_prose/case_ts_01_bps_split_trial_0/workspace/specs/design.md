# Design: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Architecture & Module Layout

The implementation consists of a single zero-dependency, Node-native TypeScript module and its corresponding `node:test` suite:

- **`src/bps_split.ts`**: Exports the `FeeTier` union type, `SplitAllocation` readonly interface, and `allocateBpsSplit` function. Uses strictly `erasableSyntaxOnly`-compatible TypeScript (no `enum`, no parameter properties, no `any`, explicit types on all parameters and return values).
- **`tests/bps_split.test.ts`**: Uses `node:test` (`describe`, `it`) and `node:assert/strict` to verify fee tiers, remainder prefix distribution, strict cent conservation, and all validation error paths.

All monetary and weight values use `bigint` exclusively—no `number` or floating-point arithmetic is used in any calculation.

---

## 2. Public Types & Function Signatures

```ts
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation;
```

### Internal Constants & Lookup Table

To satisfy cohesion and avoid `if/else` branching (Constitution Article VI), fee rates are stored in a constant lookup table keyed by `FeeTier`:

```ts
const BPS_DENOMINATOR = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};
```

---

## 3. Algorithms & Data Flow

### 3.1 Input Validation
`allocateBpsSplit` validates all inputs eagerly before performing any arithmetic:
1. **Gross amount check**: If `grossCents < 0n`, throw `RangeError('grossCents must be non-negative')`.
2. **Tier lookup**: Verify `Object.hasOwn(FEE_TIER_BPS, tier)` (preventing prototype-chain lookups such as `'toString'` at runtime). If false, throw `RangeError('Unknown fee tier: ' + String(tier))`.
3. **Weights non-empty check**: If `weights.length === 0`, throw `RangeError('weights must not be empty')`.
4. **Positive weights & total weight accumulation**: Iterate over `weights` with index `i`; if `w <= 0n`, throw `RangeError('weights[' + i + '] must be positive')`. Accumulate `totalWeight += w`.

### 3.2 Basis-Point Fee Deduction
1. Resolve `bps = FEE_TIER_BPS[tier]`.
2. Compute truncated integer fee:
   ```ts
   const feeCents = (grossCents * bps) / BPS_DENOMINATOR;
   const netCents = grossCents - feeCents;
   ```
   Because `0n <= bps <= 35n < 10_000n` and `grossCents >= 0n`, `0n <= feeCents <= grossCents` and `netCents >= 0n` hold unconditionally.

### 3.3 Pro-Rata Split & Prefix Remainder Allocation
1. Compute base shares and track their sum:
   ```ts
   const shares: bigint[] = [];
   let allocatedCents = 0n;
   for (const weight of weights) {
     const baseShare = (netCents * weight) / totalWeight;
     shares.push(baseShare);
     allocatedCents += baseShare;
   }
   ```
2. Compute the truncation remainder:
   ```ts
   const remainder = netCents - allocatedCents;
   ```
   Mathematically, since each `baseShare = floor((netCents * w_i) / totalWeight)`, the sum of fractional losses across `n = weights.length` items is strictly less than `n` cents (`0n <= remainder < BigInt(weights.length)`).
3. Distribute `+1n` to the first `remainder` entries (prefix allocation):
   ```ts
   for (let i = 0n; i < remainder; i += 1n) {
     shares[Number(i)] += 1n;
   }
   ```
4. Return `{ feeCents, netCents, sharesCents: shares }`.

### 3.4 Conservation Invariant
By construction:
- `sum(sharesCents) === allocatedCents + remainder === netCents`
- `feeCents + netCents === grossCents`
- Therefore `feeCents + sum(sharesCents) === grossCents` holds for every valid input.

---

## 4. Error-Handling Behavior

All invalid inputs fail fast with `RangeError` and descriptive messages without partial state mutation:

| Condition | Exception | Message Pattern |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | `grossCents must be non-negative` |
| Unknown `tier` at runtime | `RangeError` | `Unknown fee tier: <tier>` |
| `weights.length === 0` | `RangeError` | `weights must not be empty` |
| Any `weights[i] <= 0n` | `RangeError` | `weights[<i>] must be positive` |

---

## 5. Verification Plan (`tests/bps_split.test.ts`)

Test suite using `node:test` and `node:assert/strict` covering:
- **Tier accuracy**: All 5 tiers (`retail`, `plus`, `prime`, `sovereign`, `internal`) on `10_000n` gross cents.
- **Equal-weight prefix remainder**: `10_000n`, `'retail'`, `[1n, 1n, 1n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [3_322n, 3_322n, 3_321n]`.
- **Sub-unit fee truncation**: `100n`, `'retail'`, `[2n, 3n]` -> `feeCents = 0n`, `sharesCents = [40n, 60n]`.
- **Zero gross cents**: `0n`, `'prime'`, `[3n, 7n]` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`.
- **Multi-cent remainder prefix**: `1_000n`, `'internal'`, `[1n, 2n, 4n]` -> `sharesCents = [143n, 286n, 571n]`.
- **Large `bigint` values**: Values exceeding `Number.MAX_SAFE_INTEGER` verifying no precision loss and exact conservation.
- **Validation rejections**: Negative `grossCents`, empty `weights`, zero weight, negative weight, and invalid runtime `tier` (cast via `as unknown as FeeTier` in test only to verify runtime guard) throwing `RangeError`.
