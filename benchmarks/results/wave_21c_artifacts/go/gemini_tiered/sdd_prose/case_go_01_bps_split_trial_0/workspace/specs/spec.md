# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Overview

This specification defines the Go package `bpssplit`, implemented in `bpssplit/allocator.go` with unit tests in `bpssplit/allocator_test.go`, targeting Go 1.24+. The package computes exact, integer-only basis-point (bps) fee deductions and deterministic pro-rata cent allocations across weighted recipients, strictly conserving total cents with zero floating-point arithmetic.

## 2. Exact Public API Signatures

### Package & Files
- Package name: `bpssplit`
- Implementation file: `bpssplit/allocator.go`
- Test file: `bpssplit/allocator_test.go`

### Types, Constants, and Functions
```go
package bpssplit

type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

### Fee Tier Schedule (Lookup Table)
| Constant | String Value | Basis Points (`int64`) |
| --- | --- | --- |
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

## 3. Persona User Stories

- **US-1 (Fee Deduction):** As a payment settlement engineer, I want to deduct a tier-based basis-point fee from a gross amount in integer cents using exact `int64` arithmetic, so that fee calculations are deterministic and free of floating-point rounding errors.
- **US-2 (Pro-Rata Allocation & Cent Conservation):** As a treasury ledger operator, I want the net amount after fees to be split pro-rata across positive integer weights with any remainder cents distributed deterministically as `+1` cent to prefix indices `0 .. rem - 1`, so that `FeeCents + sum(SharesCents) == grossCents` always holds.
- **US-3 (Input Validation & Fault Reporting):** As a backend service integrator, I want `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with descriptive `error` values, so that invalid settlement requests fail fast without corrupting financial ledgers.
- **US-4 (Verification & Regression Safety):** As a QA and reliability engineer, I want comprehensive Go unit tests in `bpssplit/allocator_test.go` covering all fee tiers, remainder distribution, zero-cent edge cases, and invalid inputs, so that conservation invariants and error contracts are continuously verified.

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Input Validation
- **REQ-VAL-01:** WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-02:** WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-03:** WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-04:** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.

### 4.2 Fee & Net Calculation
- **REQ-FEE-01:** WHEN all inputs are valid, THE SYSTEM SHALL resolve the fee basis points `bps` for `tier` via a lookup table mapping `FeeTier` to `int64` (`TierRetail: 35`, `TierPlus: 20`, `TierPrime: 10`, `TierSovereign: 3`, `TierInternal: 0`).
- **REQ-FEE-02:** WHEN all inputs are valid, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` using exact `int64` integer arithmetic.
- **REQ-FEE-03:** WHEN all inputs are valid, THE SYSTEM SHALL compute `NetCents = grossCents - FeeCents` using exact `int64` integer arithmetic.

### 4.3 Pro-Rata Split & Remainder Distribution
- **REQ-SPLIT-01:** WHEN all inputs are valid, THE SYSTEM SHALL compute `totalWeight = sum(weights)` as `int64` and compute each recipient's base share as `base_i = (NetCents * weights[i]) / totalWeight` using exact `int64` integer division.
- **REQ-SPLIT-02:** WHEN all inputs are valid, THE SYSTEM SHALL compute the remainder `rem = NetCents - sum(base)` and distribute `+1` cent to each prefix index `i` in `0 <= i < rem`, producing `SharesCents` of length `len(weights)`.
- **REQ-SPLIT-03:** THE SYSTEM SHALL strictly preserve the conservation invariants `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents` for every valid invocation.
- **REQ-SPLIT-04:** WHEN `grossCents == 0` and `tier` and `weights` are valid, THE SYSTEM SHALL succeed and return `FeeCents == 0`, `NetCents == 0`, and `SharesCents` filled with `0` of length `len(weights)`.

### 4.4 Engineering & Governance Constraints
- **REQ-GOV-01:** THE SYSTEM SHALL NOT use floating-point types (`float32`, `float64`) anywhere in fee or split calculations.
- **REQ-GOV-02:** THE SYSTEM SHALL NOT mutate the caller's `weights` slice.
- **REQ-GOV-03:** THE SYSTEM SHALL NOT discard errors via `_` and SHALL target Go 1.24+.
- **REQ-GOV-04:** THE SYSTEM SHALL include unit tests in `bpssplit/allocator_test.go` verifying all tiers, exact arithmetic, remainder distribution, zero gross amount, single and multiple weights, and all error conditions.

## 5. Acceptance Criteria (Scenarios)

#### Scenario: Retail tier fee and pro-rata split with remainder distribution
- **GIVEN** `grossCents = 100000`, `tier = TierRetail` (`35` bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(100000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** no error is returned
- **AND** `FeeCents == 350` (`(100000 * 35) / 10_000`)
- **AND** `NetCents == 99650` (`100000 - 350`)
- **AND** base shares are `33216` each (`sum(base) == 99648`, `rem == 2`)
- **AND** `SharesCents` is `[]int64{33217, 33217, 33216}`
- **AND** `FeeCents + sum(SharesCents) == 100000`

#### Scenario: All five fee tiers apply exact basis-point rates
- **GIVEN** `grossCents = 100000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for each tier: `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`
- **THEN** the returned `(FeeCents, NetCents, SharesCents)` values are:
  - `TierRetail`: `(350, 99650, [99650])`
  - `TierPlus`: `(200, 99800, [99800])`
  - `TierPrime`: `(100, 99900, [99900])`
  - `TierSovereign`: `(30, 99970, [99970])`
  - `TierInternal`: `(0, 100000, [100000])`
- **AND** `FeeCents + sum(SharesCents) == 100000` in every case

#### Scenario: Unequal weights with prefix remainder distribution
- **GIVEN** `grossCents = 100`, `tier = TierInternal` (`0` bps), and `weights = []int64{2, 3, 2}`
- **WHEN** `AllocateBpsSplit(100, TierInternal, []int64{2, 3, 2})` is called
- **THEN** no error is returned
- **AND** `FeeCents == 0` and `NetCents == 100`
- **AND** base shares are `[28, 42, 28]` (`sum(base) == 98`, `rem == 2`)
- **AND** `+1` cent is added to indices `0` and `1`, yielding `SharesCents == []int64{29, 43, 28}`
- **AND** `FeeCents + sum(SharesCents) == 100`

#### Scenario: Small gross amount where integer fee truncates to zero
- **GIVEN** `grossCents = 10`, `tier = TierRetail` (`35` bps), and `weights = []int64{1, 2}`
- **WHEN** `AllocateBpsSplit(10, TierRetail, []int64{1, 2})` is called
- **THEN** no error is returned
- **AND** `FeeCents == 0` (`(10 * 35) / 10_000 == 0`)
- **AND** `NetCents == 10`
- **AND** `SharesCents == []int64{4, 6}` (`base = [3, 6]`, `rem = 1`, `+1` at index `0`)
- **AND** `FeeCents + sum(SharesCents) == 10`

#### Scenario: Zero gross amount
- **GIVEN** `grossCents = 0`, `tier = TierPlus`, and `weights = []int64{5, 10}`
- **WHEN** `AllocateBpsSplit(0, TierPlus, []int64{5, 10})` is called
- **THEN** no error is returned
- **AND** `FeeCents == 0`, `NetCents == 0`, and `SharesCents == []int64{0, 0}`

#### Scenario: Reject negative grossCents
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** a non-nil error is returned and `SplitAllocation` is its zero value

#### Scenario: Reject unknown fee tier
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** a non-nil error is returned and `SplitAllocation` is its zero value

#### Scenario: Reject empty or nil weights
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1000, TierPrime, weights)` is called
- **THEN** a non-nil error is returned and `SplitAllocation` is its zero value

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{2, 0, 3}` or `[]int64{2, -1, 3}`
- **WHEN** `AllocateBpsSplit(1000, TierSovereign, weights)` is called
- **THEN** a non-nil error is returned and `SplitAllocation` is its zero value
