# Specification: Basis-Point Fee & Pro-Rata Split Allocation (`src/bps_split.ts`)

## Overview

This specification defines the `src/bps_split.ts` TypeScript module and its `tests/bps_split.test.ts` test suite using Node-native TypeScript (`erasableSyntaxOnly`) and `node:test`. The module computes exact `bigint` basis-point (bps) platform fees and pro-rata weight-based allocations with strict cent conservation.

---

## Public Module & Type Signatures

### Module Paths
- Implementation: `src/bps_split.ts`
- Test Suite: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types & Functions (`src/bps_split.ts`)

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

## Persona User Stories

1. **US-1 — Treasury & Settlement Engineer**
   As a treasury and settlement engineer, I want to deduct a tier-based basis-point fee from a gross `bigint` cent amount and split the remaining net cents across weighted recipients using exact integer arithmetic, so that every cent is strictly conserved with zero floating-point rounding drift.

2. **US-2 — Platform Risk & Compliance Auditor**
   As a platform risk and compliance auditor, I want invalid inputs (negative gross amounts, empty weight lists, or non-positive weights) to be rejected immediately with descriptive errors, so that malformed settlement instructions cannot silently corrupt ledger balances.

3. **US-3 — Node.js TypeScript Maintainer**
   As a Node.js TypeScript maintainer, I want `src/bps_split.ts` to use `erasableSyntaxOnly`-compatible syntax (no `enum`, no parameter properties, explicit `readonly` interfaces and annotations, no `any`) and `node:test` unit tests, so that the module executes natively in Node.js without transpilation issues.

---

## EARS Requirements

- **REQ-1 (Tier Fee Lookup & Calculation):**
  WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with valid inputs, THE SYSTEM SHALL look up the `bigint` basis points `bps` for `tier` (`'retail'`: `35n`, `'plus'`: `20n`, `'prime'`: `10n`, `'sovereign'`: `3n`, `'internal'`: `0n`) and compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic.

- **REQ-2 (Pro-Rata Share & Prefix Remainder Distribution):**
  WHEN `netCents` and `weights` are valid, THE SYSTEM SHALL compute `totalWeight` as the sum of `weights`, compute each base share `base_i = (netCents * weights[i]) / totalWeight`, compute `remainder = netCents - sum(base_i)`, and add `+1n` to the first `remainder` shares (`i < remainder`) so that `sharesCents` has length `weights.length` and `feeCents + sum(sharesCents) === grossCents`.

- **REQ-3 (Negative Gross Cents Rejection):**
  WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without returning a partial result.

- **REQ-4 (Empty Weights Rejection):**
  WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) indicating that `weights` must be non-empty.

- **REQ-5 (Non-Positive Weight Rejection):**
  WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) identifying the invalid weight condition.

- **REQ-6 (Invalid Tier Rejection):**
  WHEN `tier` is not one of `'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'` at runtime, THE SYSTEM SHALL throw a descriptive `Error`.

- **REQ-7 (TypeScript Erasable Syntax & Testability):**
  WHEN `src/bps_split.ts` and `tests/bps_split.test.ts` are checked and executed, THE SYSTEM SHALL use only erasable TypeScript syntax (`type`, `interface` with `readonly` fields, explicit parameter and return types, zero `any`), avoid all floating-point arithmetic, and verify all normal and edge-case behaviors via `node:test`.

---

## Acceptance Scenarios

#### Scenario: Retail tier fee with exact pro-rata split
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 3n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` is `35n`, `netCents` is `9_965n`, `sharesCents` is `[2_491n, 7_474n]` (`(9965n * 1n) / 4n = 2491n` rem `1n` -> `+1n`? Wait: `2491 + 7473 = 9964`, remainder `1n` goes to index 0 -> `[2_492n, 7_473n]`), and `feeCents + sum(sharesCents) === 10_000n`.

*(Corrected exact calculation check: `9965n * 1n / 4n = 2491n`, `9965n * 3n / 4n = 29895n / 4n = 7473n`; `2491n + 7473n = 9964n`; `remainder = 9965n - 9964n = 1n`; prefix `+1n` at index `0` yields `sharesCents = [2_492n, 7_473n]`, sum `= 9_965n`, `35n + 9_965n = 10_000n`.)*

#### Scenario: Remainder prefix distribution across multiple recipients
- **GIVEN** `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` is `0n`, `netCents` is `1_000n`, `sharesCents` is `[334n, 333n, 333n]` (base `333n` each, remainder `1n` added to index `0`), and `feeCents + sum(sharesCents) === 1_000n`.

#### Scenario: Multi-unit remainder prefix distribution
- **GIVEN** `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n, 1n, 1n, 1n]` (6 equal weights)
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` is `0n`, `netCents` is `1_000n`, base share is `166n`, remainder is `4n`, and `sharesCents` is `[167n, 167n, 167n, 167n, 166n, 166n]`, with `sum(sharesCents) === 1_000n`.

#### Scenario: All fee tiers apply exact basis-point rates
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each tier `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- **THEN** `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively, and `sharesCents` equals `[grossCents - feeCents]`.

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0n`, `tier = 'plus'`, and `weights = [2n, 3n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`.

#### Scenario: Large bigint values beyond Number.MAX_SAFE_INTEGER
- **GIVEN** `grossCents = 90_071_992_547_409_931n`, `tier = 'sovereign'` (`3n` bps), and `weights = [3n, 7n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** all arithmetic executes without precision loss and `feeCents + sharesCents[0] + sharesCents[1] === grossCents`.

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** the function throws a descriptive error.

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** the function throws a descriptive error.

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = [2n, 0n]` or `weights = [2n, -5n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** the function throws a descriptive error.
