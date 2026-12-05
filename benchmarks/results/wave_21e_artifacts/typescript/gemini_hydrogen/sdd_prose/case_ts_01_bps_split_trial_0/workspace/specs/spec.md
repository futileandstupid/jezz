# Specification: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview

This specification defines the `src/bps_split.ts` module and its corresponding `node:test` verification suite `tests/bps_split.test.ts`. The module targets Node-native TypeScript (`erasableSyntaxOnly`) and performs exact `bigint` basis-point (bps) fee deduction and pro-rata weight-based cent allocation without floating-point arithmetic, guaranteeing strict conservation of total cents (`feeCents + sum(sharesCents) === grossCents`).

---

## 2. Public Module & Signatures

Target module: `src/bps_split.ts`
Test suite: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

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

### Fee Tier Basis-Point Schedule (Lookup Table)

| `FeeTier` | Basis Points (`bigint`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

---

## 3. User Stories

### US-1: Fee Deduction by Tier
As a **settlement engine**, I want to deduct a tier-specific basis-point fee from a gross cent amount using exact `bigint` arithmetic, so that fee calculations never suffer from floating-point rounding drift.

### US-2: Exact Pro-Rata Split Conservation
As a **treasury accountant**, I want the net cents after fees to be distributed across positive integer weights with any truncation remainder allocated `+1n` to a prefix of the shares, so that `feeCents + sum(sharesCents)` always equals `grossCents`.

### US-3: Input Validation & Fault Containment
As a **platform integrator**, I want invalid inputs such as negative gross amounts, empty weight arrays, or non-positive weights to be rejected immediately with descriptive errors, so that corrupted allocations cannot propagate downstream.

---

## 4. EARS Requirements

- **REQ-1 (Fee Computation):** WHEN `allocateBpsSplit(grossCents, tier, weights)` is invoked with valid inputs, THE SYSTEM SHALL resolve `bps` from the `FeeTier` lookup table (`retail`: `35n`, `plus`: `20n`, `prime`: `10n`, `sovereign`: `3n`, `internal`: `0n`) and compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents`.
- **REQ-2 (Base Share & Remainder Prefix Allocation):** WHEN distributing `netCents` across `weights`, THE SYSTEM SHALL compute `totalWeight = sum(weights)`, compute each base share as `(netCents * w) / totalWeight`, compute `remainder = netCents - sum(baseShares)`, and add `1n` to the first `remainder` entries of `sharesCents` (prefix distribution) so that `sum(sharesCents) === netCents` and `feeCents + sum(sharesCents) === grossCents`.
- **REQ-3 (Negative Gross Rejection):** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without returning a partial allocation.
- **REQ-4 (Empty Weights Rejection):** WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without dividing by zero.
- **REQ-5 (Non-Positive Weight Rejection):** WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`).
- **REQ-6 (Unknown Tier Rejection):** WHEN `tier` is not one of `'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'` at runtime, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`).
- **REQ-7 (Node-Native Erasable TypeScript):** THE SYSTEM SHALL use only erasable TypeScript syntax (`erasableSyntaxOnly` compatible, no `enum`, no parameter properties, explicit parameter/return types, `readonly` properties/arrays, no `any`).

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and equal-weight remainder prefix split
GIVEN `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
WHEN `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` is called
THEN `feeCents` equals `35n`, `netCents` equals `9_965n`, and `sharesCents` equals `[3_322n, 3_322n, 3_321n]`
AND `feeCents + 3_322n + 3_322n + 3_321n === 10_000n`.

#### Scenario: All fee tiers apply exact integer truncation
GIVEN `grossCents = 10_000n` and `weights = [1n]`
WHEN `allocateBpsSplit` is called for `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), and `'internal'` (`0n`)
THEN `feeCents` equals `20n`, `10n`, `3n`, and `0n` respectively
AND `netCents` equals `9_980n`, `9_990n`, `9_997n`, and `10_000n` respectively
AND `sharesCents` equals `[netCents]` in each case.

#### Scenario: Sub-unit fee truncates toward zero under integer division
GIVEN `grossCents = 100n`, `tier = 'retail'` (`35n` bps), and `weights = [2n, 3n]`
WHEN `allocateBpsSplit(100n, 'retail', [2n, 3n])` is called
THEN `feeCents` equals `(100n * 35n) / 10_000n = 0n`, `netCents` equals `100n`, and `sharesCents` equals `[40n, 60n]`.

#### Scenario: Zero gross cents produces zero fee and zero shares
GIVEN `grossCents = 0n`, `tier = 'prime'`, and `weights = [3n, 7n]`
WHEN `allocateBpsSplit(0n, 'prime', [3n, 7n])` is called
THEN `feeCents` equals `0n`, `netCents` equals `0n`, and `sharesCents` equals `[0n, 0n]`.

#### Scenario: Uneven weights with multi-cent remainder distribute +1n to prefix
GIVEN `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 2n, 4n]` (sum `7n`)
WHEN `allocateBpsSplit(1_000n, 'internal', [1n, 2n, 4n])` is called
THEN base shares are `[142n, 285n, 571n]` (sum `998n`, remainder `2n`)
AND `+1n` is added to the first `2` shares, yielding `sharesCents = [143n, 286n, 571n]`
AND `sum(sharesCents) === 1_000n`.

#### Scenario: Reject negative grossCents
GIVEN `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
WHEN `allocateBpsSplit(-1n, 'retail', [1n])` is called
THEN the function throws a descriptive `RangeError` (or `Error`).

#### Scenario: Reject empty weights array
GIVEN `grossCents = 1_000n`, `tier = 'retail'`, and `weights = []`
WHEN `allocateBpsSplit(1_000n, 'retail', [])` is called
THEN the function throws a descriptive `RangeError` (or `Error`).

#### Scenario: Reject zero or negative weight
GIVEN `grossCents = 1_000n`, `tier = 'retail'`, and `weights = [2n, 0n]` or `[2n, -1n]`
WHEN `allocateBpsSplit` is called
THEN the function throws a descriptive `RangeError` (or `Error`).
