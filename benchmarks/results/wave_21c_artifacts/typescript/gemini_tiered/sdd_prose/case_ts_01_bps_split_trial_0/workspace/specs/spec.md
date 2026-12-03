# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Overview & Governance

This specification defines the requirements, public TypeScript API contract, mathematical invariants, error handling, and acceptance criteria for the basis-point fee deduction and pro-rata cent split allocator in `src/bps_split.ts`, verified by `tests/bps_split.test.ts`.

- **Runtime & Language Constraints (Article II)**: Target Node-native TypeScript compatible with `erasableSyntaxOnly` (no `enum`, no `namespace`, no parameter properties). Explicitly annotate all function parameters, return types, and `readonly` interfaces without using `any`. Author unit tests using `node:test` and `node:assert/strict` under `tests/bps_split.test.ts`.
- **Arithmetic Integrity (Article III)**: All monetary cent and weight calculations MUST use exact `bigint` integer arithmetic. Floating-point `number` arithmetic MUST NOT be used for fee, net, or share calculations, ensuring strict conservation of cents.
- **Control Flow & Cohesion (Article VI)**: Tier-to-bps resolution MUST use a cohesive, immutable lookup table (`Readonly<Record<FeeTier, bigint>>`) rather than long `if/else` chains.

---

## 2. Public Module & Type Signatures

### Module Paths
- Implementation: `src/bps_split.ts`
- Test Suite: `tests/bps_split.test.ts`

### Exported Types & Interfaces
```ts
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}
```

### Exported Functions
```ts
export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation;
```

### Fee Tier Basis Points Schedule

| `FeeTier`   | Basis Points (`bps: bigint`) | Effective Rate |
|-------------|------------------------------|----------------|
| `'retail'`    | `35n`                        | 0.35%          |
| `'plus'`      | `20n`                        | 0.20%          |
| `'prime'`     | `10n`                        | 0.10%          |
| `'sovereign'` | `3n`                         | 0.03%          |
| `'internal'`  | `0n`                         | 0.00%          |

---

## 3. User Stories

### US-1: Tiered Basis-Point Fee Deduction
**As a** payments settlement engineer,  
**I want** to deduct an exact basis-point fee from a gross cent amount based on a named `FeeTier` (`'retail'`, `'plus'`, `'prime'`, `'sovereign'`, or `'internal'`),  
**so that** platform fees are computed deterministically without floating-point rounding drift.

### US-2: Exact Pro-Rata Net Distribution with Remainder Prefix Allocation
**As a** ledger accounting engineer,  
**I want** to split the post-fee net cents across weighted recipients using exact `bigint` floor division and assign each remaining cent (`+1n`) to the leading prefix of recipients,  
**so that** `feeCents + sum(sharesCents) === grossCents` always holds with zero cent leakage or creation.

### US-3: Fail-Fast Input Validation
**As a** backend API consumer,  
**I want** `allocateBpsSplit` to reject negative gross amounts, empty weight arrays, non-positive weights, and unrecognized fee tiers with descriptive exceptions,  
**so that** malformed settlement requests cannot corrupt downstream financial ledgers.

### US-4: Node-Native Erasable TypeScript & Automated Verification
**As a** platform maintainer,  
**I want** `src/bps_split.ts` to use strictly typed, erasable TypeScript syntax and be covered by a `node:test` suite in `tests/bps_split.test.ts`,  
**so that** the module runs directly on Node.js type-stripping runtimes and passes automated regression checks.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Lookup & Fee Calculation
- **WHEN** `allocateBpsSplit(grossCents, tier, weights)` is called with a valid `tier` in `'retail' | 'plus' | 'prime' | 'sovereign' | 'internal'`, **THE SYSTEM SHALL** resolve the tier's basis points via an immutable lookup table (`'retail' -> 35n`, `'plus' -> 20n`, `'prime' -> 10n`, `'sovereign' -> 3n`, `'internal' -> 0n`).
- **WHEN** computing the fee and net amounts, **THE SYSTEM SHALL** calculate `feeCents = (grossCents * bps) / 10_000n` and `netCents = grossCents - feeCents` using exact `bigint` arithmetic.

### REQ-2: Pro-Rata Base Share Calculation & Remainder Prefix Distribution
- **WHEN** distributing `netCents` across `weights`, **THE SYSTEM SHALL** compute `totalWeight` as the exact `bigint` sum of all elements in `weights`.
- **WHEN** computing each recipient's base share at index `i`, **THE SYSTEM SHALL** calculate `baseShare[i] = (netCents * weights[i]) / totalWeight` using exact `bigint` division.
- **WHEN** `remainder = netCents - sum(baseShare)` is greater than `0n`, **THE SYSTEM SHALL** add `+1n` to each `baseShare[i]` for indices `0 <= i < Number(remainder)` (the leading prefix) and `+0n` to all remaining indices.
- **THE SYSTEM SHALL** return a `SplitAllocation` whose `sharesCents` array has the same length as `weights` and preserves recipient order.

### REQ-3: Strict Conservation Invariants
- **THE SYSTEM SHALL** guarantee that for every valid invocation:
  - `feeCents >= 0n` and `netCents >= 0n`
  - `feeCents + netCents === grossCents`
  - `sum(sharesCents) === netCents`
  - `feeCents + sum(sharesCents) === grossCents`
  - Every element `share` in `sharesCents` satisfies `share >= 0n`

### REQ-4: Input Validation & Error Handling
- **IF** `grossCents < 0n`, **THEN THE SYSTEM SHALL** throw a descriptive `RangeError` (or `Error`) indicating that `grossCents` must be non-negative.
- **IF** `weights.length === 0`, **THEN THE SYSTEM SHALL** throw a descriptive `RangeError` (or `Error`) indicating that `weights` must be non-empty.
- **IF** any element `w` in `weights` satisfies `w <= 0n`, **THEN THE SYSTEM SHALL** throw a descriptive `RangeError` (or `Error`) indicating that all weights must be strictly positive (`> 0n`).
- **IF** `tier` is not a recognized key in the fee tier lookup table at runtime, **THEN THE SYSTEM SHALL** throw a descriptive `RangeError` (or `Error`) rejecting the unknown tier.

### REQ-5: Type Safety, Immutability, & Erasable Syntax
- **THE SYSTEM SHALL** NOT mutate the caller-provided `weights` array.
- **THE SYSTEM SHALL** compile and execute under Node-native TypeScript with `erasableSyntaxOnly` enabled, with explicit types on all parameters, return values, and `readonly` interface fields, and with zero occurrences of `any`.

### REQ-6: Verification Suite
- **THE SYSTEM SHALL** provide a `node:test` unit test suite in `tests/bps_split.test.ts` verifying all five fee tiers, exact splits, remainder prefix allocation, zero gross cents, large `bigint` values exceeding `Number.MAX_SAFE_INTEGER`, single-recipient splits, conservation invariants, and all invalid-input rejection paths.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with remainder prefix distribution across equal weights
- **GIVEN** `grossCents = 10_000n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(10_000n, 'retail', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `35n`
- **AND** `netCents` is `9_965n`
- **AND** base shares are `[3_321n, 3_321n, 3_321n]` with remainder `2n`
- **AND** `sharesCents` is `[3_322n, 3_322n, 3_321n]`
- **AND** `feeCents + 3_322n + 3_322n + 3_321n === 10_000n`.

#### Scenario: All five fee tiers apply their exact basis points
- **GIVEN** `grossCents = 100_000n` and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called for each `FeeTier`
- **THEN** `'retail'` yields `feeCents = 350n`, `netCents = 99_650n`, `sharesCents = [99_650n]`
- **AND** `'plus'` yields `feeCents = 200n`, `netCents = 99_800n`, `sharesCents = [99_800n]`
- **AND** `'prime'` yields `feeCents = 100n`, `netCents = 99_900n`, `sharesCents = [99_900n]`
- **AND** `'sovereign'` yields `feeCents = 30n`, `netCents = 99_970n`, `sharesCents = [99_970n]`
- **AND** `'internal'` yields `feeCents = 0n`, `netCents = 100_000n`, `sharesCents = [100_000n]`.

#### Scenario: Unequal weights with exact remainder prefix allocation
- **GIVEN** `grossCents = 1_000n`, `tier = 'internal'` (`0n` bps), and `weights = [1n, 2n, 4n]` (sum `7n`)
- **WHEN** `allocateBpsSplit(1_000n, 'internal', [1n, 2n, 4n])` is called
- **THEN** `feeCents` is `0n` and `netCents` is `1_000n`
- **AND** base shares are `[142n, 285n, 571n]` (sum `998n`, remainder `2n`)
- **AND** `sharesCents` is `[143n, 286n, 571n]`
- **AND** `feeCents + 143n + 286n + 571n === 1_000n`.

#### Scenario: Zero gross cents produces all-zero allocation
- **GIVEN** `grossCents = 0n`, `tier = 'retail'`, and `weights = [3n, 7n]`
- **WHEN** `allocateBpsSplit(0n, 'retail', [3n, 7n])` is called
- **THEN** `feeCents` is `0n`, `netCents` is `0n`, and `sharesCents` is `[0n, 0n]`.

#### Scenario: Small gross amount where integer fee truncates to zero
- **GIVEN** `grossCents = 100n`, `tier = 'retail'` (`35n` bps), and `weights = [1n, 1n, 1n]`
- **WHEN** `allocateBpsSplit(100n, 'retail', [1n, 1n, 1n])` is called
- **THEN** `feeCents` is `(100n * 35n) / 10_000n === 0n`
- **AND** `netCents` is `100n`
- **AND** `sharesCents` is `[34n, 33n, 33n]`
- **AND** `feeCents + 34n + 33n + 33n === 100n`.

#### Scenario: Large bigint values exceeding IEEE-754 safe integer precision
- **GIVEN** `grossCents = 100_000_000_000_000_000_000_001n`, `tier = 'sovereign'` (`3n` bps), and `weights = [1n, 2n, 3n]`
- **WHEN** `allocateBpsSplit(grossCents, 'sovereign', [1n, 2n, 3n])` is called
- **THEN** `feeCents` equals `(grossCents * 3n) / 10_000n` with full `bigint` precision
- **AND** `netCents` equals `grossCents - feeCents`
- **AND** `feeCents + sum(sharesCents) === grossCents` holds exactly.

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1n`, `tier = 'plus'`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit(-1n, 'plus', [1n])` is called
- **THEN** the function throws an error rejecting negative `grossCents`.

#### Scenario: Reject empty weights array
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = []`
- **WHEN** `allocateBpsSplit(1_000n, 'prime', [])` is called
- **THEN** the function throws an error rejecting empty `weights`.

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1_000n`, `tier = 'prime'`, and `weights = [2n, 0n, 3n]` or `weights = [2n, -1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws an error rejecting any weight `<= 0n`.

#### Scenario: Reject unknown fee tier at runtime
- **GIVEN** `grossCents = 1_000n`, an invalid runtime tier `'vip' as FeeTier`, and `weights = [1n]`
- **WHEN** `allocateBpsSplit` is called
- **THEN** the function throws an error rejecting the unknown fee tier.
