# Design Document: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Architecture & Module Layout

This design defines a single-responsibility, pure functional TypeScript module for exact basis-point fee calculation and pro-rata net cent allocation using `bigint` arithmetic.

### File Structure
- `src/bps_split.ts` — Public types, basis-point schedule lookup table, input validation, and `allocateBpsSplit` implementation.
- `tests/bps_split.test.ts` — Automated unit test suite built with Node's built-in `node:test` and `node:assert/strict` modules.

### Runtime & Compiler Constraints
- **Node-native TypeScript (`erasableSyntaxOnly`):** Uses only erasable TypeScript syntax (string-literal union types, `interface`, `readonly` modifiers, explicit type annotations). Avoids `enum`, `namespace`, and parameter properties so Node can execute `.ts` files directly via type stripping.
- **Strict Typing:** Explicit annotations on all parameters, local constants/helpers, and return types; zero usage of `any`.
- **Zero External Dependencies:** Relies exclusively on standard ECMAScript `bigint` primitives and Node built-ins (`node:test`, `node:assert/strict` in tests).
- **Purity & Determinism:** `allocateBpsSplit` is completely pure, performs no I/O, and never mutates the caller's `weights` array.

---

## 2. Public API & Type Definitions

All exported symbols in `src/bps_split.ts` strictly match `spec.md`:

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

To avoid `if/else` chains (Article VI) and ensure O(1) lookup, basis-point rates are stored in a frozen, read-only lookup table:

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

Runtime tier validation uses `Object.hasOwn(FEE_TIER_BPS, tier)` rather than `tier in FEE_TIER_BPS` or truthiness checks. This guarantees both:
1. `'internal'` (whose value is `0n`, a falsy `bigint`) is accepted.
2. Inherited `Object.prototype` keys (such as `'toString'` or `'constructor'`) cast to `FeeTier` at runtime are safely rejected.

---

## 3. Algorithms & Mathematical Invariants

### 3.1 Execution Pipeline

`allocateBpsSplit(grossCents, tier, weights)` executes in four deterministic phases:

1. **Input Validation (Fail-Fast):**
   - Verify `grossCents >= 0n`.
   - Resolve `bps` from `FEE_TIER_BPS` after confirming `Object.hasOwn(FEE_TIER_BPS, tier)`.
   - Verify `weights.length > 0`.
   - Iterate over `weights`, validating that every element `w` satisfies `w > 0n` while accumulating `totalWeight`.
2. **Basis-Point Fee & Net Computation:**
   - `feeCents = (grossCents * bps) / BPS_DENOMINATOR`
   - `netCents = grossCents - feeCents`
   - Because `0n <= bps <= 35n < 10_000n` and `grossCents >= 0n`, integer division truncates toward zero and guarantees `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.
3. **Pro-Rata Base Share Calculation:**
   - Allocate `shares: bigint[] = new Array<bigint>(weights.length)`.
   - Track `allocatedBase: bigint = 0n`.
   - For each index `i` from `0` to `weights.length - 1`:
     - `baseShare = (netCents * weights[i]) / totalWeight`
     - `shares[i] = baseShare`
     - `allocatedBase += baseShare`
4. **Remainder Prefix Distribution:**
   - Compute `remainder: bigint = netCents - allocatedBase`.
   - For each index `i` from `0` to `weights.length - 1` while `BigInt(i) < remainder`:
     - `shares[i] += 1n`
   - Return `{ feeCents, netCents, sharesCents: shares }`.

### 3.2 Proof of Remainder Bound & Cent Conservation

Let $N = \text{netCents} \ge 0$, $n = \text{weights.length} \ge 1$, $w_i > 0$, and $W = \sum_{i=0}^{n-1} w_i > 0$.

For each $i$, exact integer division satisfies:
$$\frac{N \cdot w_i}{W} - 1 < \left\lfloor \frac{N \cdot w_i}{W} \right\rfloor \le \frac{N \cdot w_i}{W}$$

Summing across all $i \in \{0, \dots, n-1\}$:
$$N - n < \sum_{i=0}^{n-1} \text{baseShare}_i \le N$$

Therefore, $\text{remainder} = N - \sum \text{baseShare}_i$ strictly satisfies:
$$0 \le \text{remainder} < n$$

Because `remainder` is strictly less than `weights.length`, adding `1n` to the first `remainder` elements (`BigInt(i) < remainder`) is always in-bounds and distributes the exact remainder without requiring a second pass. Consequently:
- `sum(sharesCents) === allocatedBase + remainder === netCents`
- `feeCents + sum(sharesCents) === feeCents + netCents === grossCents`
- `sharesCents.length === weights.length`

### 3.3 Complexity & Precision
- **Time Complexity:** $O(n)$ in `weights.length` (one validation/sum pass, one base-share pass, and one bounded remainder prefix loop of at most $n - 1$ iterations).
- **Space Complexity:** $O(n)$ for the returned `sharesCents` array.
- **Arbitrary Precision:** All arithmetic uses `bigint`, avoiding IEEE-754 `Number` conversion entirely and preserving exactness well beyond `Number.MAX_SAFE_INTEGER`.

---

## 4. Error-Handling Behavior

All invalid inputs fail fast by throwing a `RangeError` with a descriptive message before any allocation result is constructed. No errors are caught or swallowed.

| Condition | Exception | Example Message |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | `grossCents must be non-negative, received ${grossCents.toString()}` |
| `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | `Unknown fee tier: ${String(tier)}` |
| `weights.length === 0` | `RangeError` | `weights must contain at least one positive weight` |
| `weights[i] <= 0n` | `RangeError` | `weights[${i}] must be greater than 0n, received ${weights[i].toString()}` |

### Helper Decomposition

To keep `allocateBpsSplit` concise and cohesive, validation can be structured via small internal, unexported helper functions with explicit types:
- `resolveTierBps(tier: FeeTier): bigint` — Validates membership via `Object.hasOwn` and returns the corresponding basis-point `bigint`.
- `sumPositiveWeights(weights: readonly bigint[]): bigint` — Validates non-empty array and positive elements, returning `totalWeight`.

---

## 5. Verification Plan (`tests/bps_split.test.ts`)

The `node:test` suite will import `{ describe, it }` from `'node:test'`, `assert` from `'node:assert/strict'`, and `allocateBpsSplit` (plus `type FeeTier`, `type SplitAllocation`) from `'../src/bps_split.ts'` (or matching Node module resolution).

### Test Cases
1. **Retail tier with remainder prefix:** `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` yields `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [3_322n, 3_322n, 3_321n]`, and total conservation `10_000n`.
2. **All five fee tiers:** `grossCents = 100_000n`, `weights = [1n]` across `'retail'` (`350n`), `'plus'` (`200n`), `'prime'` (`100n`), `'sovereign'` (`30n`), and `'internal'` (`0n`).
3. **Non-uniform weights with remainder:** `allocateBpsSplit(100n, 'internal', [1n, 2n, 3n])` yields `sharesCents = [17n, 33n, 50n]`.
4. **Zero gross amount:** `allocateBpsSplit(0n, 'plus', [2n, 5n])` yields `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`.
5. **Large `bigint` precision:** `grossCents = 10_000_000_000_000_000_000_001n`, `tier = 'sovereign'`, `weights = [1n, 2n, 4n]` verifies exact `feeCents === (grossCents * 3n) / 10_000n` and `feeCents + sum(sharesCents) === grossCents`.
6. **Validation failures (all throw `RangeError`):**
   - Negative `grossCents` (`-1n`)
   - Empty `weights` (`[]`)
   - Zero weight (`[1n, 0n]`)
   - Negative weight (`[1n, -5n]`)
   - Unrecognized runtime tier (`'enterprise' as FeeTier` and prototype key `'toString' as FeeTier`)
