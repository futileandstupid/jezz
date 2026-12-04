# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`src/bps_split.ts`)

## 1. Overview & Governance

This specification defines the exact integer (`bigint`) basis-point fee calculation and pro-rata net cent allocation module `src/bps_split.ts` and its corresponding `node:test` verification suite `tests/bps_split.test.ts`.

All implementations MUST comply with:
- **Node-native TypeScript (`erasableSyntaxOnly`)**: No enums, namespaces, or parameter properties; explicit parameter and return type annotations; `readonly` interfaces and array parameters; zero `any` usage.
- **Exact Integer Arithmetic**: All monetary calculations and pro-rata splits MUST use `bigint` arithmetic exclusively so total cents are strictly conserved without floating-point rounding drift.
- **Clean Control Flow**: Fee tier basis-point rates MUST be resolved via a `Readonly<Record<FeeTier, bigint>>` lookup table rather than an `if/else` chain.

---

## 2. Public API Contract

### Module Path
- Implementation: `src/bps_split.ts`
- Tests: `tests/bps_split.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types & Functions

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
| ------------- | ----------------------- |
| `'retail'`    | `35n`                   |
| `'plus'`      | `20n`                   |
| `'prime'`     | `10n`                   |
| `'sovereign'` | `3n`                    |
| `'internal'`  | `0n`                    |

### Mathematical Definitions

Given valid `grossCents >= 0n`, valid `tier`, and non-empty `weights` where every `w > 0n`:
1. `bps = FEE_TIER_BPS[tier]`
2. `feeCents = (grossCents * bps) / 10_000n`
3. `netCents = grossCents - feeCents`
4. `totalWeight = sum(weights)` (accumulated as `bigint`)
5. For each index `i` with weight `w = weights[i]`:
   - `baseShare[i] = (netCents * w) / totalWeight`
6. `remainder = netCents - sum(baseShare)` (guaranteed `0n <= remainder < BigInt(weights.length)`)
7. For each index `i`:
   - `sharesCents[i] = baseShare[i] + (BigInt(i) < remainder ? 1n : 0n)`
8. **Conservation Invariants**:
   - `feeCents >= 0n` and `netCents >= 0n`
   - `sharesCents.length === weights.length`
   - `sum(sharesCents) === netCents`
   - `feeCents + sum(sharesCents) === grossCents`

---

## 3. Persona User Stories

### US-1: Exact Tiered Fee Deduction
**As a** settlement platform engineer,  
**I want** `allocateBpsSplit` to compute basis-point fees for `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'` tiers using exact `bigint` division by `10_000n`,  
**so that** fee deductions are deterministic, audit-proof, and free of IEEE-754 floating-point precision loss.

### US-2: Cent-Conserving Pro-Rata Allocation
**As a** treasury ledger operator,  
**I want** `netCents` to be distributed across weighted recipients with any undivided remainder allocated as `+1n` to the leading prefix of recipients,  
**so that** `feeCents + sum(sharesCents) === grossCents` holds strictly for every settlement.

### US-3: Fail-Fast Input Validation
**As a** payment API integrator,  
**I want** `allocateBpsSplit` to reject negative gross amounts, empty weight arrays, non-positive weights, and unrecognized fee tiers with descriptive `RangeError` exceptions,  
**so that** malformed settlement requests cannot corrupt downstream ledgers.

### US-4: Node-Native Erasable TypeScript & Automated Verification
**As a** maintainer running Node-native TypeScript,  
**I want** `src/bps_split.ts` to use only erasable TypeScript syntax and be verified by a `node:test` suite in `tests/bps_split.test.ts`,  
**so that** the module runs directly on Node without custom transpilers and all invariants are regression-tested.

---

## 4. EARS Requirements

### REQ-1: Basis-Point Fee Calculation
WHEN `allocateBpsSplit(grossCents, tier, weights)` is called with a valid `grossCents >= 0n` and a valid `FeeTier`,  
THE SYSTEM SHALL look up `bps` from a constant `FeeTier` table (`retail: 35n`, `plus: 20n`, `prime: 10n`, `sovereign: 3n`, `internal: 0n`) and compute `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic.

### REQ-2: Pro-Rata Base Shares and Prefix Remainder Distribution
WHEN `netCents` is split across valid positive `weights`,  
THE SYSTEM SHALL compute `totalWeight` as the `bigint` sum of `weights`, compute each base share as `(netCents * w) / totalWeight`, compute `remainder = netCents - sum(baseShares)`, and add `1n` to the first `remainder` entries in `sharesCents`.

### REQ-3: Strict Cent Conservation
WHEN `allocateBpsSplit` returns a `SplitAllocation`,  
THE SYSTEM SHALL guarantee that `sharesCents.length === weights.length`, `sum(sharesCents) === netCents`, and `feeCents + sum(sharesCents) === grossCents`.

### REQ-4: Reject Negative Gross Amount
WHEN `allocateBpsSplit` is called with `grossCents < 0n`,  
THE SYSTEM SHALL throw a `RangeError` with a descriptive message indicating that `grossCents` must be non-negative.

### REQ-5: Reject Empty Weights
WHEN `allocateBpsSplit` is called with an empty `weights` array (`weights.length === 0`),  
THE SYSTEM SHALL throw a `RangeError` with a descriptive message indicating that `weights` must not be empty.

### REQ-6: Reject Non-Positive Weights
WHEN `allocateBpsSplit` is called with any element `w <= 0n` in `weights`,  
THE SYSTEM SHALL throw a `RangeError` with a descriptive message indicating that every weight must be strictly greater than `0n`.

### REQ-7: Reject Unsupported Fee Tier at Runtime
WHEN `allocateBpsSplit` is called at runtime with a `tier` value not present as an own key in the fee tier lookup table,  
THE SYSTEM SHALL throw a `RangeError` with a descriptive message identifying the invalid fee tier.

### REQ-8: Input Non-Mutation & Large-Integer Safety
WHEN `allocateBpsSplit` executes with any valid inputs (including amounts and weights exceeding `Number.MAX_SAFE_INTEGER`),  
THE SYSTEM SHALL NOT mutate the caller's `weights` array and SHALL perform all arithmetic in `bigint` without converting monetary amounts or weights to `number`.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with exact divisible equal split
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `35n`, `netCents` is `9_965n`, `sharesCents` is `[3_322n, 3_322n, 3_321n]`, and `feeCents + sum(sharesCents) === 10_000n`

#### Scenario: All five fee tiers apply their exact basis-point rates
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each tier `'retail'`, `'plus'`, `'prime'`, `'sovereign'`, and `'internal'`
- **THEN** `feeCents` equals `350n`, `200n`, `100n`, `30n`, and `0n` respectively, `netCents` equals `grossCents - feeCents`, and `sharesCents` equals `[netCents]`

#### Scenario: Remainder prefix distribution with unequal weights
- **GIVEN** `grossCents = 100n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 2n, 3n, 4n]` (total weight `10n`)
- **WHEN** `allocateBpsSplit(103n, 'internal', [1n, 2n, 3n, 4n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `103n`, base shares are `[10n, 20n, 30n, 41n]` (sum `101n`, remainder `2n`), `sharesCents` is `[11n, 21n, 30n, 41n]`, and `feeCents + sum(sharesCents) === 103n`

#### Scenario: Zero gross amount produces all-zero allocation
- **GIVEN** `grossCents = 0n`, `tier = 'retail'`, and `weights = [5n, 10n]`
- **WHEN** `allocateBpsSplit(0n, 'retail', [5n, 10n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`

#### Scenario: Small gross amount where floor fee is zero
- **GIVEN** `grossCents = 100n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(100n, 'sovereign', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `(100n * 3n) / 10_000n === 0n`, `netCents` is `100n`, and `sharesCents` is `[34n, 33n, 33n]`

#### Scenario: Large bigint values beyond Number.MAX_SAFE_INTEGER conserve every cent
- **GIVEN** `grossCents = 10n ** 24n + 7n`, `tier = 'plus'` (`20n` bps), and `weights = [3n, 5n, 7n]`
- **WHEN** `allocateBpsSplit(grossCents, 'plus', weights)` is called
- **THEN** `feeCents === (grossCents * 20n) / 10_000n`, `netCents === grossCents - feeCents`, and `feeCents + sharesCents[0] + sharesCents[1] + sharesCents[2] === grossCents`

#### Scenario: Negative grossCents is rejected
- **GIVEN** `grossCents = -1n`, `tier = 'retail'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'retail', [1n])` is called
- **THEN** the function throws a `RangeError`

#### Scenario: Empty weights array is rejected
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'prime', [])` is called
- **THEN** the function throws a `RangeError`

#### Scenario: Zero or negative weight is rejected
- **GIVEN** `grossCents = 1_000n`, `tier = 'plus'`, and `weights` containing `0n` (e.g. `[2n, 0n, 3n]`) or a negative bigint (e.g. `[2n, -1n]`)
- **WHEN** `allocateBpsSplit` is called with either array
- **THEN** the function throws a `RangeError`

#### Scenario: Unknown runtime fee tier is rejected
- **GIVEN** `grossCents = 1_000n`, `tier = 'vip' as unknown as FeeTier`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws a `RangeError`
