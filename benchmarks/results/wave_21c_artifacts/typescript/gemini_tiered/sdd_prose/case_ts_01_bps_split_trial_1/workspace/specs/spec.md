# Specification: Basis-Point Fee and Pro-Rata Split Allocation (`src/bps_split.ts`)

## 1. Overview

This specification defines the Node-native TypeScript (`erasableSyntaxOnly`) module `src/bps_split.ts` and its `node:test` verification suite `tests/bps_split.test.ts`. The module computes basis-point (bps) tier fees and pro-rata weight-based splits over monetary cent amounts using exact `bigint` integer arithmetic, strictly conserving total cents with a deterministic `+1n` remainder-prefix distribution.

## 2. Public Module, Type, and Function Signatures

- **Implementation Module**: `src/bps_split.ts`
- **Test Suite**: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)
- **TypeScript Constraints**: Node-native erasable syntax (`erasableSyntaxOnly`), explicit parameter and return type annotations, `readonly` interfaces/arrays, and no `any`.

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

### Fee Tier Basis Points Lookup Table

| `FeeTier` | Basis Points (`bigint`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

## 3. Persona User Stories

- **US-1 (Settlement Engineer)**: As a settlement engineer, I want to deduct a tier-specific basis-point fee from a gross `bigint` cent amount using exact integer arithmetic, so that fee calculations never lose precision to floating-point rounding even for amounts exceeding `Number.MAX_SAFE_INTEGER`.
- **US-2 (Treasury Analyst)**: As a treasury analyst, I want the net cents after fee deduction to be split pro-rata across weighted recipients with any indivisible remainder distributed deterministically as `+1n` to the prefix entries, so that `feeCents + sum(sharesCents) === grossCents` is strictly conserved on every transaction.
- **US-3 (Platform Developer)**: As a platform developer, I want invalid inputs (negative gross cents, empty weight lists, non-positive weights, or unknown fee tiers) to fail fast with descriptive errors, so that malformed settlement instructions are never silently processed.
- **US-4 (QA Maintainer)**: As a QA maintainer, I want a `node:test` unit test suite in `tests/bps_split.test.ts` covering all fee tiers, remainder distribution, zero-cent and large-`bigint` boundaries, and validation errors, so that regressions are caught automatically.

## 4. EARS Requirements

- **REQ-01 (Fee Tier Lookup)**: WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with a valid `FeeTier`, THE SYSTEM SHALL resolve the basis-point rate from a lookup table mapping `'retail' -> 35n`, `'plus' -> 20n`, `'prime' -> 10n`, `'sovereign' -> 3n`, and `'internal' -> 0n`.
- **REQ-02 (Gross Amount Validation)**: IF `grossCents < 0n`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing allocation.
- **REQ-03 (Empty Weights Validation)**: IF `weights.length === 0`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing allocation.
- **REQ-04 (Positive Weights Validation)**: IF any element `w` in `weights` satisfies `w <= 0n`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing allocation.
- **REQ-05 (Tier Validation)**: IF `tier` is not a recognized key in the fee-tier lookup table at runtime, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing allocation.
- **REQ-06 (Exact Fee Calculation)**: WHEN inputs are valid, THE SYSTEM SHALL compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic only (no `number` floating-point math).
- **REQ-07 (Pro-Rata Base Shares)**: WHEN inputs are valid, THE SYSTEM SHALL compute `totalWeight = sum(weights)` as a `bigint` and compute each base share `baseShare[i] = (netCents * weights[i]) / totalWeight`.
- **REQ-08 (Deterministic Remainder Prefix)**: WHEN `remainder = netCents - sum(baseShares)` is greater than `0n`, THE SYSTEM SHALL add `1n` to each index `i` where `BigInt(i) < remainder` and `0n` to all subsequent indices, preserving the exact order and length of `weights`.
- **REQ-09 (Strict Cent Conservation)**: WHEN `allocateBpsSplit` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee `sum(sharesCents) === netCents`, `feeCents + sum(sharesCents) === grossCents`, `sharesCents.length === weights.length`, and every share is `>= 0n`.
- **REQ-10 (Input Immutability & Erasable Types)**: THE SYSTEM SHALL not mutate the caller's `weights` array and SHALL author `src/bps_split.ts` and `tests/bps_split.test.ts` using erasable Node-native TypeScript syntax (`erasableSyntaxOnly`) without `any`.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and exact even split
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` is `35n`, `netCents` is `9_965n`, `sharesCents` is `[4_983n, 4_982n]`, and `feeCents + 4_983n + 4_982n === 10_000n`

#### Scenario: All five fee tiers resolve exact basis points
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each tier `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- **THEN** `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively, and `netCents` equals `grossCents - feeCents` in every case

#### Scenario: Remainder prefix distribution across multiple weights
- **GIVEN** `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(100n, 'internal', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `100n`, base shares are `[33n, 33n, 33n]` with remainder `1n`, and `sharesCents` is `[34n, 33n, 33n]`

#### Scenario: Multi-cent remainder prefix distribution with unequal weights
- **GIVEN** `grossCents = 10n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 2n, 3n]` (`totalWeight = 6n`)
- **WHEN** `allocateBpsSplit(10n, 'internal', [1n, 2n, 3n])` is called
- **THEN** base shares are `[1n, 3n, 5n]` (sum `9n`, remainder `1n`), `sharesCents` is `[2n, 3n, 5n]`, and `sum(sharesCents) === 10n`

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0n`, `tier = 'retail'`, and `weights = [2n, 3n]`
- **WHEN** `allocateBpsSplit(0n, 'retail', [2n, 3n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`

#### Scenario: Exact bigint precision above Number.MAX_SAFE_INTEGER
- **GIVEN** `grossCents = 10_000_000_000_000_000_001n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n, 2n, 4n]`
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `feeCents` equals `(grossCents * 3n) / 10_000n`, `netCents` equals `grossCents - feeCents`, and `feeCents + sum(sharesCents) === grossCents` with zero precision loss

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1n`, `tier = 'plus'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'plus', [1n])` is called
- **THEN** the function throws a descriptive `RangeError`

#### Scenario: Reject empty weights
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'prime', [])` is called
- **THEN** the function throws a descriptive `RangeError`

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = [2n, 0n]` or `weights = [2n, -3n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a descriptive `RangeError`

#### Scenario: Reject unknown fee tier at runtime
- **GIVEN** `grossCents = 1_000n`, an invalid runtime `tier` value (e.g., `'vip' as FeeTier`), and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a descriptive `RangeError`
