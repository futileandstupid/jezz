# Specification: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Overview

This specification defines the Go package `bpssplit`, implemented in `bpssplit/allocator.go` and verified in `bpssplit/allocator_test.go` (targeting Go 1.24+). The package computes exact basis-point (bps) fees by fee tier and performs deterministic, cent-conserving pro-rata splits across weighted recipients using strictly `int64` integer arithmetic.

## 2. Public API & Package Contract

### Package & File Paths
- Package name: `bpssplit`
- Implementation file: `bpssplit/allocator.go`
- Test file: `bpssplit/allocator_test.go`

### Exported Types, Constants, and Functions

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

### Tier Basis-Point Schedule (Lookup Table)

| Constant | String Value | Fee Rate (bps) |
|---|---|---|
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

## 3. User Stories

### US-1: Deterministic Basis-Point Fee Deduction
As a **settlement engineer**, I want to deduct a tier-specific basis-point fee from a gross amount in integer cents using exact `int64` arithmetic, so that fee calculations never suffer from floating-point rounding drift.

### US-2: Cent-Conserving Pro-Rata Split Allocation
As a **treasury analyst**, I want the net amount after fees to be split across weighted recipients with any undivided remainder cents deterministically assigned to the prefix recipients (`0 .. rem - 1`), so that `FeeCents + sum(SharesCents) == grossCents` always holds.

### US-3: Strict Input Validation and Explicit Error Reporting
As a **platform integrator**, I want `AllocateBpsSplit` to reject negative gross amounts, unrecognized fee tiers, empty weight slices, and non-positive weights with descriptive Go `error` values, so that malformed settlement requests fail fast and safely.

## 4. Requirements (EARS)

- **REQ-001 (Exact Fee Calculation):** WHEN `AllocateBpsSplit` is called with valid `grossCents`, `tier`, and `weights`, THE SYSTEM SHALL look up `bps` from a tier lookup table and compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` integer arithmetic without any floating-point operations.
- **REQ-002 (Base Pro-Rata Shares):** WHEN `NetCents` is split across `weights`, THE SYSTEM SHALL compute `totalWeight = sum(weights)` and each recipient's base share as `base_i = (NetCents * weights[i]) / totalWeight` using exact `int64` integer division.
- **REQ-003 (Prefix Remainder Distribution):** WHEN `rem = NetCents - sum(base)` is greater than zero, THE SYSTEM SHALL add `+1` cent to each share at prefix indices `0 .. rem - 1` so that `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-004 (Zero Gross Amount):** WHEN `grossCents == 0` and `tier` and `weights` are valid, THE SYSTEM SHALL return `FeeCents = 0`, `NetCents = 0`, `SharesCents` of length `len(weights)` filled with `0`, and `nil` error.
- **REQ-005 (Negative Gross Validation):** WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-006 (Unknown Tier Validation):** WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-007 (Empty Weights Validation):** WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-008 (Non-Positive Weight Validation):** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-009 (Immutability of Input Slice):** WHEN `AllocateBpsSplit` executes, THE SYSTEM SHALL NOT mutate the caller-supplied `weights` slice.
- **REQ-010 (Verification Suite):** THE SYSTEM SHALL provide unit tests in `bpssplit/allocator_test.go` covering all five fee tiers, exact and remainder-bearing pro-rata splits, zero gross amount, single-recipient splits, conservation invariants, and all validation error conditions.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and pro-rata split with prefix remainder distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** `err` is `nil`, `FeeCents` is `35`, `NetCents` is `9965`, `SharesCents` is `[]int64{3322, 3322, 3321}` (since `base = [3321, 3321, 3321]` and `rem = 2` adds `+1` to indices `0` and `1`), and `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: All supported fee tiers apply exact basis-point rates
- **GIVEN** `grossCents = 100000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`
- **THEN** `FeeCents` equals `350`, `200`, `100`, `30`, and `0` respectively, `NetCents` equals `grossCents - FeeCents`, `SharesCents` equals `[]int64{NetCents}`, and `err` is `nil`.

#### Scenario: Weighted split with uneven weights and remainder
- **GIVEN** `grossCents = 1000`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 2, 3}`
- **WHEN** `AllocateBpsSplit(1000, TierInternal, []int64{1, 2, 3})` is called
- **THEN** `err` is `nil`, `FeeCents` is `0`, `NetCents` is `1000`, `base` is `[166, 333, 500]` (`sum = 999`, `rem = 1`), `SharesCents` is `[]int64{167, 333, 500}`, and `FeeCents + sum(SharesCents) == 1000`.

#### Scenario: Zero gross amount produces zeroed allocation
- **GIVEN** `grossCents = 0`, `tier = TierPrime`, and `weights = []int64{2, 5}`
- **WHEN** `AllocateBpsSplit(0, TierPrime, []int64{2, 5})` is called
- **THEN** `err` is `nil`, `FeeCents` is `0`, `NetCents` is `0`, and `SharesCents` is `[]int64{0, 0}`.

#### Scenario: Negative grossCents is rejected
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** a non-nil `error` is returned and the returned `SplitAllocation` is the zero value.

#### Scenario: Unknown fee tier is rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** a non-nil `error` is returned and the returned `SplitAllocation` is the zero value.

#### Scenario: Empty or nil weights slice is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1000, TierPlus, weights)` is called
- **THEN** a non-nil `error` is returned and the returned `SplitAllocation` is the zero value.

#### Scenario: Zero or negative weight is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{3, 0, 2}` or `[]int64{3, -1}`
- **WHEN** `AllocateBpsSplit(1000, TierSovereign, weights)` is called
- **THEN** a non-nil `error` is returned and the returned `SplitAllocation` is the zero value.
