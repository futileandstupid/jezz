# Specification: Basis-Point Fee and Pro-Rata Cent Split Allocator (`bpssplit`)

## 1. Overview

This specification defines the Go package `bpssplit` (targeting Go 1.24+), implemented in `bpssplit/allocator.go` and verified by `bpssplit/allocator_test.go`. The package computes exact, integer-only basis-point (bps) fee deductions and pro-rata cent allocations across weighted recipients while strictly conserving total cents.

## 2. Public API Contract

All package paths, type names, constant names, struct field names, and function signatures below are authoritative and MUST be preserved verbatim.

- **Package**: `bpssplit`
- **Implementation File**: `bpssplit/allocator.go`
- **Test File**: `bpssplit/allocator_test.go`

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

## 3. Persona User Stories

### US-1: Basis-Point Fee Calculation by Tier
As a **payment settlement engineer**, I want to deduct a tier-specific basis-point fee from a gross cent amount using exact integer arithmetic, so that fee calculations never suffer from floating-point rounding drift.

### US-2: Deterministic Pro-Rata Cent Distribution
As a **marketplace ledger developer**, I want to split the post-fee net cent amount across weighted recipients with deterministic remainder distribution, so that every cent of the original gross amount is strictly conserved (`FeeCents + sum(SharesCents) == grossCents`).

### US-3: Strict Input Validation
As a **financial platform operator**, I want invalid inputs (negative gross amounts, unrecognized fee tiers, empty weight slices, or non-positive weights) to return descriptive Go `error` values, so that malformed settlement requests fail fast without corrupting ledger balances.

## 4. EARS Requirements

### 4.1 Fee Tier Resolution
- **REQ-01**: THE SYSTEM SHALL map each supported `FeeTier` constant to its basis-point rate using a lookup table:
  - `TierRetail` (`"retail"`) -> `35` bps
  - `TierPlus` (`"plus"`) -> `20` bps
  - `TierPrime` (`"prime"`) -> `10` bps
  - `TierSovereign` (`"sovereign"`) -> `3` bps
  - `TierInternal` (`"internal"`) -> `0` bps
- **REQ-02**: WHEN `AllocateBpsSplit` is called with a `tier` not present in the supported `FeeTier` lookup table, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.

### 4.2 Input Validation
- **REQ-03**: WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-04**: WHEN `len(weights) == 0` (either `nil` or empty slice), THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-05**: WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.

### 4.3 Exact Integer Arithmetic & Conservation
- **REQ-06**: THE SYSTEM SHALL perform all monetary and weight computations exclusively with exact `int64` integer arithmetic and SHALL NOT use floating-point types (`float32`, `float64`).
- **REQ-07**: WHEN inputs are valid, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` using integer division.
- **REQ-08**: WHEN inputs are valid, THE SYSTEM SHALL compute `NetCents = grossCents - FeeCents`.
- **REQ-09**: WHEN inputs are valid, THE SYSTEM SHALL compute `totalWeight = sum(weights)` and, for each index `i` in `0 .. len(weights)-1`, compute `base[i] = (NetCents * weights[i]) / totalWeight`.
- **REQ-10**: WHEN inputs are valid, THE SYSTEM SHALL compute `rem = NetCents - sum(base)` and assign `SharesCents[i] = base[i] + 1` for all prefix indices `0 <= i < rem`, and `SharesCents[i] = base[i]` for all indices `i >= rem`.
- **REQ-11**: WHEN inputs are valid, THE SYSTEM SHALL guarantee `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-12**: WHEN `grossCents == 0` and `tier` and `weights` are valid, THE SYSTEM SHALL return `FeeCents == 0`, `NetCents == 0`, and `SharesCents` of length `len(weights)` with all elements equal to `0`.

### 4.4 Verification & Code Quality
- **REQ-13**: THE SYSTEM SHALL target Go 1.24+, return explicit `error` values without discarding errors via `_`, and include a comprehensive `bpssplit/allocator_test.go` test suite covering all tiers, remainder distribution, conservation invariants, boundary values, and error paths.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with exact pro-rata split and remainder distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** no error is returned
- **AND** `FeeCents == 35` (`(10000 * 35) / 10000`)
- **AND** `NetCents == 9965` (`10000 - 35`)
- **AND** base shares are `[3321, 3321, 3321]` with `rem == 2`
- **AND** `SharesCents` equals `[]int64{3322, 3322, 3321}`
- **AND** `FeeCents + sum(SharesCents) == 10000`

#### Scenario: Internal tier with zero fee and unequal weights
- **GIVEN** `grossCents = 100`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 2, 3}`
- **WHEN** `AllocateBpsSplit(100, TierInternal, []int64{1, 2, 3})` is called
- **THEN** no error is returned
- **AND** `FeeCents == 0`
- **AND** `NetCents == 100`
- **AND** base shares are `[16, 33, 50]` with `rem == 1`
- **AND** `SharesCents` equals `[]int64{17, 33, 50}`
- **AND** `FeeCents + sum(SharesCents) == 100`

#### Scenario: All supported fee tiers apply exact basis-point integer truncation
- **GIVEN** `grossCents = 100000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for each of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`
- **THEN** `FeeCents` equals `350`, `200`, `100`, `30`, and `0` respectively
- **AND** `NetCents` equals `99650`, `99800`, `99900`, `99970`, and `100000` respectively
- **AND** `SharesCents` equals `[]int64{NetCents}` in each case

#### Scenario: Zero gross amount with valid tier and weights
- **GIVEN** `grossCents = 0`, `tier = TierPlus`, and `weights = []int64{2, 3}`
- **WHEN** `AllocateBpsSplit(0, TierPlus, []int64{2, 3})` is called
- **THEN** no error is returned
- **AND** `FeeCents == 0`, `NetCents == 0`, and `SharesCents` equals `[]int64{0, 0}`

#### Scenario: Negative grossCents is rejected
- **GIVEN** `grossCents = -1`, `tier = TierPrime`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierPrime, []int64{1})` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is its zero value

#### Scenario: Unknown fee tier is rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is its zero value

#### Scenario: Empty or nil weights slice is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1000, TierSovereign, weights)` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is its zero value

#### Scenario: Zero or negative weight element is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierRetail`, and `weights = []int64{5, 0}` or `[]int64{5, -2}`
- **WHEN** `AllocateBpsSplit(1000, TierRetail, weights)` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is its zero value
