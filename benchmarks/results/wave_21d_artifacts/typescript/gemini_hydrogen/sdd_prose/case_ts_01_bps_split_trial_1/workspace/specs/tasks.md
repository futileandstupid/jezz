# Tasks: BPS Fee & Pro-Rata Split Allocation (`src/bps_split.ts`)

## 1. Module Setup & Public Types (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using only erasable Node-native TypeScript syntax (`erasableSyntaxOnly`), explicit parameter and return types, `readonly` interfaces/arrays, and zero `any` types.
- [x] 1.2 Define and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` (`readonly feeCents: bigint`, `readonly netCents: bigint`, `readonly sharesCents: readonly bigint[]`).
- [x] 1.3 Define `BPS_DENOMINATOR = 10_000n` and the `FEE_BPS_BY_TIER: Readonly<Record<FeeTier, bigint>>` lookup table mapping `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`).

## 2. Input Validation & Allocation Logic (`src/bps_split.ts`)

- [x] 2.1 Implement `validateInputs(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): bigint` to throw descriptive `RangeError`s when `grossCents < 0n`, `weights.length === 0`, `!Object.hasOwn(FEE_BPS_BY_TIER, tier)`, or any `weights[i] <= 0n`, and return the accumulated `totalWeight`.
- [x] 2.2 Implement and export `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` to compute `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic.
- [x] 2.3 Compute base pro-rata shares `(netCents * w) / totalWeight`, compute `remainder = netCents - allocatedCents`, and add `1n` to the first `remainder` entries (`BigInt(i) < remainder`) so `feeCents + sum(sharesCents) === grossCents` is strictly conserved.

## 3. Unit Tests & Verification (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with `erasableSyntaxOnly`-compatible TypeScript.
- [x] 3.2 Add unit tests verifying all five `FeeTier` bps rates (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) against `100_000n` gross cents and single-weight `[1n]` allocation.
- [x] 3.3 Add unit tests for zero-remainder pro-rata splits (`10_000n`, `'retail'`, `[1n, 4n]`), deterministic `+1n` remainder prefix distribution (`10_000n`, `'internal'`, `[1n, 1n, 1n]`), zero `grossCents` (`0n`, `'prime'`, `[2n, 3n]`), and large `bigint` conservation (`10_000_000_000_000_003n`, `'sovereign'`, `[3n, 5n, 7n]`).
- [x] 3.4 Add unit tests asserting `RangeError` for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero or negative weights (`[2n, 0n]`, `[2n, -3n]`), and unsupported runtime `tier` values.
- [x] 3.5 Execute the `node:test` suite and TypeScript type-check (`erasableSyntaxOnly`) and verify all tests pass.
