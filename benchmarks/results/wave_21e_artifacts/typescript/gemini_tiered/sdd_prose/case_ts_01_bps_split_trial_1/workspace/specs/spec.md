# Specification: Basis-Point Fee & Pro-Rata Split Allocation (`bps_split`)

## 1. Overview

This specification defines a Node-native TypeScript module (`src/bps_split.ts`) and its `node:test` verification suite (`tests/bps_split.test.ts`) for computing exact basis-point (bps) platform fees and deterministic pro-rata `bigint` cent allocations across weighted recipients. All monetary calculations use exact `bigint` integer arithmetic to guarantee strict cent conservation without floating-point rounding drift.

---

## 2. Public API & Module Contract

Target runtime: Node-native TypeScript with `erasableSyntaxOnly` compliance (no enums, namespaces, or parameter properties; explicit parameter and return type annotations; no `any`).

### Module Paths
- Implementation: `src/bps_split.ts`
- Test Suite: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types & Function Signature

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

Implemented via a `readonly` lookup table (`Record<FeeTier, bigint>`):

| `FeeTier` | Basis Points (`bigint`) | Rate |
| :--- | :--- | :--- |
| `'retail'` | `35n` | 0.35% |
| `'plus'` | `20n` | 0.20% |
| `'prime'` | `10n` | 0.10% |
| `'sovereign'` | `3n` | 0.03% |
| `'internal'` | `0n` | 0.00% |

---

## 3. User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a **settlement engineer**, I want to calculate the exact basis-point fee and net distributable cents from a gross `bigint` amount using a named `FeeTier`, so that fee schedules are consistent, auditable, and free of floating-point precision errors.

### US-2: Conservation-Preserving Pro-Rata Split
As a **ledger accountant**, I want net cents to be split across weighted recipients using exact `bigint` arithmetic with deterministic `+1n` remainder prefix distribution, so that `feeCents + sum(sharesCents) === grossCents` always holds to the exact cent.

### US-3: Fail-Fast Input Validation
As a **platform integrator**, I want invalid inputs such as negative gross amounts, empty weight arrays, non-positive weights, or unrecognized fee tiers to be rejected immediately with descriptive errors, so that corrupted ledger entries cannot be created.

### US-4: Large-Value & Erasable TypeScript Safety
As a **Node.js backend developer**, I want the module to use erasable TypeScript syntax and pure `bigint` math, so that it runs directly in Node-native TypeScript environments and accurately handles amounts exceeding `Number.MAX_SAFE_INTEGER`.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Lookup
- **WHEN** `allocateBpsSplit` is invoked with a valid `FeeTier` (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'`), **THE SYSTEM SHALL** resolve the tier's basis points (`35n`, `20n`, `10n`, `3n`, or `0n`) from a lookup table without using floating-point arithmetic.
- **WHEN** `allocateBpsSplit` is invoked at runtime with an unrecognized `tier` value not present in the fee schedule, **THE SYSTEM SHALL** throw a descriptive `RangeError`.

### REQ-2: Input Validation
- **WHEN** `grossCents < 0n`, **THE SYSTEM SHALL** throw a descriptive `RangeError` rejecting negative gross amounts.
- **WHEN** `weights.length === 0`, **THE SYSTEM SHALL** throw a descriptive `RangeError` rejecting an empty weights list.
- **WHEN** any element `w` in `weights` satisfies `w <= 0n`, **THE SYSTEM SHALL** throw a descriptive `RangeError` identifying that all weights must be strictly positive.

### REQ-3: Exact Fee & Net Computation
- **WHEN** inputs are valid, **THE SYSTEM SHALL** compute `feeCents = (grossCents * bps) / 10_000n` using exact `bigint` division.
- **WHEN** inputs are valid, **THE SYSTEM SHALL** compute `netCents = grossCents - feeCents`.

### REQ-4: Pro-Rata Split & Remainder Prefix Distribution
- **WHEN** inputs are valid, **THE SYSTEM SHALL** compute `totalWeight = sum(weights)` in `bigint`.
- **WHEN** inputs are valid, **THE SYSTEM SHALL** compute each recipient's base share as `baseShare_i = (netCents * weights[i]) / totalWeight`.
- **WHEN** `remainder = netCents - sum(baseShares)` is greater than `0n`, **THE SYSTEM SHALL** add `+1n` to the first `remainder` entries of `sharesCents` (indices `0` through `remainder - 1`, preserving input order).
- **WHEN** `allocateBpsSplit` returns a `SplitAllocation`, **THE SYSTEM SHALL** guarantee:
  - `sharesCents.length === weights.length`
  - `sum(sharesCents) === netCents`
  - `feeCents + sum(sharesCents) === grossCents`

### REQ-5: Zero & High-Precision Boundary Handling
- **WHEN** `grossCents === 0n` with valid `tier` and `weights`, **THE SYSTEM SHALL** return `feeCents = 0n`, `netCents = 0n`, and `sharesCents` filled with `0n` of length `weights.length`.
- **WHEN** `grossCents` or `weights` exceed `Number.MAX_SAFE_INTEGER`, **THE SYSTEM SHALL** perform all intermediate and final calculations strictly in `bigint` without converting monetary values or weights to `number`.

### REQ-6: Type Safety & Test Verification
- **WHEN** authoring `src/bps_split.ts` and `tests/bps_split.test.ts`, **THE SYSTEM SHALL** conform to Node-native erasable TypeScript (`erasableSyntaxOnly`), annotate all parameters and return types explicitly without `any`, and verify all normal, boundary, and error flows with `node:test`.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with uneven remainder prefix distribution
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `35n` (`(10_000n * 35n) / 10_000n`)
- **AND** `netCents` is `9_965n` (`10_000n - 35n`)
- **AND** base shares are `[3_321n, 3_321n, 3_321n]` with remainder `2n`
- **AND** `sharesCents` is `[3_322n, 3_322n, 3_321n]`
- **AND** `feeCents + 3_322n + 3_322n + 3_321n === 10_000n`

#### Scenario: All fee tiers compute exact basis-point fees
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each tier `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- **THEN** the resulting `feeCents` are `350n`, `200n`, `100n`, `30n`, and `0n` respectively
- **AND** `netCents` equals `grossCents - feeCents` and `sharesCents` is `[netCents]` for every tier

#### Scenario: Internal tier with zero fee and weighted unequal split
- **GIVEN** `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 2n, 3n]`
- **WHEN** `allocateBpsSplit(1_000n, 'internal', [1n, 2n, 3n])` is called
- **THEN** `feeCents` is `0n` and `netCents` is `1_000n`
- **AND** base shares are `[166n, 333n, 500n]` (sum `999n`, remainder `1n`)
- **AND** `sharesCents` is `[167n, 333n, 500n]`
- **AND** `feeCents + sum(sharesCents) === 1_000n`

#### Scenario: Zero gross cents produces zero fee and zero shares
- **GIVEN** `grossCents = 0n`, `tier = 'plus'`, and `weights = [5n, 10n]`
- **WHEN** `allocateBpsSplit(0n, 'plus', [5n, 10n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`

#### Scenario: Large bigint values beyond Number.MAX_SAFE_INTEGER
- **GIVEN** `grossCents = 100_000_000_000_000_000_007n`, `tier = 'sovereign'` (`3n` bps), and `weights = [3n, 7n, 11n]`
- **WHEN** `allocateBpsSplit(grossCents, 'sovereign', [3n, 7n, 11n])` is called
- **THEN** `feeCents` equals `(grossCents * 3n) / 10_000n`
- **AND** `netCents` equals `grossCents - feeCents`
- **AND** `feeCents + sharesCents[0] + sharesCents[1] + sharesCents[2] === grossCents`

#### Scenario: Reject negative grossCents
- **GIVEN** `grossCents = -1n`, `tier = 'prime'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'prime', [1n])` is called
- **THEN** a `RangeError` is thrown describing that `grossCents` must be non-negative

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'retail', [])` is called
- **THEN** a `RangeError` is thrown describing that `weights` must not be empty

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'plus'`, and `weights = [2n, 0n]` or `[2n, -3n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** a `RangeError` is thrown describing that every weight must be greater than `0n`

#### Scenario: Reject invalid runtime fee tier
- **GIVEN** `grossCents = 1_000n`, an unrecognized runtime `tier` cast to `FeeTier`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** a `RangeError` is thrown describing the unsupported fee tier
