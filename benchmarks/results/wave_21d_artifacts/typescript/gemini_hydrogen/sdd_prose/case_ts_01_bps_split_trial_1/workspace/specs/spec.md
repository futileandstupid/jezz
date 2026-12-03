# Specification: BPS Fee & Pro-Rata Split Allocation (`src/bps_split.ts`)

## Overview

This specification defines the `src/bps_split.ts` module and its `node:test` suite `tests/bps_split.test.ts`, targeting Node-native TypeScript with `erasableSyntaxOnly` enabled. The module computes exact `bigint` basis-point (bps) fees and pro-rata weight splits in cents, guaranteeing strict cent conservation without floating-point arithmetic.

---

## Public API & Signatures

- **Source Module:** `src/bps_split.ts`
- **Test Suite:** `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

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

### Story 1: Tiered Basis-Point Fee Deduction
As a billing platform engineer, I want to deduct a tier-specific basis-point fee from a gross cent amount using exact `bigint` arithmetic, so that fee calculations never suffer from floating-point rounding drift.

### Story 2: Exact Pro-Rata Split with Cent Conservation
As a settlement engineer, I want to distribute the post-fee net cents across positive `bigint` weights with deterministic `+1n` prefix remainder allocation, so that `feeCents + sum(sharesCents) === grossCents` always holds.

### Story 3: Strict Input Validation
As an API consumer, I want invalid inputs (negative gross cents, empty weight lists, or non-positive weights) to fail immediately with descriptive errors, so that corrupted allocations cannot silently propagate downstream.

---

## Functional Requirements (EARS)

- **REQ-1 (Fee Tier Lookup):** WHEN `allocateBpsSplit` is called with a valid `FeeTier` (`'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`), THE SYSTEM SHALL resolve the corresponding basis-point rate (`35n`, `20n`, `10n`, `3n`, or `0n`) via a `Record<FeeTier, bigint>` lookup table.
- **REQ-2 (Gross Cents Validation):** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` rejecting negative gross amounts.
- **REQ-3 (Weights Non-Empty Validation):** WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError` rejecting an empty weights array.
- **REQ-4 (Positive Weight Validation):** WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` identifying the non-positive weight.
- **REQ-5 (Exact Fee & Net Computation):** WHEN inputs are valid, THE SYSTEM SHALL compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using `bigint` integer division.
- **REQ-6 (Base Pro-Rata Shares & Remainder Prefix):** WHEN distributing `netCents` across `weights` with `totalWeight = sum(weights)`, THE SYSTEM SHALL compute each base share as `(netCents * w) / totalWeight`, compute `remainder = netCents - sum(baseShares)`, and add `1n` to the first `remainder` entries (`index < remainder`) so that `sum(sharesCents) === netCents` and `feeCents + sum(sharesCents) === grossCents`.
- **REQ-7 (Type Safety & Erasable Syntax):** WHEN authoring `src/bps_split.ts` and `tests/bps_split.test.ts`, THE SYSTEM SHALL use only erasable Node-native TypeScript syntax (`erasableSyntaxOnly`), explicit parameter and return types, `readonly` interfaces/arrays, and zero `any` types.

---

## Acceptance Scenarios

#### Scenario: Retail tier fee and even split with zero remainder
GIVEN `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
THEN `feeCents` is `35n`, `netCents` is `9_965n`, wait—`9_965n / 3n = 3_321n` with remainder `2n`, wait—let us use `weights = [1n, 4n]` where `9_965n * 1n / 5n = 1_993n` and `9_965n * 4n / 5n = 7_972n`
AND `sharesCents` is `[1_993n, 7_972n]` with `feeCents + 1_993n + 7_972n === 10_000n`.

#### Scenario: Remainder prefix distribution (+1n to first r shares)
GIVEN `grossCents = 10_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
THEN `feeCents` is `0n`, `netCents` is `10_000n`, base share is `3_333n` each, remainder is `1n`
AND `sharesCents` is `[3_334n, 3_333n, 3_333n]` so `sum(sharesCents) === 10_000n`.

#### Scenario: All fee tiers apply exact bps rates
GIVEN `grossCents = 100_000n` and `weights = [1n]`
WHEN `allocateBpsSplit` is called for `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
THEN `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively
AND `sharesCents` equals `[netCents]` in every case.

#### Scenario: Zero gross cents
GIVEN `grossCents = 0n`, `tier = 'prime'`, and `weights = [2n, 3n]`
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
THEN `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`.

#### Scenario: Large bigint values preserve exactness
GIVEN `grossCents = 10_000_000_000_000_003n`, `tier = 'sovereign'` (`3n` bps), and `weights = [3n, 5n, 7n]`
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
THEN `feeCents` is `(grossCents * 3n) / 10_000n`, `netCents` is `grossCents - feeCents`, and `feeCents + sum(sharesCents) === grossCents` holds exactly.

#### Scenario: Reject negative grossCents
GIVEN `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
THEN it throws a `RangeError`.

#### Scenario: Reject empty weights
GIVEN `grossCents = 1_000n`, `tier = 'plus'`, and `weights = []`
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
THEN it throws a `RangeError`.

#### Scenario: Reject zero or negative weight
GIVEN `grossCents = 1_000n`, `tier = 'plus'`, and `weights = [2n, 0n]` or `[2n, -3n]`
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
THEN it throws a `RangeError`.
