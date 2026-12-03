# tasks.md
# Tasks: Basis-Point Fee & Pro-Rata Split Allocation (`src/bps_split.ts`)

## 1. Module Setup, Types & Constants

- [x] 1.1 Create `src/bps_split.ts` using Node-native TypeScript (`erasableSyntaxOnly`-compatible syntax, no `enum`, no `any`, explicit parameter/return types).
- [x] 1.2 Define and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` (`readonly feeCents: bigint`, `readonly netCents: bigint`, `readonly sharesCents: readonly bigint[]`).
- [x] 1.3 Define internal `bigint` constants `BPS_DENOMINATOR = 10_000n` and `TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`).

## 2. Core Implementation (`allocateBpsSplit`)

- [x] 2.1 Implement Stage 1 fail-fast input validation in `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation`:
  - Throw `RangeError` when `grossCents < 0n`.
  - Throw `Error` when `!Object.hasOwn(TIER_BPS, tier)` (blocking invalid runtime tiers and prototype keys such as `'toString'`).
  - Throw `RangeError` when `weights.length === 0`.
  - Iterate `weights`, throwing `RangeError` if any weight `w <= 0n`, while accumulating `totalWeight`.
- [x] 2.2 Implement Stage 2 exact `bigint` fee calculation: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`.
- [x] 2.3 Implement Stage 3 pro-rata split and prefix remainder distribution: compute `base = (netCents * w) / totalWeight` for each weight, `remainder = netCents - allocatedBase`, and add `1n` to the first `remainder` entries (`BigInt(i) < remainder`) so `feeCents + sum(sharesCents) === grossCents`.

## 3. Unit Tests (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` and `node:assert/strict`.
- [x] 3.2 Add tests for normal pro-rata splits and prefix remainder distribution:
  - `grossCents = 10_000n`, `tier = 'retail'`, `weights = [1n, 3n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [2_492n, 7_473n]`.
  - `grossCents = 1_000n`, `tier = 'internal'`, `weights = [1n, 1n, 1n]` -> `sharesCents = [334n, 333n, 333n]`.
  - `grossCents = 1_000n`, `tier = 'internal'`, 6 equal `1n` weights -> `sharesCents = [167n, 167n, 167n, 167n, 166n, 166n]`.
- [x] 3.3 Add tests verifying all five `FeeTier` rates (`'retail'`: `350n`, `'plus'`: `200n`, `'prime'`: `100n`, `'sovereign'`: `30n`, `'internal'`: `0n`) for `grossCents = 100_000n` and `weights = [1n]`.
- [x] 3.4 Add boundary and large-`bigint` tests:
  - `grossCents = 0n`, `tier = 'plus'`, `weights = [2n, 3n]` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`.
  - `grossCents = 90_071_992_547_409_931n` (`> Number.MAX_SAFE_INTEGER`), `tier = 'sovereign'`, `weights = [3n, 7n]` -> exact cent conservation.
- [x] 3.5 Add error-rejection tests:
  - Negative `grossCents` (`-1n`) throws `RangeError`.
  - Empty `weights` (`[]`) throws `RangeError`.
  - Zero or negative weights (`[2n, 0n]`, `[2n, -5n]`) throw `RangeError`.
  - Invalid runtime `tier` (`'vip' as FeeTier`, `'toString' as FeeTier`) throws `Error`.

## 4. Verification & Type-Checking

- [x] 4.1 Verify `src/bps_split.ts` and `tests/bps_split.test.ts` pass TypeScript checking with `erasableSyntaxOnly` and zero `any` or floating-point arithmetic.
- [x] 4.2 Run the `node:test` suite on `tests/bps_split.test.ts` and confirm all tests pass.
