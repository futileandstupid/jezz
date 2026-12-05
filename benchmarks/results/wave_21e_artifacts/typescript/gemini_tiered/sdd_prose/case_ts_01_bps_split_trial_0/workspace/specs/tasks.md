# Implementation Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Core Module Implementation (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native erasable TypeScript (`erasableSyntaxOnly`, explicit parameter/return types, no `any`, no `enum`/`namespace`), exporting `type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'` and `interface SplitAllocation` with `readonly feeCents: bigint`, `readonly netCents: bigint`, and `readonly sharesCents: readonly bigint[]`.
- [x] 1.2 Define module-level constants `BPS_DENOMINATOR = 10_000n` and `Object.freeze`-wrapped `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, and `internal: 0n`.
- [x] 1.3 Implement fail-fast input validation in `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` throwing descriptive `RangeError` for `grossCents < 0n` (REQ-4), unsupported or prototype-inherited runtime `tier` via `!Object.hasOwn(FEE_TIER_BPS, tier)` (REQ-7), empty `weights` (`weights.length === 0`, REQ-5), and any `weight <= 0n` while accumulating `totalWeight` (REQ-6).
- [x] 1.4 Implement exact `bigint` basis-point fee calculation (`feeCents = (grossCents * bps) / BPS_DENOMINATOR`, `netCents = grossCents - feeCents`) and pro-rata share computation (`baseShare[i] = (netCents * weights[i]) / totalWeight`) with `+1n` prefix remainder distribution for `BigInt(i) < remainder`, guaranteeing strict cent conservation (`feeCents + sum(sharesCents) === grossCents`) and non-mutation of `weights` (REQ-1, REQ-2, REQ-3, REQ-8).

## 2. Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 2.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` (`deepEqual`, `equal`, `throws`) with erasable TypeScript syntax and explicit types.
- [x] 2.2 Add tests verifying all five fee tiers (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) at `grossCents = 100_000n` and `weights = [1n]` produce exact `feeCents` (`350n`, `200n`, `100n`, `30n`, `0n`), `netCents`, and `sharesCents`.
- [x] 2.3 Add tests verifying equal and unequal weighted pro-rata splits with remainder prefix distribution (`allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` and `allocateBpsSplit(103n, 'internal', [1n, 2n, 3n, 4n])`) and strict cent conservation invariants.
- [x] 2.4 Add edge-case tests for zero gross amount (`0n`), small gross amount with zero floor fee (`100n`, `'sovereign'`, `[1n, 1n, 1n]`), large `bigint` values beyond `Number.MAX_SAFE_INTEGER` (`10n ** 24n + 7n`, `'plus'`, `[3n, 5n, 7n]`), and `weights` input non-mutation.
- [x] 2.5 Add validation error tests asserting `RangeError` for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero or negative weights (`[2n, 0n, 3n]`, `[2n, -1n]`), unknown runtime tier (`'vip' as unknown as FeeTier`), and inherited prototype property tier (`'toString' as unknown as FeeTier`).

## 3. Verification & Governance Check

- [x] 3.1 Execute the `node:test` suite on `tests/bps_split.test.ts` and verify Node-native TypeScript compatibility (`erasableSyntaxOnly`, zero type/runtime errors).
- [x] 3.2 Audit `src/bps_split.ts` and `tests/bps_split.test.ts` against `spec.md` and `design.md` (exact API signatures, `bigint`-only arithmetic, `FEE_TIER_BPS` lookup table, no `any`), and update completed items in `tasks.md` from `- [ ]` to `- [x]`.