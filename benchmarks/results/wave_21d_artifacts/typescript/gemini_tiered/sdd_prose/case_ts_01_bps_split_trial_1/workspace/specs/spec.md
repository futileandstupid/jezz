# Specification: Basis-Point Fee and Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview

This specification defines a Node-native TypeScript module (`src/bps_split.ts`) and its accompanying `node:test` test suite (`tests/bps_split.test.ts`) for computing exact basis-point (bps) platform fees and pro-rata net allocations using `bigint` cent arithmetic. All syntax must comply with TypeScript `erasableSyntaxOnly` rules, use explicit types without `any`, and strictly conserve every cent across fee and share outputs.

## 2. Public API & Module Contract

### Module Paths
- Implementation: `src/bps_split.ts`
- Unit tests: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types & Function Signatures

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

## 3. User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a payments engineer, I want to compute exact basis-point fees for each supported `FeeTier` using `bigint` arithmetic, so that fee deductions never suffer floating-point rounding drift.

### US-2: Exact Pro-Rata Net Distribution with Remainder Conservation
As a ledger architect, I want net cents after fees to be distributed across weighted recipients with any integer division remainder allocated `+1n` to the leading prefix of shares, so that `feeCents + sum(sharesCents) === grossCents` always holds.

### US-3: Strict Input Validation and Erasable TypeScript Compliance
As a platform maintainer, I want invalid monetary amounts, empty or non-positive weights, and invalid tiers to fail fast with descriptive errors while keeping the codebase `erasableSyntaxOnly`-compatible and strictly typed, so that runtime execution under Node-native TypeScript is safe and predictable.

## 4. EARS Requirements

- **REQ-001 (Fee Tier Lookup):** THE SYSTEM SHALL map `FeeTier` values via a lookup table as `'retail' => 35n`, `'plus' => 20n`, `'prime' => 10n`, `'sovereign' => 3n`, and `'internal' => 0n` basis points.
- **REQ-002 (Negative Gross Rejection):** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` and SHALL NOT return a partial allocation.
- **REQ-003 (Empty Weights Rejection):** WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError`.
- **REQ-004 (Non-Positive Weight Rejection):** WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError`.
- **REQ-005 (Unknown Tier Rejection):** WHEN `tier` is not one of `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'` at runtime, THE SYSTEM SHALL throw a descriptive `RangeError`.
- **REQ-006 (Exact Fee & Net Computation):** WHEN valid inputs are provided, THE SYSTEM SHALL compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exclusively `bigint` integer arithmetic.
- **REQ-007 (Pro-Rata Base Shares):** WHEN computing recipient shares, THE SYSTEM SHALL calculate `totalWeight = sum(weights)` and each base share as `baseShare_i = (netCents * weights[i]) / totalWeight` using `bigint` integer division.
- **REQ-008 (Remainder Prefix Distribution):** WHEN `remainder = netCents - sum(baseShares)` is greater than `0n`, THE SYSTEM SHALL add `1n` to each share at index `i` where `BigInt(i) < remainder`, leaving subsequent shares at their base value.
- **REQ-009 (Strict Cent Conservation):** THE SYSTEM SHALL guarantee `feeCents + sum(sharesCents) === grossCents`, `sum(sharesCents) === netCents`, and `sharesCents.length === weights.length` for all valid inputs, including amounts exceeding `Number.MAX_SAFE_INTEGER`.
- **REQ-010 (Type Safety & Erasable Syntax):** THE SYSTEM SHALL use Node-native TypeScript compatible with `erasableSyntaxOnly` (no `enum`, no parameter properties, no `any`), explicitly type all parameters and return values, and return a `SplitAllocation` conforming to the `readonly` interface contract.
- **REQ-011 (Automated Verification):** THE SYSTEM SHALL include a `node:test` test suite in `tests/bps_split.test.ts` covering all five fee tiers, remainder prefix distribution, zero-gross handling, large `bigint` precision, and all validation failure paths.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and pro-rata split with remainder prefix
- GIVEN `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
- WHEN `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` is called
- THEN `feeCents` equals `35n`
- AND `netCents` equals `9_965n`
- AND base shares are `[3_321n, 3_321n, 3_321n]` with remainder `2n`
- AND `sharesCents` equals `[3_322n, 3_322n, 3_321n]`
- AND `feeCents + sharesCents[0] + sharesCents[1] + sharesCents[2] === 10_000n`

#### Scenario: All five fee tiers apply their exact basis-point rates
- GIVEN `grossCents = 100_000n` and `weights = [1n]`
- WHEN `allocateBpsSplit` is called for `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- THEN `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively
- AND `netCents` equals `grossCents - feeCents` and `sharesCents` equals `[netCents]` for each tier

#### Scenario: Non-uniform weights with remainder conservation
- GIVEN `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 2n, 3n]`
- WHEN `allocateBpsSplit(100n, 'internal', [1n, 2n, 3n])` is called
- THEN `feeCents` equals `0n` and `netCents` equals `100n`
- AND base shares are `[16n, 33n, 50n]` (sum `99n`, remainder `1n`)
- AND `sharesCents` equals `[17n, 33n, 50n]`
- AND `feeCents + sum(sharesCents) === 100n`

#### Scenario: Zero gross amount
- GIVEN `grossCents = 0n`, `tier = 'plus'`, and `weights = [2n, 5n]`
- WHEN `allocateBpsSplit(0n, 'plus', [2n, 5n])` is called
- THEN `feeCents` equals `0n`, `netCents` equals `0n`, and `sharesCents` equals `[0n, 0n]`

#### Scenario: Large bigint values beyond IEEE-754 safe integer precision
- GIVEN `grossCents = 10_000_000_000_000_000_000_001n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n, 2n, 4n]`
- WHEN `allocateBpsSplit` is called
- THEN exact `bigint` arithmetic is used without precision loss
- AND `feeCents === (grossCents * 3n) / 10_000n`
- AND `feeCents + sum(sharesCents) === grossCents`

#### Scenario: Negative grossCents is rejected
- GIVEN `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- WHEN `allocateBpsSplit(-1n, 'retail', [1n])` is called
- THEN a `RangeError` is thrown with a descriptive message

#### Scenario: Empty weights array is rejected
- GIVEN `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- WHEN `allocateBpsSplit(1_000n, 'prime', [])` is called
- THEN a `RangeError` is thrown with a descriptive message

#### Scenario: Zero or negative weight is rejected
- GIVEN `grossCents = 1_000n`, `tier = 'prime'`, and `weights` containing `0n` or `-5n`
- WHEN `allocateBpsSplit` is called
- THEN a `RangeError` is thrown with a descriptive message

#### Scenario: Invalid runtime fee tier is rejected
- GIVEN `grossCents = 1_000n`, an unrecognized `tier` cast to `FeeTier`, and `weights = [1n]`
- WHEN `allocateBpsSplit` is called
- THEN a `RangeError` is thrown with a descriptive message
