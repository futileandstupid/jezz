# Tasks: Basis-Point Fee and Pro-Rata Split Allocator (`bps_split`)

## 1. Core Implementation (`src/bps_split.ts`)

- [x] 1.1 Create `src/bps_split.ts` using Node-native erasable TypeScript (`erasableSyntaxOnly`) with explicit type annotations and zero `any`, exporting `FeeTier`, `SplitAllocation` (with `readonly` fields `feeCents`, `netCents`, `sharesCents`), and `allocateBpsSplit`.
- [x] 1.2 Define `BPS_DENOMINATOR: bigint = 10_000n` and the frozen lookup table `FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>>` mapping `'retail': 35n`, `'plus': 20n`, `'prime': 10n`, `'sovereign': 3n`, and `'internal': 0n`.
- [x] 1.3 Implement fail-fast input validation in `allocateBpsSplit` throwing descriptive `RangeError` instances for: `grossCents < 0n`, unrecognized or prototype-chain `tier` via `Object.hasOwn(FEE_TIER_BPS, tier)`, empty `weights` (`weights.length === 0`), and any non-positive weight (`weights[i] <= 0n`) while accumulating `totalWeight: bigint` without mutating `weights`.
- [x] 1.4 Implement exact `bigint` fee and net calculations (`feeCents = (grossCents * bps) / BPS_DENOMINATOR`, `netCents = grossCents - feeCents`), pro-rata base shares (`(netCents * weights[i]) / totalWeight`), and `+1n` prefix remainder distribution using a `bigint` remainder countdown so `feeCents + sum(sharesCents) === grossCents` holds strictly.

## 2. Unit Tests (`tests/bps_split.test.ts`)

- [x] 2.1 Create `tests/bps_split.test.ts` using `node:test` and `node:assert/strict` with explicit erasable TypeScript annotations and zero `any`.
- [x] 2.2 Add tests verifying exact fee and net calculations across all five `FeeTier` values (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`), including truncating integer division cases (e.g., `5_000n` on `'prime'` and `'sovereign'`).
- [x] 2.3 Add tests verifying pro-rata splits and `+1n` remainder prefix distribution: exact even split (`100_000n`, `'retail'`, `[1n, 1n]`), single-cent remainder (`100n`, `'internal'`, `[1n, 1n, 1n]`), multi-cent remainder with asymmetric weights (`10_000n`, `'plus'`, `[1n, 2n, 4n]`), and single-recipient splits.
- [x] 2.4 Add boundary, conservation, and immutability tests covering `grossCents = 0n`, `grossCents = 1n`, very large `bigint` values exceeding `Number.MAX_SAFE_INTEGER` (e.g., `10_000_000_000_000_000_000_001n`), strict cent conservation (`feeCents + sum(sharesCents) === grossCents`), and non-mutation of the caller-supplied `weights` array.
- [x] 2.5 Add validation error tests asserting `RangeError` with descriptive messages for negative `grossCents`, empty `weights`, zero or negative weights, unknown runtime fee tiers (`'enterprise'`), and prototype-chain keys (`'toString'`).

## 3. Verification

- [x] 3.1 Run the `node:test` suite via `node --test tests/bps_split.test.ts` and verify all test cases pass.
- [x] 3.2 Verify erasable TypeScript syntax and strict typing compliance (no `any`, no `enum`/`namespace`, all parameters/returns/`readonly` fields annotated; run `tsc --noEmit --erasableSyntaxOnly` if available) and confirm all checklist items are complete.
