# Design Document: Basis-Points Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Overview & Architectural Goals

This design specifies the implementation architecture for `src/bps_split.ts` and its automated verification suite `tests/bps_split.test.ts` in accordance with `spec.md`.

### Core Architectural Principles
- **Node-Native TypeScript (`erasableSyntaxOnly`)**: Use only erasable TypeScript syntax (`type`, `interface`, explicit type annotations, `readonly` modifiers). Do not use `enum`, `namespace`, or parameter properties.
- **Strict Type Safety**: Annotate all parameters, return types, constants, and helper functions explicitly. Never use `any`.
- **Exact `bigint` Financial Arithmetic**: Perform all monetary and pro-rata calculations exclusively with `bigint` integer arithmetic so IEEE-754 floating-point precision loss is impossible and total cents are strictly conserved.
- **Lookup-Table Resolution**: Resolve `FeeTier` basis-points rates from a static `Readonly<Record<FeeTier, bigint>>` lookup table rather than conditional `if`/`else if` chains.
- **Purity & Immutability**: `allocateBpsSplit` is a pure, stateless function with no I/O, no external dependencies, and no mutation of caller-owned inputs (`weights: readonly bigint[]`).
- **Fail-Fast Validation**: Reject invalid inputs immediately with descriptive `RangeError` exceptions before performing downstream allocations.

---

## 2. File Layout & Module Boundaries

```text
.
├── src/
│   └── bps_split.ts        # Public types, lookup table, and allocateBpsSplit implementation
└── tests/
    └── bps_split.test.ts   # node:test + node:assert/strict verification suite
```

- **`src/bps_split.ts`**: Zero runtime imports; exports only the public contract (`FeeTier`, `SplitAllocation`, `allocateBpsSplit`).
- **`tests/bps_split.test.ts`**: Imports `describe`, `it` from `node:test`, `assert` from `node:assert/strict`, and the public symbols from `../src/bps_split.ts`.

---

## 3. Public API Contract

All exported identifiers, field names, and signatures MUST match `spec.md` verbatim:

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

## 4. Internal Constants & Lookup Table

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

### Safe Runtime Tier Lookup
To prevent inherited `Object.prototype` keys (such as `'toString'` or `'constructor'`) from resolving if an untyped caller passes an invalid runtime value, tier resolution uses `Object.hasOwn(FEE_TIER_BPS, tier)`:

```ts
function resolveTierBps(tier: FeeTier): bigint {
  if (!Object.hasOwn(FEE_TIER_BPS, tier)) {
    throw new RangeError(
      `Unknown fee tier "${String(tier)}". Expected one of: retail, plus, prime, sovereign, internal.`,
    );
  }
  return FEE_TIER_BPS[tier];
}
```

---

## 5. Algorithm Design

### 5.1 Step-by-Step Execution Flow

1. **Validate `grossCents`**:
   - If `grossCents < 0n`, throw `new RangeError('grossCents must be non-negative')`.
2. **Resolve Fee Tier (`bps`)**:
   - Call `resolveTierBps(tier)`. Throws `RangeError` if `tier` is not an own key of `FEE_TIER_BPS`.
3. **Validate `weights` & Compute `totalWeight`** (single pass, `O(n)`):
   - If `weights.length === 0`, throw `new RangeError('weights must be non-empty')`.
   - Initialize `let totalWeight: bigint = 0n;`.
   - Iterate `for (let i = 0; i < weights.length; i += 1)`:
     - Read `const weight: bigint = weights[i]!;`.
     - If `weight <= 0n`, throw `new RangeError(\`weights[${i}] must be strictly positive; received ${weight}\`)`.
     - `totalWeight += weight;`.
4. **Compute Fee & Net Amount**:
   - `const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;` (exact `bigint` floor division since `grossCents >= 0n` and `bps >= 0n`).
   - `const netCents: bigint = grossCents - feeCents;`.
5. **Compute Base Pro-Rata Shares** (single pass, `O(n)`):
   - Allocate a fresh mutable array `const shares: bigint[] = new Array<bigint>(weights.length);` (never mutating `weights`).
   - Initialize `let allocatedSum: bigint = 0n;`.
   - For each index `i` from `0` to `weights.length - 1`:
     - `const baseShare: bigint = (netCents * weights[i]!) / totalWeight;`
     - `shares[i] = baseShare;`
     - `allocatedSum += baseShare;`
6. **Distribute Remainder Across Prefix**:
   - Compute `let remainder: bigint = netCents - allocatedSum;`.
   - For `let i = 0; i < shares.length && remainder > 0n; i += 1`:
     - `shares[i] = shares[i]! + 1n;`
     - `remainder -= 1n;`
7. **Return Result**:
   - Return `{ feeCents, netCents, sharesCents: shares }` conforming to `SplitAllocation`.

### 5.2 Mathematical Invariants & Correctness Proof

- **Fee Bounds**: Because `grossCents >= 0n` and `0n <= bps <= 35n < 10_000n`, `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.
- **Remainder Bounds**: For each weight $w_i > 0$ with $W = \sum_{i=0}^{n-1} w_i$:
  $$\text{baseShare}_i = \left\lfloor \frac{\text{netCents} \cdot w_i}{W} \right\rfloor = \frac{\text{netCents} \cdot w_i - r_i}{W}, \quad 0 \le r_i < W$$
  Summing over all $n$ entries:
  $$\text{remainder} = \text{netCents} - \sum_{i=0}^{n-1} \text{baseShare}_i = \frac{\sum_{i=0}^{n-1} r_i}{W} < \frac{n \cdot W}{W} = n$$
  Therefore `0n <= remainder <= BigInt(weights.length - 1)` always holds. Every unit of `remainder` is guaranteed to be absorbed by the prefix loop (`i = 0 .. remainder - 1`), so `remainder` reaches `0n` before the loop exits.
- **Strict Conservation**:
  $$\sum_{i=0}^{n-1} \text{sharesCents}_i = \left(\sum_{i=0}^{n-1} \text{baseShare}_i\right) + \text{remainder} = \text{netCents}$$
  $$\text{feeCents} + \sum_{i=0}^{n-1} \text{sharesCents}_i = \text{feeCents} + \text{netCents} = \text{grossCents}$$
- **Zero-Amount Case**: When `grossCents === 0n`, `feeCents = 0n`, `netCents = 0n`, every `baseShare = 0n`, `remainder = 0n`, and `sharesCents` is `[0n, ..., 0n]` of length `weights.length`.
- **Complexity**: Time `O(n)` and auxiliary space `O(n)` where `n = weights.length`. All loops are strictly bounded by `weights.length`.

---

## 6. Error Handling Matrix

| Condition | Exception Type | Behavior / Message Contract |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | Thrown immediately; indicates `grossCents` must be non-negative |
| `tier` not an own key of `FEE_TIER_BPS` | `RangeError` | Thrown immediately; includes invalid tier value and valid tier names |
| `weights.length === 0` | `RangeError` | Thrown immediately; indicates `weights` must be non-empty |
| Any `weights[i] <= 0n` (`0n` or negative) | `RangeError` | Thrown immediately; identifies offending index and non-positive value |

No errors are caught or swallowed internally.

---

## 7. Verification Strategy (`tests/bps_split.test.ts`)

Tests are authored with `node:test` (`describe`, `it`) and `node:assert/strict` and run natively via `node --test tests/bps_split.test.ts`.

### Test Coverage Matrix
1. **Fee Tier Table Verification (REQ-01, REQ-02, REQ-03)**:
   - All 5 tiers (`retail`, `plus`, `prime`, `sovereign`, `internal`) against `1_000_000n` and `[1n]` yield exact fees (`3_500n`, `2_000n`, `1_000n`, `300n`, `0n`).
   - Sub-basis-point truncation (e.g., `grossCents = 100n`, `tier = 'retail'` -> `feeCents = 0n`).
2. **Pro-Rata Split & Remainder Prefix Distribution (REQ-04, REQ-05, REQ-06)**:
   - Retail tier even split: `(10_000n, 'retail', [1n, 1n])` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [4_983n, 4_982n]`.
   - Single-cent remainder: `(100n, 'internal', [1n, 1n, 1n])` -> `[34n, 33n, 33n]`.
   - Multi-cent remainder: `(101n, 'internal', [1n, 1n, 1n])` -> `[34n, 34n, 33n]`.
   - Non-uniform weights: `(123_456n, 'prime', [5n, 3n, 2n])` -> `feeCents: 123n`, `netCents: 123_333n`, `sharesCents: [61_667n, 37_000n, 24_666n]`.
   - Strict conservation check (`feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`) across all test cases.
3. **Zero & Large `bigint` Boundary Cases (REQ-07, REQ-14)**:
   - `grossCents = 0n` with `[2n, 5n]` -> `feeCents: 0n`, `netCents: 0n`, `sharesCents: [0n, 0n]`.
   - Large values beyond `Number.MAX_SAFE_INTEGER`: `(90_071_992_547_409_930_001n, 'sovereign', [7n, 11n, 13n])` conserve exact cents with zero precision loss.
4. **Immutability (REQ-13)**:
   - Verify caller's `weights` array (including `Object.freeze([1n, 2n, 3n])`) is never mutated.
5. **Validation & Error Paths (REQ-08, REQ-09, REQ-10, REQ-11)**:
   - Negative `grossCents` (`-1n`) throws `RangeError`.
   - Empty `weights` (`[]`) throws `RangeError`.
   - Zero weight (`[2n, 0n, 3n]`) and negative weight (`[2n, -1n]`) throw `RangeError`.
   - Unknown runtime tier (`'enterprise' as FeeTier`) and prototype key (`'toString' as FeeTier`) throw `RangeError`.
