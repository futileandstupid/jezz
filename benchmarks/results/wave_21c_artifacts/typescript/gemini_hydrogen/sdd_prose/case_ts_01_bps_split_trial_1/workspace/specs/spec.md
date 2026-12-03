# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview

This specification defines the `src/bps_split.ts` module and its corresponding `node:test` suite in `tests/bps_split.test.ts` using erasable Node-native TypeScript (`erasableSyntaxOnly`) and exact `bigint` arithmetic. The module deducts a tier-based basis-point (bps) fee from a non-negative gross cent amount and allocates the remaining net cents across positive integer weights while strictly conserving total cents.

## 2. Public Module & Type Signatures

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

### Fee Tier Basis-Point Schedule

| `FeeTier` | Basis Points (`bigint`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

## 3. Persona User Stories

- **US-1 (Treasury Operations Engineer):** As a treasury operations engineer, I want to deduct a deterministic basis-point fee per `FeeTier` using exact `bigint` integer division, so that fee calculations never suffer from floating-point rounding drift.
- **US-2 (Settlement Platform Developer):** As a settlement platform developer, I want to split `netCents` pro-rata across weighted recipients with deterministic `+1n` remainder prefix distribution, so that `feeCents + sum(sharesCents) === grossCents` holds for every valid allocation.
- **US-3 (Risk & Compliance Reviewer):** As a risk and compliance reviewer, I want invalid inputs such as negative gross cents, empty weight arrays, or non-positive weights to be rejected with descriptive errors, so that malformed settlement instructions fail fast before ledger posting.

## 4. EARS Requirements

- **REQ-1 (Type Safety & Erasable Syntax):** THE SYSTEM SHALL implement `src/bps_split.ts` and `tests/bps_split.test.ts` using Node-native erasable TypeScript syntax (`erasableSyntaxOnly`), explicit parameter and return type annotations, `readonly` interfaces/arrays, and no `any` types.
- **REQ-2 (Fee Tier Lookup):** WHEN `allocateBpsSplit` is invoked with a valid `FeeTier` (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'`), THE SYSTEM SHALL resolve the basis-point rate via a lookup mapping (`35n`, `20n`, `10n`, `3n`, or `0n` respectively).
- **REQ-3 (Exact Fee & Net Computation):** WHEN `grossCents >= 0n` and `weights` is valid, THE SYSTEM SHALL compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic.
- **REQ-4 (Pro-Rata Base Shares & Remainder Prefix):** WHEN `netCents` is allocated across `weights`, THE SYSTEM SHALL compute `totalWeight = sum(weights)`, base share `(netCents * w) / totalWeight` for each weight `w`, and `remainder = netCents - sum(baseShares)`, adding `+1n` to each of the first `remainder` entries in `sharesCents` so that `feeCents + sum(sharesCents) === grossCents`.
- **REQ-5 (Negative Gross Rejection):** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing allocation.
- **REQ-6 (Empty Weights Rejection):** WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing allocation.
- **REQ-7 (Non-Positive Weight Rejection):** WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing allocation.

## 5. Acceptance Scenarios

#### Scenario: Exact pro-rata split with zero remainder
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 2n, 2n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 2n, 2n])` is called
- **THEN** `feeCents` is `35n`, `netCents` is `9_965n`, `sharesCents` is `[1_993n, 3_986n, 3_986n]`, and `feeCents + sum(sharesCents) === 10_000n`

#### Scenario: Remainder prefix distribution (+1n to first N shares)
- **GIVEN** `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(1_000n, 'internal', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `1_000n`, `sharesCents` is `[334n, 333n, 333n]`, and `feeCents + sum(sharesCents) === 1_000n`

#### Scenario: Fee tier schedule verification across all tiers
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each `FeeTier` (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, `'internal'`)
- **THEN** `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively, `netCents` equals `grossCents - feeCents`, and `sharesCents` equals `[netCents]`

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0n`, `tier = 'plus'`, and `weights = [3n, 7n]`
- **WHEN** `allocateBpsSplit(0n, 'plus', [3n, 7n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`

#### Scenario: Large bigint values without precision loss
- **GIVEN** `grossCents = 10_000_000_000_000_000_003n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n, 3n, 5n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** `feeCents`, `netCents`, and `sharesCents` are computed with exact `bigint` arithmetic and `feeCents + sum(sharesCents) === grossCents`

#### Scenario: Reject negative grossCents
- **GIVEN** `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'retail', [1n])` is called
- **THEN** the function throws a descriptive error indicating `grossCents` must be non-negative

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'prime', [])` is called
- **THEN** the function throws a descriptive error indicating `weights` must not be empty

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = [2n, 0n, 3n]` or `[2n, -1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a descriptive error indicating every weight must be strictly greater than `0n`
