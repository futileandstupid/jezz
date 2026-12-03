# Specification: Basis-Point Fee and Pro-Rata Split Allocator (`bps_split`)

## 1. Overview

This specification defines the `src/bps_split.ts` TypeScript module and its `node:test` test suite in `tests/bps_split.test.ts`. The module computes exact basis-point (`bps`) fees by tier and distributes the remaining net cents across weighted recipients using exact `bigint` integer arithmetic, preserving strict cent conservation without floating-point operations. All TypeScript constructs MUST adhere to Node-native erasable syntax (`erasableSyntaxOnly`), explicit type annotations without `any`, and `readonly` data structures.

---

## 2. Public Module & API Signatures

### Target Files
- Implementation: `src/bps_split.ts`
- Test Suite: `tests/bps_split.test.ts` (using `node:test`)

### Exact Exported Types & Function Signatures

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

| `FeeTier`     | Basis Points (`bigint`) |
|---------------|-------------------------|
| `'retail'`    | `35n`                   |
| `'plus'`      | `20n`                   |
| `'prime'`     | `10n`                   |
| `'sovereign'` | `3n`                    |
| `'internal'`  | `0n`                    |

---

## 3. User Stories

### US-1: Tiered Basis-Point Fee Deduction
**As a** settlement engineer,
**I want** to deduct an exact basis-point fee from a gross amount in cents based on a named `FeeTier`,
**so that** fee revenue is calculated deterministically using exact `bigint` arithmetic without floating-point rounding drift.

### US-2: Exact Weighted Pro-Rata Net Distribution
**As a** treasury operations developer,
**I want** the post-fee net amount to be allocated proportionally across positive integer weights with any indivisible remainder cents distributed as a `+1n` prefix,
**so that** `feeCents + sum(sharesCents) === grossCents` holds strictly for every valid input.

### US-3: Fail-Fast Input Validation
**As a** payment API integrator,
**I want** invalid inputs such as negative gross amounts, empty weight lists, non-positive weights, or unrecognized fee tiers to be rejected immediately with descriptive errors,
**so that** corrupted or nonsensical financial allocations are never silently produced.

### US-4: Node-Native Erasable TypeScript & Automated Verification
**As a** platform maintainer,
**I want** `src/bps_split.ts` to use erasable Node-native TypeScript (`erasableSyntaxOnly`) without `any` and to be verified by a `node:test` suite in `tests/bps_split.test.ts`,
**so that** the module runs directly on Node's native TypeScript execution with full type safety and regression coverage.

---

## 4. EARS Requirements

### Functional Requirements

- **REQ-01 (Fee Tier Lookup):**
  THE SYSTEM SHALL map each `FeeTier` value to its exact `bigint` basis-point rate via a lookup table (`retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, `internal: 0n`) rather than long `if/else` chains.

- **REQ-02 (Exact Fee Calculation):**
  WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with valid arguments, THE SYSTEM SHALL compute `feeCents = (grossCents * bps) / 10_000n` using exact `bigint` division (truncating toward zero).

- **REQ-03 (Exact Net Calculation):**
  WHEN `feeCents` has been computed, THE SYSTEM SHALL compute `netCents = grossCents - feeCents`.

- **REQ-04 (Pro-Rata Base Shares):**
  WHEN `netCents` and `weights` are valid, THE SYSTEM SHALL compute `totalWeight` as the exact `bigint` sum of all elements in `weights` and compute each base share as `baseShare[i] = (netCents * weights[i]) / totalWeight`.

- **REQ-05 (Remainder Prefix Distribution):**
  WHEN `remainder = netCents - sum(baseShare)` is greater than `0n`, THE SYSTEM SHALL add `+1n` to each `baseShare[i]` for `0 <= i < Number(remainder)` (prefix distribution) so that `sum(sharesCents) === netCents`.

- **REQ-06 (Strict Cent Conservation):**
  WHEN `allocateBpsSplit` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee that `feeCents + sum(sharesCents) === grossCents`, `sharesCents.length === weights.length`, and every element in `sharesCents` is `>= 0n`.

- **REQ-07 (Zero Gross Handling):**
  WHEN `grossCents === 0n` and `tier` and `weights` are valid, THE SYSTEM SHALL return `feeCents = 0n`, `netCents = 0n`, and `sharesCents` filled with `0n` matching `weights.length`.

### Validation & Error Handling Requirements

- **REQ-08 (Negative Gross Rejection):**
  IF `grossCents < 0n`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (an instance of `Error`) without returning a partial allocation.

- **REQ-09 (Empty Weights Rejection):**
  IF `weights.length === 0`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (an instance of `Error`).

- **REQ-10 (Non-Positive Weight Rejection):**
  IF any element `w` in `weights` satisfies `w <= 0n`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (an instance of `Error`).

- **REQ-11 (Invalid Fee Tier Rejection):**
  IF `tier` is not one of `'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'` at runtime, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (an instance of `Error`).

### Non-Functional & Governance Requirements

- **REQ-12 (Erasable TypeScript & Type Safety):**
  THE SYSTEM SHALL use only erasable TypeScript syntax (`erasableSyntaxOnly`, e.g., no `enum`, no `namespace`, no parameter properties), explicitly annotate all function parameters, return types, and `readonly` interface fields, and contain zero uses of `any`.

- **REQ-13 (No Floating-Point Arithmetic):**
  THE SYSTEM SHALL NOT use JavaScript `number` floating-point arithmetic for monetary cent or weight calculations.

- **REQ-14 (Input Immutability):**
  WHEN `allocateBpsSplit` executes, THE SYSTEM SHALL NOT mutate the caller-supplied `weights` array.

- **REQ-15 (Test Suite Verification):**
  THE SYSTEM SHALL provide comprehensive unit tests in `tests/bps_split.test.ts` using `node:test` and `node:assert/strict` covering all fee tiers, remainder prefix distribution, zero/large amounts, conservation invariants, and all validation error cases.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and exact even split
- **GIVEN** `grossCents = 100_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- **WHEN** `allocateBpsSplit(100_000n, 'retail', [1n, 1n])` is called
- **THEN** `feeCents` is `350n`, `netCents` is `99_650n`, `sharesCents` is `[49_825n, 49_825n]`, and `feeCents + 49_825n + 49_825n === 100_000n`.

#### Scenario: Remainder prefix distribution on indivisible net amount
- **GIVEN** `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(100n, 'internal', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `100n`, base shares are `[33n, 33n, 33n]` with remainder `1n`, `sharesCents` is `[34n, 33n, 33n]`, and `0n + 34n + 33n + 33n === 100n`.

#### Scenario: Multi-cent remainder prefix distribution with asymmetric weights
- **GIVEN** `grossCents = 10_000n`, `tier = 'plus'` (`20n` bps), and `weights = [1n, 2n, 4n]`
- **WHEN** `allocateBpsSplit(10_000n, 'plus', [1n, 2n, 4n])` is called
- **THEN** `feeCents` is `20n`, `netCents` is `9_980n`, `totalWeight` is `7n`, base shares are `[1_425n, 2_851n, 5_702n]` (sum `9_978n`, remainder `2n`), `sharesCents` is `[1_426n, 2_852n, 5_702n]`, and `20n + 1_426n + 2_852n + 5_702n === 10_000n`.

#### Scenario: Prime and sovereign tier basis-point truncation
- **GIVEN** `grossCents = 5_000n`, `weights = [1n]`
- **WHEN** `allocateBpsSplit(5_000n, 'prime', [1n])` and `allocateBpsSplit(5_000n, 'sovereign', [1n])` are called
- **THEN** `'prime'` (`10n` bps) yields `feeCents = 5n`, `netCents = 4_995n`, `sharesCents = [4_995n]`, and `'sovereign'` (`3n` bps) yields `feeCents = 1n` (`(5_000n * 3n) / 10_000n`), `netCents = 4_999n`, `sharesCents = [4_999n]`.

#### Scenario: Zero gross cents with multiple weights
- **GIVEN** `grossCents = 0n`, `tier = 'retail'`, and `weights = [3n, 7n]`
- **WHEN** `allocateBpsSplit(0n, 'retail', [3n, 7n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`.

#### Scenario: Very large bigint values exceeding Number.MAX_SAFE_INTEGER
- **GIVEN** `grossCents = 10_000_000_000_000_000_000_001n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n, 3n, 5n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** no precision is lost and `feeCents + sharesCents[0] + sharesCents[1] + sharesCents[2] === grossCents`.

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'retail', [1n])` is called
- **THEN** the function throws a `RangeError` with a descriptive message indicating `grossCents` must be non-negative.

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'plus'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'plus', [])` is called
- **THEN** the function throws a `RangeError` with a descriptive message indicating `weights` must not be empty.

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = [2n, 0n, 3n]` or `weights = [2n, -1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a `RangeError` with a descriptive message indicating every weight must be strictly positive (`> 0n`).

#### Scenario: Reject unknown fee tier at runtime
- **GIVEN** `grossCents = 1_000n`, an unrecognized runtime tier `'enterprise' as unknown as FeeTier`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a `RangeError` with a descriptive message indicating an invalid fee tier.
