# Tasks: Basis-Points Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Module Setup & Public API Types (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using only Node-native `erasableSyntaxOnly` TypeScript syntax (no `enum`, no `namespace` runtime code, no parameter properties, no `any`, and explicit parameter/return/`readonly` annotations).
- [x] 1.2 Export `FeeTier` union type (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `readonly` `SplitAllocation` interface (`feeCents`, `netCents`, `sharesCents`).
- [x] 1.3 Define `BPS_DENOMINATOR = 10_000n` and the `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` lookup table (`retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, `internal: 0n`).

## 2. Input Validation & Error Handling (`src/bps_split.ts`)

- [x] 2.1 Validate `grossCents >= 0n` and throw a descriptive `RangeError` when `grossCents < 0n`.
- [x] 2.2 Validate `tier` using `Object.hasOwn(FEE_TIER_BPS, tier)` and throw a descriptive `RangeError` for unknown or prototype-property tier values (e.g., `'toString'`).
- [x] 2.3 Validate `weights.length > 0` and every element `w > 0n` while accumulating `totalWeight`, throwing a descriptive `RangeError` on empty arrays or non-positive weights.

## 3. Exact `bigint` Fee Deduction & Pro-Rata Split (`src/bps_split.ts`)

- [x] 3.1 Implement `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` computing `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic.
- [x] 3.2 Compute each base share as `(netCents * w) / totalWeight`, accumulate `allocatedSum`, and derive `remainder = netCents - allocatedSum`.
- [x] 3.3 Distribute `+1n` remainder across the prefix indices of `sharesCents` while `remainder > 0n` (bounded by `i < shares.length`), returning `{ feeCents, netCents, sharesCents: shares }`.

## 4. Unit & Invariant Verification (`tests/bps_split.test.ts`)

- [x] 4.1 Create `tests/bps_split.test.ts` using `node:test` and `node:assert/strict` with `erasableSyntaxOnly`-compatible TypeScript.
- [x] 4.2 Add tests for standard and weighted splits (`10_000n` `'retail'` `[1n, 1n]`, `100n` `'internal'` `[1n, 1n, 1n]`, `101n` `'internal'` `[1n, 1n, 1n]`, and asymmetric weights).
- [x] 4.3 Add tests verifying all five `FeeTier` values (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) on `100_000n` with `[1n]`.
- [x] 4.4 Add boundary and scale tests for `grossCents = 0n`, single-element weights, and large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10_000_000_000_000_000_007n`), asserting strict conservation (`sharesCents.length === weights.length`, all shares `>= 0n`, `sum(sharesCents) === netCents`, `feeCents + sum(sharesCents) === grossCents`).
- [x] 4.5 Add error-rejection tests asserting `RangeError` / `Error` for negative `grossCents`, empty `weights`, zero/negative weight elements, and invalid/prototype-property `tier` strings.
- [x] 4.6 Verify TypeScript type-checking (`erasableSyntaxOnly`) and execute `tests/bps_split.test.ts` via `node --test`, confirming all tests pass.
