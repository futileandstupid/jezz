# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## Overview

This specification defines the `src/bps_split.ts` module and its `node:test` verification suite `tests/bps_split.test.ts`. The module computes exact `bigint` basis-point (bps) platform fees and pro-rata weighted split allocations in cents using Node-native erasable TypeScript (`erasableSyntaxOnly`), guaranteeing strict cent conservation without floating-point arithmetic.

---

## Target Modules & Public Signatures

- **Implementation Module:** `src/bps_split.ts`
- **Test Suite Module:** `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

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

### Fee Tier Basis Points Mapping

| `FeeTier` | Basis Points (`bigint`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

---

## User Stories

### Story 1: Exact Basis-Point Fee & Net Calculation
As a billing platform engineer, I want to deduct a tier-based basis-point fee from a gross cent amount using exact `bigint` integer division, so that fee and net amounts are deterministic and free of floating-point rounding drift.

### Story 2: Weighted Pro-Rata Split with Strict Cent Conservation
As a settlement service developer, I want to distribute the net cent amount across weighted recipients with a deterministic `+1n` prefix remainder allocation, so that `feeCents + sum(sharesCents)` always equals `grossCents`.

### Story 3: Defensive Input Validation
As an API consumer, I want `allocateBpsSplit` to reject negative gross amounts, empty weight lists, non-positive weights, and invalid fee tiers with descriptive errors, so that invalid settlement instructions fail fast before ledger posting.

### Story 4: Erasable Node-Native TypeScript & Testability
As a maintainer, I want `src/bps_split.ts` to use `erasableSyntaxOnly`-compatible TypeScript and be verified by `tests/bps_split.test.ts` using `node:test`, so that the module runs natively in Node.js type-stripping environments.

---

## EARS Requirements

### Functional & Arithmetic Requirements

- **REQ-001 (Fee Tier Lookup):** WHEN `allocateBpsSplit` is called with a valid `FeeTier` (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'`), THE SYSTEM SHALL resolve the corresponding basis-point rate (`35n`, `20n`, `10n`, `3n`, or `0n` respectively) via a lookup table.
- **REQ-002 (Exact Fee Computation):** WHEN `allocateBpsSplit` computes the fee, THE SYSTEM SHALL calculate `feeCents = (grossCents * bps) / 10_000n` using exact `bigint` integer division.
- **REQ-003 (Net Amount Computation):** WHEN `allocateBpsSplit` computes the net distributable amount, THE SYSTEM SHALL calculate `netCents = grossCents - feeCents`.
- **REQ-004 (Base Pro-Rata Share Computation):** WHEN `allocateBpsSplit` distributes `netCents` across `weights` with total weight `totalWeight = sum(weights)`, THE SYSTEM SHALL compute each base share at index `i` as `(netCents * weights[i]) / totalWeight` using exact `bigint` division.
- **REQ-005 (Remainder Prefix Distribution):** WHEN `remainder = netCents - sum(baseShares)` is greater than `0n`, THE SYSTEM SHALL add `1n` to each share at indices `0` through `Number(remainder) - 1` (the prefix of `sharesCents`) so that `sum(sharesCents) === netCents`.
- **REQ-006 (Strict Cent Conservation):** WHEN `allocateBpsSplit` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee that `feeCents + sum(sharesCents) === grossCents`.

### Validation & Error Handling Requirements

- **REQ-007 (Negative Gross Rejection):** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) and SHALL NOT return a `SplitAllocation`.
- **REQ-008 (Empty Weights Rejection):** WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) and SHALL NOT return a `SplitAllocation`.
- **REQ-009 (Non-Positive Weight Rejection):** WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) and SHALL NOT return a `SplitAllocation`.
- **REQ-010 (Invalid Tier Rejection):** WHEN `tier` is not one of `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`).

### Type Safety & Runtime Compatibility Requirements

- **REQ-011 (Erasable TypeScript Syntax):** WHEN `src/bps_split.ts` and `tests/bps_split.test.ts` are compiled or executed with `erasableSyntaxOnly`, THE SYSTEM SHALL use only erasable TypeScript constructs (no `enum`, no namespaces, no parameter properties, no `any`) with explicit parameter, return, and `readonly` interface annotations.
- **REQ-012 (Node Test Suite):** WHEN `tests/bps_split.test.ts` is executed with `node:test`, THE SYSTEM SHALL verify all five fee tiers, zero gross amount, exact splits, remainder prefix distribution, large `bigint` values, and all invalid-input error paths.

---

## Acceptance Scenarios

#### Scenario: Retail tier fee and remainder prefix distribution
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `35n`, `netCents` is `9_965n`, `sharesCents` is `[3_322n, 3_322n, 3_321n]` (remainder `2n` added as `+1n` to indices `0` and `1`), and `feeCents + sum(sharesCents) === 10_000n`.

#### Scenario: Internal tier with zero basis points and unequal weights
- **GIVEN** `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 2n, 3n]`
- **WHEN** `allocateBpsSplit(1_000n, 'internal', [1n, 2n, 3n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `1_000n`, `sharesCents` is `[167n, 334n, 499n]` (base `[166n, 333n, 499n]` with remainder `2n` applied to indices `0` and `1`), and `feeCents + sum(sharesCents) === 1_000n`.

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0n`, `tier = 'prime'` (`10n` bps), and `weights = [2n, 3n]`
- **WHEN** `allocateBpsSplit(0n, 'prime', [2n, 3n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`.

#### Scenario: Plus and sovereign tiers truncation behavior
- **GIVEN** `grossCents = 500n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n]`
- **WHEN** `allocateBpsSplit(500n, 'sovereign', [1n])` is called
- **THEN** `feeCents` is `(500n * 3n) / 10_000n = 0n`, `netCents` is `500n`, and `sharesCents` is `[500n]`.

#### Scenario: Negative grossCents rejected
- **GIVEN** `grossCents = -1n`, `tier = 'plus'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'plus', [1n])` is called
- **THEN** the function throws an error indicating `grossCents` must be non-negative.

#### Scenario: Empty weights array rejected
- **GIVEN** `grossCents = 100n`, `tier = 'plus'`, and `weights = []`
- **WHEN** `allocateBpsSplit(100n, 'plus', [])` is called
- **THEN** the function throws an error indicating `weights` must not be empty.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `grossCents = 100n`, `tier = 'retail'`, and `weights = [2n, 0n]` or `[2n, -1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws an error indicating every weight must be strictly positive (`> 0n`).

#### Scenario: Large bigint values without precision loss
- **GIVEN** `grossCents = 1_000_000_000_000_000_003n`, `tier = 'plus'` (`20n` bps), and `weights = [3n, 5n, 7n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** `feeCents`, `netCents`, and `sharesCents` are computed with exact `bigint` arithmetic and `feeCents + sum(sharesCents) === grossCents`.
