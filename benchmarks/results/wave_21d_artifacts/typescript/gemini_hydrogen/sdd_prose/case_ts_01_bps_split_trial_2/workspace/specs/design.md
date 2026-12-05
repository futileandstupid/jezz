# design.md
# Architecture & Design: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview & Architecture

The system consists of a single cohesive, zero-dependency TypeScript module (`src/bps_split.ts`) and its corresponding `node:test` verification suite (`tests/bps_split.test.ts`).

### Design Goals & Constraints
- **Node-Native TypeScript (`erasableSyntaxOnly`):** All type constructs (`type`, `interface`, `readonly`) are strictly erasable so the module executes directly under Node's type-stripping mode without `enum`, `namespace`, parameter properties, or `any`.
- **Exact `bigint` Arithmetic:** All monetary cent values, basis points, weights, and intermediate products use `bigint` integer arithmetic. Floating-point `number` arithmetic is never used for monetary calculations.
- **Strict Conservation:** Every allocation satisfies `feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`.
- **Deterministic Lookup:** Fee tier basis points are resolved via a constant `Record<FeeTier, bigint>` lookup table rather than conditional branching.

### Module Layout

| File | Responsibility |
| --- | --- |
| `src/bps_split.ts` | Public types (`FeeTier`, `SplitAllocation`), fee schedule constant, input validation, and `allocateBpsSplit` implementation. |
| `tests/bps_split.test.ts` | Unit tests using `node:test` and `node:assert/strict` covering all tiers, remainder distribution, zero amounts, and error conditions. |

---

## 2. Public Types & Function Signatures

All exported symbols in `src/bps_split.ts` match `spec.md`:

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

### 3.1 Input Validation & Tier Lookup

1. **Gross Cents Check:** Verify `grossCents >= 0n`. If `grossCents < 0n`, throw `RangeError` immediately.
2. **Tier Lookup:** Resolve `bps` from `FEE_TIER_BPS[tier]` (using `Object.hasOwn(FEE_TIER_BPS, tier)` to guard against invalid runtime values). If not found, throw `RangeError`.
3. **Weights Check & Total Weight:**
   - If `weights.length === 0`, throw `RangeError`.
   - Iterate through `weights`, verifying each `w > 0n`. If any `w <= 0n`, throw `RangeError`.
   - Accumulate `totalWeight += w` during the single validation pass.

### 3.2 Fee & Net Computation

Using exact `bigint` division (which truncates toward zero; since operands are non-negative, truncation equals floor):

```ts
const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
const netCents: bigint = grossCents - feeCents;
```

Because `0n <= bps <= 35n < 10_000n` and `grossCents >= 0n`, we have `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.

### 3.3 Pro-Rata Base Shares & Remainder-Prefix Distribution

1. **Base Shares Pass:**
   - Allocate an array `shares: bigint[]` of length `weights.length`.
   - Initialize `allocatedCents = 0n`.
   - For each index `i` from `0` to `weights.length - 1`:
     - `base = (netCents * weights[i]) / totalWeight`
     - `shares[i] = base`
     - `allocatedCents += base`
2. **Remainder Calculation:**
   - `remainder = netCents - allocatedCents`
   - By integer division properties, each truncated term loses less than `1n`, so `0n <= remainder < BigInt(weights.length)`.
3. **Remainder-Prefix Pass:**
   - For each index `i` from `0` to `weights.length - 1` while `BigInt(i) < remainder`:
     - `shares[i] += 1n`
4. **Return Value:**
   - Return `{ feeCents, netCents, sharesCents: shares }` (frozen with `Object.freeze` on both `shares` and the returned object to enforce runtime immutability alongside `readonly` types).

### Complexity
- **Time Complexity:** `O(n)` where `n = weights.length` (one pass for weight validation/summation, one pass for base shares, and at most `n - 1` iterations for remainder prefix).
- **Space Complexity:** `O(n)` for the output `sharesCents` array.

---

## 4. Error Handling & Boundary Conditions

| Condition | Exception Type | Behavior |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | Thrown before any allocation; message states `grossCents` must be non-negative. |
| `weights.length === 0` | `RangeError` | Thrown before any allocation; message states `weights` must not be empty. |
| Any `w <= 0n` in `weights` | `RangeError` | Thrown before any allocation; message states all weights must be positive (`> 0n`). |
| Unknown `tier` at runtime | `RangeError` | Thrown via `Object.hasOwn` guard on `FEE_TIER_BPS`; message identifies the invalid tier. |
| `grossCents === 0n` | None (valid) | Returns `{ feeCents: 0n, netCents: 0n, sharesCents: [0n, ...] }`. |
| `grossCents` small (`(grossCents * bps) < 10_000n`) | None (valid) | `feeCents` truncates to `0n`; `netCents === grossCents`. |

---

## 5. Verification Strategy (`tests/bps_split.test.ts`)

The test suite in `tests/bps_split.test.ts` uses `node:test` (`describe`, `it`) and `node:assert/strict` to verify:
- **All Acceptance Scenarios:**
  - Even split with `'retail'` tier (`10_000n`, `[1n, 1n]` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [4_983n, 4_982n]`).
  - Remainder-prefix distribution across three equal weights (`1_000n`, `'internal'`, `[1n, 1n, 1n]` -> `[334n, 333n, 333n]`).
  - Exact fee calculation across all five tiers (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) on `100_000n` with `[3n, 7n]`.
  - Zero gross cents (`0n`, `'plus'`, `[2n, 5n]` -> `feeCents: 0n`, `netCents: 0n`, `sharesCents: [0n, 0n]`).
- **Validation & Error Paths:**
  - Negative `grossCents` (`-1n`) throws `RangeError`.
  - Empty `weights` (`[]`) throws `RangeError`.
  - Zero weight (`[2n, 0n]`) and negative weight (`[2n, -3n]`) throw `RangeError`.
- **Conservation & Large `bigint` Invariants:**
  - Single recipient (`weights = [1n]`) receives `100%` of `netCents`.
  - Large `bigint` amounts exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10_000_000_000_000_000_000n`) conserve `feeCents + sum(sharesCents) === grossCents` without precision loss.
