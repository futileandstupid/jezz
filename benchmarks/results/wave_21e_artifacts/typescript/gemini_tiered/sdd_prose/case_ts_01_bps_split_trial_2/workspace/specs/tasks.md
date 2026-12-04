# Tasks: Basis-Points Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Module Scaffolding, Types & Fee-Tier Lookup (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native erasable TypeScript syntax (`erasableSyntaxOnly`, explicit type annotations, no `any`, no `enum`) and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and the `readonly` interface `SplitAllocation` (`feeCents: bigint`, `netCents: bigint`, `sharesCents: readonly bigint[]`).
- [x] 1.2 Define `BPS_DENOMINATOR: bigint = 10_000n`, the frozen `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` lookup table (`retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, `internal: 0n`), and helper `resolveTierBps(tier: FeeTier): bigint` using `Object.hasOwn(FEE_TIER_BPS, tier)` that throws a descriptive `RangeError` for unrecognized or prototype-inherited keys.

## 2. Core Allocator Implementation (`src/bps_split.ts`)

- [x] 2.1 Implement fail-fast input validation in `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation`: throw `RangeError` when `grossCents < 0n`, resolve `bps` via `resolveTierBps(tier)`, throw `RangeError` when `weights.length === 0`, and validate in a single pass that every weight satisfies `weight > 0n` while accumulating `totalWeight` without mutating `weights`.
- [x] 2.2 Implement exact `bigint` fee and net amount calculations: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`.
- [x] 2.3 Implement exact `bigint` pro-rata share allocation into a new `bigint[]` array (`baseShare = (netCents * weights[i]) / totalWeight`), compute `remainder = netCents - allocatedSum`, distribute `+1n` across prefix indices `0` through `remainder - 1`, and return `{ feeCents, netCents, sharesCents }`.

## 3. Unit Testing Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`, importing `allocateBpsSplit` and exported types from `../src/bps_split.ts`.
- [x] 3.2 Add tests verifying all five `FeeTier` basis-point rates (`retail`, `plus`, `prime`, `sovereign`, `internal`) against `1_000_000n` and verifying sub-basis-point floor truncation (e.g., `100n` at `'retail'` produces `feeCents: 0n`).
- [x] 3.3 Add tests verifying pro-rata splits and remainder prefix distribution for even weights (`(10_000n, 'retail', [1n, 1n])`), single-cent remainder (`(100n, 'internal', [1n, 1n, 1n])`), multi-cent remainder (`(101n, 'internal', [1n, 1n, 1n])`), and non-uniform weights (`(123_456n, 'prime', [5n, 3n, 2n])`), asserting strict conservation (`sharesCents.length === weights.length`, `sum(sharesCents) === netCents`, `feeCents + sum(sharesCents) === grossCents`).
- [x] 3.4 Add boundary and immutability tests for `grossCents === 0n` (`[2n, 5n]` -> `[0n, 0n]`), large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (`(90_071_992_547_409_930_001n, 'sovereign', [7n, 11n, 13n])`), and non-mutation of frozen caller `weights` arrays.
- [x] 3.5 Add error-path tests asserting `RangeError` is thrown with descriptive messages for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero weight (`[2n, 0n, 3n]`), negative weight (`[2n, -1n]`), unknown runtime tier (`'enterprise' as FeeTier`), and inherited prototype key (`'toString' as FeeTier`).

## 4. Verification & Finalization

- [x] 4.1 Execute `node --test tests/bps_split.test.ts` and verify all test cases pass under Node-native TypeScript execution.
- [x] 4.2 Verify `src/bps_split.ts` and `tests/bps_split.test.ts` comply with `erasableSyntaxOnly`, strict explicit typing without `any`, exact `bigint` arithmetic, and mark every checklist item in `tasks.md` as `- [x]` upon completion.
