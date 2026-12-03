# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview & Governance

This specification defines the exact integer (`bigint`) basis-point fee calculation and pro-rata split allocation module in `src/bps_split.ts` and its unit test suite in `tests/bps_split.test.ts`. All code MUST target Node-native TypeScript with `erasableSyntaxOnly` compatibility, explicit parameter and return type annotations, `readonly` data structures, zero usage of `any`, and exact `bigint` arithmetic (zero floating-point operations) so that total cents are strictly conserved.

---

## 2. Public Module & Type Signatures

### Module Paths
- Implementation: `src/bps_split.ts`
- Tests (`node:test`): `tests/bps_split.test.ts`

### Exported Types & Functions (`src/bps_split.ts`)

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

## 3. Persona User Stories

### US-1: Tiered Fee Deduction
As a **settlement engineer**, I want to calculate basis-point platform fees from a gross cent amount using a strongly typed `FeeTier` lookup table and exact `bigint` arithmetic, so that fees are deterministic and free of floating-point rounding drift.

### US-2: Conserved Pro-Rata Split Allocation
As a **ledger accountant**, I want the net amount after fees to be distributed across positive integer weights with any indivisible remainder cents allocated deterministically as `+1n` to the leading shares, so that `feeCents + sum(sharesCents) === grossCents` always holds without losing or creating a single cent.

### US-3: Fail-Fast Input Validation
As a **payments API consumer**, I want invalid inputs such as negative gross amounts, empty weight lists, non-positive weights, or unrecognized fee tiers to fail immediately with descriptive errors, so that corrupted allocations never enter the ledger.

---

## 4. EARS Functional & Non-Functional Requirements

### Fee Calculation
- **REQ-01**: WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with valid inputs, THE SYSTEM SHALL resolve the tier's basis-point rate `bps` via a lookup table mapping `'retail' -> 35n`, `'plus' -> 20n`, `'prime' -> 10n`, `'sovereign' -> 3n`, and `'internal' -> 0n`.
- **REQ-02**: WHEN computing the fee, THE SYSTEM SHALL calculate `feeCents = (grossCents * bps) / 10_000n` using exact `bigint` arithmetic and calculate `netCents = grossCents - feeCents`.

### Pro-Rata Share Allocation & Conservation
- **REQ-03**: WHEN distributing `netCents` across `weights`, THE SYSTEM SHALL compute `totalWeight = sum(weights)` as a `bigint` and compute each initial base share as `baseShare[i] = (netCents * weights[i]) / totalWeight` using exact `bigint` division.
- **REQ-04**: WHEN `remainder = netCents - sum(baseShare)` is greater than `0n`, THE SYSTEM SHALL add `+1n` to each share at index `i` where `BigInt(i) < remainder` (prefix distribution).
- **REQ-05**: THE SYSTEM SHALL guarantee the conservation invariants `sum(sharesCents) === netCents`, `feeCents + sum(sharesCents) === grossCents`, and `sharesCents.length === weights.length` for all valid inputs.
- **REQ-06**: WHEN `grossCents === 0n` with valid `tier` and `weights`, THE SYSTEM SHALL return `feeCents: 0n`, `netCents: 0n`, and `sharesCents` containing `0n` for every weight.

### Validation & Fault Handling
- **REQ-07**: IF `grossCents < 0n`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (a subclass of `Error`) without returning a partial result.
- **REQ-08**: IF `weights.length === 0`, THEN THE SYSTEM SHALL throw a descriptive `RangeError`.
- **REQ-09**: IF any element `w` in `weights` satisfies `w <= 0n`, THEN THE SYSTEM SHALL throw a descriptive `RangeError`.
- **REQ-10**: IF `tier` is not a recognized key in the fee-tier lookup table at runtime, THEN THE SYSTEM SHALL throw a descriptive `RangeError`.

### Type Safety, Purity & Testability
- **REQ-11**: THE SYSTEM SHALL use only erasable Node-native TypeScript syntax (`erasableSyntaxOnly`), avoiding TypeScript `enum`, `namespace`, parameter properties, and `any`.
- **REQ-12**: THE SYSTEM SHALL NOT mutate the caller-supplied `weights` array and SHALL return a `SplitAllocation` object conforming to `readonly` field semantics.
- **REQ-13**: THE SYSTEM SHALL provide a `node:test` test suite in `tests/bps_split.test.ts` verifying all fee tiers, remainder prefix distribution, conservation invariants, large `bigint` values beyond `Number.MAX_SAFE_INTEGER`, zero gross amounts, and all validation failure cases.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier exact split without remainder
- **GIVEN** `grossCents = 100_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 3n]`
- **WHEN** `allocateBpsSplit(100_000n, 'retail', [1n, 3n])` is called
- **THEN** `feeCents` is `350n`, `netCents` is `99_650n`, `sharesCents` is `[24_913n, 74_737n]` (base `[24_912n, 74_737n]` plus `+1n` remainder at index `0`), and `feeCents + sum(sharesCents) === 100_000n`

#### Scenario: Remainder prefix distribution across equal weights
- **GIVEN** `grossCents = 10_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'internal', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `10_000n`, `sharesCents` is `[3_334n, 3_333n, 3_333n]`, and `feeCents + sum(sharesCents) === 10_000n`

#### Scenario: Multiple remainder cents distributed to leading prefix
- **GIVEN** `grossCents = 10n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(10n, 'internal', [1n, 1n, 1n, 1n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `10n`, `sharesCents` is `[3n, 3n, 2n, 2n]` (`+1n` added to indices `0` and `1`), and `sum(sharesCents) === 10n`

#### Scenario: All five fee tiers apply their exact basis-point rates
- **GIVEN** `grossCents = 10_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each tier `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- **THEN** the resulting `feeCents` are `35n`, `20n`, `10n`, `3n`, and `0n` respectively, and each `sharesCents` is `[10_000n - feeCents]`

#### Scenario: Zero gross amount
- **GIVEN** `grossCents = 0n`, `tier = 'prime'`, and `weights = [2n, 5n, 3n]`
- **WHEN** `allocateBpsSplit(0n, 'prime', [2n, 5n, 3n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n, 0n]`

#### Scenario: Large bigint precision beyond IEEE-754 safe integer range
- **GIVEN** `grossCents = 10_000_000_000_000_000_000_001n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n, 2n, 4n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** exact `bigint` arithmetic is used with zero precision loss and `feeCents + sum(sharesCents) === grossCents`

#### Scenario: Reject negative grossCents
- **GIVEN** `grossCents = -1n`, `tier = 'plus'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'plus', [1n])` is called
- **THEN** the function throws a `RangeError` with a descriptive message

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'retail', [])` is called
- **THEN** the function throws a `RangeError` with a descriptive message

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'retail'`, and `weights = [2n, 0n, 3n]` or `weights = [2n, -5n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a `RangeError` with a descriptive message

#### Scenario: Reject unknown runtime fee tier
- **GIVEN** `grossCents = 1_000n`, an invalid runtime `tier` cast to `FeeTier`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a `RangeError` with a descriptive message
