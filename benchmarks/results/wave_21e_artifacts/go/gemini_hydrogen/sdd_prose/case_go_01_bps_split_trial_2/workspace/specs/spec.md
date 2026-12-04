# Specification: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Overview

The `bpssplit` Go package (`bpssplit/allocator.go` and `bpssplit/allocator_test.go`, targeting Go 1.24+) provides deterministic, exact integer (`int64`) financial calculation for deducting a basis-point (bps) fee from a gross amount in cents and distributing the remaining net cents across weighted recipients without floating-point arithmetic or cent loss.

## 2. Public API & Exact Signatures

Package: `bpssplit`
Files:
- `bpssplit/allocator.go`
- `bpssplit/allocator_test.go`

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

## 3. User Stories

- **US-1 (Treasury & Settlement Engineer):** As a settlement engineer, I want to deduct a tier-based basis-point fee from a gross cent amount using exact `int64` arithmetic, so that fee calculations never suffer from floating-point rounding drift.
- **US-2 (Platform Billing Developer):** As a billing developer, I want to split the net cents across multiple weighted recipients with deterministic prefix remainder distribution, so that `FeeCents + sum(SharesCents) == grossCents` always holds.
- **US-3 (API & Risk Maintainer):** As a risk maintainer, I want `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with explicit descriptive errors, so that invalid settlement instructions fail fast.

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `AllocateBpsSplit` is called with a `FeeTier`, THE SYSTEM SHALL map `TierRetail` to `35` bps, `TierPlus` to `20` bps, `TierPrime` to `10` bps, `TierSovereign` to `3` bps, and `TierInternal` to `0` bps via a lookup table.
- **REQ-2 (Input Validation - Gross Amount):** WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-3 (Input Validation - Fee Tier):** WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-4 (Input Validation - Weights):** WHEN `len(weights) == 0` or any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-5 (Exact Fee & Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` integer arithmetic without floating-point operations.
- **REQ-6 (Pro-Rata Base & Prefix Remainder Distribution):** WHEN inputs are valid, THE SYSTEM SHALL compute `base_i = (NetCents * weights[i]) / sum(weights)` for each index `i`, compute `rem = NetCents - sum(base)`, and add `+1` cent to `SharesCents[i]` for prefix indices `0 .. rem - 1` so that `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-7 (Zero Gross Handling):** WHEN `grossCents == 0` and `tier` and `weights` are valid, THE SYSTEM SHALL return `FeeCents == 0`, `NetCents == 0`, and `SharesCents` of length `len(weights)` with all elements equal to `0` and a `nil` error.
- **REQ-8 (Verification Suite):** THE SYSTEM SHALL include `bpssplit/allocator_test.go` covering all fee tiers, zero gross amounts, exact pro-rata splits, prefix remainder distribution, conservation invariant checks, and all invalid-input error paths.

## 5. Acceptance Scenarios

#### Scenario: Retail fee and equal split with remainder
GIVEN `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
WHEN `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
THEN `err` is `nil`
AND `FeeCents` is `35` (`(10000 * 35) / 10000`)
AND `NetCents` is `9965` (`10000 - 35`)
AND `base_i` is `3321` (`9965 / 3`) with `rem = 2`
AND `SharesCents` is `[]int64{3322, 3322, 3321}`
AND `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: Internal tier with zero fee and weighted split
GIVEN `grossCents = 100`, `tier = TierInternal` (0 bps), and `weights = []int64{2, 3}`
WHEN `AllocateBpsSplit(100, TierInternal, []int64{2, 3})` is called
THEN `err` is `nil`
AND `FeeCents` is `0`
AND `NetCents` is `100`
AND `SharesCents` is `[]int64{40, 60}`.

#### Scenario: Zero gross cents with valid tier and weights
GIVEN `grossCents = 0`, `tier = TierPrime`, and `weights = []int64{1, 2}`
WHEN `AllocateBpsSplit(0, TierPrime, []int64{1, 2})` is called
THEN `err` is `nil`
AND `FeeCents` is `0`
AND `NetCents` is `0`
AND `SharesCents` is `[]int64{0, 0}`.

#### Scenario: Negative gross cents rejected
GIVEN `grossCents = -1`, `tier = TierPlus`, and `weights = []int64{1}`
WHEN `AllocateBpsSplit(-1, TierPlus, []int64{1})` is called
THEN `err` is non-nil.

#### Scenario: Unknown fee tier rejected
GIVEN `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1, 2}`
WHEN `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1, 2})` is called
THEN `err` is non-nil.

#### Scenario: Empty weights slice rejected
GIVEN `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{}`
WHEN `AllocateBpsSplit(1000, TierSovereign, []int64{})` is called
THEN `err` is non-nil.

#### Scenario: Non-positive weight rejected
GIVEN `grossCents = 1000`, `tier = TierRetail`, and `weights = []int64{2, 0, 1}` (or `{2, -1}`)
WHEN `AllocateBpsSplit` is called with those arguments
THEN `err` is non-nil.
