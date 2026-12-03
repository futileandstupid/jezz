# Design Document: BPS Fee & Pro-Rata Split Allocation (`src/bps_split.ts`)

## 1. Architecture & Module Layout

The implementation is organized as a single-responsibility Node-native TypeScript module paired with a `node:test` verification suite:

- **`src/bps_split.ts`**: Exports the public `FeeTier` union type, `SplitAllocation` readonly interface, and `allocateBpsSplit` function. Uses only erasable TypeScript syntax compatible with `erasableSyntaxOnly` (no `enum`, no parameter properties, no runtime-emitting `namespace` constructs) and zero `any` types.
- **`tests/bps_split.test.ts`**: Unit test suite authored with `node:test` (`describe`, `it`) and `node:assert/strict` covering all fee tiers, remainder distribution, zero/large `bigint` inputs, conservation invariants, and `RangeError` validation paths.

### Design Principles
- **Exact Integer Arithmetic**: All monetary values (`grossCents`, `feeCents`, `netCents`, `sharesCents`) and weights use `bigint`. No `number` or floating-point operations are performed on monetary amounts.
- **Lookup-Table Dispatch**: Fee basis points are resolved via a `Readonly<Record<FeeTier, bigint>>` constant map rather than `if/else` or `switch` chains.
- **Strict Conservation**: The algorithm guarantees `feeCents + sum(sharesCents) === grossCents` for all valid inputs.

---

## 2. Public Types & Function Signatures

All public symbols in `src/bps_split.ts` preserve the exact names, field modifiers, and signatures specified in `spec.md`:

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

### Internal Constants & Helpers

```ts
const BPS_DENOMINATOR = 10_000n;

const FEE_BPS_BY_TIER: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};
```

- A small internal helper `validateInputs(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): bigint` (or inline validation + `totalWeight` accumulation) validates inputs and returns `totalWeight` so the validation pass and weight summation are not duplicated.

---

## 3. Algorithms & Data Flow

### Step 1: Input Validation & Total Weight Accumulation
1. Verify `grossCents >= 0n`; otherwise throw `RangeError`.
2. Verify `weights.length > 0`; otherwise throw `RangeError`.
3. Verify `Object.hasOwn(FEE_BPS_BY_TIER, tier)` to guard against invalid runtime values passed from untyped callers; otherwise throw `RangeError`.
4. Iterate over `weights` once to:
   - Verify each weight `w > 0n`; if `w <= 0n`, throw `RangeError` identifying the invalid weight and index.
   - Accumulate `totalWeight += w`.

### Step 2: Exact Fee & Net Computation
1. Resolve `bps = FEE_BPS_BY_TIER[tier]`.
2. Compute `feeCents = (grossCents * bps) / BPS_DENOMINATOR` using `bigint` truncating integer division.
3. Compute `netCents = grossCents - feeCents`.

### Step 3: Pro-Rata Base Shares & Deterministic Remainder Prefix
1. Compute base shares for each weight `w` at index `i`:
   - `baseShare = (netCents * w) / totalWeight`
   - Accumulate `allocatedCents += baseShare` and push `baseShare` into `baseShares`.
2. Compute `remainder = netCents - allocatedCents`.
   - Mathematically, since `0 <= (netCents * w_i) mod totalWeight < totalWeight` for each of the `n = weights.length` terms, the sum of truncated remainders satisfies `0n <= remainder < BigInt(weights.length)`.
3. Construct `sharesCents` by adding `1n` to the first `remainder` entries (`BigInt(i) < remainder ? baseShare + 1n : baseShare`).
4. Return `{ feeCents, netCents, sharesCents }`.

### Conservation & Complexity
- **Conservation Invariant**:
  - `sum(sharesCents) = sum(baseShares) + remainder = allocatedCents + (netCents - allocatedCents) = netCents`.
  - `feeCents + sum(sharesCents) = feeCents + netCents = feeCents + (grossCents - feeCents) = grossCents`.
- **Complexity**: $O(n)$ time and $O(n)$ space where $n = \text{weights.length}$.

---

## 4. Error Handling & Edge Cases

| Condition | Error Type | Behavior |
| --- | --- | --- | 
| `grossCents < 0n` | `RangeError` | Throw descriptive message: `grossCents must be non-negative, received ${grossCents}` |
| `weights.length === 0` | `RangeError` | Throw descriptive message: `weights must not be empty` |
| `weights[i] <= 0n` | `RangeError` | Throw descriptive message: `weights[${i}] must be positive, received ${w}` |
| Unknown `tier` at runtime | `RangeError` | Throw descriptive message: `Unsupported fee tier: ${String(tier)}` |

### Edge Cases
- **`grossCents === 0n`**: `feeCents = 0n`, `netCents = 0n`, `remainder = 0n`, `sharesCents` is an array of `0n` with length `weights.length`.
- **Single weight (`weights = [w]`)**: `totalWeight === w`, so `baseShare = netCents`, `remainder = 0n`, `sharesCents = [netCents]`.
- **Large `bigint` values**: Arbitrary-precision `bigint` prevents overflow for values exceeding `Number.MAX_SAFE_INTEGER`.

---

## 5. Verification Plan (`tests/bps_split.test.ts`)

The test suite in `tests/bps_split.test.ts` will use `node:test` and `node:assert/strict` to verify:
1. **All 5 `FeeTier` rates** (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) against `100_000n` gross cents.
2. **Zero-remainder pro-rata split** (`grossCents = 10_000n`, `'retail'`, `[1n, 4n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [1_993n, 7_972n]`).
3. **Deterministic `+1n` remainder prefix** (`grossCents = 10_000n`, `'internal'`, `[1n, 1n, 1n]` -> `[3_334n, 3_333n, 3_333n]`).
4. **Zero `grossCents`** (`0n`, `'prime'`, `[2n, 3n]` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`).
5. **Large `bigint` precision** (`10_000_000_000_000_003n`, `'sovereign'`, `[3n, 5n, 7n]`) verifying exact `feeCents + sum(sharesCents) === grossCents`.
6. **Validation rejections** (`RangeError` for `-1n` grossCents, `[]` weights, `[2n, 0n]`, and `[2n, -3n]`).
