# design.md
# Design: Basis-Point Fee & Pro-Rata Split Allocation (`src/bps_split.ts`)

## 1. Architecture Overview

The solution consists of a single self-contained, Node-native TypeScript module (`src/bps_split.ts`) and a corresponding unit test suite (`tests/bps_split.test.ts`) using `node:test` and `node:assert/strict`.

### Design Principles
- **Erasable TypeScript Syntax (`erasableSyntaxOnly`)**: Uses only type-level constructs (`type`, `interface` with `readonly` properties, explicit parameter/return type annotations) and standard ES module runtime constructs (`const` lookup objects, `bigint` literals, pure functions). No `enum`, `namespace`, or parameter properties are used, and `any` is strictly prohibited.
- **Exact `bigint` Arithmetic**: All monetary amounts, basis points, weights, and intermediate products/quotients use `bigint` to eliminate floating-point rounding drift and support arbitrarily large cent values beyond `Number.MAX_SAFE_INTEGER`.
- **Strict Cent Conservation**: Every call guarantees `feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`.
- **Lookup Table over Branching**: Fee tier basis-point rates are stored in a `Record<FeeTier, bigint>` lookup table rather than an `if/else` or `switch` chain.

### Module Layout
- `src/bps_split.ts`: Exports `FeeTier`, `SplitAllocation`, and `allocateBpsSplit`, plus an internal `TIER_BPS` lookup table and validation helpers.
- `tests/bps_split.test.ts`: Exercises all fee tiers, pro-rata splits, prefix remainder distribution, zero-cent and large-`bigint` edge cases, and all input validation error paths.

---

## 2. Public Types & Function Signatures

All public symbols in `src/bps_split.ts` match `spec.md` verbatim:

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

### Internal Constants

```ts
const BPS_DENOMINATOR = 10_000n;

const TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};
```

---

## 3. Algorithms & Data Flow

`allocateBpsSplit(grossCents, tier, weights)` executes in three deterministic stages:

### Stage 1: Input Validation (Fail-Fast)
1. **Gross amount check**: Verify `grossCents >= 0n`. If `grossCents < 0n`, throw `new RangeError(...)`.
2. **Tier lookup & check**: Check `Object.hasOwn(TIER_BPS, tier)` (to prevent prototype-key lookups such as `'toString'` at runtime). If absent, throw `new Error(...)`.
3. **Weights non-empty check**: Verify `weights.length > 0`. If `weights.length === 0`, throw `new RangeError(...)`.
4. **Weight positivity & total weight accumulation**: Iterate over `weights`; for each `w` at index `i`, if `w <= 0n`, throw `new RangeError(...)`. Otherwise accumulate `totalWeight += w`.

### Stage 2: Basis-Point Fee Calculation
1. Retrieve `bps = TIER_BPS[tier]`.
2. Compute truncated integer fee:
   $$
   \text{feeCents} = \frac{\text{grossCents} \times \text{bps}}{10\,000n}
   $$
   In `bigint` arithmetic: `const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;`.
3. Compute remaining net cents:
   `const netCents: bigint = grossCents - feeCents;`.
   Because `0n <= bps <= 35n < 10_000n` and `grossCents >= 0n`, `0n <= feeCents <= grossCents` and `netCents >= 0n`.

### Stage 3: Pro-Rata Split & Prefix Remainder Distribution
1. Initialize `shares: bigint[] = []` and `allocatedBase: bigint = 0n`.
2. For each weight `w` in `weights`:
   - Compute truncated base share: `const base: bigint = (netCents * w) / totalWeight;`.
   - Append `base` to `shares` and add `base` to `allocatedBase`.
3. Compute undistributed remainder:
   `const remainder: bigint = netCents - allocatedBase;`.
   Since each `base` is floored (`<= netCents * w / totalWeight`), `0n <= remainder < BigInt(weights.length)`.
4. Distribute `remainder` across the prefix of `shares`:
   For `let i = 0; BigInt(i) < remainder; i += 1`, increment `shares[i] += 1n`.
5. Return `{ feeCents, netCents, sharesCents: shares }`.

### Complexity & Invariants
- **Time Complexity**: $O(n)$ where $n = \text{weights.length}$ (two linear passes: validation/base calculation and bounded prefix remainder increment).
- **Space Complexity**: $O(n)$ for the output `sharesCents` array.
- **Conservation Invariant**: `feeCents + sum(sharesCents) === grossCents` holds for all valid inputs, including `grossCents === 0n` and `grossCents > Number.MAX_SAFE_INTEGER`.

---

## 4. Error-Handling Behavior

All invalid inputs fail immediately before returning any partial allocation:

| Condition | Exception Type | Message / Behavior |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | Descriptive message indicating `grossCents` must be non-negative (e.g., `grossCents must be non-negative, received ${grossCents}`). |
| Unknown runtime `tier` | `Error` | Descriptive message identifying the invalid tier (e.g., `Invalid fee tier: ${String(tier)}`). |
| `weights.length === 0` | `RangeError` | Descriptive message indicating `weights` must be non-empty. |
| Any `w <= 0n` in `weights` | `RangeError` | Descriptive message identifying the invalid non-positive weight and its index. |

---

## 5. Verification Plan (`tests/bps_split.test.ts`)

The `node:test` suite using `node:assert/strict` will verify:
1. **Normal pro-rata splits & remainder prefix distribution**:
   - `grossCents = 10_000n`, `tier = 'retail'`, `weights = [1n, 3n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [2_492n, 7_473n]`.
   - `grossCents = 1_000n`, `tier = 'internal'`, `weights = [1n, 1n, 1n]` -> `sharesCents = [334n, 333n, 333n]`.
   - `grossCents = 1_000n`, `tier = 'internal'`, 6 equal `1n` weights -> `sharesCents = [167n, 167n, 167n, 167n, 166n, 166n]`.
2. **All fee tiers**:
   - `grossCents = 100_000n`, `weights = [1n]` across `'retail'` (`350n`), `'plus'` (`200n`), `'prime'` (`100n`), `'sovereign'` (`30n`), and `'internal'` (`0n`).
3. **Boundary & large-integer cases**:
   - `grossCents = 0n` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`.
   - `grossCents = 90_071_992_547_409_931n` (`> Number.MAX_SAFE_INTEGER`) with `tier = 'sovereign'` and `weights = [3n, 7n]` -> exact cent conservation.
4. **Error rejection**:
   - Negative `grossCents` (`-1n`) throws `RangeError`.
   - Empty `weights` (`[]`) throws `RangeError`.
   - Zero or negative weights (`[2n, 0n]`, `[2n, -5n]`) throw `RangeError`.
   - Invalid runtime `tier` (e.g., `'vip' as FeeTier` or `'toString' as FeeTier`) throws `Error`.
