# Specification: Basis-Points Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview

This specification defines `src/bps_split.ts` and its accompanying `node:test` suite `tests/bps_split.test.ts`. The module provides exact, `bigint`-only basis-point (bps) fee deduction and pro-rata weight-based cent allocation for Node-native TypeScript (`erasableSyntaxOnly`), guaranteeing strict cent conservation without floating-point arithmetic.

## 2. Target Files & Runtime Constraints

- **Implementation Module**: `src/bps_split.ts`
- **Test Suite**: `tests/bps_split.test.ts` (authored using `node:test` and `node:assert/strict`)
- **TypeScript Dialect**: Node-native TypeScript compatible with `erasableSyntaxOnly` (no `enum`, no parameter properties, no namespaces with runtime code, no `any`).
- **Arithmetic**: 100% exact `bigint` integer arithmetic; no `number` or floating-point operations for monetary amounts, basis points, or weights.

## 3. Public API Signatures (`src/bps_split.ts`)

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

### Fee Tier Basis Points Lookup

| `FeeTier` | Basis Points (`bps`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

## 4. Persona User Stories

- **US-1 (Ledger Engineer)**: As a ledger engineer, I want to deduct a tier-based basis-point fee from a gross `bigint` cent amount using exact integer division, so that fee calculations never suffer from floating-point rounding drift.
- **US-2 (Settlement Engineer)**: As a settlement engineer, I want to split the net cents across positive `bigint` weights with deterministic `+1n` remainder prefix distribution, so that `feeCents + sum(sharesCents) === grossCents` is strictly conserved on every transaction.
- **US-3 (API Consumer / Validator)**: As a platform integrator, I want invalid inputs such as negative gross cents, empty weight lists, or non-positive weights to be rejected immediately with descriptive errors, so that corrupted allocations cannot enter downstream settlement ledgers.

## 5. EARS Requirements

- **REQ-1 (Fee Computation)**: WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with valid inputs, THE SYSTEM SHALL resolve `bps` from `tier` (`'retail'`: `35n`, `'plus'`: `20n`, `'prime'`: `10n`, `'sovereign'`: `3n`, `'internal'`: `0n`) and compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic.
- **REQ-2 (Pro-Rata Base Shares & Remainder Prefix)**: WHEN `netCents` is distributed across `weights`, THE SYSTEM SHALL compute `totalWeight` as the sum of all elements in `weights`, compute each base share as `(netCents * w) / totalWeight`, compute the remaining cents `remainder = netCents - sum(baseShares)`, and add `+1n` to the first `remainder` elements of `sharesCents` (prefix distribution).
- **REQ-3 (Strict Cent Conservation)**: WHEN `allocateBpsSplit` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee that `sharesCents.length === weights.length`, every share in `sharesCents` is `>= 0n`, `sum(sharesCents) === netCents`, and `feeCents + sum(sharesCents) === grossCents`.
- **REQ-4 (Reject Negative Gross Cents)**: WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`) and SHALL NOT return a partial allocation.
- **REQ-5 (Reject Empty Weights)**: WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`) and SHALL NOT return a partial allocation.
- **REQ-6 (Reject Non-Positive Weights)**: WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`) and SHALL NOT return a partial allocation.
- **REQ-7 (Reject Unknown Fee Tier)**: WHEN `tier` is not one of `'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-8 (Erasable TypeScript & Test Coverage)**: WHEN the module and tests are compiled and executed in Node-native TypeScript, THE SYSTEM SHALL use only erasable TypeScript syntax (`erasableSyntaxOnly`) with explicit parameter/return/readonly annotations (no `any`) and verify all normal and edge behaviors via `node:test` in `tests/bps_split.test.ts`.

## 6. Acceptance Scenarios

#### Scenario: Standard fee deduction and exact even split
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 1n])` is called
- **THEN** `feeCents` is `35n`, `netCents` is `9_965n`, and `sharesCents` is `[4_983n, 4_982n]` (base `4_982n` each with `+1n` remainder on index `0`), satisfying `35n + 4_983n + 4_982n === 10_000n`.

#### Scenario: Zero fee tier ('internal') with weighted remainder prefix
- **GIVEN** `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(100n, 'internal', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `100n`, and `sharesCents` is `[34n, 33n, 33n]` (`+1n` remainder on index `0`), satisfying `0n + 34n + 33n + 33n === 100n`.

#### Scenario: Remainder prefix across multiple recipients
- **GIVEN** `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(1_000n, 'internal', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `1_000n`, and wait—`1_000n / 3n = 333n` remainder `1n` -> `[334n, 333n, 333n]`; AND GIVEN `grossCents = 101n`, `tier = 'internal'`, `weights = [1n, 1n, 1n]`, `101n / 3n = 33n` remainder `2n` -> `sharesCents` is `[34n, 34n, 33n]` (`+1n` on indices `0` and `1`).

#### Scenario: All fee tiers map to exact basis points
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- **THEN** `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively, and `sharesCents[0] === netCents`.

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0n`, `tier = 'plus'`, and `weights = [2n, 3n]`
- **WHEN** `allocateBpsSplit(0n, 'plus', [2n, 3n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`.

#### Scenario: Large bigint values beyond Number.MAX_SAFE_INTEGER
- **GIVEN** `grossCents = 10_000_000_000_000_000_007n`, `tier = 'sovereign'` (`3n` bps), and `weights = [3n, 7n, 11n]`
- **WHEN** `allocateBpsSplit(grossCents, 'sovereign', [3n, 7n, 11n])` is called
- **THEN** `feeCents + sharesCents[0] + sharesCents[1] + sharesCents[2] === grossCents` with zero precision loss.

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'retail', [1n])` is called
- **THEN** the function throws a descriptive `Error`.

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'retail', [])` is called
- **THEN** the function throws a descriptive `Error`.

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = [2n, 0n]` or `[2n, -5n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a descriptive `Error`.
