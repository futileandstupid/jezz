# design.md
# Design: Basis-Points Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview & Architectural Goals

This document defines the architecture, exact TypeScript interfaces, `bigint` arithmetic algorithms, validation rules, and verification plan for `src/bps_split.ts` and `tests/bps_split.test.ts`.

Key design goals:
- **Node-Native TypeScript (`erasableSyntaxOnly`):** All types, interfaces, and annotations are strictly erasable (no `enum`, no parameter properties, no `namespace` runtime emits, no `any`). The module can run directly under Node's type-stripping runtime.
- **Exact Integer Conservation:** All monetary values and weights use `bigint`. No floating-point `number` arithmetic is performed anywhere in fee calculation or pro-rata distribution.
- **Table-Driven Fee Lookup:** Fee basis points are resolved via an immutable lookup table (`FEE_TIER_BPS`) with prototype-safe key checking (`Object.hasOwn`).
- **Fail-Fast Validation:** Invalid inputs (`grossCents < 0n`, empty `weights`, non-positive weights, or unknown runtime `tier`) throw descriptive errors before any allocation is returned.

---

## 2. Module Layout

| File | Responsibility |
| --- | --- |
| `src/bps_split.ts` | Public types (`FeeTier`, `SplitAllocation`), `FEE_TIER_BPS` lookup table, input validation, and `allocateBpsSplit` implementation. |
| `tests/bps_split.test.ts` | `node:test` + `node:assert/strict` unit test suite covering all tiers, remainder distribution, zero gross, conservation invariants, and error cases. |

---

## 3. Exact Public Types, Constants, and Function Signatures

### 3.1 Public Types & Function (`src/bps_split.ts`)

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

### 3.2 Internal Constants

```ts
const BPS_DENOMINATOR: bigint = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};
```

Using `Readonly<Record<FeeTier, bigint>>` with a union type `FeeTier` satisfies `erasableSyntaxOnly` (unlike `enum`) and enforces exhaustiveness at compile time.

---

## 4. Algorithms & Mathematical Invariants

### 4.1 Fee & Net Computation

1. Resolve `bps = FEE_TIER_BPS[tier]`.
2. Compute integer fee (truncated toward zero, which equals floor for `grossCents >= 0n` and `bps >= 0n`):
   ```ts
   const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
   const netCents: bigint = grossCents - feeCents;
   ```
3. Since `0n <= bps <= 35n < 10_000n` and `grossCents >= 0n`, we always have:
   - `0n <= feeCents <= grossCents`
   - `0n <= netCents <= grossCents`
   - `feeCents + netCents === grossCents`

### 4.2 Pro-Rata Base Share & Prefix Remainder Distribution

1. Compute `totalWeight` while validating each weight:
   ```ts
   let totalWeight: bigint = 0n;
   for (let i = 0; i < weights.length; i += 1) {
     const w: bigint = weights[i]!;
     if (w <= 0n) {
       throw new RangeError(`weights[${i}] must be > 0n, received ${w}`);
     }
     totalWeight += w;
   }
   ```
   Because `weights.length >= 1` and every `w > 0n`, `totalWeight >= 1n` (division by zero is impossible).

2. Compute base shares and track their sum:
   ```ts
   const baseShares: bigint[] = new Array<bigint>(weights.length);
   let allocatedBase: bigint = 0n;
   for (let i = 0; i < weights.length; i += 1) {
     const base: bigint = (netCents * weights[i]!) / totalWeight;
     baseShares[i] = base;
     allocatedBase += base;
   }
   ```

3. Compute remainder and distribute `1n` to the prefix:
   ```ts
   let remainder: bigint = netCents - allocatedBase;
   const sharesCents: bigint[] = new Array<bigint>(weights.length);
   for (let i = 0; i < weights.length; i += 1) {
     if (remainder > 0n) {
       sharesCents[i] = baseShares[i]! + 1n;
       remainder -= 1n;
     } else {
       sharesCents[i] = baseShares[i]!;
     }
   }
   ```
   **Why decrement `remainder` instead of `Number(remainder)`:** Decrementing `remainder -= 1n` keeps the entire distribution loop in exact `bigint` arithmetic without converting `remainder` to a `number`.

4. **Proof of Remainder Bound & Exact Conservation:**
   - For each index `i`, `baseShares[i] = floor((netCents * w_i) / totalWeight)`, so:
     `(netCents * w_i) / totalWeight - 1 < baseShares[i] <= (netCents * w_i) / totalWeight`
   - Summing over `i = 0 .. n - 1` (with `sum(w_i) = totalWeight`):
     `netCents - n < allocatedBase <= netCents`
   - Therefore `0n <= remainder < BigInt(weights.length)`.
   - Adding `1n` to the first `remainder` elements distributes every remaining cent without exhausting the array, guaranteeing:
     - `sum(sharesCents) === netCents`
     - `feeCents + sum(sharesCents) === grossCents`

---

## 5. Input Validation & Error-Handling Behavior

All validation runs up front in `allocateBpsSplit` before any allocation is computed or returned:

| Check | Condition | Exception Thrown | Message Guidance |
| --- | --- | --- | --- |
| 1. Non-negative gross | `grossCents < 0n` | `RangeError` | `grossCents must be non-negative (>= 0n), received ${grossCents}` |
| 2. Known fee tier | `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | `Unknown fee tier: ${String(tier)}` |
| 3. Non-empty weights | `weights.length === 0` | `RangeError` | `weights must not be empty` |
| 4. Positive weights | `w <= 0n` for any `w` in `weights` | `RangeError` | `weights[${i}] must be strictly positive (> 0n), received ${w}` |

Notes:
- `Object.hasOwn(FEE_TIER_BPS, tier)` prevents prototype-chain keys (e.g., `'toString'`, `'constructor'`) from bypassing runtime tier validation when called from untyped JS or cast inputs.
- Returning a frozen or fresh `readonly` object `{ feeCents, netCents, sharesCents }` ensures callers cannot mutate the returned structure through the public TypeScript type.

---

## 6. Verification Plan (`tests/bps_split.test.ts`)

Author unit tests using `node:test` (`describe`, `it`) and `node:assert/strict`:

1. **Standard retail split:** `allocateBpsSplit(10_000n, 'retail', [1n, 1n])` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [4_983n, 4_982n]`, conservation holds.
2. **Prefix remainder distribution:** `allocateBpsSplit(100n, 'internal', [1n, 1n, 1n])` -> `feeCents: 0n`, `netCents: 100n`, `sharesCents: [34n, 33n, 33n]`.
3. **Unequal weights & remainder:** e.g., `allocateBpsSplit(100n, 'internal', [1n, 2n, 3n])` -> verifies exact `bigint` pro-rata floor + prefix remainder and conservation.
4. **All supported tiers:** `grossCents = 100_000n`, `weights = [1n]` across `'retail'` (`350n`), `'plus'` (`200n`), `'prime'` (`100n`), `'sovereign'` (`30n`), and `'internal'` (`0n`).
5. **Zero gross amount:** `allocateBpsSplit(0n, 'plus', [2n, 3n])` -> `feeCents: 0n`, `netCents: 0n`, `sharesCents: [0n, 0n]`.
6. **Large `bigint` values:** Values exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10n ** 24n`) to verify zero precision loss.
7. **Validation errors:**
   - `grossCents = -1n` throws `RangeError`.
   - `weights = []` throws `RangeError`.
   - `weights = [2n, 0n]` and `weights = [2n, -1n]` throw `RangeError`.
   - Runtime unknown tier (e.g., `'enterprise' as FeeTier` and `'toString' as FeeTier`) throws `RangeError`.
