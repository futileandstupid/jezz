# Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## Phase 1: Core Types & Lookup Table (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native TypeScript (`erasableSyntaxOnly`, no `enum`, `namespace`, parameter properties, or `any`) and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` (`readonly feeCents: bigint`, `readonly netCents: bigint`, `readonly sharesCents: readonly bigint[]`).
- [x] 1.2 Define internal `BPS_DENOMINATOR: bigint = 10_000n` and frozen lookup table `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `'retail' -> 35n`, `'plus' -> 20n`, `'prime' -> 10n`, `'sovereign' -> 3n`, and `'internal' -> 0n` (REQ-01, REQ-11).

## Phase 2: Validation & Exact `bigint` Allocation (`src/bps_split.ts`)

- [x] 2.1 Implement `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` with fail-fast input validation throwing descriptive `RangeError` for `grossCents < 0n`, `!Object.hasOwn(FEE_TIER_BPS, tier)` (including prototype-chain keys), `weights.length === 0`, and any `weights[i] <= 0n` (REQ-07, REQ-08, REQ-09, REQ-10).
- [x] 2.2 Implement exact `bigint` fee and net calculations (`feeCents = (grossCents * bps) / BPS_DENOMINATOR`, `netCents = grossCents - feeCents`), total weight summation, and base pro-rata share allocation (`(netCents * weights[i]) / totalWeight`) without mutating `weights` (REQ-02, REQ-03, REQ-06, REQ-12).
- [x] 2.3 Implement leading-prefix remainder distribution (`remainder = netCents - allocatedBase`, adding `+1n` to `shares[i]` for `BigInt(i) < remainder`) and return `Object.freeze({ feeCents, netCents, sharesCents: Object.freeze(shares) })` preserving exact cent conservation (REQ-04, REQ-05, REQ-12).

## Phase 3: Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` and `node:assert/strict` importing `allocateBpsSplit` and types from `../src/bps_split.ts` (REQ-13).
- [x] 3.2 Add unit tests verifying all five `FeeTier` basis-point rates (`retail`: `35n`, `plus`: `20n`, `prime`: `10n`, `sovereign`: `3n`, `internal`: `0n`) against `grossCents = 10_000n` and `weights = [1n]` (REQ-01, REQ-02).
- [x] 3.3 Add unit tests verifying pro-rata splits, single-cent and multi-cent leading-prefix remainder distribution (`100_000n` retail `[1n, 3n]`, `10_000n` internal `[1n, 1n, 1n]`, `10n` internal `[1n, 1n, 1n, 1n]`), conservation invariants (`sum(sharesCents) === netCents` and `feeCents + sum(sharesCents) === grossCents`), zero `grossCents`, large `bigint` values beyond `Number.MAX_SAFE_INTEGER`, and non-mutation of input `weights` (REQ-03, REQ-04, REQ-05, REQ-06, REQ-12).
- [x] 3.4 Add unit tests verifying `RangeError` is thrown with descriptive messages for negative `grossCents`, empty `weights`, zero weight, negative weight, unknown runtime tier, and prototype-property tier (e.g., `'toString'`) (REQ-07, REQ-08, REQ-09, REQ-10).

## Phase 4: Verification & Sign-Off

- [x] 4.1 Execute `node --test tests/bps_split.test.ts` and verify all tests pass with zero failures and full `erasableSyntaxOnly` TypeScript compliance (REQ-11, REQ-13).
- [x] 4.2 Review implementation against all requirements (REQ-01 through REQ-13) and mark all checklist items in `tasks.md` complete (`- [x]`).
