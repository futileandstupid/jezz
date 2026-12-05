# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview

This specification defines the `src/bps_split.ts` module and its `node:test` suite in `tests/bps_split.test.ts`, targeting Node-native TypeScript (`erasableSyntaxOnly`) with exact `bigint` integer arithmetic. The module computes a tier-based basis-point (bps) fee from a non-negative gross amount in cents and distributes the remaining net cents across weighted recipients using a deterministic remainder-prefix allocation so that total cents are strictly conserved.

## 2. Public API & Signatures

Target module: `src/bps_split.ts`
Test module: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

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

- **US-1 (Treasury & Settlement Engineer):** As a treasury settlement engineer, I want to deduct a tier-specific basis-point fee from a `bigint` gross cent amount and split the net amount by integer weights, so that every cent is conserved without floating-point rounding drift.
- **US-2 (Platform Integrator):** As a platform integrator, I want `FeeTier`, `SplitAllocation`, and `allocateBpsSplit` exported with erasable Node-native TypeScript types and `readonly` fields, so that the module runs directly under Node's type-stripping mode and prevents accidental mutation of allocation results.
- **US-3 (Risk & Compliance Auditor):** As a risk auditor, I want invalid inputs such as negative gross cents, empty weight lists, or non-positive weights to be rejected immediately with descriptive errors, so that malformed settlement instructions never produce silent misallocations.

## 4. EARS Requirements

- **REQ-1 (Fee Tier Lookup):** WHEN `allocateBpsSplit` is called with a valid `FeeTier` (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'`), THE SYSTEM SHALL resolve the corresponding basis points (`35n`, `20n`, `10n`, `3n`, or `0n`) using a deterministic lookup mapping.
- **REQ-2 (Gross Cents Validation):** WHEN `grossCents < 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing any allocation.
- **REQ-3 (Weights Validation):** WHEN `weights.length === 0` or any element `w` in `weights` satisfies `w <= 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) without performing any allocation.
- **REQ-4 (Exact Fee & Net Computation):** WHEN inputs are valid, THE SYSTEM SHALL compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` integer division (truncating toward zero).
- **REQ-5 (Pro-Rata Base Shares & Remainder Prefix):** WHEN inputs are valid, THE SYSTEM SHALL compute `totalWeight = sum(weights)`, base share `base_i = (netCents * weights[i]) / totalWeight` for each index `i`, and `remainder = netCents - sum(base_i)`, and SHALL add `+1n` to the first `remainder` indices (`0 <= i < remainder`) so that `sum(sharesCents) === netCents` and `feeCents + sum(sharesCents) === grossCents`.
- **REQ-6 (Erasable TypeScript & Immutability):** THE SYSTEM SHALL use only erasable TypeScript syntax (`erasableSyntaxOnly` compatible, no `enum`, no parameter properties, no `any`), explicitly type all parameters and return values, and return a `SplitAllocation` with `readonly` properties.

## 5. Acceptance Scenarios

#### Scenario: Even split with retail fee tier
- GIVEN `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n]`
- WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
- THEN `feeCents` equals `35n`, `netCents` equals `9_965n`, `sharesCents` equals `[4_983n, 4_982n]`, and `feeCents + 4_983n + 4_982n === 10_000n`.

#### Scenario: Remainder prefix distribution across three weighted recipients
- GIVEN `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
- THEN `feeCents` equals `0n`, `netCents` equals `1_000n`, base shares are `[333n, 333n, 333n]` with remainder `1n`, and `sharesCents` equals `[334n, 333n, 333n]`.

#### Scenario: All fee tiers compute exact truncated bigint fees
- GIVEN `grossCents = 100_000n` and `weights = [3n, 7n]`
- WHEN `allocateBpsSplit` is invoked for each tier `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- THEN `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively, and in every case `feeCents + sharesCents[0] + sharesCents[1] === 100_000n`.

#### Scenario: Zero gross cents produces zero fee and zero shares
- GIVEN `grossCents = 0n`, `tier = 'plus'`, and `weights = [2n, 5n]`
- WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
- THEN `feeCents` equals `0n`, `netCents` equals `0n`, and `sharesCents` equals `[0n, 0n]`.

#### Scenario: Negative gross cents is rejected
- GIVEN `grossCents = -1n`, `tier = 'prime'`, and `weights = [1n]`
- WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
- THEN the function throws an error indicating `grossCents` must be non-negative.

#### Scenario: Empty weights array is rejected
- GIVEN `grossCents = 5_000n`, `tier = 'sovereign'`, and `weights = []`
- WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
- THEN the function throws an error indicating `weights` must not be empty.

#### Scenario: Zero or negative weight is rejected
- GIVEN `grossCents = 5_000n`, `tier = 'retail'`, and `weights = [2n, 0n]` (or `[2n, -3n]`)
- WHEN `allocateBpsSplit(grossCents, tier, weights)` is called
- THEN the function throws an error indicating all weights must be positive (`> 0n`).
