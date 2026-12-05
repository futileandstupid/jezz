# Specification: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Overview

The `bpssplit` Go package (targeting Go 1.24+) provides deterministic, exact-integer financial fee deduction and pro-rata cent allocation. Given a non-negative gross amount in integer cents, a basis-points (bps) fee tier, and positive integer recipient weights, the allocator computes the platform fee in cents, derives the net distributable cents, allocates integer base shares proportionally by weight, and distributes any truncation remainder as `+1` cent to prefix indices `0 .. rem-1` so that total cents are strictly conserved without floating-point arithmetic.

## 2. Public Package Layout & API Signatures

- **Package**: `bpssplit`
- **Implementation File**: `bpssplit/allocator.go`
- **Test File**: `bpssplit/allocator_test.go`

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

### Basis-Points Fee Schedule (Lookup Table)

| Constant | String Value | Basis Points (`bps`) |
| --- | --- | --- |
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

## 3. Persona User Stories

### Story 1: Tiered Fee Deduction
**As a** settlement engineer,  
**I want** to deduct a basis-points fee according to a named `FeeTier` using exact `int64` arithmetic,  
**so that** fee calculations are deterministic, auditable, and free of floating-point rounding drift.

### Story 2: Exact Pro-Rata Split with Remainder Conservation
**As a** ledger accountant,  
**I want** net cents to be split across weighted recipients with any integer division remainder distributed deterministically (`+1` cent to prefix indices `0 .. rem-1`),  
**so that** `FeeCents + sum(SharesCents) == grossCents` holds identically for every valid allocation.

### Story 3: Strict Input Validation
**As a** platform API developer,  
**I want** `AllocateBpsSplit` to reject negative gross amounts, unrecognized fee tiers, empty weight slices, and non-positive weights with descriptive `error` values,  
**so that** invalid financial instructions fail fast without corrupting downstream ledger state.

### Story 4: Comprehensive Automated Verification
**As a** release maintainer,  
**I want** a `bpssplit/allocator_test.go` test suite covering all tiers, zero-cent allocations, remainder distribution, conservation invariants, and invalid input rejections,  
**so that** regressions in financial arithmetic are caught immediately.

## 4. EARS Requirements

### 4.1 Input Validation

- **REQ-VAL-001**: WHEN `AllocateBpsSplit` is called with `grossCents < 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-002**: WHEN `AllocateBpsSplit` is called with a `tier` not present in `{TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal}`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-003**: WHEN `AllocateBpsSplit` is called with a `nil` or empty `weights` slice (`len(weights) == 0`), THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-004**: WHEN `AllocateBpsSplit` is called with any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.

### 4.2 Exact Fee & Net Computation

- **REQ-FEE-001**: WHEN `AllocateBpsSplit` receives valid inputs, THE SYSTEM SHALL resolve `bps` from a lookup table mapping `FeeTier` constants to their `int64` basis-points values (`35`, `20`, `10`, `3`, `0`).
- **REQ-FEE-002**: WHEN computing the fee, THE SYSTEM SHALL use exact `int64` arithmetic with no floating-point operations: `FeeCents = (grossCents * bps) / 10_000`.
- **REQ-FEE-003**: WHEN computing the net distributable amount, THE SYSTEM SHALL set `NetCents = grossCents - FeeCents`.

### 4.3 Pro-Rata Allocation & Remainder Distribution

- **REQ-SPLIT-001**: WHEN computing recipient shares, THE SYSTEM SHALL compute `totalWeight = sum(weights)` in `int64` and each recipient's base share as `base_i = (NetCents * weights[i]) / totalWeight` using exact integer division.
- **REQ-SPLIT-002**: WHEN `rem = NetCents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to `SharesCents[i]` for each prefix index `0 <= i < rem`, leaving `SharesCents[i] = base_i` for `rem <= i < len(weights)`.
- **REQ-SPLIT-003**: WHEN `AllocateBpsSplit` succeeds, THE SYSTEM SHALL preserve exact cent conservation such that `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-SPLIT-004**: WHEN `AllocateBpsSplit` succeeds, THE SYSTEM SHALL return `SharesCents` with `len(SharesCents) == len(weights)` without mutating the caller's `weights` slice.

### 4.4 Code Quality & Testing

- **REQ-QUAL-001**: THE SYSTEM SHALL target Go 1.24+, avoid all floating-point types (`float32`, `float64`) in monetary calculations, and never discard errors via `_`.
- **REQ-QUAL-002**: THE SYSTEM SHALL provide unit tests in `bpssplit/allocator_test.go` verifying all fee tiers, remainder prefix distribution, zero gross cents, single-recipient splits, input immutability, conservation invariants, and all error conditions.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with uneven pro-rata split and prefix remainder distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents == 35` (`(10000 * 35) / 10000`)
- **AND** `NetCents == 9965` (`10000 - 35`)
- **AND** `base` shares are `[3321, 3321, 3321]` with `rem == 2`
- **AND** `SharesCents` equals `[]int64{3322, 3322, 3321}`
- **AND** `FeeCents + 3322 + 3322 + 3321 == 10000`.

#### Scenario: Internal tier applies zero basis-points fee
- **GIVEN** `grossCents = 1000`, `tier = TierInternal` (0 bps), and `weights = []int64{3, 7}`
- **WHEN** `AllocateBpsSplit(1000, TierInternal, []int64{3, 7})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents == 0`, `NetCents == 1000`, and `SharesCents` equals `[]int64{300, 700}`.

#### Scenario: Plus, Prime, and Sovereign tiers apply exact integer bps truncation
- **GIVEN** `grossCents = 50000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called with `TierPlus` (20 bps), `TierPrime` (10 bps), and `TierSovereign` (3 bps)
- **THEN** `TierPlus` yields `FeeCents == 100`, `NetCents == 49900`, `SharesCents == []int64{49900}`
- **AND** `TierPrime` yields `FeeCents == 50`, `NetCents == 49950`, `SharesCents == []int64{49950}`
- **AND** `TierSovereign` yields `FeeCents == 15`, `NetCents == 49985`, `SharesCents == []int64{49985}`.

#### Scenario: Zero gross cents succeeds with zero fee and zero shares
- **GIVEN** `grossCents = 0`, `tier = TierRetail`, and `weights = []int64{2, 5}`
- **WHEN** `AllocateBpsSplit(0, TierRetail, []int64{2, 5})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents == 0`, `NetCents == 0`, and `SharesCents` equals `[]int64{0, 0}`.

#### Scenario: Negative gross cents is rejected
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierRetail, []int64{1})` is called
- **THEN** `err` is non-nil and the returned `SplitAllocation` is the zero value.

#### Scenario: Unknown fee tier is rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1, 2}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1, 2})` is called
- **THEN** `err` is non-nil and the returned `SplitAllocation` is the zero value.

#### Scenario: Empty or nil weights slice is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1000, TierPlus, weights)` is called
- **THEN** `err` is non-nil and the returned `SplitAllocation` is the zero value.

#### Scenario: Zero or negative weight is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = []int64{5, 0}` or `weights = []int64{5, -2}`
- **WHEN** `AllocateBpsSplit(1000, TierPrime, weights)` is called
- **THEN** `err` is non-nil and the returned `SplitAllocation` is the zero value.
