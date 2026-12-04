# Tasks: Basis-Points Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## Phase 1: Module Types & Fee Lookup Table (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using `erasableSyntaxOnly`-compliant Node-native TypeScript (no `enum`, no `any`, no parameter properties, explicit parameter and return type annotations).
- [x] 1.2 Define and export the `FeeTier` union type (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` interface with `readonly feeCents: bigint`, `readonly netCents: bigint`, and `readonly sharesCents: readonly bigint[]`.
- [x] 1.3 Define internal `bigint` constants `BPS_DENOMINATOR = 10_000n` and `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`).

## Phase 2: Validation & Exact `bigint` Allocation (`src/bps_split.ts`)

- [x] 2.1 Export `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` and implement up-front input validation throwing `RangeError` for:
  - `grossCents < 0n`
  - unrecognized `tier` checked via `Object.hasOwn(FEE_TIER_BPS, tier)`
  - `weights.length === 0`
  - any `w <= 0n` in `weights` while accumulating `totalWeight`.
- [x] 2.2 Implement exact `bigint` fee and net computation: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`.
- [x] 2.3 Implement pro-rata base share calculation `(netCents * weights[i]!) / totalWeight`, compute `remainder = netCents - allocatedBase`, and distribute `1n` across the prefix indices while decrementing `remainder -= 1n` in pure `bigint` arithmetic so `feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`.

## Phase 3: Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`.
- [x] 3.2 Add unit tests for standard retail split (`10_000n`, `'retail'`, `[1n, 1n]`), prefix remainder distribution (`100n`, `'internal'`, `[1n, 1n, 1n]`), unequal weights (`[1n, 2n, 3n]`), and zero gross amount (`0n`, `'plus'`, `[2n, 3n]`).
- [x] 3.3 Add unit tests verifying all five `FeeTier` values (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) and large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10n ** 24n`) for exact cent conservation.
- [x] 3.4 Add unit tests verifying `RangeError` is thrown for negative `grossCents`, empty `weights`, zero/negative elements in `weights`, and unknown or prototype-key runtime `tier` values (`'enterprise'`, `'toString'`).

## Phase 4: Verification

- [x] 4.1 Run the TypeScript type-check (including `erasableSyntaxOnly` verification if configured) and execute `tests/bps_split.test.ts` under Node's test runner (`node --test tests/bps_split.test.ts`) to confirm all tests pass.
