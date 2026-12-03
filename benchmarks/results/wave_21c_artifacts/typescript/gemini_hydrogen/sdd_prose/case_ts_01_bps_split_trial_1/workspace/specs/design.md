# Design Document: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Architecture Overview

The system consists of a single self-contained domain module and a corresponding Node-native test suite:

- **`src/bps_split.ts`**: Pure, stateless TypeScript module implementing tier-based basis-point fee deduction and exact pro-rata remainder-preserving allocation using `bigint` arithmetic.
- **`tests/bps_split.test.ts`**: Unit test suite authored with `node:test` and `node:assert/strict` verifying all acceptance scenarios, conservation invariants, boundary conditions, and error paths.

### Design Constraints

- **Erasable Syntax (`erasableSyntaxOnly`)**: Uses only type-level constructs (`type`, `interface`, `readonly`, type annotations) that erase cleanly without runtime emit such as `enum` or parameter properties.
- **Zero Floating-Point Arithmetic**: All monetary values, basis-point rates, weights, and intermediate products use `bigint` exclusively.
- **Strict Immutability & Type Safety**: All parameters, return types, lookup maps, and `SplitAllocation` fields are explicitly typed with `readonly` modifiers and zero `any` usage.

---

## 2. Public Types & Signatures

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

---

## 3. Internal Data Structures & Constants

### Basis-Point Schedule Lookup Table

Per Article VI, tier resolution uses a constant lookup table rather than conditional branching:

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

## 4. Algorithms & Control Flow

### 4.1 `allocateBpsSplit(grossCents, tier, weights)`

Execution proceeds in four deterministic stages:

1. **Input Validation (Fail-Fast)**
   - Check `grossCents < 0n`. If true, throw `RangeError`.
   - Check `weights.length === 0`. If true, throw `RangeError`.
   - Resolve `bps = FEE_TIER_BPS[tier]`. If `bps === undefined` (e.g., an untyped JavaScript caller passes an invalid tier string), throw `RangeError`.
   - Iterate through `weights` to validate that every weight `w > 0n` while accumulating `totalWeight`: if any `w <= 0n`, throw `RangeError`.

2. **Fee & Net Computation**
   - Compute exact truncated integer fee:
     `feeCents = (grossCents * bps) / BPS_DENOMINATOR`
   - Compute remaining net cents:
     `netCents = grossCents - feeCents`
   - Invariant: `feeCents >= 0n`, `netCents >= 0n`, and `feeCents + netCents === grossCents`.

3. **Pro-Rata Base Share Calculation**
   - Initialize `allocatedSum = 0n` and `baseShares: bigint[] = []`.
   - For each `w` in `weights`:
     - `share = (netCents * w) / totalWeight`
     - Push `share` to `baseShares` and add `share` to `allocatedSum`.

4. **Remainder Prefix Distribution**
   - Compute `remainder = netCents - allocatedSum`.
   - By properties of integer floor division, `0n <= remainder < BigInt(weights.length)`.
   - Construct `sharesCents: bigint[]` of length `weights.length`:
     - For index `i` from `0` to `weights.length - 1`:
       - Add `1n` to `baseShares[i]` if `BigInt(i) < remainder`, otherwise keep `baseShares[i]`.
   - Return `{ feeCents, netCents, sharesCents }`.

### 4.2 Conservation Invariant Proof

- `sum(sharesCents) = sum(baseShares) + remainder = allocatedSum + (netCents - allocatedSum) = netCents`.
- `feeCents + sum(sharesCents) = feeCents + netCents = feeCents + (grossCents - feeCents) = grossCents`.

### 4.3 Complexity

- **Time Complexity**: $O(n)$ where $n = \text{weights.length}$ (two linear passes over `weights`, bounded by `weights.length`).
- **Space Complexity**: $O(n)$ for the output `sharesCents` array.

---

## 5. Error-Handling Behavior

| Condition | Exception Type | Message Semantics |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | Descriptive message stating `grossCents` must be non-negative (`>= 0n`). |
| `weights.length === 0` | `RangeError` | Descriptive message stating `weights` must not be empty. |
| Any `w <= 0n` in `weights` | `RangeError` | Descriptive message stating every weight must be strictly greater than `0n` (including index/value context). |
| Unknown `tier` at runtime | `RangeError` | Descriptive message stating `tier` is not a valid `FeeTier`. |

All validation errors are thrown immediately before any allocation array is constructed, ensuring atomic failure.

---

## 6. Verification Plan (`tests/bps_split.test.ts`)

Using `node:test` (`describe`, `it`) and `node:assert/strict`:

1. **Exact Pro-Rata Split (Zero Remainder)**: `grossCents = 10_000n`, `'retail'`, `[1n, 2n, 2n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [1_993n, 3_986n, 3_986n]`.
2. **Remainder Prefix Distribution**: `grossCents = 1_000n`, `'internal'`, `[1n, 1n, 1n]` -> `feeCents = 0n`, `netCents = 1_000n`, `sharesCents = [334n, 333n, 333n]`.
3. **All Fee Tiers Schedule**: `grossCents = 100_000n`, `[1n]` across `'retail'` (`350n`), `'plus'` (`200n`), `'prime'` (`100n`), `'sovereign'` (`30n`), `'internal'` (`0n`).
4. **Zero Gross Cents**: `grossCents = 0n`, `'plus'`, `[3n, 7n]` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`.
5. **Large `bigint` Precision & Conservation**: `grossCents = 10_000_000_000_000_000_003n`, `'sovereign'`, `[1n, 3n, 5n]` verifying exact `bigint` arithmetic and `feeCents + sum(sharesCents) === grossCents`.
6. **Validation Rejections**:
   - `grossCents = -1n` throws `RangeError`.
   - `weights = []` throws `RangeError`.
   - `weights = [2n, 0n, 3n]` and `[2n, -1n]` throw `RangeError`.
