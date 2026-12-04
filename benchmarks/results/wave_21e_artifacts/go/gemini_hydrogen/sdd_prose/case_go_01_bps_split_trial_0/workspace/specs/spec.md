# Specification: `bpssplit` — Basis-Points Fee & Pro-Rata Cent Allocator

## 1. Overview

The `bpssplit` Go package (Go 1.24+) provides exact integer basis-points (bps) fee deduction and pro-rata cent distribution across weighted recipients. All monetary calculations use `int64` integer arithmetic so that total cents are strictly conserved without floating-point rounding drift.

### Target Files
- `bpssplit/allocator.go`
- `bpssplit/allocator_test.go`

---

## 2. Public API Signatures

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

## 3. User Stories

### US-1: Basis-Points Fee Deduction by Tier
As a billing platform engineer, I want to deduct a tier-specific basis-points fee from a gross cent amount using exact integer division, so that fee calculations are deterministic and free of floating-point precision errors.

### US-2: Weighted Pro-Rata Net Distribution with Cent Conservation
As a settlement engineer, I want to split the net cent amount across positive integer weights and distribute any integer-division remainder one cent at a time to the leading indices, so that `FeeCents + sum(SharesCents) == grossCents` holds for every valid allocation.

### US-3: Strict Input Validation
As an API consumer, I want `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with descriptive errors, so that invalid financial instructions fail fast before ledger posting.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Mapping
- **WHEN** `AllocateBpsSplit` is called with `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, **THE SYSTEM SHALL** resolve the fee rate to `35`, `20`, `10`, `3`, or `0` basis points respectively via a deterministic lookup.

### REQ-2: Input Validation
- **WHEN** `grossCents < 0`, **THE SYSTEM SHALL** return a non-nil `error` and a zero-value `SplitAllocation`.
- **WHEN** `tier` is not one of the five defined `FeeTier` constants, **THE SYSTEM SHALL** return a non-nil `error` and a zero-value `SplitAllocation`.
- **WHEN** `weights` is nil or has length `0`, **THE SYSTEM SHALL** return a non-nil `error` and a zero-value `SplitAllocation`.
- **WHEN** any element `w` in `weights` satisfies `w <= 0`, **THE SYSTEM SHALL** return a non-nil `error` and a zero-value `SplitAllocation`.

### REQ-3: Exact Fee and Net Calculation
- **WHEN** inputs pass validation, **THE SYSTEM SHALL** compute `FeeCents = (grossCents * bps) / 10_000` using exact `int64` integer division (truncating toward zero) and `NetCents = grossCents - FeeCents`.

### REQ-4: Pro-Rata Share Calculation and Remainder Distribution
- **WHEN** computing `SharesCents` of length `len(weights)` from `NetCents` and `totalWeight = sum(weights)`, **THE SYSTEM SHALL** compute `base_i = (NetCents * weights[i]) / totalWeight` for each index `i`, compute `rem = NetCents - sum(base)`, and add `+1` cent to each index `0 <= i < rem`.

### REQ-5: Strict Cent Conservation Invariant
- **WHEN** `AllocateBpsSplit` returns a nil `error`, **THE SYSTEM SHALL** guarantee `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents`, with `len(SharesCents) == len(weights)` and every share `>= 0`.

---

## 5. Acceptance Scenarios

#### Scenario: Standard retail fee split with exact division
- **GIVEN** `grossCents = 100_000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1}`
- **WHEN** `AllocateBpsSplit(100_000, TierRetail, []int64{1, 1})` is called
- **THEN** it returns `error == nil`, `FeeCents = 350`, `NetCents = 99_650`, and `SharesCents = []int64{49_825, 49_825}`, satisfying `350 + 49_825 + 49_825 == 100_000`.

#### Scenario: Remainder cents distributed to prefix indices
- **GIVEN** `grossCents = 10_000`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10_000, TierInternal, []int64{1, 1, 1})` is called
- **THEN** `FeeCents = 0`, `NetCents = 10_000`, `base = [3333, 3333, 3333]`, `rem = 1`, and `SharesCents = []int64{3334, 3333, 3333}`, satisfying `sum(SharesCents) == 10_000`.

#### Scenario: Multi-cent remainder with unequal weights
- **GIVEN** `grossCents = 1_000`, `tier = TierSovereign` (3 bps), and `weights = []int64{2, 3, 4}`
- **WHEN** `AllocateBpsSplit(1_000, TierSovereign, []int64{2, 3, 4})` is called
- **THEN** `FeeCents = (1_000 * 3) / 10_000 = 0`, `NetCents = 1_000`, `totalWeight = 9`, `base = [222, 333, 444]`, `rem = 1`, and `SharesCents = []int64{223, 333, 444}`.

#### Scenario: TierPlus and TierPrime fee calculations
- **GIVEN** `grossCents = 50_000` and `weights = []int64{3, 7}`
- **WHEN** `AllocateBpsSplit` is called with `TierPlus` (20 bps) and separately with `TierPrime` (10 bps)
- **THEN** `TierPlus` yields `FeeCents = 100`, `NetCents = 49_900`, `SharesCents = []int64{14_970, 34_930}`; and `TierPrime` yields `FeeCents = 50`, `NetCents = 49_950`, `SharesCents = []int64{14_985, 34_965}`.

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0`, `tier = TierRetail`, and `weights = []int64{1, 2}`
- **WHEN** `AllocateBpsSplit(0, TierRetail, []int64{1, 2})` is called
- **THEN** it returns `error == nil`, `FeeCents = 0`, `NetCents = 0`, and `SharesCents = []int64{0, 0}`.

#### Scenario: Negative gross cents rejected
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Unknown fee tier rejected
- **GIVEN** `grossCents = 1_000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1_000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Empty or nil weights rejected
- **GIVEN** `grossCents = 1_000`, `tier = TierPrime`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1_000, TierPrime, weights)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `grossCents = 1_000`, `tier = TierPlus`, and `weights = []int64{2, 0}` or `[]int64{2, -1}`
- **WHEN** `AllocateBpsSplit(1_000, TierPlus, weights)` is called
- **THEN** it returns a non-nil `error`.
