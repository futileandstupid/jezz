# Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Module Types & Constants (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using strictly Node-native erasable TypeScript (`erasableSyntaxOnly` compatible, no `enum`, `namespace`, parameter properties, or `any`).
- [x] 1.2 Export `FeeTier` union type (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` interface with `readonly` properties (`feeCents: bigint`, `netCents: bigint`, `sharesCents: readonly bigint[]`).
- [x] 1.3 Define internal constants `BPS_DENOMINATOR = 10_000n` and the `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` lookup table (`retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, `internal: 0n`).

## 2. Core Implementation (`allocateBpsSplit` in `src/bps_split.ts`)

- [x] 2.1 Implement and export `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` with explicit parameter and return type annotations.
- [x] 2.2 Add input validation that throws descriptive `RangeError` exceptions before any allocation when `grossCents < 0n`, `tier` is not an own property of `FEE_TIER_BPS`, `weights.length === 0`, or any weight satisfies `w <= 0n`, while summing `totalWeight` in a single pass.
- [x] 2.3 Compute exact `bigint` fee and net amounts: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`.
- [x] 2.4 Compute pro-rata base shares `base_i = (netCents * weights[i]) / totalWeight`, calculate `remainder = netCents - allocatedCents`, and distribute `+1n` across the first `remainder` indices (`0 <= i < remainder`) so `feeCents + sum(sharesCents) === grossCents`.
- [x] 2.5 Freeze `shares` and the returned `SplitAllocation` object with `Object.freeze` to enforce runtime immutability.

## 3. Unit Tests (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`.
- [x] 3.2 Add tests for all acceptance scenarios: even split with `'retail'` tier (`10_000n`, `[1n, 1n]`), remainder-prefix distribution (`1_000n`, `'internal'`, `[1n, 1n, 1n]`), all five fee tiers on `100_000n` with `[3n, 7n]`, and `grossCents = 0n`.
- [x] 3.3 Add error-path tests verifying `RangeError` is thrown for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero weight (`[2n, 0n]`), negative weight (`[2n, -3n]`), and unknown runtime `tier`.
- [x] 3.4 Add invariant tests for single-recipient allocation (`weights = [1n]`), small `grossCents` where `feeCents` truncates to `0n`, large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` conserving total cents, and runtime immutability of the returned `SplitAllocation`.

## 4. Verification

- [x] 4.1 Run the `node:test` suite (`node --test tests/bps_split.test.ts`) and verify all tests pass with zero failures or skipped assertions.
