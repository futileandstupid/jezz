# Specification: `bpssplit` Basis-Points Fee & Pro-Rata Cent Allocator

## 1. Overview

The `bpssplit` Go package (targeting Go 1.24+) provides exact integer-arithmetic calculation of basis-points (bps) platform fees and deterministic pro-rata cent allocation across weighted recipients. All monetary computations strictly use `int64` integer arithmetic—never floating-point—to guarantee exact cent conservation (`FeeCents + sum(SharesCents) == grossCents`).

### Package & File Layout

- **Package Name**: `bpssplit`
- **Implementation File**: `bpssplit/allocator.go`
- **Unit Test File**: `bpssplit/allocator_test.go`

---

## 2. Public API Specification

All exact type names, constant names, field names, and function signatures below are authoritative:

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

### Fee Tier Basis Points Schedule

Fee tier basis-point rates SHALL be resolved via a cohesive lookup table (`map[FeeTier]int64`) rather than a long `if`/`else if` chain:

| Constant | String Value | Basis Points (`bps`) |
| --- | --- | --- |
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

---

## 3. Persona User Stories

### US-1: Tiered Basis-Points Fee Deduction
- **As a** payment settlement engineer,
- **I want** `AllocateBpsSplit` to compute the exact integer fee in cents for a supported `FeeTier` (`retail`, `plus`, `prime`, `sovereign`, or `internal`),
- **so that** platform fees are deducted deterministically without floating-point rounding drift.

### US-2: Exact Pro-Rata Net Allocation with Deterministic Remainder Distribution
- **As a** treasury operations lead,
- **I want** the post-fee net amount (`NetCents`) to be split across weighted recipients using exact `int64` division with any remainder cents distributed as `+1` cent to prefix indices `0 .. rem - 1`,
- **so that** every single cent of `grossCents` is conserved (`FeeCents + sum(SharesCents) == grossCents`).

### US-3: Strict Input Validation & Descriptive Fault Reporting
- **As a** backend service developer,
- **I want** `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with descriptive non-nil `error` values,
- **so that** invalid financial instructions fail fast and never corrupt downstream ledgers.

### US-4: Automated Verification of Arithmetic & Edge Cases
- **As a** QA and reliability engineer,
- **I want** a comprehensive `bpssplit/allocator_test.go` test suite exercising all tiers, zero-cent inputs, remainder prefix distribution, conservation invariants, and all validation errors,
- **so that** regressions in financial math or error handling are caught immediately by `go test`.

---

## 4. EARS Functional & Non-Functional Requirements

### Input Validation
- **REQ-001**: WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.
- **REQ-002**: WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.
- **REQ-003**: WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.
- **REQ-004**: WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.

### Exact Integer Arithmetic & Conservation
- **REQ-005**: WHEN all inputs are valid, THE SYSTEM SHALL look up `bps` from a `map[FeeTier]int64` lookup table and compute `FeeCents = (grossCents * bps) / 10_000` using exact `int64` integer division.
- **REQ-006**: WHEN `FeeCents` is computed, THE SYSTEM SHALL compute `NetCents = grossCents - FeeCents`.
- **REQ-007**: WHEN `NetCents` is computed, THE SYSTEM SHALL compute the weight total `totalWeight = sum(weights)` and, for each index `i` in `0 .. len(weights)-1`, compute `base_i = (NetCents * weights[i]) / totalWeight` using exact `int64` integer division.
- **REQ-008**: WHEN `rem = NetCents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each prefix index `i` in `0 .. rem-1` so that `SharesCents[i] = base_i + 1` for `i < rem` and `SharesCents[i] = base_i` for `i >= rem`.
- **REQ-009**: FOR EVERY valid invocation, THE SYSTEM SHALL guarantee the conservation invariant `FeeCents + sum(SharesCents) == grossCents`, `sum(SharesCents) == NetCents`, and `len(SharesCents) == len(weights)`.
- **REQ-010**: THE SYSTEM SHALL NOT use floating-point types (`float32`, `float64`) anywhere in fee or split calculations.

### Code Quality & Verification
- **REQ-011**: THE SYSTEM SHALL target Go 1.24+, return explicit `error` values, and never discard errors via `_`.
- **REQ-012**: THE SYSTEM SHALL provide unit tests in `bpssplit/allocator_test.go` covering all five `FeeTier` constants, exact splits, remainder distribution, zero `grossCents`, single-recipient splits, multi-recipient splits, and every error condition.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with exact pro-rata split and remainder prefix distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (`35` bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `35` (`(10000 * 35) / 10000`)
- **AND** `NetCents` is `9965` (`10000 - 35`)
- **AND** base shares are `[3321, 3321, 3321]` with `rem = 2`
- **AND** `SharesCents` is `[]int64{3322, 3322, 3321}`
- **AND** `FeeCents + sum(SharesCents) == 10000`

#### Scenario: Internal tier zero-fee allocation
- **GIVEN** `grossCents = 100`, `tier = TierInternal` (`0` bps), and `weights = []int64{1, 3}`
- **WHEN** `AllocateBpsSplit(100, TierInternal, []int64{1, 3})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `0`
- **AND** `NetCents` is `100`
- **AND** `SharesCents` is `[]int64{25, 75}`
- **AND** `FeeCents + sum(SharesCents) == 100`

#### Scenario: All supported fee tiers resolve to their exact bps rates
- **GIVEN** `grossCents = 100000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for each of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`
- **THEN** `FeeCents` equals `350`, `200`, `100`, `30`, and `0` respectively
- **AND** `NetCents` equals `99650`, `99800`, `99900`, `99970`, and `100000` respectively
- **AND** `SharesCents` equals `[]int64{NetCents}` in each case

#### Scenario: Zero gross cents is valid
- **GIVEN** `grossCents = 0`, `tier = TierPrime`, and `weights = []int64{2, 3}`
- **WHEN** `AllocateBpsSplit(0, TierPrime, []int64{2, 3})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `0`, `NetCents` is `0`, and `SharesCents` is `[]int64{0, 0}`

#### Scenario: Small gross cents truncates fee to zero via integer division
- **GIVEN** `grossCents = 50`, `tier = TierSovereign` (`3` bps), and `weights = []int64{1, 2, 3}`
- **WHEN** `AllocateBpsSplit(50, TierSovereign, []int64{1, 2, 3})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents` is `0` (`(50 * 3) / 10000 == 0`)
- **AND** `NetCents` is `50`
- **AND** base shares are `[8, 16, 25]` (`sum = 49`, `rem = 1`)
- **AND** `SharesCents` is `[]int64{9, 16, 25}`
- **AND** `FeeCents + sum(SharesCents) == 50`

#### Scenario: Reject negative gross cents
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** a non-nil `error` is returned

#### Scenario: Reject unknown fee tier
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** a non-nil `error` is returned

#### Scenario: Reject empty or nil weights slice
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1000, TierPlus, weights)` is called
- **THEN** a non-nil `error` is returned

#### Scenario: Reject zero or negative weight
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{2, 0, 3}` or `weights = []int64{2, -1}`
- **WHEN** `AllocateBpsSplit(1000, TierPlus, weights)` is called
- **THEN** a non-nil `error` is returned
