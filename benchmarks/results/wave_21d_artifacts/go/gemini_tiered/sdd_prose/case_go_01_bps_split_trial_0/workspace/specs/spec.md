# Specification: Basis-Point Fee Deduction and Pro-Rata Cent Split (`bpssplit`)

## 1. Overview

This specification defines the Go package `bpssplit` (targeting Go 1.24+), implemented in `bpssplit/allocator.go` and verified in `bpssplit/allocator_test.go`. The package deducts a tier-based basis-point (bps) fee from a gross monetary amount in integer cents and allocates the remaining net cents across weighted recipients using exact `int64` arithmetic with deterministic prefix remainder distribution, strictly conserving total cents.

## 2. Public API Contract

All package paths, type names, constant names and values, struct fields, and function signatures below are normative:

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

### Fee Tier Schedule

| Constant | String Value | Basis Points (`bps`) |
| --- | --- | --- |
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

### Exact Arithmetic Formula

All calculations MUST use exact `int64` integer arithmetic (zero floating-point operations):

1. `FeeCents = (grossCents * bps) / 10_000`
2. `NetCents = grossCents - FeeCents`
3. `totalWeight = sum(weights[i])` for `i` in `0 .. len(weights)-1`
4. `base[i] = (NetCents * weights[i]) / totalWeight` for `i` in `0 .. len(weights)-1`
5. `rem = NetCents - sum(base)` (invariant: `0 <= rem < len(weights)`)
6. For `i` in `0 .. rem-1`, `SharesCents[i] = base[i] + 1`; for `i` in `rem .. len(weights)-1`, `SharesCents[i] = base[i]`
7. Conservation invariant: `FeeCents + sum(SharesCents) == grossCents` and `sum(SharesCents) == NetCents`

## 3. User Stories

- **US-1 (Settlement Engineer — Tiered Fee Deduction):** As a settlement engineer, I want to deduct a basis-point fee from a gross cent amount based on a strongly typed `FeeTier`, so that platform fees are computed deterministically without floating-point rounding drift.
- **US-2 (Treasury Operator — Pro-Rata Net Split):** As a treasury operator, I want the post-fee net cents to be split across weighted recipients with any integer remainder distributed +1 cent to prefix indices `0 .. rem-1`, so that every single cent is accounted for and `FeeCents + sum(SharesCents) == grossCents` always holds.
- **US-3 (Payments API Developer — Strict Input Validation):** As a payments API developer, I want `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with descriptive errors, so that invalid settlement requests fail fast before funds are moved.

## 4. EARS Requirements

- **REQ-001 (Fee Tier Lookup):** WHEN `AllocateBpsSplit` receives a recognized `FeeTier` (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`), THE SYSTEM SHALL resolve its basis-point rate via a lookup table (`35`, `20`, `10`, `3`, or `0` bps respectively).
- **REQ-002 (Exact Fee and Net Computation):** WHEN valid inputs are provided to `AllocateBpsSplit`, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` arithmetic without any floating-point operations.
- **REQ-003 (Pro-Rata Base Shares and Prefix Remainder Distribution):** WHEN `NetCents` is split across `weights`, THE SYSTEM SHALL compute `base[i] = (NetCents * weights[i]) / sum(weights)` in `int64` arithmetic, compute `rem = NetCents - sum(base)`, and add `1` cent to each prefix index `i` where `0 <= i < rem` to produce `SharesCents`.
- **REQ-004 (Cent Conservation Invariant):** WHEN `AllocateBpsSplit` succeeds, THE SYSTEM SHALL return a `SplitAllocation` where `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-005 (Negative Gross Validation):** WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-006 (Unknown Tier Validation):** WHEN `tier` is not one of the five defined `FeeTier` constants, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-007 (Empty Weights Validation):** WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-008 (Non-Positive Weight Validation):** WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-009 (Zero Gross Amount Handling):** WHEN `grossCents == 0` with a valid `tier` and valid positive `weights`, THE SYSTEM SHALL return `FeeCents = 0`, `NetCents = 0`, `SharesCents` filled with `0` of length `len(weights)`, and a `nil` error.
- **REQ-010 (Verification Suite):** WHEN `go test ./...` is executed against package `bpssplit`, THE SYSTEM SHALL verify all fee tiers, exact cent conservation, prefix remainder distribution, boundary inputs, and every error path in `bpssplit/allocator_test.go`.

## 5. Acceptance Scenarios

#### Scenario: Retail tier deduction with prefix remainder distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** it returns a `nil` error
- **AND** `FeeCents == 35`, `NetCents == 9965`
- **AND** `SharesCents` equals `[]int64{3322, 3322, 3321}` (base `3321` each, `rem = 2` added to indices `0` and `1`)
- **AND** `FeeCents + sum(SharesCents) == 10000`

#### Scenario: Prime tier deduction with uneven weights and zero remainder
- **GIVEN** `grossCents = 100000`, `tier = TierPrime` (10 bps), and `weights = []int64{1, 3}`
- **WHEN** `AllocateBpsSplit(100000, TierPrime, []int64{1, 3})` is called
- **THEN** it returns a `nil` error
- **AND** `FeeCents == 100`, `NetCents == 99900`
- **AND** `SharesCents` equals `[]int64{24975, 74925}`
- **AND** `FeeCents + sum(SharesCents) == 100000`

#### Scenario: Internal zero-fee tier and Sovereign low-fee tier
- **GIVEN** `grossCents = 50000`, `tier = TierInternal` (0 bps), and `weights = []int64{2, 3, 5}`
- **WHEN** `AllocateBpsSplit(50000, TierInternal, []int64{2, 3, 5})` is called
- **THEN** it returns `FeeCents == 0`, `NetCents == 50000`, `SharesCents == []int64{10000, 15000, 25000}`, and `err == nil`
- **AND WHEN** `AllocateBpsSplit(10000, TierSovereign, []int64{1})` is called
- **THEN** it returns `FeeCents == 3`, `NetCents == 9997`, `SharesCents == []int64{9997}`, and `err == nil`

#### Scenario: Small gross amount with integer floor fee truncation
- **GIVEN** `grossCents = 250`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 2}`
- **WHEN** `AllocateBpsSplit(250, TierRetail, []int64{1, 2})` is called
- **THEN** it returns `FeeCents == 0` (`(250 * 35) / 10000 == 0`), `NetCents == 250`
- **AND** `SharesCents` equals `[]int64{84, 166}` (base `[83, 166]`, `rem = 1` added to index `0`)
- **AND** `FeeCents + sum(SharesCents) == 250`

#### Scenario: Zero gross amount with valid tier and weights
- **GIVEN** `grossCents = 0`, `tier = TierPlus` (20 bps), and `weights = []int64{2, 3}`
- **WHEN** `AllocateBpsSplit(0, TierPlus, []int64{2, 3})` is called
- **THEN** it returns `FeeCents == 0`, `NetCents == 0`, `SharesCents == []int64{0, 0}`, and `err == nil`

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** it returns a zero `SplitAllocation` and a non-nil `error`

#### Scenario: Reject unknown fee tier
- **GIVEN** `grossCents = 10000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(10000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** it returns a zero `SplitAllocation` and a non-nil `error`

#### Scenario: Reject empty or nil weights
- **GIVEN** `grossCents = 10000`, `tier = TierPlus`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(10000, TierPlus, weights)` is called
- **THEN** it returns a zero `SplitAllocation` and a non-nil `error`

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 10000`, `tier = TierPlus`, and `weights = []int64{5, 0}` or `[]int64{5, -2}`
- **WHEN** `AllocateBpsSplit(10000, TierPlus, weights)` is called
- **THEN** it returns a zero `SplitAllocation` and a non-nil `error`
