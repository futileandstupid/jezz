# Specification: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Overview

This specification defines the Go 1.24+ package `bpssplit`, implemented in `bpssplit/allocator.go` and verified in `bpssplit/allocator_test.go`. The package computes basis-point (bps) fees by tier and distributes the resulting net amount across weighted recipients using exact `int64` integer arithmetic with strict cent conservation.

## 2. Public API & Package Contract

- **Package**: `bpssplit`
- **Implementation File**: `bpssplit/allocator.go`
- **Test File**: `bpssplit/allocator_test.go`
- **Target Runtime**: Go 1.24+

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

### Tier Fee Schedule

| Constant | String Value | Rate (bps) |
| --- | --- | ---: |
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

## 3. User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a settlement engineer, I want to compute the exact integer fee in cents for a gross amount according to a named `FeeTier`, so that fee deductions are deterministic, auditable, and free of floating-point rounding drift.

### US-2: Cent-Conserving Pro-Rata Net Distribution
As a ledger developer, I want to allocate `NetCents` across positive integer weights with any indivisible remainder distributed deterministically as `+1` cent to prefix indices `0 .. rem - 1`, so that `FeeCents + sum(SharesCents) == grossCents` always holds.

### US-3: Strict Input Validation
As an API integrator, I want `AllocateBpsSplit` to reject negative gross amounts, unrecognized fee tiers, empty weight slices, and non-positive weights with explicit descriptive errors, so that invalid financial instructions fail fast without corrupting downstream balances.

## 4. EARS Requirements

- **REQ-001 (Exact Integer Arithmetic)**: THE SYSTEM SHALL perform all fee, net, base share, and remainder calculations using exact `int64` integer arithmetic without using floating-point types (`float32` or `float64`).
- **REQ-002 (Tier Lookup Table)**: THE SYSTEM SHALL resolve each `FeeTier` to its basis-point rate (`TierRetail`: 35, `TierPlus`: 20, `TierPrime`: 10, `TierSovereign`: 3, `TierInternal`: 0) using a lookup table rather than a long conditional chain.
- **REQ-003 (Fee & Net Computation)**: WHEN `AllocateBpsSplit` receives valid inputs, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using `int64` arithmetic.
- **REQ-004 (Pro-Rata Base Share & Remainder Distribution)**: WHEN `AllocateBpsSplit` computes recipient shares from `NetCents` and `weights`, THE SYSTEM SHALL compute `base_i = (NetCents * weights[i]) / sum(weights)` for each index `i`, compute `rem = NetCents - sum(base)`, and add `+1` cent to `SharesCents[i]` for each prefix index `0 <= i < rem`.
- **REQ-005 (Strict Cent Conservation)**: WHEN `AllocateBpsSplit` succeeds, THE SYSTEM SHALL guarantee that `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-006 (Zero Gross Amount)**: WHEN `grossCents` equals `0` and `tier` and `weights` are valid, THE SYSTEM SHALL return `FeeCents = 0`, `NetCents = 0`, and a `SharesCents` slice of length `len(weights)` filled with `0` values, with a `nil` error.
- **REQ-007 (Negative Gross Rejection)**: WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-008 (Unknown Tier Rejection)**: WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-009 (Empty Weights Rejection)**: WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-010 (Non-Positive Weight Rejection)**: WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-011 (Unit Test Coverage)**: THE SYSTEM SHALL provide `bpssplit/allocator_test.go` covering all five `FeeTier` constants, remainder prefix distribution, zero gross amounts, single-recipient splits, cent conservation invariants, and every invalid input error path.

## 5. Acceptance Criteria & Scenarios

#### Scenario: Retail tier fee and pro-rata split with prefix remainder distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents == 35` (`(10000 * 35) / 10000`)
- **AND** `NetCents == 9965` (`10000 - 35`)
- **AND** `SharesCents` equals `[]int64{3322, 3322, 3321}` (base `3321`, remainder `2` added as `+1` to indices `0` and `1`)
- **AND** `FeeCents + sum(SharesCents) == 10000`

#### Scenario: Tier fee rates across Plus, Prime, Sovereign, and Internal tiers
- **GIVEN** `grossCents = 100000` and `weights = []int64{3, 7}`
- **WHEN** `AllocateBpsSplit` is called for `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps)
- **THEN** `TierPlus` returns `FeeCents = 200`, `NetCents = 99800`, `SharesCents = []int64{29940, 69860}`
- **AND** `TierPrime` returns `FeeCents = 100`, `NetCents = 99900`, `SharesCents = []int64{29970, 69930}`
- **AND** `TierSovereign` returns `FeeCents = 30`, `NetCents = 99970`, `SharesCents = []int64{29991, 69979}`
- **AND** `TierInternal` returns `FeeCents = 0`, `NetCents = 100000`, `SharesCents = []int64{30000, 70000}`
- **AND** every result satisfies `FeeCents + sum(SharesCents) == grossCents` with `err == nil`

#### Scenario: Zero gross amount with valid tier and weights
- **GIVEN** `grossCents = 0`, `tier = TierRetail`, and `weights = []int64{2, 5}`
- **WHEN** `AllocateBpsSplit(0, TierRetail, []int64{2, 5})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents == 0`, `NetCents == 0`, and `SharesCents` equals `[]int64{0, 0}`

#### Scenario: Small gross amount where integer fee truncates to zero
- **GIVEN** `grossCents = 100`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 2}`
- **WHEN** `AllocateBpsSplit(100, TierRetail, []int64{1, 2})` is called
- **THEN** `err` is `nil`
- **AND** `FeeCents == 0` (`(100 * 35) / 10000 == 0`)
- **AND** `NetCents == 100`
- **AND** `SharesCents` equals `[]int64{34, 66}` (base `[33, 66]`, remainder `1` added to index `0`)
- **AND** `FeeCents + sum(SharesCents) == 100`

#### Scenario: Reject negative gross amount
- **GIVEN** `grossCents = -1`, `tier = TierPlus`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierPlus, []int64{1})` is called
- **THEN** a non-nil `error` is returned

#### Scenario: Reject unknown fee tier
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** a non-nil `error` is returned

#### Scenario: Reject empty or nil weights
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = nil` or `weights = []int64{}`
- **WHEN** `AllocateBpsSplit` is called
- **THEN** a non-nil `error` is returned

#### Scenario: Reject zero or negative weight element
- **GIVEN** `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{5, 0}` or `weights = []int64{5, -2}`
- **WHEN** `AllocateBpsSplit` is called
- **THEN** a non-nil `error` is returned
