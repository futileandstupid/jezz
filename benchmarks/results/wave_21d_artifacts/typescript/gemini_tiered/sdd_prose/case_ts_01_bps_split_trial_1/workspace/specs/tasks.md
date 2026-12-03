# Tasks: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## Phase 1: Core Module & Type Contracts (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native TypeScript (`erasableSyntaxOnly`, no `enum`, no `any`) and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and the `readonly` `SplitAllocation` interface (`feeCents`, `netCents`, `sharesCents`).
- [x] 1.2 Define `BPS_DENOMINATOR: bigint = 10_000n` and the frozen lookup table `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `'retail' => 35n`, `'plus' => 20n`, `'prime' => 10n`, `'sovereign' => 3n`, and `'internal' => 0n`.

## Phase 2: Input Validation Helpers (`src/bps_split.ts`)

- [x] 2.1 Implement internal helper `resolveTierBps(tier: FeeTier): bigint` using `Object.hasOwn(FEE_TIER_BPS, tier)` so `'internal'` (`0n`) is accepted while unrecognized or `Object.prototype` keys throw a descriptive `RangeError`.
- [x] 2.2 Implement internal helper `sumPositiveWeights(weights: readonly bigint[]): bigint` to throw a descriptive `RangeError` when `weights.length === 0` or any weight `w <= 0n`, and otherwise return `totalWeight`.

## Phase 3: Fee Calculation & Pro-Rata Allocation (`src/bps_split.ts`)

- [x] 3.1 Implement and export `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` with fail-fast validation rejecting `grossCents < 0n` with a descriptive `RangeError`, resolving `bps` via `resolveTierBps`, and validating/summing `weights` via `sumPositiveWeights`.
- [x] 3.2 Compute exact `bigint` fee and net amounts: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`.
- [x] 3.3 Compute pro-rata base shares `baseShare = (netCents * weights[i]) / totalWeight` and distribute `remainder = netCents - allocatedBase` by adding `1n` to each prefix index where `BigInt(i) < remainder`, guaranteeing `feeCents + sum(sharesCents) === grossCents` without mutating `weights`.

## Phase 4: Automated Unit Testing (`tests/bps_split.test.ts`)

- [x] 4.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with `erasableSyntaxOnly`-compatible syntax and explicit types without `any`.
- [x] 4.2 Add unit tests verifying all five `FeeTier` rates (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`), the retail tier split with remainder prefix (`10_000n`, `[1n, 1n, 1n]`), and non-uniform weights with remainder conservation (`100n`, `'internal'`, `[1n, 2n, 3n]`).
- [x] 4.3 Add unit tests for zero gross amount (`0n`, `'plus'`, `[2n, 5n]`), large `bigint` values beyond `Number.MAX_SAFE_INTEGER` (`10_000_000_000_000_000_000_001n`, `'sovereign'`, `[1n, 2n, 4n]`), and cent conservation invariants (`feeCents + sum(sharesCents) === grossCents`, `sum(sharesCents) === netCents`, `sharesCents.length === weights.length`).
- [x] 4.4 Add unit tests asserting descriptive `RangeError` failures for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero weight (`[1n, 0n]`), negative weight (`[1n, -5n]`), unrecognized runtime tier (`'enterprise' as FeeTier`), and inherited prototype key (`'toString' as FeeTier`).

## Phase 5: Verification & Completion

- [x] 5.1 Run `node --test tests/bps_split.test.ts` and verify strict TypeScript `erasableSyntaxOnly` compliance with all tests passing.
