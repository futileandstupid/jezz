# Specification: Basis-Points Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview & Scope

This specification defines the `src/bps_split.ts` module and its `node:test` verification suite `tests/bps_split.test.ts`, targeting Node-native TypeScript with `erasableSyntaxOnly` compatibility. The module computes basis-points (bps) platform fees and pro-rata `bigint` cent allocations across weighted recipients while strictly conserving total cents.

## 2. Exact Public Module, Type, and Function Signatures

Module: `src/bps_split.ts`
Test Suite: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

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

### Fee Tier Basis-Points Lookup Table

| `FeeTier` | Basis Points (`bigint`) |
| --- | --- |
| `'retail'` | `35n` |
| `'plus'` | `20n` |
| `'prime'` | `10n` |
| `'sovereign'` | `3n` |
| `'internal'` | `0n` |

## 3. Persona User Stories

- **Story 1 (Treasury & Settlement Engineer):** As a treasury settlement engineer, I want to deduct a tier-based basis-points fee from a gross `bigint` cent amount and split the remaining net cents across weighted recipients using exact integer arithmetic, so that no cents are ever lost or created by floating-point rounding.
- **Story 2 (Platform API Integrator):** As a platform API integrator, I want `allocateBpsSplit` to reject negative gross amounts, empty weight lists, and non-positive weights with descriptive errors, so that invalid settlement payloads fail fast before persisting corrupt ledger entries.
- **Story 3 (TypeScript Runtime Maintainer):** As a TypeScript runtime maintainer, I want `src/bps_split.ts` to use erasable Node-native TypeScript syntax (`erasableSyntaxOnly`, `readonly` interfaces, explicit types, no `any`, no `enum`) and `node:test` unit tests, so that the module executes directly under Node's native type-stripping runtime without a build step.

## 4. EARS Functional & Non-Functional Requirements

1. **Fee Computation:** WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with valid inputs, THE SYSTEM SHALL look up the `bigint` basis points `bps` for `tier` (`'retail'`: `35n`, `'plus'`: `20n`, `'prime'`: `10n`, `'sovereign'`: `3n`, `'internal'`: `0n`) and compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents`.
2. **Pro-Rata Base Share & Prefix Remainder Distribution:** WHEN `netCents` is distributed across `weights`, THE SYSTEM SHALL compute `totalWeight` as the sum of `weights`, compute each base share as `(netCents * w) / totalWeight`, compute the integer remainder `netCents - sum(baseShares)`, and add `1n` to the first `remainder` shares (prefix indices `0` through `Number(remainder) - 1`).
3. **Strict Cent Conservation:** WHEN `allocateBpsSplit` returns a `SplitAllocation`, THE SYSTEM SHALL guarantee that `feeCents + sum(sharesCents) === grossCents` and `sum(sharesCents) === netCents` for all valid inputs.
4. **Negative Gross Rejection:** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`) without returning a partial allocation.
5. **Empty Weights Rejection:** WHEN `weights.length === 0`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`).
6. **Non-Positive Weight Rejection:** WHEN any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`).
7. **Unknown Tier Guard:** WHEN an unrecognized `tier` value is supplied at runtime, THE SYSTEM SHALL throw a descriptive `Error`.
8. **Erasable TypeScript & Zero-Float Compliance:** THE SYSTEM SHALL define all types and implementations in `src/bps_split.ts` using `erasableSyntaxOnly`-compliant TypeScript with explicit parameter/return annotations, `readonly` properties, no `any`, and no floating-point `number` arithmetic.

## 5. Acceptance Scenarios

#### Scenario: Standard retail fee and even pro-rata split
- GIVEN `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- WHEN `allocateBpsSplit(10_000n, 'retail', [1n, 1n])` is called
- THEN `feeCents` equals `35n`, `netCents` equals `9_965n`, `sharesCents` equals `[4_983n, 4_982n]`, and `feeCents + 4_983n + 4_982n === 10_000n`

#### Scenario: Prefix remainder distribution across unequal weights
- GIVEN `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- WHEN `allocateBpsSplit(100n, 'internal', [1n, 1n, 1n])` is called
- THEN `feeCents` equals `0n`, `netCents` equals `100n`, `sharesCents` equals `[34n, 33n, 33n]`, and `sum(sharesCents) === 100n`

#### Scenario: Tier basis-points mapping across all supported tiers
- GIVEN `grossCents = 100_000n` and `weights = [1n]`
- WHEN `allocateBpsSplit` is called for `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- THEN `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively, and `sharesCents[0]` equals `grossCents - feeCents`

#### Scenario: Zero gross amount
- GIVEN `grossCents = 0n`, `tier = 'plus'`, and `weights = [2n, 3n]`
- WHEN `allocateBpsSplit(0n, 'plus', [2n, 3n])` is called
- THEN `feeCents` equals `0n`, `netCents` equals `0n`, and `sharesCents` equals `[0n, 0n]`

#### Scenario: Reject negative gross cents
- GIVEN `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- WHEN `allocateBpsSplit(-1n, 'retail', [1n])` is called
- THEN the function throws a descriptive error indicating `grossCents` must be non-negative

#### Scenario: Reject empty weights array
- GIVEN `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- WHEN `allocateBpsSplit(1_000n, 'prime', [])` is called
- THEN the function throws a descriptive error indicating `weights` must not be empty

#### Scenario: Reject zero or negative weight
- GIVEN `grossCents = 1_000n`, `tier = 'sovereign'`, and `weights = [2n, 0n]` or `[2n, -1n]`
- WHEN `allocateBpsSplit` is called
- THEN the function throws a descriptive error indicating all weights must be strictly positive (`> 0n`)