# Tasks: Basis-Point Fee & Pro-Rata Split Allocation (`bps_split`)

## Phase 1: Module Scaffolding, Types & Lookup Table (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native erasable TypeScript (`erasableSyntaxOnly`: no `enum`, `namespace`, parameter properties, or `any`, with explicit parameter and return types).
- [x] 1.2 Define and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and the `readonly` `SplitAllocation` interface (`feeCents: bigint`, `netCents: bigint`, `sharesCents: readonly bigint[]`).
- [x] 1.3 Define internal constant `BPS_DENOMINATOR: bigint = 10_000n` and immutable lookup table `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` wrapped in `Object.freeze` mapping `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`).

## Phase 2: Validation & Exact `bigint` Allocation Logic (`src/bps_split.ts`)

- [x] 2.1 Implement exported function `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` with fail-fast `RangeError` checks for `grossCents < 0n`, unrecognized/prototype `tier` via `!Object.hasOwn(FEE_TIER_BPS, tier)`, empty `weights` (`weights.length === 0`), and any non-positive weight (`weights[i] <= 0n`) while accumulating `totalWeight: bigint`.
- [x] 2.2 Implement exact `bigint` fee and net computation: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents` without any `number` or floating-point arithmetic.
- [x] 2.3 Implement pro-rata base share calculation (`baseShare = (netCents * weights[i]) / totalWeight`), compute `remainder = netCents - allocatedSum`, and distribute `+1n` across indices `0` through `remainder - 1` without mutating the input `weights` array or casting `remainder` to `number`, returning `{ feeCents, netCents, sharesCents }`.

## Phase 3: Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` (`deepEqual`, `equal`, `throws`) compliant with `erasableSyntaxOnly` and explicit type annotations.
- [x] 3.2 Add tests verifying exact `feeCents`, `netCents`, and `sharesCents` across all five `FeeTier` values (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) on `100_000n` with `[1n]`.
- [x] 3.3 Add tests verifying pro-rata splits, deterministic `+1n` remainder prefix distribution, and strict cent conservation (`feeCents + sum(sharesCents) === grossCents`) for equal weights (`10_000n`, `'retail'`, `[1n, 1n, 1n]`), unequal weights (`1_000n`, `'internal'`, `[1n, 2n, 3n]`), and exact zero-remainder splits.
- [x] 3.4 Add boundary tests for `grossCents === 0n` (`'plus'`, `[5n, 10n]`), small `grossCents` where `feeCents` floors to `0n` (`1n`, `'retail'`), and high-precision `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (both `grossCents = 100_000_000_000_000_000_007n` with `'sovereign'` and `[3n, 7n, 11n]`, and large `weights`).
- [x] 3.5 Add error-handling tests asserting `RangeError` is thrown for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero or negative weights (`[2n, 0n]`, `[2n, -3n]`), and invalid runtime `tier` values (including unknown strings like `'vip'` and `Object.prototype` keys like `'toString'`), plus a test confirming the input `weights` array is not mutated.

## Phase 4: Verification & Checklist Completion

- [x] 4.1 Run Node-native TypeScript execution and the `node:test` suite (`tests/bps_split.test.ts`) and verify all tests pass with zero type or runtime errors.
- [x] 4.2 Review `src/bps_split.ts` and `tests/bps_split.test.ts` against `spec.md` and `design.md` (exact signatures, `erasableSyntaxOnly`, pure `bigint` math, lookup table dispatch) and toggle all completed items in `tasks.md` from `- [ ]` to `- [x]`.
