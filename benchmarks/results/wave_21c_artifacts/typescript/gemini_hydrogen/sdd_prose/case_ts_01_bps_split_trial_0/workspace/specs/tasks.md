# tasks.md
# Implementation & Verification Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Public Types, Constants & Module Scaffolding (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native, `erasableSyntaxOnly`-compliant TypeScript (no `enum`, no `namespace`, no parameter properties, no `any`).
- [x] 1.2 Define and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` (`readonly feeCents: bigint`, `readonly netCents: bigint`, `readonly sharesCents: readonly bigint[]`).
- [x] 1.3 Define `BPS_DENOMINATOR = 10_000n` and the `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` lookup table mapping `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`).

## 2. Validation & Exact `bigint` Allocation Logic (`src/bps_split.ts`)

- [x] 2.1 Implement `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` with explicit parameter and return type annotations.
- [x] 2.2 Implement fail-fast input validation throwing descriptive `RangeError`s: reject `grossCents < 0n` (REQ-007), validate `typeof tier === 'string' && Object.hasOwn(FEE_TIER_BPS, tier)` (REQ-001, REQ-010), reject `weights.length === 0` (REQ-008), and validate every weight `w > 0n` while accumulating `totalWeight` (REQ-009).
- [x] 2.3 Compute exact `bigint` fee and net amounts: `feeCents = (grossCents * bps) / 10_000n` (REQ-002) and `netCents = grossCents - feeCents` (REQ-003).
- [x] 2.4 Compute base pro-rata shares `(netCents * weights[i]) / totalWeight` and track `distributed` (REQ-004), then distribute `remainder = netCents - distributed` as `+1n` to indices `0` through `Number(remainder) - 1` (REQ-005) so `feeCents + sum(sharesCents) === grossCents` (REQ-006).

## 3. Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with `erasableSyntaxOnly`-compliant TypeScript.
- [x] 3.2 Add tests verifying all five `FeeTier` mappings (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) and exact `bigint` fee/net truncation behavior (e.g., `500n` at `'sovereign'` yielding `feeCents = 0n`).
- [x] 3.3 Add tests verifying weighted pro-rata splits and `+1n` remainder prefix distribution, including `[1n, 1n, 1n]` at `10_000n` `'retail'` (`[3_322n, 3_322n, 3_321n]`) and `[1n, 2n, 3n]` at `1_000n` `'internal'` (`[167n, 333n, 500n]`).
- [x] 3.4 Add boundary and precision tests covering `grossCents = 0n` (`sharesCents = [0n, 0n]`) and large `bigint` values (`1_000_000_000_000_000_003n`, `'plus'`, `[3n, 5n, 7n]`) asserting strict cent conservation (`feeCents + sum(sharesCents) === grossCents`).
- [x] 3.5 Add negative tests asserting `RangeError` is thrown for `grossCents = -1n`, `weights = []`, non-positive weights (`[2n, 0n]`, `[2n, -1n]`), and invalid tiers (`'vip'`, `'toString'`).

## 4. Verification & Type-Check

- [x] 4.1 Run TypeScript type-checking with `erasableSyntaxOnly` enabled against `src/bps_split.ts` and `tests/bps_split.test.ts` and confirm zero errors.
- [x] 4.2 Execute `tests/bps_split.test.ts` with `node --test` and confirm all test cases pass.