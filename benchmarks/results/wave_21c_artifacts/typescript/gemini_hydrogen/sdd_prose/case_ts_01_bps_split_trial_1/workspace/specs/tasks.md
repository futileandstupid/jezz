# Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## Phase 1: Core Module Types & Constants (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` with `erasableSyntaxOnly`-compatible Node-native TypeScript, defining `export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'` and `export interface SplitAllocation` with `readonly` `bigint` fields (`feeCents`, `netCents`, `sharesCents`) and no `any` types.
- [x] 1.2 Define `BPS_DENOMINATOR = 10_000n` and `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` lookup mapping (`retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, `internal: 0n`) in `src/bps_split.ts`.

## Phase 2: Validation & Allocation Implementation (`src/bps_split.ts`)

- [x] 2.1 Implement fail-fast input validation in `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation`: throw a descriptive `RangeError` when `grossCents < 0n`, `weights.length === 0`, `FEE_TIER_BPS[tier]` is `undefined` at runtime, or any weight `w <= 0n`, while accumulating `totalWeight` in a single pass.
- [x] 2.2 Implement exact `bigint` fee and net computation: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`.
- [x] 2.3 Implement pro-rata base share calculation (`(netCents * w) / totalWeight`) and deterministic `+1n` remainder prefix distribution (`remainder = netCents - allocatedSum`, adding `1n` for `BigInt(i) < remainder`), returning `{ feeCents, netCents, sharesCents }` such that `feeCents + sum(sharesCents) === grossCents`.

## Phase 3: Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with `erasableSyntaxOnly`-compatible TypeScript and explicit types.
- [x] 3.2 Add unit tests for exact pro-rata split with zero remainder (`grossCents = 10_000n`, `'retail'`, `[1n, 2n, 2n]`) and `+1n` remainder prefix distribution (`grossCents = 1_000n`, `'internal'`, `[1n, 1n, 1n]`).
- [x] 3.3 Add unit tests verifying all `FeeTier` rates (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) at `100_000n` with `[1n]`, zero gross cents (`0n`, `'plus'`, `[3n, 7n]`), and large `bigint` precision (`10_000_000_000_000_000_003n`, `'sovereign'`, `[1n, 3n, 5n]`) with `feeCents + sum(sharesCents) === grossCents`.
- [x] 3.4 Add unit tests for validation rejections (`grossCents = -1n`, `weights = []`, `weights = [2n, 0n, 3n]`, `weights = [2n, -1n]`) asserting `RangeError` with descriptive error messages.

## Phase 4: Verification

- [x] 4.1 Run `node:test` on `tests/bps_split.test.ts` and verify TypeScript type-checking under `erasableSyntaxOnly` passes with all tests green.
