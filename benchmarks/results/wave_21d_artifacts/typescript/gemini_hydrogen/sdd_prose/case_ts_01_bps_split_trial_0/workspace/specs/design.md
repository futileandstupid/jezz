# Design Document: Basis-Points Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Architecture & Module Layout

The solution consists of a single cohesive TypeScript module and its corresponding `node:test` verification suite, targeting Node-native TypeScript execution with `erasableSyntaxOnly` enabled.

- **`src/bps_split.ts`**: Pure, stateless domain module containing public types, the basis-points lookup table, input validation, exact `bigint` fee calculation, and pro-rata split allocation.
- **`tests/bps_split.test.ts`**: Unit and property-style invariant tests using `node:test` and `node:assert/strict`.

### Runtime & Compiler Constraints
- **Erasable Syntax Only**: No TypeScript `enum`, no `namespace` with runtime statements, no constructor parameter properties, and no `any`.
- **Exact Integer Arithmetic**: All monetary amounts, basis points, weights, and intermediate products use `bigint`. No `number` or floating-point arithmetic is used in any calculation (only array length/indexing uses `number`, with `BigInt` conversion only if needed or avoided via `bigint` remainder countdown).
- **Immutability**: All interfaces and returned arrays are typed `readonly`.

---

## 2. Public API & Data Model (`src/bps_split.ts`)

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

To satisfy clean control flow (lookup table instead of `if/else` chains) and `erasableSyntaxOnly`:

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

## 3. Detailed Algorithms

### 3.1 Basis-Points Fee Deduction (REQ-1)
1. Resolve `bps` from `FEE_TIER_BPS` using `Object.hasOwn(FEE_TIER_BPS, tier)` so prototype keys (e.g., `'toString'`, `'__proto__'`) are rejected.
2. Compute truncated integer fee:
   $$\text{feeCents} = \left\lfloor \frac{\text{grossCents} \times \text{bps}}{10\,000} \right\rfloor = \text{(grossCents * bps) / 10\_000n}$$
3. Compute net cents:
   $$\text{netCents} = \text{grossCents} - \text{feeCents}$$

Since `0n <= bps <= 35n < 10_000n` and `grossCents >= 0n`, we always have `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.

### 3.2 Pro-Rata Base Shares & Remainder Prefix Distribution (REQ-2, REQ-3)
1. Validate `weights` and compute `totalWeight`:
   - Iterate over `weights`; reject if `weights.length === 0` or any `w <= 0n`.
   - Accumulate `totalWeight += w` (guaranteed `>= 1n`).
2. Compute base shares and track allocated sum:
   - For each weight $w_i$ at index $i$:
     $$\text{base}_i = \left\lfloor \frac{\text{netCents} \times w_i}{\text{totalWeight}} \right\rfloor = \text{(netCents * w) / totalWeight}$$
   - Push `base_i` into `shares` and accumulate `allocatedSum += base_i`.
3. Compute remainder:
   $$\text{remainder} = \text{netCents} - \text{allocatedSum}$$
   - By floor-division bounds, each term loses $< 1$ cent, so $0 \le \text{remainder} < \text{weights.length}$.
4. Distribute `+1n` remainder prefix:
   - Loop `i` from `0` while `remainder > 0n` (and `i < shares.length` as a defensive bound):
     - `shares[i] += 1n`
     - `remainder -= 1n`
     - `i += 1`
5. Return `{ feeCents, netCents, sharesCents: shares }`.

### 3.3 Complexity
- **Time Complexity**: $O(n)$ where $n = \text{weights.length}$ (two linear passes over `weights`, plus at most $n - 1$ prefix increments).
- **Space Complexity**: $O(n)$ for the output `sharesCents` array.

---

## 4. Error Handling & Input Validation (REQ-4 to REQ-7)

All validation runs eagerly before any allocation output is produced:

| Condition | Error Type | Example Message |
| --- | --- | --- |
| `grossCents < 0n` | `RangeError` | `"grossCents must be non-negative"` |
| `!Object.hasOwn(FEE_TIER_BPS, tier)` | `RangeError` | `` `Unknown fee tier: ${String(tier)}` `` |
| `weights.length === 0` | `RangeError` | `"weights must not be empty"` |
| Any `w <= 0n` in `weights` | `RangeError` | `` `All weights must be positive; received ${w} at index ${i}` `` |

All thrown errors inherit from `Error` and include descriptive context without leaking partial state.

---

## 5. Verification Strategy (`tests/bps_split.test.ts`)

Author a `node:test` suite using `node:assert/strict` covering:
1. **Standard & Weighted Splits**: Even split with `'retail'` (`10_000n` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [4_983n, 4_982n]`), `'internal'` with 3 equal weights (`100n` -> `[34n, 33n, 33n]`, `101n` -> `[34n, 34n, 33n]`), and asymmetric weights.
2. **All Fee Tiers**: Verify `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`) on `100_000n`.
3. **Boundary & Scale Cases**: `grossCents = 0n` (`feeCents: 0n`, `netCents: 0n`, all shares `0n`), single weight `[1n]`, and large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10_000_000_000_000_000_007n`).
4. **Conservation Invariants**: Assert `sharesCents.length === weights.length`, every share `>= 0n`, `sum(sharesCents) === netCents`, and `feeCents + sum(sharesCents) === grossCents`.
5. **Error Rejection**: Assert `assert.throws` with `RangeError` / `Error` for negative `grossCents`, empty `weights`, zero/negative weight elements, and invalid `tier` values (including prototype-property strings like `'toString'`).
