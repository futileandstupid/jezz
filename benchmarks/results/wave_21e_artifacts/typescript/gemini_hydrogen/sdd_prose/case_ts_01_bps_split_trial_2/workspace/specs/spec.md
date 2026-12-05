# Specification: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview

This specification defines the `src/bps_split.ts` module and its `node:test` verification suite `tests/bps_split.test.ts`, targeting Node-native TypeScript (`erasableSyntaxOnly`). The module provides exact `bigint` arithmetic for deducting a tier-based basis-point (bps) fee from a gross cent amount and distributing the remaining net cents across weighted recipients using floor division with a `+1n` remainder prefix so that total cents are strictly conserved.

## 2. Public Module & Type Signatures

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
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

---

## 3. Persona User Stories

### Story 1: Platform Billing Engineer — Exact Tiered Fee Deduction
As a platform billing engineer, I want to compute the basis-point fee and net distributable amount for a gross transaction in `bigint` cents according to a named `FeeTier`, so that fee calculations never suffer from floating-point rounding drift.

### Story 2: Marketplace Payout Service — Conserved Weighted Pro-Rata Splits
As a marketplace payout service, I want to split `netCents` across an arbitrary non-empty list of positive `bigint` weights with deterministic `+1n` remainder-prefix allocation, so that every single cent of `grossCents` is accounted for (`feeCents + sum(sharesCents) === grossCents`).

### Story 3: Risk & Validation Layer — Strict Input Containment
As a risk and validation layer, I want `allocateBpsSplit` to reject negative gross amounts, empty weight lists, and non-positive weights with descriptive errors, so that invalid financial instructions fail fast without silent corruption.

### Story 4: Node-Native TypeScript Maintainer — Erasable Syntax & Automated Verification
As a Node-native TypeScript maintainer, I want `src/bps_split.ts` to use `erasableSyntaxOnly`-compatible types (no enums, parameter properties, or `any`) and be verified by `tests/bps_split.test.ts` using `node:test`, so that the module runs directly on Node's native TypeScript stripping.

---

## 4. Functional & Non-Functional Requirements (EARS)

### Requirement 1: Fee Tier Lookup
- **R1.1:** WHEN `allocateBpsSplit` is called with a valid `FeeTier` (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'`), THE SYSTEM SHALL resolve the fee rate via a lookup mapping to `35n`, `20n`, `10n`, `3n`, or `0n` basis points respectively.

### Requirement 2: Input Validation
- **R2.1:** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting negative gross amounts.
- **R2.2:** WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting empty weight arrays.
- **R2.3:** WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting non-positive weights.

### Requirement 3: Exact Integer Fee & Net Calculation
- **R3.1:** WHEN inputs are valid, THE SYSTEM SHALL compute `feeCents = (grossCents * bps) / 10_000n` using exact `bigint` integer division (truncating toward zero).
- **R3.2:** WHEN `feeCents` is computed, THE SYSTEM SHALL compute `netCents = grossCents - feeCents`.

### Requirement 4: Pro-Rata Split & Remainder-Prefix Conservation
- **R4.1:** WHEN distributing `netCents` across `weights`, THE SYSTEM SHALL compute `totalWeight` as the `bigint` sum of all elements in `weights`.
- **R4.2:** WHEN `totalWeight` is known, THE SYSTEM SHALL compute each base share `i` as `(netCents * weights[i]) / totalWeight` using exact `bigint` division.
- **R4.3:** WHEN the sum of base shares is less than `netCents`, THE SYSTEM SHALL compute `remainder = netCents - sum(baseShares)` and add `+1n` to each of the first `remainder` entries in `sharesCents` (prefix distribution).
- **R4.4:** WHEN `allocateBpsSplit` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee `feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents`.

### Requirement 5: Type Safety & Erasable Syntax
- **R5.1:** WHEN authoring `src/bps_split.ts` and `tests/bps_split.test.ts`, THE SYSTEM SHALL use only erasable TypeScript syntax (`erasableSyntaxOnly`), explicit parameter/return type annotations, `readonly` properties/arrays, and zero uses of `any` or floating-point `number` arithmetic.

---

## 5. Acceptance Scenarios

#### Scenario: Standard retail fee with even split and zero remainder
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` equals `35n`, `netCents` equals `9_965n`, `sharesCents` equals `[4_983n, 4_982n]` (Wait: `9_965n * 1n / 2n = 4_982n`, remainder `1n` goes to index `0` -> `[4_983n, 4_982n]`), and `feeCents + 4_983n + 4_982n === 10_000n`.

#### Scenario: Remainder-prefix distribution across three unequal weights
- **GIVEN** `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` equals `0n`, `netCents` equals `100n`, base shares are `[33n, 33n, 33n]` with remainder `1n`, `sharesCents` equals `[34n, 33n, 33n]`, and `sum(sharesCents) === 100n`.

#### Scenario: Multiple remainder cents distributed as +1n prefix
- **GIVEN** `grossCents = 101n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` equals `0n`, `netCents` equals `101n`, base shares are `[33n, 33n, 33n]` with remainder `2n`, and `sharesCents` equals `[34n, 34n, 33n]`.

#### Scenario: Zero gross amount
- **GIVEN** `grossCents = 0n`, `tier = 'plus'` (`20n` bps), and `weights = [3n, 7n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` equals `0n`, `netCents` equals `0n`, and `sharesCents` equals `[0n, 0n]`.

#### Scenario: Tier fee schedule accuracy (prime and sovereign)
- **GIVEN** `grossCents = 1_000_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called with `'prime'` (`10n` bps) and `'sovereign'` (`3n` bps)
- **THEN** `'prime'` yields `feeCents = 1_000n`, `netCents = 999_000n`, `sharesCents = [999_000n]`, and `'sovereign'` yields `feeCents = 300n`, `netCents = 999_700n`, `sharesCents = [999_700n]`.

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** the function throws an error indicating `grossCents` must be non-negative.

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = []`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** the function throws an error indicating `weights` must not be empty.

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = [2n, 0n]` or `[2n, -5n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** the function throws an error indicating all weights must be strictly positive (`> 0n`).
