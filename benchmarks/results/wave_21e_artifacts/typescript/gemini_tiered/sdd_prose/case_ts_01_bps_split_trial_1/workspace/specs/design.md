# Design: Basis-Point Fee & Pro-Rata Split Allocation (`bps_split`)

## 1. Architecture & Module Layout

This module is implemented as a standalone, zero-dependency, Node-native TypeScript library compliant with `erasableSyntaxOnly` (no TypeScript `enum`, `namespace`, or parameter properties; explicit parameter and return types; no `any`).

### File Structure
- `src/bps_split.ts` — Public types, immutable basis-point fee schedule lookup table, input validation, and exact `bigint` fee and pro-rata split allocation logic.
- `tests/bps_split.test.ts` — Comprehensive `node:test` + `node:assert/strict` verification suite covering all requirements, acceptance scenarios, boundary conditions, and runtime error paths.

### Design Principles
- **Pure & Deterministic**: `allocateBpsSplit` has no side effects, does not mutate the caller's `weights` array, and produces identical output for identical inputs.
- **Strict `bigint` Arithmetic**: Every monetary value, basis-point rate, weight, sum, and remainder is computed exclusively with `bigint` operations—never `number` or floating-point arithmetic—preserving exact precision above `Number.MAX_SAFE_INTEGER`.
- **Lookup-Table Dispatch**: Tier-to-bps resolution uses a `Readonly<Record<FeeTier, bigint>>` table with own-property verification (`Object.hasOwn`) rather than an `if/else` chain or `switch` statement.
- **Fail-Fast Validation**: All domain invariants are validated before allocation begins, throwing descriptive `RangeError` exceptions on any violation.

---

## 2. Public API & Type Definitions

All exported types and signatures in `src/bps_split.ts` match `spec.md` verbatim:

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

| `FeeTier` | Basis Points (`bigint`) | Effective Rate |
| :--- | :--- | :--- |
| `'retail'` | `35n` | `0.35%` |
| `'plus'` | `20n` | `0.20%` |
| `'prime'` | `10n` | `0.10%` |
| `'sovereign'` | `3n` | `0.03%` |
| `'internal'` | `0n` | `0.00%` |

Using `Object.freeze` prevents accidental runtime mutation, and resolving via `Object.hasOwn(FEE_TIER_BPS, tier)` rejects inherited `Object.prototype` keys (e.g. `'toString'`, `'constructor'`, `'__proto__'`) as well as arbitrary unknown strings.

---

## 3. Algorithms & Mathematical Invariants

### Step 1: Input Validation & Weight Summation
1. **Gross amount check**: If `grossCents < 0n`, throw `RangeError`.
2. **Fee tier lookup**: If `!Object.hasOwn(FEE_TIER_BPS, tier)`, throw `RangeError`. Otherwise bind `const bps: bigint = FEE_TIER_BPS[tier]`.
3. **Non-empty weights check**: If `weights.length === 0`, throw `RangeError`.
4. **Positive weights & total weight**: Iterate through `weights` with index `i`:
   - If `weights[i] <= 0n`, throw `RangeError`.
   - Accumulate `totalWeight += weights[i]` (starts at `0n`).
   - Since `weights.length >= 1` and every weight `>= 1n`, `totalWeight >= 1n` is guaranteed (division by zero is impossible).

### Step 2: Exact Basis-Point Fee & Net Computation
```ts
const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
const netCents: bigint = grossCents - feeCents;
```
- Because `grossCents >= 0n` and `0n <= bps <= 35n < 10_000n`, `bigint` division truncates toward zero (equivalent to floor division for non-negative operands), guaranteeing `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.
- When `grossCents === 0n`, `feeCents === 0n` and `netCents === 0n`.

### Step 3: Pro-Rata Base Shares & Deterministic Remainder Prefix Distribution
1. Allocate a mutable working array `shares: bigint[] = new Array<bigint>(weights.length)` and initialize `allocatedSum: bigint = 0n`.
2. **Base share pass**: For `i = 0` to `weights.length - 1`:
   ```ts
   const baseShare: bigint = (netCents * weights[i]) / totalWeight;
   shares[i] = baseShare;
   allocatedSum += baseShare;
   ```
3. **Remainder computation**:
   ```ts
   let remainder: bigint = netCents - allocatedSum;
   ```
4. **Prefix distribution pass**:
   ```ts
   for (let i = 0; i < shares.length && remainder > 0n; i += 1) {
     shares[i] += 1n;
     remainder -= 1n;
   }
   ```
5. Return `{ feeCents, netCents, sharesCents: shares }`.

### Proof of Conservation & Remainder Bound
For each recipient $i \in \{0, \dots, n - 1\}$, Euclidean division gives:
$$\text{netCents} \cdot w_i = q_i \cdot W + r_i, \quad 0 \le r_i < W$$
where $W = \sum_{i=0}^{n-1} w_i > 0$ and $q_i = \lfloor (\text{netCents} \cdot w_i) / W \rfloor$. Summing over all $n$ recipients:
$$\text{netCents} \cdot W = W \sum_{i=0}^{n-1} q_i + \sum_{i=0}^{n-1} r_i$$
Dividing by $W$ yields:
$$\text{remainder} = \text{netCents} - \sum_{i=0}^{n-1} q_i = \frac{\sum_{i=0}^{n-1} r_i}{W}$$
Because $0 \le r_i < W$ for each $i$, we have $0 \le \sum_{i=0}^{n-1} r_i < n \cdot W$, and therefore:
$$0 \le \text{remainder} < n = \text{weights.length}$$
Thus, the prefix loop distributes `+1n` to indices `0` through `remainder - 1` strictly within array bounds, leaving `remainder === 0n` upon exit and guaranteeing:
- `sharesCents.length === weights.length`
- `sum(sharesCents) === netCents`
- `feeCents + sum(sharesCents) === grossCents`
- No `Number(remainder)` cast is ever required.

### Complexity
- **Time Complexity**: $O(n)$ where $n = \text{weights.length}$ (two linear passes over `weights`, plus at most $n - 1$ increments in the prefix pass).
- **Space Complexity**: $O(n)$ for the returned `sharesCents` array.

---

## 4. Error-Handling Behavior

All invalid inputs fail fast by throwing a `RangeError` with a descriptive message. No errors are silently caught or coerced.

| Condition | Trigger | Exception Type | Message Semantics |
| :--- | :--- | :--- | :--- |
| Negative gross amount | `grossCents < 0n` | `RangeError` | States `grossCents` must be non-negative (`>= 0n`), including the offending value. |
| Unknown / invalid runtime tier | `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | States `tier` is not a supported `FeeTier`, including the invalid value. |
| Empty weights array | `weights.length === 0` | `RangeError` | States `weights` must contain at least one element. |
| Non-positive weight | `weights[i] <= 0n` | `RangeError` | States all weights must be strictly positive (`> 0n`), identifying index `i` and value. |

---

## 5. Verification Strategy (`tests/bps_split.test.ts`)

Tests are authored with Node's built-in `node:test` (`describe`, `it`) and `node:assert/strict` (`deepEqual`, `equal`, `throws`), ensuring zero external test dependencies and full `erasableSyntaxOnly` compliance:

1. **All Fee Tiers (REQ-1, REQ-3)**: Verify exact `feeCents`, `netCents`, and `sharesCents` for `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`) on `100_000n` with `[1n]`.
2. **Remainder Prefix Distribution (REQ-4)**:
   - Equal weights with remainder: `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [3_322n, 3_322n, 3_321n]`.
   - Unequal weights with zero fee: `allocateBpsSplit(1_000n, 'internal', [1n, 2n, 3n])` -> `feeCents: 0n`, `netCents: 1_000n`, `sharesCents: [167n, 333n, 500n]`.
   - Exact division with `remainder === 0n`.
3. **Zero & Boundary Values (REQ-5)**:
   - `grossCents === 0n` with `'plus'` and `[5n, 10n]` -> `feeCents: 0n`, `netCents: 0n`, `sharesCents: [0n, 0n]`.
   - Small `grossCents` where `feeCents` floors to `0n` (e.g., `grossCents = 1n`, `tier = 'retail'`).
   - Values exceeding `Number.MAX_SAFE_INTEGER`: `grossCents = 100_000_000_000_000_000_007n`, `tier = 'sovereign'`, `weights = [3n, 7n, 11n]`, asserting exact fee formula and strict cent conservation.
   - Large `weights` exceeding `Number.MAX_SAFE_INTEGER`.
4. **Input Validation Errors (REQ-1, REQ-2)**:
   - `grossCents = -1n` throws `RangeError`.
   - `weights = []` throws `RangeError`.
   - `weights = [2n, 0n]` and `weights = [2n, -3n]` throw `RangeError`.
   - Invalid runtime tier (e.g. `'vip' as unknown as FeeTier` and `'toString' as unknown as FeeTier`) throws `RangeError`.
5. **Immutability**: Verify that the input `weights` array is not mutated by `allocateBpsSplit`.