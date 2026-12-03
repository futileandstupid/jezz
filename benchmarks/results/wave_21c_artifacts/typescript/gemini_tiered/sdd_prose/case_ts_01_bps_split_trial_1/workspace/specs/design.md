# Design Document: Basis-Point Fee and Pro-Rata Split Allocation (`src/bps_split.ts`)

## 1. Architecture & Module Layout

This design specifies a single-purpose, zero-dependency, Node-native TypeScript module targeting `--experimental-strip-types` / `erasableSyntaxOnly` compatibility:

- **Implementation**: `src/bps_split.ts`
  - Pure, stateless domain module exporting public types (`FeeTier`, `SplitAllocation`) and the primary allocation function (`allocateBpsSplit`).
  - Uses an internal immutable lookup table (`FEE_TIER_BPS`) and exact `bigint` arithmetic throughout.
  - No classes, no TypeScript `enum` / `namespace` constructs, no `any`, and no floating-point (`number`) arithmetic for monetary or weight calculations.
- **Verification Suite**: `tests/bps_split.test.ts`
  - Uses Node's built-in `node:test` (`describe`, `it`) and `node:assert/strict`.
  - Imports `allocateBpsSplit` and type-only imports (`import type { FeeTier, SplitAllocation }`) from `../src/bps_split.ts`.

### Architectural Data Flow

```text
Inputs: (grossCents: bigint, tier: FeeTier, weights: readonly bigint[])
   │
   ├─► 1. Input Validation (fail-fast RangeError)
   │      ├─ grossCents >= 0n
   │      ├─ Object.hasOwn(FEE_TIER_BPS, tier)
   │      ├─ weights.length > 0
   │      └─ every w in weights: w > 0n (accumulating totalWeight)
   │
   ├─► 2. Exact Fee Deduction (bigint)
   │      ├─ bps = FEE_TIER_BPS[tier]
   │      ├─ feeCents = (grossCents * bps) / 10_000n
   │      └─ netCents = grossCents - feeCents
   │
   ├─► 3. Pro-Rata Base Share & Remainder Computation (bigint)
   │      ├─ baseShares[i] = (netCents * weights[i]) / totalWeight
   │      └─ remainder = netCents - sum(baseShares)
   │
   └─► 4. Deterministic Remainder Prefix Distribution
          ├─ sharesCents[i] = baseShares[i] + (BigInt(i) < remainder ? 1n : 0n)
          └─ Return { feeCents, netCents, sharesCents }
```

## 2. Exact Public Types, Constants, and Function Signatures

### 2.1 Public Exports (`src/bps_split.ts`)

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

### 2.2 Internal Constants & Lookup Table

```ts
const BPS_DENOMINATOR = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
});
```

- `FEE_TIER_BPS` satisfies Article VI (lookup table instead of `if/else` chains) and REQ-01.
- `Object.freeze` prevents accidental internal mutation.
- Runtime tier validation uses `Object.hasOwn(FEE_TIER_BPS, tier)` rather than `tier in FEE_TIER_BPS` or truthiness checks, preventing prototype-chain properties (such as `'toString'` or `'constructor'`) from bypassing validation.

## 3. Algorithms & Mathematical Invariants

### 3.1 Step-by-Step Algorithm (`allocateBpsSplit`)

1. **Validate `grossCents` (REQ-02)**:
   - If `grossCents < 0n`, throw `new RangeError(...)`.
2. **Resolve and Validate `tier` (REQ-01, REQ-05)**:
   - Check `Object.hasOwn(FEE_TIER_BPS, tier)`. If false, throw `new RangeError(...)`.
   - Read `const bps: bigint = FEE_TIER_BPS[tier]`.
3. **Validate `weights` and Accumulate `totalWeight` (REQ-03, REQ-04)**:
   - If `weights.length === 0`, throw `new RangeError(...)`.
   - Iterate over `weights` by index `i = 0 .. weights.length - 1`:
     - Read `const weight: bigint = weights[i]!`.
     - If `weight <= 0n`, throw `new RangeError(...)` including index `i` and value.
     - Accumulate `totalWeight += weight`.
4. **Compute Exact Fee and Net Cents (REQ-06)**:
   - `const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;`
   - `const netCents: bigint = grossCents - feeCents;`
   - Because `grossCents >= 0n` and `0n <= bps <= 35n < 10_000n`, BigInt division truncates toward zero (equivalent to `floor` for non-negative dividends), guaranteeing `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.
5. **Compute Pro-Rata Base Shares (REQ-07)**:
   - Allocate a new `const shares: bigint[] = new Array<bigint>(weights.length);` (never mutating `weights`, satisfying REQ-10).
   - Initialize `let allocatedBase = 0n;`.
   - For each `i = 0 .. weights.length - 1`:
     - `const baseShare: bigint = (netCents * weights[i]!) / totalWeight;`
     - `shares[i] = baseShare;`
     - `allocatedBase += baseShare;`
6. **Compute and Distribute Remainder Prefix (REQ-08)**:
   - `const remainder: bigint = netCents - allocatedBase;`
   - For each `i = 0 .. weights.length - 1` while `BigInt(i) < remainder`:
     - `shares[i] = shares[i]! + 1n;`
   - (Equivalently, since `remainder < BigInt(weights.length)` is mathematically guaranteed, the loop runs for `let i = 0; BigInt(i) < remainder; i += 1` in `O(remainder) <= O(n)` time, leaving all subsequent indices unchanged.)
7. **Return Result (REQ-09)**:
   - Return `{ feeCents, netCents, sharesCents: shares }`.

### 3.2 Mathematical Proof of Strict Conservation & Bounds

Let $N = \text{netCents} \ge 0$, $n = \text{weights.length} \ge 1$, $w_i > 0$, and $W = \sum_{i=0}^{n-1} w_i > 0$.

For each $i$, write $N \cdot w_i = q_i W + r_i$ where $q_i = \lfloor (N \cdot w_i) / W \rfloor \ge 0$ and $0 \le r_i \le W - 1$.

Summing over all $i = 0, \dots, n-1$:
$$N \cdot W = W \sum_{i=0}^{n-1} q_i + \sum_{i=0}^{n-1} r_i$$

Therefore:
$$\text{remainder} = N - \sum_{i=0}^{n-1} q_i = \frac{1}{W} \sum_{i=0}^{n-1} r_i$$

Since $0 \le r_i \le W - 1$ for every $i$:
$$0 \le \sum_{i=0}^{n-1} r_i \le n(W - 1) < nW \implies 0 \le \text{remainder} \le n - 1$$

Consequently:
- `0n <= remainder < BigInt(weights.length)` always holds.
- Adding `1n` to each index `i` where `BigInt(i) < remainder` adds exactly `remainder` cents across the first `Number(remainder)` entries without ever exceeding array bounds.
- **Conservation**: `sum(sharesCents) === allocatedBase + remainder === netCents`, and `feeCents + sum(sharesCents) === feeCents + netCents === grossCents`.
- **Non-negativity**: Every `sharesCents[i] >= baseShare[i] >= 0n`.
- **Complexity**: $O(n)$ time and $O(n)$ space, where $n = \text{weights.length}$, with strictly bounded loops (no recursion, no unbounded iteration).

## 4. Error-Handling Behavior

All validation failures fail fast before performing fee or split computations by throwing `RangeError` with clear, actionable messages (Article V, REQ-02 through REQ-05):

| Condition | Error Type | Example Message |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | `grossCents must be non-negative, received ${grossCents.toString()}` |
| `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | `Unknown fee tier: ${String(tier)}` |
| `weights.length === 0` | `RangeError` | `weights must contain at least one positive weight` |
| `weights[i] <= 0n` | `RangeError` | `weights[${i}] must be positive (> 0n), received ${weight.toString()}` |

- No errors are caught or swallowed.
- Because validation occurs prior to allocation, callers never receive partial or corrupted `SplitAllocation` objects.

## 5. Type Safety, Erasable Syntax & Immutability

- **Erasable TypeScript (`erasableSyntaxOnly`)**:
  - Only erasable type constructs are used: `type` aliases, `interface`, `readonly` modifiers, type annotations, and `import type`.
  - No `enum`, no `namespace`, no class parameter properties, and no `any`.
- **Immutability**:
  - `weights` is typed `readonly bigint[]` and is only ever read; a fresh `bigint[]` is allocated for `sharesCents`.
  - `SplitAllocation` declares all properties `readonly` and `sharesCents` as `readonly bigint[]`.
- **Exact Arithmetic**:
  - Zero `number` arithmetic is used for cent or weight computations. `BigInt(i)` is used only to compare array index `i` against `remainder` (bounded by `weights.length`).

## 6. Verification & Test Plan (`tests/bps_split.test.ts`)

Using `node:test` and `node:assert/strict`, the test suite will verify:

1. **Retail tier & even split**: `10_000n`, `'retail'`, `[1n, 1n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [4_983n, 4_982n]`, conservation holds.
2. **All five fee tiers**: `100_000n`, `[1n]` across `'retail'` (`350n`), `'plus'` (`200n`), `'prime'` (`100n`), `'sovereign'` (`30n`), `'internal'` (`0n`).
3. **Remainder prefix distribution**:
   - Equal weights: `100n`, `'internal'`, `[1n, 1n, 1n]` -> `[34n, 33n, 33n]`.
   - Multi-cent remainder (`remainder > 1n`): e.g. `101n`, `'internal'`, `[1n, 1n, 1n]` -> `[34n, 34n, 33n]`.
   - Unequal weights: `10n`, `'internal'`, `[1n, 2n, 3n]` -> `[2n, 3n, 5n]`.
4. **Zero gross cents**: `0n`, `'retail'`, `[2n, 3n]` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`.
5. **Large `bigint` precision above `Number.MAX_SAFE_INTEGER`**: `10_000_000_000_000_000_001n`, `'sovereign'`, `[1n, 2n, 4n]` -> exact fee, net, and strict conservation.
6. **Input immutability**: Verify the caller's `weights` array is identical before and after `allocateBpsSplit`.
7. **Validation errors (`assert.throws(..., RangeError)`)**:
   - Negative `grossCents` (`-1n`).
   - Empty `weights` (`[]`).
   - Zero weight (`[2n, 0n]`) and negative weight (`[2n, -3n]`).
   - Unknown runtime `tier` (`'vip' as FeeTier`) and prototype-key runtime `tier` (`'toString' as FeeTier`).
