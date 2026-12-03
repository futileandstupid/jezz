# Specification: Basis-Point Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Overview

The `bpssplit` package provides deterministic, exact integer arithmetic for deducting a tier-based basis-point (bps) fee from a gross cent amount and distributing the resulting net cents across weighted recipients without floating-point rounding drift.

- **Target Language & Runtime:** Go 1.24+
- **Package:** `bpssplit`
- **Deliverables:**
  - `bpssplit/allocator.go`
  - `bpssplit/allocator_test.go`

---

## 2. Public API & Exact Signatures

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

### US-1: Tiered Basis-Point Fee Deduction
As a **treasury settlement engineer**, I want to deduct a predefined basis-point fee from a gross transaction amount in cents using a named `FeeTier`, so that fee calculation is consistent, auditable, and free of floating-point precision errors.

### US-2: Exact Pro-Rata Net Distribution
As a **payments platform developer**, I want to split the post-fee net cents across one or more positive integer weights with deterministic remainder allocation, so that `FeeCents + sum(SharesCents) == grossCents` always holds to the exact cent.

### US-3: Strict Input Validation
As a **risk and compliance reviewer**, I want `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with explicit errors, so that invalid financial instructions fail fast and never produce silent misallocations.

---

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `AllocateBpsSplit` is invoked with a `FeeTier`, THE SYSTEM SHALL resolve the basis-point rate via a lookup table: `TierRetail` (`"retail"`) = `35` bps, `TierPlus` (`"plus"`) = `20` bps, `TierPrime` (`"prime"`) = `10` bps, `TierSovereign` (`"sovereign"`) = `3` bps, and `TierInternal` (`"internal"`) = `0` bps.
- **REQ-2 (Negative Gross Validation):** WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-3 (Unknown Tier Validation):** WHEN `tier` is not one of the five defined `FeeTier` constants, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-4 (Empty Weights Validation):** WHEN `len(weights) == 0` (including `nil` or empty slice), THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-5 (Non-Positive Weight Validation):** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-6 (Exact Integer Fee & Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using pure `int64` integer arithmetic (no `float32`/`float64`).
- **REQ-7 (Pro-Rata Share & Remainder Conservation):** WHEN inputs are valid, THE SYSTEM SHALL compute `base_i = (NetCents * weights[i]) / sum(weights)` for each index `i`, compute `rem = NetCents - sum(base)`, and add `+1` cent to prefix indices `0 .. rem - 1`, ensuring `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-8 (Zero Gross Amount Handling):** WHEN `grossCents == 0` and `tier` and `weights` are valid, THE SYSTEM SHALL return `FeeCents = 0`, `NetCents = 0`, and `SharesCents` containing `len(weights)` zeros with `nil` error.
- **REQ-9 (Verification Suite):** WHEN `bpssplit/allocator_test.go` is executed via `go test ./...`, THE SYSTEM SHALL verify all five fee tiers, exact cent conservation across remainder-producing splits, zero gross amounts, and all error paths.

---

## 5. Acceptance Scenarios

#### Scenario: Standard retail fee and even pro-rata split
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1})` is called
- **THEN** it returns `nil` error, `FeeCents = 35`, `NetCents = 9965`, and `SharesCents = []int64{4983, 4982}` (base `4982` each, `rem = 1` added to index `0`), satisfying `35 + 4983 + 4982 == 10000`.

#### Scenario: Remainder distributed across prefix indices
- **GIVEN** `grossCents = 1000`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(1000, TierInternal, []int64{1, 1, 1})` is called
- **THEN** it returns `nil` error, `FeeCents = 0`, `NetCents = 1000`, and `SharesCents = []int64{334, 333, 333}` (base `333` each, `rem = 1` added to index `0`).

#### Scenario: Multiple remainder cents across weighted recipients
- **GIVEN** `grossCents = 100`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 2, 4}` (sum `7`)
- **WHEN** `AllocateBpsSplit(100, TierInternal, []int64{1, 2, 4})` is called
- **THEN** base shares are `[14, 28, 57]` (sum `99`), `rem = 1`, and `SharesCents = []int64{15, 28, 57}`, with `FeeCents + sum(SharesCents) == 100`.

#### Scenario: All defined fee tiers apply exact integer truncation
- **GIVEN** `grossCents = 10000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`
- **THEN** `FeeCents` equals `35`, `20`, `10`, `3`, and `0` respectively, and `SharesCents[0] == NetCents`.

#### Scenario: Zero gross amount with valid tier and weights
- **GIVEN** `grossCents = 0`, `tier = TierPlus`, and `weights = []int64{3, 5}`
- **WHEN** `AllocateBpsSplit(0, TierPlus, []int64{3, 5})` is called
- **THEN** it returns `nil` error, `FeeCents = 0`, `NetCents = 0`, and `SharesCents = []int64{0, 0}`.

#### Scenario: Negative grossCents rejected
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Unknown FeeTier rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("vip")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("vip"), []int64{1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Empty or nil weights rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1000, TierPrime, weights)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{2, 0}` or `[]int64{2, -3}`
- **WHEN** `AllocateBpsSplit(1000, TierSovereign, weights)` is called
- **THEN** it returns a non-nil `error`.
