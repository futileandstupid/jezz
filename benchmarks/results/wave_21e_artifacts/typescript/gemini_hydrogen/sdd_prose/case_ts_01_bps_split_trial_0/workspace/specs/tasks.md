# Tasks: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Module Types & Constants (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native erasable TypeScript (`erasableSyntaxOnly` compatible: no `enum`, no parameter properties, no `any`, explicit parameter and return types).
- [x] 1.2 Export `FeeTier` union type (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` interface with `readonly feeCents: bigint`, `readonly netCents: bigint`, and `readonly sharesCents: readonly bigint[]`.
- [x] 1.3 Define internal constants `BPS_DENOMINATOR = 10_000n` and `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, and `internal: 0n`.

## 2. Core Implementation & Validation (`src/bps_split.ts`)

- [x] 2.1 Implement and export `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation`.
- [x] 2.2 Implement eager input validation throwing `RangeError`:
  - `grossCents < 0n` -> `RangeError('grossCents must be non-negative')`
  - `!Object.hasOwn(FEE_TIER_BPS, tier)` -> `RangeError('Unknown fee tier: ' + String(tier))`
  - `weights.length === 0` -> `RangeError('weights must not be empty')`
  - Any `weights[i] <= 0n` -> `RangeError('weights[' + i + '] must be positive')`
- [x] 2.3 Compute `totalWeight` across `weights`, resolve `bps = FEE_TIER_BPS[tier]`, and calculate exact integer `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`.
- [x] 2.4 Compute base shares `(netCents * weight) / totalWeight`, track `allocatedCents`, calculate `remainder = netCents - allocatedCents`, and add `1n` to the first `remainder` entries of `shares` so `feeCents + sum(sharesCents) === grossCents`.

## 3. Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`.
- [x] 3.2 Add tests for all five `FeeTier` values (`retail`, `plus`, `prime`, `sovereign`, `internal`) on `10_000n` gross cents verifying exact `feeCents`, `netCents`, and `sharesCents`.
- [x] 3.3 Add tests for remainder prefix distribution and conservation:
  - Equal-weight split (`10_000n`, `'retail'`, `[1n, 1n, 1n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [3_322n, 3_322n, 3_321n]`)
  - Multi-cent remainder (`1_000n`, `'internal'`, `[1n, 2n, 4n]` -> `sharesCents = [143n, 286n, 571n]`)
  - Sub-unit fee truncation (`100n`, `'retail'`, `[2n, 3n]` -> `feeCents = 0n`, `netCents = 100n`, `sharesCents = [40n, 60n]`)
  - Zero gross cents (`0n`, `'prime'`, `[3n, 7n]` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`)
  - Large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` verifying no precision loss and strict conservation (`feeCents + sum(sharesCents) === grossCents`).
- [x] 3.4 Add validation error tests asserting `RangeError` is thrown for negative `grossCents`, empty `weights`, zero weight, negative weight, and invalid runtime `tier`.

## 4. Verification

- [x] 4.1 Run TypeScript type-checking with `erasableSyntaxOnly` enabled to confirm zero type or syntax errors.
- [x] 4.2 Run `node --test tests/bps_split.test.ts` and verify all test cases pass.
