# Design Document: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Architecture Overview

The `bps_split` module is a zero-dependency, Node-native TypeScript (`erasableSyntaxOnly`) library that performs exact basis-point (bps) fee deduction and cent-conserving pro-rata allocation across weighted recipients using `bigint` integer arithmetic.

### Module Layout

| File | Responsibility |
| :--- | :--- |
| `src/bps_split.ts` | Public type definitions, constant fee-tier lookup table, input validation, and `allocateBpsSplit` implementation. |
| `tests/bps_split.test.ts` | `node:test` and `node:assert/strict` unit test suite verifying tiers, remainder distribution, invariants, immutability, large `bigint` precision, and error handling. |

### Design Principles
- **Erasable TypeScript Only (`erasableSyntaxOnly`)**: Uses union types, `interface`, and `const` lookup objects instead of `enum`, `namespace`, or parameter properties so Node can execute `.ts` files directly via type stripping.
- **Exact Integer Arithmetic**: Every monetary value, weight, denominator, and intermediate product is a `bigint`. No `number` floating-point arithmetic is used in monetary calculations.
- **Table-Driven Dispatch**: Tier-to-bps mapping uses a `Readonly<Record<FeeTier, bigint>>` constant lookup table rather than `if`/`else if` chains.
- **Fail-Fast Validation**: All inputs are validated up front before computing fees or allocations, raising descriptive `RangeError` instances.
- **Immutability**: The input `weights` array is never mutated, and the returned `SplitAllocation` (and its `sharesCents` array) exposes `readonly` types and frozen runtime objects.

---

## 2. Public API & Data Model

Exact exported declarations in `src/bps_split.ts`:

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
const BPS_DENOMINATOR: bigint = 10_000n;

const TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
});
```

| `FeeTier` | `TIER_BPS[tier]` | Effective Rate |
| :--- | :--- | :--- |
| `'retail'` | `35n` | `0.35%` |
| `'plus'` | `20n` | `0.20%` |
| `'prime'` | `10n` | `0.10%` |
| `'sovereign'` | `3n` | `0.03%` |
| `'internal'` | `0n` | `0.00%` |

---

## 3. Algorithms & Mathematical Invariants

### 3.1 Execution Flow

1. **Validate `grossCents`**: Reject if `grossCents < 0n`.
2. **Resolve & Validate `tier`**: Check `Object.hasOwn(TIER_BPS, tier)` (preventing `Object.prototype` key collisions such as `'toString'` or `'constructor'` at runtime). Read `const bps: bigint = TIER_BPS[tier]`.
3. **Validate `weights` and Compute `totalWeight`**:
   - Reject if `weights.length === 0`.
   - Iterate over `weights` with index `i` (`0 <= i < weights.length`): reject if `weights[i] <= 0n`; accumulate `totalWeight += weights[i]`.
4. **Compute Fee & Net Proceeds**:
   - `feeCents = (grossCents * bps) / BPS_DENOMINATOR` (truncated toward zero; since `grossCents >= 0n` and `0n <= bps < 10_000n`, `0n <= feeCents <= grossCents`).
   - `netCents = grossCents - feeCents` (`netCents >= 0n`).
5. **Compute Base Pro-Rata Shares**:
   - Allocate a fresh `shares: bigint[]` array of length `weights.length`.
   - Track `allocatedBase: bigint = 0n`.
   - For each index `i`, compute `base = (netCents * weights[i]) / totalWeight`, store `shares[i] = base`, and add `allocatedBase += base`.
6. **Distribute Remainder Prefix**:
   - Compute `remainder: bigint = netCents - allocatedBase`.
   - For each index `i` from `0` to `weights.length - 1`: if `BigInt(i) < remainder`, increment `shares[i] += 1n`.
7. **Return Immutable Result**:
   - Freeze `shares` and return `Object.freeze({ feeCents, netCents, sharesCents: shares })`.

### 3.2 Proof of Conservation & Remainder Bounds

Let $N = \text{netCents} \ge 0$, $k = \text{weights.length} \ge 1$, $w_i \ge 1$, and $W = \sum_{i=0}^{k-1} w_i > 0$.

For each recipient $i$, integer division yields:

$$\frac{N w_i}{W} - 1 < b_i = \left\lfloor \frac{N w_i}{W} \right\rfloor \le \frac{N w_i}{W}$$

Summing across all $k$ recipients:

$$N - k < \sum_{i=0}^{k-1} b_i \le N$$

Therefore the remainder $r = N - \sum_{i=0}^{k-1} b_i$ strictly satisfies:

$$0 \le r \le k - 1 < k$$

Because $r < k$, adding `1n` to every index $i$ with `BigInt(i) < r` adds `1n` to exactly $r$ distinct slots (`0` through `Number(r) - 1`), guaranteeing:
- $\sum_{i=0}^{k-1} \text{sharesCents}[i] = \sum_{i=0}^{k-1} b_i + r = N = \text{netCents}$
- $\text{feeCents} + \sum_{i=0}^{k-1} \text{sharesCents}[i] = \text{feeCents} + \text{netCents} = \text{grossCents}$

### 3.3 Complexity & Bounded Execution
- **Time Complexity**: $O(k)$ where $k = \text{weights.length}$ (three bounded linear passes; no recursion, no unbounded loops).
- **Space Complexity**: $O(k)$ for the returned `sharesCents` array.

---

## 4. Error-Handling Behavior

All validation failures throw `RangeError` with descriptive messages and never swallow exceptions:

| Condition | Requirement | Exception | Message Guidance |
| :--- | :--- | :--- | :--- |
| `grossCents < 0n` | `REQ-VAL-01` | `RangeError` | Includes `grossCents` and states it must be non-negative (`>= 0n`). |
| `!Object.hasOwn(TIER_BPS, tier)` | `REQ-VAL-04` | `RangeError` | Includes `String(tier)` and states the fee tier is unrecognized. |
| `weights.length === 0` | `REQ-VAL-02` | `RangeError` | States `weights` must not be empty. |
| Any `w <= 0n` in `weights` | `REQ-VAL-03` | `RangeError` | Includes the invalid weight and index, stating weights must be strictly positive (`> 0n`). |

---

## 5. Verification Strategy (`tests/bps_split.test.ts`)

Tests are authored with `node:test` (`describe`, `it`) and `node:assert/strict`, importing directly from `../src/bps_split.ts` so they run natively under `node --test`:

1. **Fee Tier Schedule**: Verify exact `feeCents`, `netCents`, and `sharesCents` for `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`) on `grossCents = 100_000n` and `[1n]`.
2. **Even & Weighted Splits with Remainder Prefix**:
   - `10_000n`, `'retail'`, `[1n, 1n]` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [4_983n, 4_982n]`.
   - `10n`, `'internal'`, `[1n, 1n, 1n, 1n]` -> `sharesCents: [3n, 3n, 2n, 2n]`.
   - `1_000n`, `'plus'`, `[1n, 2n, 4n]` -> `feeCents: 2n`, `netCents: 998n`, `sharesCents: [143n, 285n, 570n]`.
3. **Boundary & Arbitrary-Precision Values**:
   - `grossCents = 0n` -> `feeCents: 0n`, `netCents: 0n`, `sharesCents: [0n, 0n]`.
   - `grossCents = 10n ** 24n + 7n`, `'sovereign'`, `[3n, 7n, 11n]` -> exact conservation `feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`.
4. **Immutability**: Verify input `weights` array is unchanged after invocation and returned object/array are frozen.
5. **Validation Failures**: Verify `assert.throws(..., RangeError)` for `grossCents = -1n`, `weights = []`, `weights = [2n, 0n]`, `weights = [2n, -3n]`, invalid tier `'vip' as FeeTier`, and prototype property `'toString' as FeeTier`.
