# Design Document: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Architecture & Module Layout

The solution is a single, self-contained, stateless Node-native TypeScript module with zero external runtime dependencies, accompanied by a `node:test` verification suite.

| Path | Responsibility |
| --- | --- |
| `src/bps_split.ts` | Public types (`FeeTier`, `SplitAllocation`), basis-point lookup table, input validation, and exact `bigint` fee + pro-rata split allocator (`allocateBpsSplit`). |
| `tests/bps_split.test.ts` | Unit tests using `node:test` and `node:assert/strict` covering all fee tiers, remainder distribution, conservation invariants, large `bigint` values, immutability, and `RangeError` validation paths. |

### Compliance with Node-Native TypeScript (`erasableSyntaxOnly`)
- Uses string-literal union types (`type FeeTier = ...`) and `readonly` interfaces instead of TypeScript `enum` or `namespace` constructs.
- Declares explicit parameter types, return types, and `readonly` array types everywhere with zero `any` usage.
- Uses `const` object lookup with `Readonly<Record<FeeTier, bigint>>` and `Object.hasOwn(...)` for safe runtime tier resolution.

---

## 2. Exact Public API & Internal Constants

### Public Type & Function Signatures (`src/bps_split.ts`)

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

### Internal Constants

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

- `Object.freeze` prevents accidental runtime mutation of the fee schedule.
- `FEE_TIER_BPS` satisfies Article VI by replacing `if/else` or `switch` chains with an O(1) lookup table.

---

## 3. Input Validation & Error Handling

All validation runs fail-fast before any allocation array is created, throwing descriptive `RangeError` instances without swallowing errors:

1. **Non-negative gross amount (REQ-4)**
   - Condition: `grossCents < 0n`
   - Action: `throw new RangeError('grossCents must be non-negative');`

2. **Valid runtime fee tier (REQ-7)**
   - Condition: `!Object.hasOwn(FEE_TIER_BPS, tier)`
   - Rationale: Checking `Object.hasOwn` instead of `tier in FEE_TIER_BPS` or truthiness guards against both unknown strings (e.g., `'vip'`) and inherited `Object.prototype` property names (e.g., `'toString'`, `'constructor'`).
   - Action: `throw new RangeError(\`Unsupported fee tier: ${String(tier)}\`);`

3. **Non-empty weights (REQ-5)**
   - Condition: `weights.length === 0`
   - Action: `throw new RangeError('weights must not be empty');`

4. **Strictly positive weights (REQ-6)**
   - Checked during the `totalWeight` accumulation pass over `weights`.
   - Condition: `weight <= 0n` at index `i`
   - Action: `throw new RangeError(\`weights[${i}] must be strictly greater than 0n\`);`

---

## 4. Exact Integer Algorithm

### Step-by-Step Execution

```ts
// 1. Validate grossCents, tier, and weights.length
// 2. Accumulate totalWeight while validating every weight > 0n
let totalWeight = 0n;
for (let i = 0; i < weights.length; i += 1) {
  const weight = weights[i];
  if (weight <= 0n) {
    throw new RangeError(`weights[${i}] must be strictly greater than 0n`);
  }
  totalWeight += weight;
}

// 3. Exact basis-point fee & net amount (REQ-1)
const bps: bigint = FEE_TIER_BPS[tier];
const feeCents: bigint = (grossCents * bps) / BPS_DENOMINATOR;
const netCents: bigint = grossCents - feeCents;

// 4. Compute floor base shares and track their sum (REQ-2)
const baseShares: bigint[] = new Array<bigint>(weights.length);
let allocatedBase = 0n;
for (let i = 0; i < weights.length; i += 1) {
  const share: bigint = (netCents * weights[i]) / totalWeight;
  baseShares[i] = share;
  allocatedBase += share;
}

// 5. Distribute remainder +1n to the leading prefix (REQ-2, REQ-3, REQ-8)
const remainder: bigint = netCents - allocatedBase;
const sharesCents: bigint[] = new Array<bigint>(weights.length);
for (let i = 0; i < weights.length; i += 1) {
  sharesCents[i] = baseShares[i] + (BigInt(i) < remainder ? 1n : 0n);
}

return {
  feeCents,
  netCents,
  sharesCents,
};
```

*(Implementation optimization: step 5 can update `baseShares` in place as `sharesCents` after computing `remainder`, since `baseShares` is freshly allocated and never shared with the caller, while `weights` is never mutated.)*

### Mathematical Correctness & Conservation Proof
- **Non-negative fee and net**: Since `grossCents >= 0n` and `0n <= bps <= 35n < 10_000n`, integer truncation yields `0n <= feeCents <= grossCents`, hence `netCents = grossCents - feeCents >= 0n`.
- **Remainder bounds**: Let $n = \text{weights.length}$ and $W = \sum_{i=0}^{n-1} w_i > 0$. For each $i$,
  $$\frac{\text{netCents} \cdot w_i}{W} - 1 < \left\lfloor \frac{\text{netCents} \cdot w_i}{W} \right\rfloor \le \frac{\text{netCents} \cdot w_i}{W}.$$
  Summing over $i = 0 \dots n-1$ gives:
  $$\text{netCents} - n < \sum_{i=0}^{n-1} \text{baseShare}[i] \le \text{netCents},$$
  so $0 \le \text{remainder} < n$.
- **Strict cent conservation**: Adding `1n` to exactly the first `remainder` indices ($0 \le i < \text{remainder}$) adds `remainder` total cents, ensuring:
  $$\sum_{i=0}^{n-1} \text{sharesCents}[i] = \text{allocatedBase} + \text{remainder} = \text{netCents},$$
  and therefore `feeCents + sum(sharesCents) === grossCents`.
- **Zero floating-point / `number` conversion**: Every monetary quantity, weight, intermediate product, and remainder comparison (`BigInt(i) < remainder`) operates strictly in `bigint`, ensuring arbitrary-precision safety well beyond `Number.MAX_SAFE_INTEGER`.

### Complexity & Bounded Execution
- **Time Complexity**: $O(n)$ in the number of weights $n$ (three linear passes, or two linear passes if updating the freshly allocated output array in place), plus `bigint` arithmetic proportional to bit length.
- **Space Complexity**: $O(n)$ for the returned `sharesCents` array.
- **Bounded Loops**: All loops are strictly bounded by `weights.length` with deterministic `+1` increments.

---

## 5. Verification Strategy (`tests/bps_split.test.ts`)

The test suite will use `node:test` (`describe`, `it`) and `node:assert/strict` (`deepEqual`, `equal`, `throws`) to verify:

1. **All Five Fee Tiers**: `grossCents = 100_000n`, `weights = [1n]` for `'retail'` (`350n`), `'plus'` (`200n`), `'prime'` (`100n`), `'sovereign'` (`30n`), and `'internal'` (`0n`).
2. **Equal Split with Remainder Prefix**: `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` -> `{ feeCents: 35n, netCents: 9_965n, sharesCents: [3_322n, 3_322n, 3_321n] }`.
3. **Unequal Weights with Remainder Prefix**: `allocateBpsSplit(103n, 'internal', [1n, 2n, 3n, 4n])` -> `{ feeCents: 0n, netCents: 103n, sharesCents: [11n, 21n, 30n, 41n] }`.
4. **Zero Gross Amount**: `allocateBpsSplit(0n, 'retail', [5n, 10n])` -> `{ feeCents: 0n, netCents: 0n, sharesCents: [0n, 0n] }`.
5. **Small Gross Amount (Zero Floor Fee)**: `allocateBpsSplit(100n, 'sovereign', [1n, 1n, 1n])` -> `{ feeCents: 0n, netCents: 100n, sharesCents: [34n, 33n, 33n] }`.
6. **Large `bigint` Precision**: `grossCents = 10n ** 24n + 7n`, `tier = 'plus'`, `weights = [3n, 5n, 7n]` verifying exact fee, net, and cent conservation.
7. **Input Non-Mutation**: Verify `weights` array contents are unchanged after `allocateBpsSplit` returns.
8. **Validation Errors (`RangeError`)**:
   - Negative `grossCents` (`-1n`).
   - Empty `weights` (`[]`).
   - Zero weight (`[2n, 0n, 3n]`) and negative weight (`[2n, -1n]`).
   - Unknown runtime `tier` (`'vip' as unknown as FeeTier`) and inherited prototype key (`'toString' as unknown as FeeTier`).
