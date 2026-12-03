# Design Document: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Architecture & Module Layout

The feature is implemented as a self-contained, zero-dependency TypeScript module targeting Node-native TypeScript execution (`erasableSyntaxOnly`):

```
.
├── src/
│   └── bps_split.ts          # Public types, immutable fee schedule, and allocateBpsSplit implementation
└── tests/
    └── bps_split.test.ts     # node:test + node:assert/strict unit test suite
```

### Design Principles & Constitutional Alignment
- **Article I (Specification Primacy)**: Exact module paths (`src/bps_split.ts`, `tests/bps_split.test.ts`), exported type/interface names (`FeeTier`, `SplitAllocation`), field names (`feeCents`, `netCents`, `sharesCents`), and function signature (`allocateBpsSplit`) match `spec.md` verbatim.
- **Article II (Type Safety & Erasable Syntax)**: Uses only erasable TypeScript constructs (`type`, `interface`, explicit parameter/return annotations, `readonly` properties/arrays). Prohibits `enum`, `namespace`, parameter properties, and `any`.
- **Article III (Exact Integer Arithmetic)**: All financial and weight computations use native `bigint`. No `number` floating-point arithmetic is used in fee, net, or share calculations.
- **Article V (Fault Handling & Bounded Execution)**: Fail-fast validation throws descriptive `RangeError` instances on invalid inputs; all loops are strictly bounded by `weights.length`.
- **Article VI (Cohesion & Clean Control Flow)**: Tier-to-basis-points resolution uses a frozen lookup table (`Readonly<Record<FeeTier, bigint>>`) rather than `if/else` chains.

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

- `Object.freeze` enforces runtime immutability in addition to TypeScript's `Readonly<...>` compile-time guarantee.
- Runtime tier lookup uses `Object.hasOwn(FEE_TIER_BPS, tier)` so inherited `Object.prototype` property names (such as `'toString'` or `'constructor'`) are never accepted as valid fee tiers.

---

## 3. Algorithms & Mathematical Invariants

### 3.1 Execution Pipeline

`allocateBpsSplit(grossCents, tier, weights)` executes in four deterministic, $O(n)$ steps (where $n = \text{weights.length}$):

1. **Input Validation & Weight Summation**
   - Validate `grossCents >= 0n`.
   - Validate `tier` via `Object.hasOwn(FEE_TIER_BPS, tier)` and retrieve `bps = FEE_TIER_BPS[tier]`.
   - Validate `weights.length > 0`.
   - Iterate over `weights` once to validate every `weight > 0n` and compute `totalWeight = sum(weights)`.

2. **Basis-Point Fee & Net Calculation**
   - `feeCents = (grossCents * bps) / BPS_DENOMINATOR`
   - `netCents = grossCents - feeCents`
   - Because `grossCents >= 0n` and `0n <= bps <= 35n < 10_000n`, `bigint` division truncates toward zero (equivalent to floor division for non-negative operands), guaranteeing `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.

3. **Pro-Rata Base Share Calculation**
   - Allocate a fresh output array `shares: bigint[] = new Array<bigint>(weights.length)` (the caller's `weights` array is never mutated).
   - Track `allocatedBase: bigint = 0n`.
   - For each index `i` from `0` to `weights.length - 1`:
     - `const share: bigint = (netCents * weights[i]) / totalWeight;`
     - `shares[i] = share;`
     - `allocatedBase += share;`

4. **Remainder Prefix Allocation**
   - Compute `const remainder: bigint = netCents - allocatedBase;`.
   - For `let i: number = 0; BigInt(i) < remainder; i += 1`, increment `shares[i] += 1n;`.
   - Return `{ feeCents, netCents, sharesCents: shares }`.

### 3.2 Conservation & Bounds Proof

Let $N = \text{netCents} \ge 0$, $w_i > 0$ for $0 \le i < n$, and $W = \sum_{i=0}^{n-1} w_i > 0$.

- For each recipient $i$, the exact rational share is $q_i = \frac{N \cdot w_i}{W}$, and the base share is $b_i = \lfloor q_i \rfloor \ge 0$, with fractional loss $r_i = q_i - b_i \in [0, 1)$.
- Summing across all $n$ recipients:
  $$\text{remainder} = N - \sum_{i=0}^{n-1} b_i = \sum_{i=0}^{n-1} (q_i - b_i) = \sum_{i=0}^{n-1} r_i$$
- Because $0 \le r_i < 1$ for every $i$ and $\text{remainder}$ is an integer:
  $$0 \le \text{remainder} \le n - 1 < \text{weights.length}$$
- Therefore:
  - The remainder prefix loop always terminates strictly within bounds (`0 <= i < weights.length`).
  - After adding `+1n` to the first `remainder` entries, $\sum_{i=0}^{n-1} \text{shares}[i] = \text{allocatedBase} + \text{remainder} = \text{netCents}$.
  - Combining with Step 2 yields `feeCents + sum(sharesCents) === feeCents + netCents === grossCents` with zero cent leakage or creation for arbitrarily large `bigint` values.

### 3.3 Complexity
- **Time Complexity**: $O(n)$ in the number of recipients `n = weights.length` (two linear passes plus a prefix pass of at most `n - 1` increments).
- **Space Complexity**: $O(n)$ for the returned `sharesCents` array.

---

## 4. Error-Handling Specification

All validation failures throw a `RangeError` (subclass of `Error`) with a clear, diagnostic message before performing allocation:

| Condition | Exception Type | Message Semantics |
|---|---|---|
| `grossCents < 0n` | `RangeError` | Indicates `grossCents` must be non-negative (`>= 0n`), including the offending value. |
| `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | Indicates unrecognized `FeeTier` value and lists valid tiers. |
| `weights.length === 0` | `RangeError` | Indicates `weights` must contain at least one recipient weight. |
| `weights[i] <= 0n` | `RangeError` | Indicates all weights must be strictly positive (`> 0n`), including index `i` and value. |

No exceptions are caught or suppressed internally.

---

## 5. Verification Strategy (`tests/bps_split.test.ts`)

Tests are authored with Node's built-in test runner (`node:test`) and strict assertions (`node:assert/strict`), executing directly against `src/bps_split.ts`:

1. **Fee Tier Schedule Coverage**: Verify all five tiers (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) against `grossCents = 100_000n` and `weights = [1n]`.
2. **Equal & Unequal Weight Pro-Rata + Remainder Prefix**:
   - `10_000n`, `'retail'`, `[1n, 1n, 1n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [3_322n, 3_322n, 3_321n]`.
   - `1_000n`, `'internal'`, `[1n, 2n, 4n]` -> `feeCents = 0n`, `netCents = 1_000n`, `sharesCents = [143n, 286n, 571n]`.
3. **Boundary & Precision Edge Cases**:
   - Zero gross (`0n`) -> all-zero fee, net, and shares.
   - Small gross (`100n`, `'retail'`, `[1n, 1n, 1n]`) -> integer fee truncates to `0n`, shares `[34n, 33n, 33n]`.
   - Large `bigint` exceeding `Number.MAX_SAFE_INTEGER` (`100_000_000_000_000_000_000_001n`, `'sovereign'`, `[1n, 2n, 3n]`) -> exact precision and strict conservation.
   - Single-recipient split -> entire `netCents` assigned to index `0`.
4. **Immutability & Invariant Checks**:
   - Verify caller `weights` array is unchanged after invocation.
   - Helper assertion verifying `feeCents >= 0n`, `netCents >= 0n`, `feeCents + netCents === grossCents`, `sum(sharesCents) === netCents`, `feeCents + sum(sharesCents) === grossCents`, and `share >= 0n` for every test case.
5. **Error Paths**:
   - Negative `grossCents` (`-1n`).
   - Empty `weights` (`[]`).
   - Zero weight (`[2n, 0n, 3n]`) and negative weight (`[2n, -1n]`).
   - Unknown runtime tier (`'vip' as FeeTier`) and prototype-property tier (`'toString' as FeeTier`).
