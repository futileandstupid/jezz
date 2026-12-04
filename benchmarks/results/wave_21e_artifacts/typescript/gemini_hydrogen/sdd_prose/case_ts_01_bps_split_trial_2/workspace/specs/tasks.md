# tasks.md
# Implementation & Verification Tasks: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Module & Type Definitions (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native TypeScript (`erasableSyntaxOnly`-compatible syntax, explicit parameter/return type annotations, `readonly` properties/arrays, zero `any`, and zero floating-point `number` arithmetic).
- [x] 1.2 Define and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` (`readonly feeCents: bigint`, `readonly netCents: bigint`, `readonly sharesCents: readonly bigint[]`).
- [x] 1.3 Define `BPS_DENOMINATOR: bigint = 10_000n` and the `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` lookup table mapping `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`).

## 2. Core Helpers & Split Algorithm (`src/bps_split.ts`)

- [x] 2.1 Implement `resolveFeeBps(tier: FeeTier): bigint` using `Object.hasOwn(FEE_TIER_BPS, tier)` to return the tier's basis points or throw `RangeError` for an unrecognized runtime tier.
- [x] 2.2 Implement `validateInputs(grossCents: bigint, weights: readonly bigint[]): bigint` to reject `grossCents < 0n`, `weights.length === 0`, and any `weight <= 0n` with descriptive `RangeError` exceptions, returning `totalWeight`.
- [x] 2.3 Implement `distributeNetCents(netCents: bigint, weights: readonly bigint[], totalWeight: bigint): readonly bigint[]` to compute exact `bigint` floor base shares `(netCents * weights[i]) / totalWeight`, calculate `remainder = netCents - baseSum`, and distribute `+1n` to the first `remainder` entries (`BigInt(i) < remainder`).
- [x] 2.4 Implement and export `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` orchestrating `validateInputs`, `resolveFeeBps`, `feeCents = (grossCents * bps) / BPS_DENOMINATOR`, `netCents = grossCents - feeCents`, and `distributeNetCents`.

## 3. Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with `erasableSyntaxOnly`-compatible TypeScript.
- [x] 3.2 Add unit tests verifying exact fee and net calculations across all five `FeeTier` values (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`).
- [x] 3.3 Add unit tests verifying `+1n` remainder-prefix distribution for equal and unequal weights (including `10_000n` retail `[1n, 1n]`, `100n` internal `[1n, 1n, 1n]`, `101n` internal `[1n, 1n, 1n]`, and multi-cent remainders).
- [x] 3.4 Add boundary and conservation-invariant unit tests covering `grossCents = 0n`, large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10n ** 24n`), and strict conservation (`feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`).
- [x] 3.5 Add error-path unit tests verifying `RangeError` is thrown for negative `grossCents`, empty `weights`, zero or negative weights in any position, and unknown runtime `tier` values.

## 4. Verification & Type-Check

- [x] 4.1 Run `node --test tests/bps_split.test.ts` (and TypeScript type-checking with `erasableSyntaxOnly` if configured) and confirm all tests and checks pass without errors.
