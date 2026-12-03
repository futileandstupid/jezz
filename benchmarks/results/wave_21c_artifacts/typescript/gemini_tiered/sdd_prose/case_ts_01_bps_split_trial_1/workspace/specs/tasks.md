# Tasks: Basis-Point Fee and Pro-Rata Split Allocation (`src/bps_split.ts`)

## 1. Module Setup, Types, and Lookup Table

- [x] 1.1 Create `src/bps_split.ts` using Node-native erasable TypeScript (`erasableSyntaxOnly`, explicit parameter/return type annotations, no `any`, no `enum`/`namespace`) and export `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`) and `SplitAllocation` (`readonly feeCents: bigint`, `readonly netCents: bigint`, `readonly sharesCents: readonly bigint[]`).
- [x] 1.2 Define internal immutable constants `BPS_DENOMINATOR = 10_000n` and `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = Object.freeze({ retail: 35n, plus: 20n, prime: 10n, sovereign: 3n, internal: 0n })` in `src/bps_split.ts`.

## 2. Input Validation and Exact Allocation Logic

- [x] 2.1 Implement `allocateBpsSplit(grossCents: bigint, tier: FeeTier, weights: readonly bigint[]): SplitAllocation` with fail-fast `RangeError` validation: reject `grossCents < 0n`, reject unknown or prototype-chain `tier` values using `Object.hasOwn(FEE_TIER_BPS, tier)`, reject empty `weights` (`weights.length === 0`), and reject any weight `<= 0n` while accumulating `totalWeight` as a `bigint`.
- [x] 2.2 Implement exact `bigint` fee and net computation: `feeCents = (grossCents * bps) / BPS_DENOMINATOR` and `netCents = grossCents - feeCents`, ensuring zero floating-point `number` arithmetic is used.
- [x] 2.3 Allocate a new `bigint[]` without mutating `weights`, compute each base share `(netCents * weights[i]) / totalWeight` and `remainder = netCents - allocatedBase`, distribute `+1n` deterministically to prefix indices where `BigInt(i) < remainder`, and return `{ feeCents, netCents, sharesCents }`.

## 3. Unit Test Suite (`tests/bps_split.test.ts`)

- [x] 3.1 Create `tests/bps_split.test.ts` using `node:test` (`describe`, `it`), `node:assert/strict`, and erasable TypeScript imports (`allocateBpsSplit` and `import type { FeeTier, SplitAllocation }` from `../src/bps_split.ts`).
- [x] 3.2 Add unit tests for the retail tier even split (`10_000n`, `'retail'`, `[1n, 1n]` -> `feeCents = 35n`, `netCents = 9_965n`, `sharesCents = [4_983n, 4_982n]`) and all five fee tiers (`100_000n`, `[1n]` -> `350n`, `200n`, `100n`, `30n`, `0n`).
- [x] 3.3 Add unit tests for deterministic remainder-prefix distribution: equal weights with 1-cent remainder (`100n`, `'internal'`, `[1n, 1n, 1n]` -> `[34n, 33n, 33n]`), equal weights with multi-cent remainder (`101n`, `'internal'`, `[1n, 1n, 1n]` -> `[34n, 34n, 33n]`), and unequal weights (`10n`, `'internal'`, `[1n, 2n, 3n]` -> `[2n, 3n, 5n]`).
- [x] 3.4 Add boundary and invariant unit tests for zero `grossCents` (`0n`, `'retail'`, `[2n, 3n]` -> `feeCents = 0n`, `netCents = 0n`, `sharesCents = [0n, 0n]`), large `bigint` values above `Number.MAX_SAFE_INTEGER` (`10_000_000_000_000_000_001n`, `'sovereign'`, `[1n, 2n, 4n]`), strict cent conservation (`feeCents + sum(sharesCents) === grossCents`), and caller `weights` immutability.
- [x] 3.5 Add validation error unit tests asserting `RangeError` for negative `grossCents` (`-1n`), empty `weights` (`[]`), zero weight (`[2n, 0n]`), negative weight (`[2n, -3n]`), unknown runtime `tier` (`'vip' as FeeTier`), and prototype-key runtime `tier` (`'toString' as FeeTier`).

## 4. Verification & Finalization

- [x] 4.1 Run `node --test tests/bps_split.test.ts` (and TypeScript type-checking with `erasableSyntaxOnly` if available) and confirm all tests pass.
- [x] 4.2 Verify all requirements in `spec.md` and `design.md` are met and update every completed checklist item in `tasks.md` from `- [ ]` to `- [x]`.
