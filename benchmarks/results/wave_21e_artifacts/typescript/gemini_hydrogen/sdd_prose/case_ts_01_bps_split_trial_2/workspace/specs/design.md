# design.md
# Architecture & Design: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview & Technical Context

This document defines the architecture, data models, exact `bigint` algorithms, error-handling semantics, and verification strategy for `src/bps_split.ts` and its test suite `tests/bps_split.test.ts`.

### Runtime & Compiler Constraints
- **Target Runtime:** Node.js native TypeScript execution (type stripping with `erasableSyntaxOnly` enabled).
- **Erasable Syntax Rules:** No TypeScript `enum` declarations, no constructor parameter properties, no `namespace` blocks, and no `any` types. All types, interfaces, and type annotations must be purely erasable.
- **Arithmetic Discipline:** Strictly `bigint` integer arithmetic throughout. Floating-point `number` values are never used in monetary or weight calculations.
- **Test Framework:** `node:test` and `node:assert/strict`.

---

## 2. Module Structure

```
.
├── src/
│   └── bps_split.ts       # Fee-tier lookup, input validation, bps fee deduction, and conserved pro-rata split
└── tests/
    └── bps_split.test.ts  # Unit tests covering all tiers, remainder-prefix splits, invariants, and error cases
```

---

## 3. Public API & Type Definitions (`src/bps_split.ts`)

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

- `BPS_DENOMINATOR: bigint = 10_000n` (since 100% = 10,000 basis points).
- `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` lookup mapping:

| `FeeTier` | Basis Points (`bigint`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

Using a `Readonly<Record<FeeTier, bigint>>` lookup object avoids `if/else` chains and satisfies `erasableSyntaxOnly`.

---

## 4. Internal Helper Decomposition

To keep `allocateBpsSplit` cohesive with shallow nesting and single-purpose helpers:

1. **`resolveFeeBps(tier: FeeTier): bigint`**
   - Performs a safe own-property lookup against `FEE_TIER_BPS` (e.g., `Object.hasOwn(FEE_TIER_BPS, tier)`).
   - Throws `RangeError` if an unrecognized tier is passed at runtime (e.g., from untyped JS callers).

2. **`validateInputs(grossCents: bigint, weights: readonly bigint[]): bigint`**
   - Validates `grossCents >= 0n`; otherwise throws `RangeError`.
   - Validates `weights.length > 0`; otherwise throws `RangeError`.
   - Iterates through `weights`, verifying each `weight > 0n` (throwing `RangeError` on `<= 0n`), and accumulates `totalWeight: bigint` in the same pass.
   - Returns `totalWeight`.

3. **`distributeNetCents(netCents: bigint, weights: readonly bigint[], totalWeight: bigint): readonly bigint[]`**
   - Computes base shares and tracks their running sum.
   - Computes `remainder = netCents - baseSum`.
   - Distributes `+1n` to the first `remainder` indices (`BigInt(i) < remainder`) to produce the final `sharesCents` array.

4. **`allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation`**
   - Orchestrates validation, fee lookup, fee/net calculation, and pro-rata distribution.

---

## 5. Algorithms & Mathematical Invariants

### 5.1 Fee & Net Calculation
Given `grossCents >= 0n` and `bps = resolveFeeBps(tier)`:

```ts
const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
const netCents: bigint = grossCents - feeCents;
```

- Because `grossCents >= 0n` and `0n <= bps <= 35n < 10_000n`, `bigint` division truncates toward zero (equivalent to floor for non-negative operands), yielding `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.

### 5.2 Weighted Pro-Rata Split with `+1n` Remainder Prefix
Given `netCents >= 0n`, non-empty `weights` with every `weights[i] > 0n`, and `totalWeight = sum(weights)`:

1. **Base Shares:** For each index `i` in `0 .. weights.length - 1`:
   $$
   \text{base}_i = \left\lfloor \frac{\text{netCents} \cdot \text{weights}[i]}{\text{totalWeight}} \right\rfloor
   $$
   Accumulate `baseSum += base_i`.
2. **Remainder:**
   $$
   \text{remainder} = \text{netCents} - \text{baseSum}
   $$
   Because each floor drops a fractional part strictly less than `1`, summing over `n = weights.length` entries satisfies:
   $$
   0 \le \text{remainder} < n
   $$
3. **Prefix Distribution:**
   For `i` from `0` while `BigInt(i) < remainder`, increment `shares[i] += 1n`.

### 5.3 Strict Conservation Invariants
- $\sum_{i=0}^{n-1} \text{sharesCents}[i] = \text{baseSum} + \text{remainder} = \text{netCents}$
- $\text{feeCents} + \sum_{i=0}^{n-1} \text{sharesCents}[i] = \text{feeCents} + \text{netCents} = \text{grossCents}$

---

## 6. Error-Handling Behavior

All validation failures throw `RangeError` with clear, descriptive messages (fail-fast, no silent fallbacks):

| Condition | Error Type | Example Message |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | `'grossCents must be non-negative'` |
| `weights.length === 0` | `RangeError` | `'weights must not be empty'` |
| `weights[i] <= 0n` | `RangeError` | `'all weights must be strictly positive (> 0n)'` |
| Unknown `tier` at runtime | `RangeError` | `` `Unsupported fee tier: ${String(tier)}` `` |

---

## 7. Verification Strategy (`tests/bps_split.test.ts`)

Using `node:test` (`describe`, `it`) and `node:assert/strict`:

1. **Fee Tier Accuracy:** Verify `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`) against known `grossCents` values.
2. **Remainder-Prefix Splits:**
   - `10_000n`, `'retail'`, `[1n, 1n]` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [4_983n, 4_982n]`.
   - `100n`, `'internal'`, `[1n, 1n, 1n]` -> `sharesCents: [34n, 33n, 33n]`.
   - `101n`, `'internal'`, `[1n, 1n, 1n]` -> `sharesCents: [34n, 34n, 33n]`.
   - Unequal weights with multi-cent remainder.
3. **Boundary & Large `bigint` Cases:**
   - `grossCents = 0n` -> `feeCents: 0n`, `netCents: 0n`, `sharesCents: [0n, ...]`. 
   - Large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (e.g. `10n ** 24n`) to confirm zero precision loss.
   - Conservation invariant check (`feeCents + sum(sharesCents) === grossCents`) across all test cases.
4. **Input Validation & Error Paths:**
   - Negative `grossCents` (`-1n`) throws `RangeError`.
   - Empty `weights` (`[]`) throws `RangeError`.
   - Zero (`0n`) or negative (`-5n`) weight in any position throws `RangeError`.
