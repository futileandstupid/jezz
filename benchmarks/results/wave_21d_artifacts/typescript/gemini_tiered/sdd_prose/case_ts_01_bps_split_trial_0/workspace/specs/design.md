# Design Document: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Architecture Overview

This design specifies the implementation architecture for the exact integer (`bigint`) basis-point fee calculator and conserved pro-rata split allocator defined in `spec.md`.

### Module Layout

| File | Responsibility |
| --- | --- |
| `src/bps_split.ts` | Exports public types (`FeeTier`, `SplitAllocation`) and the pure allocation function `allocateBpsSplit`. Contains the frozen basis-point lookup table and input validation logic. |
| `tests/bps_split.test.ts` | Comprehensive `node:test` unit test suite using `node:assert/strict` covering all fee tiers, remainder distribution, conservation invariants, large `bigint` precision, immutability, and error paths. |

### Runtime & TypeScript Constraints

- **Node-Native TypeScript (`erasableSyntaxOnly`)**: Only type-level constructs that can be stripped without emit transformations are used. String literal unions (`type FeeTier = ...`) and `interface` declarations replace TypeScript `enum`, `namespace`, and parameter properties.
- **Strict Type Safety**: Zero usage of `any`; all function parameters, local helpers, constants, and return types are explicitly annotated.
- **Exact Integer Arithmetic**: All monetary calculations and weights use `bigint`. Floating-point (`number`) is never used for monetary values, rates, or shares, eliminating IEEE-754 rounding drift and supporting arbitrary-precision amounts beyond `Number.MAX_SAFE_INTEGER`.
- **Purity & Immutability**: `allocateBpsSplit` is a pure function with no I/O or shared mutable state. The caller-supplied `weights` array is never mutated, and the returned `SplitAllocation` exposes `readonly` properties and a freshly allocated `sharesCents` array.

---

## 2. Public API & Data Structures

All public exports in `src/bps_split.ts` preserve the exact names and signatures mandated by `spec.md`:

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

To avoid `if/else` chains (Constitution Article VI) and guarantee compile-time exhaustiveness across all `FeeTier` members, basis-point rates are stored in a frozen `Record<FeeTier, bigint>` lookup table:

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

Runtime tier lookups guard against prototype-chain keys (e.g., `'toString'`, `'__proto__'`, `'constructor'`) via `Object.hasOwn(FEE_TIER_BPS, tier)` before indexing.

---

## 3. Algorithms & Mathematical Invariants

### Step-by-Step Execution Flow (`allocateBpsSplit`)

1. **Validate `grossCents` (REQ-07)**
   - If `grossCents < 0n`, throw `RangeError`.
2. **Resolve & Validate `tier` (REQ-01, REQ-10)**
   - Check `Object.hasOwn(FEE_TIER_BPS, tier)`. If false, throw `RangeError`.
   - Read `bps: bigint = FEE_TIER_BPS[tier]`.
3. **Validate `weights` & Compute `totalWeight` (REQ-03, REQ-08, REQ-09)**
   - If `weights.length === 0`, throw `RangeError`.
   - Iterate linearly over `weights` (`for (let i = 0; i < weights.length; i += 1)`):
     - Let `w = weights[i]`.
     - If `w <= 0n`, throw `RangeError` identifying the invalid index and value.
     - Accumulate `totalWeight += w`.
4. **Compute Fee & Net Amount (REQ-02)**
   - `feeCents = (grossCents * bps) / BPS_DENOMINATOR` (exact `bigint` floor division, since `grossCents >= 0n` and `bps >= 0n`).
   - `netCents = grossCents - feeCents`.
   - Note: Since `0n <= bps <= 35n < 10_000n`, `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.
5. **Compute Base Pro-Rata Shares (REQ-03)**
   - Allocate a new `bigint[]` array `shares` of length `weights.length`.
   - Initialize `allocatedBase: bigint = 0n`.
   - For each index `i` from `0` to `weights.length - 1`:
     - `const baseShare: bigint = (netCents * weights[i]) / totalWeight;`
     - `shares[i] = baseShare;`
     - `allocatedBase += baseShare;`
6. **Distribute Remainder to Leading Prefix (REQ-04, REQ-05, REQ-06)**
   - Compute `const remainder: bigint = netCents - allocatedBase;`.
   - For `let i = 0; BigInt(i) < remainder; i += 1`:
     - `shares[i] += 1n;`
   - Note: When `grossCents === 0n`, `feeCents === 0n`, `netCents === 0n`, every `baseShare === 0n`, and `remainder === 0n`, so `shares` contains `0n` for every weight without special-case branching.
7. **Return Result (REQ-05, REQ-12)**
   - Return `Object.freeze({ feeCents, netCents, sharesCents: Object.freeze(shares) })`.

### Conservation & Boundedness Proof

Let $N = \text{netCents} \ge 0$, $n = \text{weights.length} \ge 1$, $w_i \ge 1$ for $0 \le i < n$, and $W = \sum_{i=0}^{n-1} w_i \ge n$.

For each $i$, integer floor division satisfies:

$$\frac{N \cdot w_i}{W} - 1 < \left\lfloor \frac{N \cdot w_i}{W} \right\rfloor \le \frac{N \cdot w_i}{W}$$

Summing across all $0 \le i < n$:

$$N - n < \sum_{i=0}^{n-1} \text{baseShare}_i \le N$$

Therefore, $\text{remainder} = N - \sum_{i=0}^{n-1} \text{baseShare}_i$ strictly satisfies:

$$0 \le \text{remainder} < n$$

This guarantees:
1. The prefix distribution loop `for (let i = 0; BigInt(i) < remainder; i += 1)` always terminates in at most $n - 1$ steps and never accesses an out-of-bounds index.
2. After adding `+1n` to the first `remainder` shares, $\sum_{i=0}^{n-1} \text{sharesCents}_i = \text{allocatedBase} + \text{remainder} = \text{netCents}$.
3. $\text{feeCents} + \sum_{i=0}^{n-1} \text{sharesCents}_i = \text{feeCents} + \text{netCents} = \text{grossCents}$.

### Complexity

- **Time Complexity**: $O(n)$ where $n = \text{weights.length}$ (two linear passes over `weights`, plus one prefix pass of at most $n - 1$ iterations).
- **Space Complexity**: $O(n)$ for the output `sharesCents` array.
- **Termination**: All loops are strictly bounded by `weights.length`; no recursion or unbounded iteration exists.

---

## 4. Error-Handling Specification

All validation failures fail fast by throwing a descriptive `RangeError` before performing allocation. No errors are swallowed or coerced.

| Requirement | Invalid Condition | Exception Type | Descriptive Message Pattern |
| --- | --- | --- | --- |
| REQ-07 | `grossCents < 0n` | `RangeError` | `grossCents must be non-negative; received ${grossCents}` |
| REQ-10 | `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | `Unknown fee tier: ${String(tier)}` |
| REQ-08 | `weights.length === 0` | `RangeError` | `weights must contain at least one positive weight` |
| REQ-09 | `weights[i] <= 0n` | `RangeError` | `weights[${i}] must be positive (> 0n); received ${weights[i]}` |

---

## 5. Verification & Test Strategy (`tests/bps_split.test.ts`)

Tests will be implemented using Node's built-in `node:test` (`describe`, `it`) and `node:assert/strict` (`assert.deepStrictEqual`, `assert.strictEqual`, `assert.throws`) and will import directly from `../src/bps_split.ts`.

### Test Matrix

1. **Tier Fee Schedule (REQ-01, REQ-02)**: Verify all five tiers (`retail`: `35n`, `plus`: `20n`, `prime`: `10n`, `sovereign`: `3n`, `internal`: `0n`) against `grossCents = 10_000n` and `weights = [1n]`.
2. **Exact & Remainder Splits (REQ-03, REQ-04, REQ-05)**:
   - Retail tier split: `allocateBpsSplit(100_000n, 'retail', [1n, 3n])` -> `{ feeCents: 350n, netCents: 99_650n, sharesCents: [24_913n, 74_737n] }`.
   - Equal weights with 1-cent remainder: `allocateBpsSplit(10_000n, 'internal', [1n, 1n, 1n])` -> `[3_334n, 3_333n, 3_333n]`.
   - Multiple remainder cents to leading prefix: `allocateBpsSplit(10n, 'internal', [1n, 1n, 1n, 1n])` -> `[3n, 3n, 2n, 2n]`.
   - Conservation check (`sum(sharesCents) === netCents` and `feeCents + sum(sharesCents) === grossCents`) across varied weights and gross amounts.
3. **Boundary & Precision Cases (REQ-06, REQ-12)**:
   - Zero gross amount: `allocateBpsSplit(0n, 'prime', [2n, 5n, 3n])` -> `{ feeCents: 0n, netCents: 0n, sharesCents: [0n, 0n, 0n] }`.
   - Very large `bigint` exceeding `Number.MAX_SAFE_INTEGER`: `grossCents = 10_000_000_000_000_000_000_001n`, `tier = 'sovereign'`, `weights = [1n, 2n, 4n]` verifying exact conservation.
   - Input immutability: confirm caller `weights` array is unchanged after invocation.
4. **Validation Failures (REQ-07..REQ-10)**:
   - Negative `grossCents` (`-1n`) throws `RangeError`.
   - Empty `weights` (`[]`) throws `RangeError`.
   - Zero weight (`[2n, 0n, 3n]`) and negative weight (`[2n, -5n]`) throw `RangeError`.
   - Unknown runtime tier (`'enterprise' as unknown as FeeTier`) and prototype-property tier (`'toString' as unknown as FeeTier`) throw `RangeError`.
