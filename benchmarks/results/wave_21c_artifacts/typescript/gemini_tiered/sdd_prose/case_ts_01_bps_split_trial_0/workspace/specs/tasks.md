# Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Core Implementation (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` targeting Node-native TypeScript (`erasableSyntaxOnly`, explicit parameter/return types, no `any`) and export the `FeeTier` union type (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `readonly` `SplitAllocation` interface (`feeCents`, `netCents`, `sharesCents`).
- [x] 1.2 Define internal `BPS_DENOMINATOR: bigint = 10_000n` and the immutable lookup table `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` using `Object.freeze` (`retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, `internal: 0n`).
- [x] 1.3 Implement fail-fast input validation and weight summation in `allocateBpsSplit(grossCents, tier, weights)`: throw descriptive `RangeError` instances for `grossCents < 0n`, unrecognized `tier` (guarded with `Object.hasOwn(FEE_TIER_BPS, tier)` to reject prototype keys), empty `weights`, and any weight `<= 0n`, without mutating `weights`.
- [x] 1.4 Implement exact `bigint` fee deduction (`feeCents = (grossCents * bps) / BPS_DENOMINATOR`, `netCents = grossCents - feeCents`), pro-rata base share computation (`(netCents * weights[i]) / totalWeight`), and remainder prefix allocation (`+1n` while `BigInt(i) < remainder`), returning `{ feeCents, netCents, sharesCents }`.

## 2. Unit Testing (`tests/bps_split.test.ts`)

- [x] 2.1 Create `tests/bps_split.test.ts` using `node:test` and `node:assert/strict`, including a reusable invariant helper asserting `feeCents >= 0n`, `netCents >= 0n`, `feeCents + netCents === grossCents`, `sum(sharesCents) === netCents`, `feeCents + sum(sharesCents) === grossCents`, and `share >= 0n`.
- [x] 2.2 Add tests verifying all five `FeeTier` rates (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`) against `grossCents = 100_000n` and `weights = [1n]` (covering single-recipient splits and exact basis-point fees).
- [x] 2.3 Add tests for equal-weight and unequal-weight pro-rata splits with remainder prefix distribution (`10_000n` / `'retail'` / `[1n, 1n, 1n]` -> `[3_322n, 3_322n, 3_321n]`; `1_000n` / `'internal'` / `[1n, 2n, 4n]` -> `[143n, 286n, 571n]`) and verify caller `weights` array immutability.
- [x] 2.4 Add boundary and precision edge-case tests: zero `grossCents` (`0n`), small `grossCents` where integer fee truncates to `0n` (`100n`, `'retail'`, `[1n, 1n, 1n]` -> `feeCents = 0n`, `sharesCents = [34n, 33n, 33n]`), and large `bigint` amounts exceeding `Number.MAX_SAFE_INTEGER` (`100_000_000_000_000_000_000_001n`, `'sovereign'`, `[1n, 2n, 3n]`).
- [x] 2.5 Add error-path tests verifying descriptive `RangeError` exceptions for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero weight (`[2n, 0n, 3n]`), negative weight (`[2n, -1n]`), unknown runtime tier (`'vip' as FeeTier`), and inherited prototype property tier (`'toString' as FeeTier`).

## 3. Verification & Governance Check

- [x] 3.1 Execute `tests/bps_split.test.ts` with Node's built-in test runner and verify strict TypeScript compatibility under `erasableSyntaxOnly` with zero `any` usages and all acceptance scenarios passing.
