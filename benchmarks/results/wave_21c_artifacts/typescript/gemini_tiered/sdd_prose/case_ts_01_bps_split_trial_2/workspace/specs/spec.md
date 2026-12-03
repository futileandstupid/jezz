# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Overview

This specification defines a Node-native TypeScript (`erasableSyntaxOnly`) module `src/bps_split.ts` and its corresponding `node:test` verification suite `tests/bps_split.test.ts`. The module computes basis-point (bps) platform fees and exact pro-rata integer splits across weighted recipients using `bigint` arithmetic, strictly conserving total cents with zero floating-point operations.

---

## 2. Public API & Module Signatures

### Module Path
- Implementation: `src/bps_split.ts`
- Test Suite: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types & Functions

```ts
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation;
```

### Fee Tier Basis-Point Schedule

| `FeeTier` | Basis Points (`bigint`) |
| :--- | :--- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

### Engineering Constraints
- Target Node-native TypeScript with `erasableSyntaxOnly` compatibility (no `enum`, no `namespace`, no parameter properties).
- Explicitly annotate all function parameters, return types, and `readonly` interfaces without using `any`.
- Use a lookup table (`Record<FeeTier, bigint>`) rather than `if`/`else if` chains for tier-to-bps resolution.
- Use exclusively `bigint` integer arithmetic; floating-point numbers (`number`) must never be used for monetary calculations.

---

## 3. Persona User Stories

### Story 1 — Settlement Engineer: Exact Fee Calculation by Tier
As a settlement engineer, I want to calculate basis-point fees for each pricing tier (`retail`, `plus`, `prime`, `sovereign`, `internal`) using exact `bigint` arithmetic, so that fee deductions are deterministic and never suffer from IEEE-754 rounding drift.

### Story 2 — Treasury Operations Lead: Cent-Conserving Pro-Rata Splits
As a treasury operations lead, I want net proceeds after fees to be distributed across weighted beneficiaries with any indivisible remainder cents allocated deterministically to the leading recipients (`+1n` prefix), so that `feeCents + sum(sharesCents) === grossCents` holds for every transaction.

### Story 3 — Platform Risk Engineer: Strict Input Validation
As a platform risk engineer, I want `allocateBpsSplit` to reject negative gross amounts, empty weight lists, non-positive weights, and unrecognized fee tiers with descriptive errors, so that malformed settlement payloads fail fast before mutating ledger state.

### Story 4 — Maintainability & QA Engineer: Zero-Dependency Node-Native Verification
As a QA engineer, I want a `node:test` test suite under `tests/bps_split.test.ts` covering all fee tiers, remainder distribution, large `bigint` values, and invalid inputs, so that correctness is verified directly on Node without external test runners or transpilation.

---

## 4. EARS Requirements

### 4.1 Input Validation
- **REQ-VAL-01**: WHEN `allocateBpsSplit` is called with `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting negative gross amounts.
- **REQ-VAL-02**: WHEN `allocateBpsSplit` is called with an empty `weights` array (`weights.length === 0`), THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting empty weights.
- **REQ-VAL-03**: WHEN `allocateBpsSplit` is called with any element `w` in `weights` where `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting non-positive weights.
- **REQ-VAL-04**: WHEN `allocateBpsSplit` is called with a `tier` value not present in the `FeeTier` lookup table (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`), THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting the invalid tier.

### 4.2 Fee & Net Calculation
- **REQ-FEE-01**: WHEN valid inputs are provided, THE SYSTEM SHALL resolve `bps` via a constant lookup table mapping `'retail' -> 35n`, `'plus' -> 20n`, `'prime' -> 10n`, `'sovereign' -> 3n`, and `'internal' -> 0n`.
- **REQ-FEE-02**: THE SYSTEM SHALL compute `feeCents` using exact `bigint` integer division as `(grossCents * bps) / 10_000n`.
- **REQ-FEE-03**: THE SYSTEM SHALL compute `netCents` as `grossCents - feeCents`.

### 4.3 Pro-Rata Allocation & Conservation
- **REQ-SPLIT-01**: THE SYSTEM SHALL compute `totalWeight` as the exact `bigint` sum of all elements in `weights`.
- **REQ-SPLIT-02**: FOR EACH weight `w` at index `i` in `weights`, THE SYSTEM SHALL compute the base share as `(netCents * w) / totalWeight`.
- **REQ-SPLIT-03**: THE SYSTEM SHALL compute `remainder = netCents - sum(baseShares)` and add `+1n` to each share whose zero-based index `i` satisfies `BigInt(i) < remainder` (the remainder prefix).
- **REQ-SPLIT-04**: THE SYSTEM SHALL guarantee the exact conservation invariant `feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents` for all valid inputs, including `grossCents === 0n` and arbitrary-precision `bigint` values exceeding `Number.MAX_SAFE_INTEGER`.
- **REQ-SPLIT-05**: THE SYSTEM SHALL NOT mutate the input `weights` array and SHALL return a `SplitAllocation` object whose properties and `sharesCents` array are `readonly`.

### 4.4 Type Safety & Testing
- **REQ-TS-01**: THE SYSTEM SHALL use only erasable TypeScript syntax (`erasableSyntaxOnly`) with explicit types on all parameters, return values, and interfaces, and zero occurrences of `any`.
- **REQ-TEST-01**: THE SYSTEM SHALL provide unit tests in `tests/bps_split.test.ts` authored with `node:test` and `node:assert/strict` verifying all tiers, remainder prefix distribution, zero and large `bigint` values, immutability, and all validation failures.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with exact even split
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 1n])` is called
- **THEN** `feeCents` equals `35n`
- **AND** `netCents` equals `9_965n`
- **AND** `sharesCents` equals `[4_983n, 4_982n]` (base `[4_982n, 4_982n]` plus `+1n` remainder prefix at index `0`)
- **AND** `feeCents + 4_983n + 4_982n === 10_000n`

#### Scenario: All five fee tiers resolve exact basis points
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each tier `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- **THEN** `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively
- **AND** `netCents` equals `99_650n`, `99_800n`, `99_900n`, `99_970n`, and `100_000n` respectively
- **AND** `sharesCents` equals `[netCents]` for each tier

#### Scenario: Multi-recipient remainder prefix distribution
- **GIVEN** `grossCents = 10n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(10n, 'internal', [1n, 1n, 1n, 1n])` is called
- **THEN** `feeCents` equals `0n`, `netCents` equals `10n`
- **AND** base shares are `[2n, 2n, 2n, 2n]` with remainder `2n`
- **AND** `sharesCents` equals `[3n, 3n, 2n, 2n]` (`+1n` applied to indices `0` and `1`)
- **AND** `feeCents + sum(sharesCents) === 10n`

#### Scenario: Weighted uneven split with remainder
- **GIVEN** `grossCents = 1_000n`, `tier = 'plus'` (`20n` bps), and `weights = [1n, 2n, 4n]`
- **WHEN** `allocateBpsSplit(1_000n, 'plus', [1n, 2n, 4n])` is called
- **THEN** `feeCents` equals `2n` (`(1_000n * 20n) / 10_000n`)
- **AND** `netCents` equals `998n`
- **AND** base shares are `[142n, 285n, 570n]` (sum `997n`, remainder `1n`)
- **AND** `sharesCents` equals `[143n, 285n, 570n]`
- **AND** `feeCents + sum(sharesCents) === 1_000n`

#### Scenario: Zero gross amount
- **GIVEN** `grossCents = 0n`, `tier = 'retail'`, and `weights = [3n, 5n]`
- **WHEN** `allocateBpsSplit(0n, 'retail', [3n, 5n])` is called
- **THEN** `feeCents` equals `0n`, `netCents` equals `0n`, and `sharesCents` equals `[0n, 0n]`

#### Scenario: Arbitrary-precision bigint values beyond Number.MAX_SAFE_INTEGER
- **GIVEN** `grossCents = 10n ** 24n + 7n`, `tier = 'sovereign'` (`3n` bps), and `weights = [3n, 7n, 11n]`
- **WHEN** `allocateBpsSplit(grossCents, 'sovereign', [3n, 7n, 11n])` is called
- **THEN** exact `bigint` arithmetic is preserved without precision loss
- **AND** `feeCents + sum(sharesCents) === grossCents`

#### Scenario: Reject negative grossCents
- **GIVEN** `grossCents = -1n`, `tier = 'prime'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'prime', [1n])` is called
- **THEN** the function throws an error indicating `grossCents` must be non-negative

#### Scenario: Reject empty weights
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'prime', [])` is called
- **THEN** the function throws an error indicating `weights` must not be empty

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = [2n, 0n]` or `weights = [2n, -3n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws an error indicating every weight must be strictly positive (`> 0n`)

#### Scenario: Reject invalid runtime fee tier
- **GIVEN** `grossCents = 1_000n`, an unrecognized runtime `tier` value (e.g., `'vip' as FeeTier`), and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a descriptive error rejecting the unknown fee tier
