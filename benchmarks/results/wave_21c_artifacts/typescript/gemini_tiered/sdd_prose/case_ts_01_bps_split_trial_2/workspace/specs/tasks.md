# Implementation Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## Phase 1: Core Module & Data Model (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using strictly erasable TypeScript syntax (`erasableSyntaxOnly`, zero `any`, explicit parameter and return types) and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `readonly` interface `SplitAllocation` (`feeCents`, `netCents`, `sharesCents`).
- [x] 1.2 Define internal `bigint` constants `BPS_DENOMINATOR = 10_000n` and frozen lookup table `TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `'retail': 35n`, `'plus': 20n`, `'prime': 10n`, `'sovereign': 3n`, and `'internal': 0n` (avoiding `if`/`else if` chains).

## Phase 2: Validation & Exact `bigint` Allocation (`src/bps_split.ts`)

- [x] 2.1 Implement fail-fast input validation in `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` throwing descriptive `RangeError` instances for: `grossCents < 0n` (`REQ-VAL-01`), unrecognized `tier` checked via `Object.hasOwn(TIER_BPS, tier)` (`REQ-VAL-04`), empty `weights` array (`REQ-VAL-02`), and any weight `w <= 0n` (`REQ-VAL-03`).
- [x] 2.2 Implement exact `bigint` fee and net computation: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents` (`REQ-FEE-01`, `REQ-FEE-02`, `REQ-FEE-03`).
- [x] 2.3 Implement exact pro-rata share computation: sum `totalWeight`, compute each base share `(netCents * weights[i]) / totalWeight`, calculate `remainder = netCents - allocatedBase`, and apply `+1n` to every index `i` where `BigInt(i) < remainder` (`REQ-SPLIT-01`, `REQ-SPLIT-02`, `REQ-SPLIT-03`, `REQ-SPLIT-04`).
- [x] 2.4 Ensure input `weights` is never mutated and return a frozen `SplitAllocation` with a frozen `sharesCents` array (`REQ-SPLIT-05`).

## Phase 3: Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`, importing directly from `../src/bps_split.ts` (`REQ-TEST-01`).
- [x] 3.2 Add unit tests verifying all five fee tiers (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) on `grossCents = 100_000n` with `weights = [1n]` produce exact `feeCents`, `netCents`, and `sharesCents`.
- [x] 3.3 Add unit tests verifying even and weighted splits with `+1n` remainder prefix distribution and strict cent conservation (`feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`), covering `(10_000n, 'retail', [1n, 1n])`, `(10n, 'internal', [1n, 1n, 1n, 1n])`, and `(1_000n, 'plus', [1n, 2n, 4n])`.
- [x] 3.4 Add unit tests for boundary and arbitrary-precision values: `grossCents = 0n` (`[0n, 0n]`) and `grossCents = 10n ** 24n + 7n` with `'sovereign'` and `[3n, 7n, 11n]`.
- [x] 3.5 Add unit tests verifying immutability: input `weights` array is unmodified after invocation and the returned `SplitAllocation` and `sharesCents` are frozen.
- [x] 3.6 Add unit tests verifying `RangeError` is thrown for all invalid inputs: `grossCents = -1n`, `weights = []`, `weights = [2n, 0n]`, `weights = [2n, -3n]`, unrecognized tier `'vip' as FeeTier`, and prototype property `'toString' as FeeTier`.

## Phase 4: Verification & Compliance

- [x] 4.1 Run `node --test tests/bps_split.test.ts` to verify all unit tests pass natively in Node without external runners or transpilation.
- [x] 4.2 Verify strict TypeScript compliance (`erasableSyntaxOnly`, explicit annotations, zero `any`, no floating-point monetary arithmetic) across `src/bps_split.ts` and `tests/bps_split.test.ts`.
