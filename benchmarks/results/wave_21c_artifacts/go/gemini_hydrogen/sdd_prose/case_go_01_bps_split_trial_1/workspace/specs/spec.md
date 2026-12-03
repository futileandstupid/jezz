# Specification: `bpssplit` — Basis-Point Fee & Pro-Rata Cent Allocator

## Overview

The `bpssplit` Go package (targeting Go 1.24+) provides exact integer arithmetic for deducting a tier-based basis-point (`bps`) fee from a gross cent amount and distributing the remaining net cents across weighted participants without floating-point rounding or cent loss.

---

## Public API & Package Layout

- **Package**: `bpssplit`
- **Files**:
  - `bpssplit/allocator.go`
  - `bpssplit/allocator_test.go`

### Exact Public Signatures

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

---

## User Stories

### US-1: Tiered Basis-Point Fee Deduction
As a treasury settlement engineer, I want to deduct a deterministic basis-point fee based on a customer's `FeeTier` using exact `int64` arithmetic, so that fee calculations never suffer from floating-point precision drift.

### US-2: Conservation-Guaranteed Pro-Rata Distribution
As a ledger reconciliation engineer, I want net cents to be split across positive integer weights with any remainder cents deterministically assigned to the prefix indices, so that `FeeCents + sum(SharesCents) == grossCents` always holds.

### US-3: Strict Input Validation
As an API consumer, I want `AllocateBpsSplit` to return descriptive errors on negative amounts, unknown fee tiers, empty weights, or non-positive weights, so that invalid settlement instructions fail fast before ledger posting.

---

## Functional Requirements (EARS)

- **REQ-1 (Fee Tier Mapping)**: WHEN `AllocateBpsSplit` is called with a recognized `FeeTier`, THE SYSTEM SHALL resolve the basis points (`bps`) using a deterministic lookup mapping: `TierRetail` (`"retail"`) -> `35`, `TierPlus` (`"plus"`) -> `20`, `TierPrime` (`"prime"`) -> `10`, `TierSovereign` (`"sovereign"`) -> `3`, and `TierInternal` (`"internal"`) -> `0`.
- **REQ-2 (Exact Fee & Net Calculation)**: WHEN `grossCents >= 0` and `tier` is valid, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` integer division without floating-point arithmetic.
- **REQ-3 (Exact Pro-Rata Base & Prefix Remainder Distribution)**: WHEN `weights` is non-empty and all elements satisfy `weights[i] > 0`, THE SYSTEM SHALL compute `totalWeight = sum(weights)`, `base_i = (NetCents * weights[i]) / totalWeight` for each index `i`, and `rem = NetCents - sum(base)`, and SHALL add `+1` cent to `SharesCents[i]` for each prefix index `0 <= i < rem` so that `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-4 (Negative Gross Cents Rejection)**: WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-5 (Unknown Fee Tier Rejection)**: WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-6 (Empty Weights Rejection)**: WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-7 (Non-Positive Weight Rejection)**: WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-8 (Zero Gross Cents Handling)**: WHEN `grossCents == 0` with a valid `tier` and valid `weights`, THE SYSTEM SHALL return `FeeCents = 0`, `NetCents = 0`, and `SharesCents` of length `len(weights)` filled with `0` and a `nil` error.

---

## Acceptance Scenarios

#### Scenario: Standard retail fee and even pro-rata split without remainder
- **GIVEN** `grossCents = 100_000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1}`
- **WHEN** `AllocateBpsSplit(100_000, TierRetail, []int64{1, 1})` is called
- **THEN** it returns `FeeCents = 350`, `NetCents = 99_650`, `SharesCents = []int64{49_825, 49_825}`, and `err = nil`, satisfying `FeeCents + sum(SharesCents) == 100_000`.

#### Scenario: Pro-rata split with remainder distributed to prefix indices
- **GIVEN** `grossCents = 10_000`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10_000, TierInternal, []int64{1, 1, 1})` is called
- **THEN** `FeeCents = 0`, `NetCents = 10_000`, `base_i = 3_333` for each index, `rem = 1`, and `SharesCents = []int64{3_334, 3_333, 3_333}` with `err = nil`, conserving `FeeCents + sum(SharesCents) == 10_000`.

#### Scenario: Weighted split with multiple remainder cents across prefix indices
- **GIVEN** `grossCents = 1_000`, `tier = TierPrime` (10 bps), and `weights = []int64{2, 3, 2}` (`sum(weights) = 7`)
- **WHEN** `AllocateBpsSplit(1_000, TierPrime, []int64{2, 3, 2})` is called
- **THEN** `FeeCents = 1`, `NetCents = 999`, `base = [285, 428, 285]` (sum `998`), `rem = 1`, and `SharesCents = []int64{286, 428, 285}` with `err = nil`.

#### Scenario: All supported fee tiers compute exact basis points
- **GIVEN** `grossCents = 10_000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for each tier `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`
- **THEN** `FeeCents` equals `35`, `20`, `10`, `3`, and `0` respectively, and `NetCents` equals `grossCents - FeeCents`.

#### Scenario: Zero gross cents produces zero-valued shares
- **GIVEN** `grossCents = 0`, `tier = TierPlus`, and `weights = []int64{3, 7}`
- **WHEN** `AllocateBpsSplit(0, TierPlus, []int64{3, 7})` is called
- **THEN** it returns `FeeCents = 0`, `NetCents = 0`, `SharesCents = []int64{0, 0}`, and `err = nil`.

#### Scenario: Negative gross cents returns error
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Unknown fee tier returns error
- **GIVEN** `grossCents = 10_000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(10_000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Empty or nil weights returns error
- **GIVEN** `grossCents = 10_000`, `tier = TierRetail`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(10_000, TierRetail, weights)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Zero or negative weight returns error
- **GIVEN** `grossCents = 10_000`, `tier = TierRetail`, and `weights = []int64{5, 0}` or `[]int64{5, -2}`
- **WHEN** `AllocateBpsSplit(10_000, TierRetail, weights)` is called
- **THEN** it returns a non-nil `error`.
