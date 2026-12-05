# Specification: `bpssplit` — Exact Basis-Points Fee & Pro-Rata Split Allocator

## 1. Overview

The `bpssplit` Go package (targeting Go 1.24+) provides exact integer-arithmetic monetary fee deduction (in basis points) and weighted pro-rata distribution of net cents across one or more recipients. All calculations use `int64` arithmetic without floating-point operations so that total cents are strictly conserved (`FeeCents + sum(SharesCents) == grossCents`).

## 2. Package & Public API Signatures

### Files
- `bpssplit/allocator.go`
- `bpssplit/allocator_test.go`

### Package Declaration
```go
package bpssplit
```

### Public Types, Constants, and Functions
```go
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

## 3. User Stories

### US-1: Fee-Tiered Basis-Points Deduction
As a settlement engineer, I want to deduct a tier-based basis-points fee from a gross amount in integer cents using a lookup table, so that platform fees are computed deterministically without floating-point rounding drift.

### US-2: Exact Weighted Pro-Rata Net Distribution
As a ledger developer, I want to split the net amount across weighted recipients with any integer division remainder distributed deterministically (+1 cent to prefix indices `0 .. rem - 1`), so that `FeeCents + sum(SharesCents) == grossCents` always holds.

### US-3: Defensive Input Validation
As an API consumer, I want `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with descriptive errors, so that invalid financial instructions never produce corrupt allocations.

## 4. EARS Functional & Non-Functional Requirements

- **REQ-001 (Fee Tier Lookup Table)**: THE SYSTEM SHALL map each supported `FeeTier` to its basis-points rate via a lookup table: `TierRetail` = `35`, `TierPlus` = `20`, `TierPrime` = `10`, `TierSovereign` = `3`, and `TierInternal` = `0`.
- **REQ-002 (Exact Fee Calculation)**: WHEN `AllocateBpsSplit` receives valid inputs, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` arithmetic without floating-point operations.
- **REQ-003 (Exact Base Pro-Rata Shares)**: WHEN `AllocateBpsSplit` receives valid inputs, THE SYSTEM SHALL compute `totalWeight = sum(weights)` and, for each index `i` in `0 .. len(weights)-1`, compute `base[i] = (NetCents * weights[i]) / totalWeight` using exact `int64` arithmetic.
- **REQ-004 (Deterministic Remainder Distribution)**: WHEN `rem = NetCents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to `SharesCents[i]` for each prefix index `i` in `0 .. rem-1` so that `sum(SharesCents) == NetCents`.
- **REQ-005 (Strict Cent Conservation)**: WHEN `AllocateBpsSplit` succeeds, THE SYSTEM SHALL guarantee `FeeCents + sum(SharesCents) == grossCents`, `len(SharesCents) == len(weights)`, and every element of `SharesCents` is non-negative.
- **REQ-006 (Zero Gross Amount Handling)**: WHEN `grossCents == 0` with a valid `tier` and valid `weights`, THE SYSTEM SHALL return `FeeCents == 0`, `NetCents == 0`, `SharesCents` of length `len(weights)` filled with `0`, and `nil` error.
- **REQ-007 (Negative Gross Rejection)**: WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-008 (Unknown Tier Rejection)**: WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-009 (Empty Weights Rejection)**: WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-010 (Non-Positive Weight Rejection)**: WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-011 (Go 1.24+ & Test Coverage)**: THE SYSTEM SHALL target Go 1.24+, return explicit `error` values without discarding errors, and provide comprehensive unit tests in `bpssplit/allocator_test.go` covering all tiers, remainder distribution, edge cases, conservation invariants, and invalid inputs.

## 5. Acceptance Criteria (Scenarios)

#### Scenario: Retail tier split with remainder distributed to prefix indices
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `35` (`(10000 * 35) / 10000`)
- **AND** `NetCents` is `9965` (`10000 - 35`)
- **AND** base shares are `[3321, 3321, 3321]` with `rem = 2`
- **AND** `SharesCents` is `[]int64{3322, 3322, 3321}`
- **AND** `FeeCents + sum(SharesCents) == 10000`

#### Scenario: All five fee tiers apply exact basis-points rates
- **GIVEN** `grossCents = 100000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for each tier: `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`
- **THEN** `FeeCents` is `350`, `200`, `100`, `30`, and `0` respectively
- **AND** `NetCents` is `99650`, `99800`, `99900`, `99970`, and `100000` respectively
- **AND** `SharesCents` equals `[]int64{NetCents}` with `err == nil`

#### Scenario: Weighted pro-rata split with unequal weights and zero remainder
- **GIVEN** `grossCents = 10000`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 3, 6}`
- **WHEN** `AllocateBpsSplit(10000, TierInternal, []int64{1, 3, 6})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `0`, `NetCents` is `10000`, and `SharesCents` is `[]int64{1000, 3000, 6000}`

#### Scenario: Zero gross amount with valid tier and weights
- **GIVEN** `grossCents = 0`, `tier = TierPrime`, and `weights = []int64{2, 5}`
- **WHEN** `AllocateBpsSplit(0, TierPrime, []int64{2, 5})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `0`, `NetCents` is `0`, and `SharesCents` is `[]int64{0, 0}`

#### Scenario: Sub-basis-point fee truncation
- **GIVEN** `grossCents = 100`, `tier = TierSovereign` (3 bps), and `weights = []int64{1, 2}`
- **WHEN** `AllocateBpsSplit(100, TierSovereign, []int64{1, 2})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `0` (`(100 * 3) / 10000`)
- **AND** `NetCents` is `100`
- **AND** `SharesCents` is `[]int64{34, 66}` (`base = [33, 66]`, `rem = 1` added to index `0`)
- **AND** `FeeCents + sum(SharesCents) == 100`

#### Scenario: Negative grossCents rejected
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is the zero value

#### Scenario: Unknown FeeTier rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is the zero value

#### Scenario: Empty or nil weights rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is the zero value

#### Scenario: Zero or negative weight rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{5, 0}` or `[]int64{5, -2}`
- **WHEN** `AllocateBpsSplit` is called
- **THEN** a non-nil `error` is returned and `SplitAllocation` is the zero value
