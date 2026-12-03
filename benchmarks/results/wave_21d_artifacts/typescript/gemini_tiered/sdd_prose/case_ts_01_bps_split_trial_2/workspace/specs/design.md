# Design Document: Basis-Point Fee and Pro-Rata Split Allocator (`bps_split`)

## 1. Architectural Overview

The `bps_split` module is a self-contained, pure-function TypeScript library targeting Node-native TypeScript execution (`erasableSyntaxOnly`). It separates fee schedule lookup, input validation, and exact `bigint` arithmetic into a cohesive module with zero runtime dependencies.

### File Layout

- `src/bps_split.ts` — Core implementation exporting `FeeTier`, `SplitAllocation`, and `allocateBpsSplit`.
- `tests/bps_split.test.ts` — Unit test suite built with `node:test` and `node:assert/strict`.

### Design Principles

- **Erasable TypeScript Only (`erasableSyntaxOnly`):** Uses string literal union types, `interface` declarations, `const` lookup tables, and standard ES functions. Avoids `enum`, `namespace`, and parameter properties.
- **Strict Type Safety:** Explicit annotations on every parameter, return type, internal constant, and `readonly` interface property, with zero `any` usage.
- **Exact `bigint` Conservation:** All monetary amounts, basis-point rates, weights, and remainder tracking use `bigint` exclusively—no `number` floating-point arithmetic or `Number()` conversions on monetary quantities.
- **Lookup-Table Dispatch:** Fee tier rates are stored in a frozen lookup structure rather than an `if/else` or `switch` chain.
- **Immutability & Purity:** `allocateBpsSplit` is deterministic, has no side effects, and never mutates the caller-supplied `weights` array.

---

## 2. Public API & Data Model (`src/bps_split.ts`)

### Exported Types

```ts
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}
```

### Exported Function Signature

```ts
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation;
```

### Internal Constants & Lookup Table

```ts
const BPS_DENOMINATOR: bigint = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
});
```

**Prototype-Safe Lookup:** Runtime lookup checks `Object.hasOwn(FEE_TIER_BPS, tier)` before reading `FEE_TIER_BPS[tier]`. This prevents prototype chain properties (e.g., `'toString'`, `'constructor'`, `'__proto__'`) from bypassing runtime tier validation.

---

## 3. Algorithm & Mathematical Specification

### Step-by-Step Execution Flow

1. **Validate Inputs (Fail-Fast):**
   - Check `grossCents < 0n`; if true, throw `RangeError`.
   - Check `Object.hasOwn(FEE_TIER_BPS, tier)`; if false, throw `RangeError`.
   - Check `weights.length === 0`; if true, throw `RangeError`.
   - Iterate over `weights` to compute `totalWeight: bigint`, validating that every `weight > 0n`; if any `weight <= 0n`, throw `RangeError`.

2. **Compute Fee and Net Cents:**
   - `const bps: bigint = FEE_TIER_BPS[tier];`
   - `const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;` (exact `bigint` division truncating toward zero; since `grossCents >= 0n` and `0n <= bps <= 35n < 10_000n`, `0n <= feeCents <= grossCents`).
   - `const netCents: bigint = grossCents - feeCents;` (guarantees `netCents >= 0n` and `feeCents + netCents === grossCents`).

3. **Compute Pro-Rata Base Shares:**
   - Allocate a new array `shares: bigint[] = new Array<bigint>(weights.length)`.
   - Initialize `allocatedSum: bigint = 0n`.
   - For each index `i` from `0` to `weights.length - 1`:
     - `const baseShare: bigint = (netCents * weights[i]) / totalWeight;`
     - `shares[i] = baseShare;`
     - `allocatedSum += baseShare;`

4. **Distribute Remainder as `+1n` Prefix:**
   - Compute `let remainder: bigint = netCents - allocatedSum;`.
   - **Invariant Proof:** For each `i`, `baseShare[i] = floor((netCents * weights[i]) / totalWeight)`, so:
     - `(netCents * weights[i]) / totalWeight - 1 < baseShare[i] <= (netCents * weights[i]) / totalWeight`.
     - Summing across all `n = weights.length` elements yields `netCents - n < allocatedSum <= netCents`.
     - Therefore `0n <= remainder < BigInt(weights.length)` always holds.
   - Iterate `i` from `0` while `remainder > 0n` (guaranteed to terminate in fewer than `weights.length` steps):
     - `shares[i] += 1n;`
     - `remainder -= 1n;`
   - Using `remainder` directly as a `bigint` countdown avoids converting `remainder` to a JS `number`, preserving pure `bigint` arithmetic.

5. **Return Allocation:**
   - Return `{ feeCents, netCents, sharesCents: shares }`.

### Invariants Guaranteed on Return

- `feeCents >= 0n` and `netCents >= 0n`
- `feeCents + netCents === grossCents`
- `sharesCents.length === weights.length`
- `sharesCents.every((share: bigint): boolean => share >= 0n)`
- `sharesCents.reduce((acc: bigint, s: bigint): bigint => acc + s, 0n) === netCents`
- `feeCents + sum(sharesCents) === grossCents` (strict cent conservation)
- When `grossCents === 0n`: `feeCents === 0n`, `netCents === 0n`, `remainder === 0n`, and `sharesCents` contains `0n` for every weight.

### Complexity & Boundedness

- **Time Complexity:** `O(n)` where `n = weights.length` (one validation/sum pass, one base-share pass, and one remainder prefix pass of at most `n - 1` iterations).
- **Space Complexity:** `O(n)` for the returned `sharesCents` array.
- **Bounded Execution:** Every loop is strictly bounded by `weights.length`.

---

## 4. Error Handling Design

All invalid inputs fail fast before any allocation work is performed and throw `RangeError` (subclass of `Error`) with clear, actionable diagnostic messages:

| Condition | Exception Type | Message Pattern |
|---|---|---|
| `grossCents < 0n` | `RangeError` | `grossCents must be non-negative, received ${grossCents}` |
| `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | `Invalid fee tier: ${String(tier)}` |
| `weights.length === 0` | `RangeError` | `weights must not be empty` |
| `weights[i] <= 0n` | `RangeError` | `weights[${i}] must be strictly positive, received ${weights[i]}` |

No errors are caught or suppressed internally.

---

## 5. Verification Strategy (`tests/bps_split.test.ts`)

The test suite uses Node's built-in `node:test` (`describe`, `it`) and `node:assert/strict` (`assert.deepEqual`, `assert.equal`, `assert.throws`) with explicit TypeScript annotations and zero `any`.

### Test Matrix

1. **Fee Tier Coverage (`REQ-01`, `REQ-02`, `REQ-03`):**
   - Verify exact fee and net outputs for all five tiers: `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`), including truncating integer division cases (e.g., `5_000n` on `'sovereign'` -> `1n`).
2. **Pro-Rata & Remainder Prefix Distribution (`REQ-04`, `REQ-05`, `REQ-06`):**
   - Exact even split (`100_000n`, `'retail'`, `[1n, 1n]`).
   - Single-cent remainder (`100n`, `'internal'`, `[1n, 1n, 1n]` -> `[34n, 33n, 33n]`).
   - Multi-cent remainder with asymmetric weights (`10_000n`, `'plus'`, `[1n, 2n, 4n]` -> `[1_426n, 2_852n, 5_702n]`).
   - Single-recipient split (`weights = [1n]` or `[42n]`).
3. **Boundary & Large-Value Cases (`REQ-06`, `REQ-07`, `REQ-13`):**
   - `grossCents = 0n` with single and multiple weights -> all `0n`.
   - `grossCents = 1n` with multiple weights -> `[1n, 0n, ...]`.
   - Large `bigint` exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10_000_000_000_000_000_000_001n`, `'sovereign'`, `[1n, 3n, 5n]`) verifying exact conservation.
4. **Input Immutability (`REQ-14`):**
   - Pass a frozen or snapshot-copied `weights` array and verify contents are unchanged after execution.
5. **Validation & Error Paths (`REQ-08` through `REQ-11`):**
   - Negative `grossCents` (`-1n`, `-100_000n`) -> `RangeError`.
   - Empty `weights` (`[]`) -> `RangeError`.
   - Zero weight (`[2n, 0n, 3n]`) and negative weight (`[2n, -1n]`) -> `RangeError`.
   - Unknown runtime tier (`'enterprise' as unknown as FeeTier`) and prototype key (`'toString' as unknown as FeeTier`) -> `RangeError`.

### Execution Commands

- Run tests directly with Node-native TypeScript: `node --test tests/bps_split.test.ts`
- Typecheck with erasable syntax enforcement (when `tsc` is available): `tsc --noEmit --erasableSyntaxOnly`