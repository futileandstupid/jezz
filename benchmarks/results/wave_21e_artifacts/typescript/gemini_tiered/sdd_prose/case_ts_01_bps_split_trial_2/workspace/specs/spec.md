# Specification: Basis-Points Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Overview

This specification defines a Node-native TypeScript module (`src/bps_split.ts`) and its `node:test` verification suite (`tests/bps_split.test.ts`) for computing exact, integer-based (`bigint`) basis-points fee deductions and pro-rata weight splits with strict cent conservation.

All implementation code MUST adhere to Node-native TypeScript (`erasableSyntaxOnly`), explicit type annotations without `any`, `readonly` data contracts, exact `bigint` arithmetic (no floating-point operations), and lookup-table-driven tier resolution.

---

## 2. Public API & Module Contract

### 2.1 File Layout

- **Implementation Module**: `src/bps_split.ts`
- **Test Suite**: `tests/bps_split.test.ts` (authored with `node:test` and `node:assert/strict`)

### 2.2 Exported Types & Signatures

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

### 2.3 Fee Tier Basis-Points Lookup Table

| `FeeTier` | Basis Points (`bigint`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

---

## 3. User Stories

### US-1: Fee-Tier Basis-Points Deduction
As a payments ledger engineer, I want to deduct a tier-specific basis-points fee from a gross cent amount using exact `bigint` arithmetic, so that fee calculations never suffer from IEEE-754 floating-point drift.

### US-2: Exact Pro-Rata Split with Remainder Conservation
As a treasury settlement operator, I want the net amount after fees to be split across positive integer weights with any indivisible remainder distributed `+1n` per entry from the start of the list, so that `feeCents + sum(sharesCents) === grossCents` is strictly conserved on every settlement.

### US-3: Fail-Fast Input Validation
As an API integrator, I want invalid inputs such as negative gross amounts, empty weight lists, non-positive weights, or unrecognized fee tiers to be rejected immediately with descriptive errors, so that corrupted allocations never enter downstream accounting systems.

### US-4: Node-Native Erasable TypeScript & Automated Verification
As a platform maintainer, I want `src/bps_split.ts` to use erasable TypeScript syntax with explicit `readonly` types and comprehensive `node:test` coverage in `tests/bps_split.test.ts`, so that the module executes directly under Node's native TypeScript stripping without build-time syntax transforms.

---

## 4. EARS Requirements

### 4.1 Fee Calculation
- **REQ-01**: WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with valid arguments, THE SYSTEM SHALL resolve the tier's basis points (`bps`) from a static lookup table mapping `'retail' -> 35n`, `'plus' -> 20n`, `'prime' -> 10n`, `'sovereign' -> 3n`, and `'internal' -> 0n`.
- **REQ-02**: WHEN computing the fee for a valid `grossCents` and `tier`, THE SYSTEM SHALL calculate `feeCents = (grossCents * bps) / 10_000n` using exact `bigint` integer division.
- **REQ-03**: WHEN computing the net distributable amount, THE SYSTEM SHALL calculate `netCents = grossCents - feeCents`.

### 4.2 Pro-Rata Share Allocation & Conservation
- **REQ-04**: WHEN computing base shares across `weights`, THE SYSTEM SHALL compute `totalWeight = sum(weights)` and, for each weight `w` in `weights`, compute the base share `(netCents * w) / totalWeight` using exact `bigint` integer division.
- **REQ-05**: WHEN `sum(baseShares)` is less than `netCents`, THE SYSTEM SHALL compute `remainder = netCents - sum(baseShares)` and add `+1n` to the first `remainder` entries (indices `0` through `Number(remainder) - 1`) in `sharesCents`.
- **REQ-06**: WHEN returning a `SplitAllocation`, THE SYSTEM SHALL guarantee that `sharesCents.length === weights.length`, `sum(sharesCents) === netCents`, and `feeCents + sum(sharesCents) === grossCents`.
- **REQ-07**: WHEN `grossCents === 0n` and `weights` contains one or more positive `bigint` weights, THE SYSTEM SHALL return `feeCents: 0n`, `netCents: 0n`, and `sharesCents` filled with `0n` matching `weights.length`.

### 4.3 Input Validation & Fault Handling
- **REQ-08**: WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without returning a partial result.
- **REQ-09**: WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) indicating that weights must be non-empty.
- **REQ-10**: WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) indicating that all weights must be strictly positive.
- **REQ-11**: WHEN `tier` is not a recognized key in the `FeeTier` basis-points lookup table at runtime, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`).

### 4.4 Code Quality & Type Safety
- **REQ-12**: THE SYSTEM SHALL compile and run under Node-native TypeScript (`erasableSyntaxOnly`), avoiding non-erasable constructs (such as `enum` or parameter properties) and avoiding the `any` type.
- **REQ-13**: THE SYSTEM SHALL treat the input `weights` array as `readonly` and never mutate the caller's array.
- **REQ-14**: THE SYSTEM SHALL provide a `node:test` test suite at `tests/bps_split.test.ts` verifying all five `FeeTier` rates, remainder prefix distribution, zero-amount handling, large `bigint` precision, immutability, conservation invariants, and all validation error paths.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and exact even split
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 1n])` is invoked
- **THEN** `feeCents` is `35n`, `netCents` is `9_965n`, `sharesCents` is `[4_983n, 4_982n]`, and `feeCents + 4_983n + 4_982n === 10_000n`

#### Scenario: Remainder prefix distribution across multiple weights
- **GIVEN** `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(100n, 'internal', [1n, 1n, 1n])` is invoked
- **THEN** `feeCents` is `0n`, `netCents` is `100n`, base shares are `[33n, 33n, 33n]` with remainder `1n`, `sharesCents` is `[34n, 33n, 33n]`, and `feeCents + sum(sharesCents) === 100n`

#### Scenario: Multi-cent remainder prefix distribution
- **GIVEN** `grossCents = 101n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(101n, 'internal', [1n, 1n, 1n])` is invoked
- **THEN** `feeCents` is `0n`, `netCents` is `101n`, base shares are `[33n, 33n, 33n]` with remainder `2n`, `sharesCents` is `[34n, 34n, 33n]`, and `feeCents + sum(sharesCents) === 101n`

#### Scenario: All five fee tiers apply exact basis points
- **GIVEN** `grossCents = 1_000_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is invoked for each tier in `['retail', 'plus', 'prime', 'sovereign', 'internal']`
- **THEN** `feeCents` equals `3_500n` (`retail`), `2_000n` (`plus`), `1_000n` (`prime`), `300n` (`sovereign`), and `0n` (`internal`), with `netCents = grossCents - feeCents` and `sharesCents = [netCents]`

#### Scenario: Non-uniform weights preserve exact conservation
- **GIVEN** `grossCents = 123_456n`, `tier = 'prime'` (`10n` bps), and `weights = [5n, 3n, 2n]`
- **WHEN** `allocateBpsSplit(123_456n, 'prime', [5n, 3n, 2n])` is invoked
- **THEN** `feeCents` is `(123_456n * 10n) / 10_000n = 123n`, `netCents` is `123_333n`, base shares are `[61_666n, 36_999n, 24_666n]` (sum `123_331n`, remainder `2n`), `sharesCents` is `[61_667n, 37_000n, 24_666n]`, and `feeCents + sum(sharesCents) === 123_456n`

#### Scenario: Zero gross cents produces all-zero allocation
- **GIVEN** `grossCents = 0n`, `tier = 'plus'`, and `weights = [2n, 5n]`
- **WHEN** `allocateBpsSplit(0n, 'plus', [2n, 5n])` is invoked
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`

#### Scenario: Large bigint values beyond Number.MAX_SAFE_INTEGER remain exact
- **GIVEN** `grossCents = 90_071_992_547_409_930_001n`, `tier = 'sovereign'` (`3n` bps), and `weights = [7n, 11n, 13n]`
- **WHEN** `allocateBpsSplit` is invoked
- **THEN** no precision loss occurs and `feeCents + sum(sharesCents) === grossCents` holds exactly

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'retail', [1n])` is invoked
- **THEN** the function throws an error with a descriptive message

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'retail', [])` is invoked
- **THEN** the function throws an error with a descriptive message

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'plus'`, and `weights = [2n, 0n, 3n]` or `weights = [2n, -1n]`
- **WHEN** `allocateBpsSplit` is invoked
- **THEN** the function throws an error with a descriptive message

#### Scenario: Reject unknown fee tier at runtime
- **GIVEN** `grossCents = 1_000n`, an invalid runtime `tier` such as `'enterprise' as FeeTier`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is invoked
- **THEN** the function throws an error with a descriptive message
