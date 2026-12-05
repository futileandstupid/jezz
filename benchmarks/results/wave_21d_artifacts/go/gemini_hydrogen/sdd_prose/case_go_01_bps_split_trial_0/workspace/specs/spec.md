# Specification: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## Overview

The `bpssplit` Go package (`bpssplit/allocator.go` and `bpssplit/allocator_test.go`, targeting Go 1.24+) provides exact integer-arithmetic basis-points (bps) fee deduction and weighted pro-rata cent allocation. All monetary calculations strictly use `int64` arithmetic without floating-point operations so that every cent is conserved (`FeeCents + sum(SharesCents) == grossCents`).

---

## Public API & Signatures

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

---

## User Stories

### US-1: Basis-Points Fee Calculation
As a financial settlement engineer, I want `AllocateBpsSplit` to compute the platform fee in integer cents from a gross amount and a named `FeeTier`, so that fee deductions are deterministic and free of floating-point rounding drift.

### US-2: Exact Weighted Pro-Rata Split with Remainder Conservation
As a payout ledger maintainer, I want `AllocateBpsSplit` to split `NetCents` across weighted recipients using integer division and distribute any leftover cents deterministically to the leading recipients, so that `FeeCents + sum(SharesCents) == grossCents` holds for every valid input.

### US-3: Strict Input Validation
As an API consumer, I want `AllocateBpsSplit` to reject negative gross amounts, unrecognized fee tiers, empty weight slices, and non-positive weights with explicit descriptive `error` values, so that invalid settlement instructions fail fast before mutating ledger state.

---

## Requirements (EARS)

### REQ-1: Fee Tier Mapping
- **REQ-1.1:** WHEN `tier` is `TierRetail` (`"retail"`), THE SYSTEM SHALL apply a fee rate of `35` basis points (`bps = 35`).
- **REQ-1.2:** WHEN `tier` is `TierPlus` (`"plus"`), THE SYSTEM SHALL apply a fee rate of `20` basis points (`bps = 20`).
- **REQ-1.3:** WHEN `tier` is `TierPrime` (`"prime"`), THE SYSTEM SHALL apply a fee rate of `10` basis points (`bps = 10`).
- **REQ-1.4:** WHEN `tier` is `TierSovereign` (`"sovereign"`), THE SYSTEM SHALL apply a fee rate of `3` basis points (`bps = 3`).
- **REQ-1.5:** WHEN `tier` is `TierInternal` (`"internal"`), THE SYSTEM SHALL apply a fee rate of `0` basis points (`bps = 0`).

### REQ-2: Input Validation
- **REQ-2.1:** WHEN `grossCents < 0`, THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.
- **REQ-2.2:** WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.
- **REQ-2.3:** WHEN `weights` is empty (`len(weights) == 0`), THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.
- **REQ-2.4:** WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.

### REQ-3: Exact Integer Fee & Net Computation
- **REQ-3.1:** WHEN all inputs are valid, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` using exact `int64` integer division (truncating toward zero).
- **REQ-3.2:** WHEN `FeeCents` is computed, THE SYSTEM SHALL compute `NetCents = grossCents - FeeCents`.

### REQ-4: Weighted Pro-Rata Split & Remainder Distribution
- **REQ-4.1:** WHEN splitting `NetCents` across `weights`, THE SYSTEM SHALL compute `totalWeight = sum(weights)` as an `int64` and compute each base share `base_i = (NetCents * weights[i]) / totalWeight` using exact `int64` division.
- **REQ-4.2:** WHEN `rem = NetCents - sum(base)` is non-zero, THE SYSTEM SHALL add `+1` cent to each prefix index `i` in `0 .. rem - 1` so that `SharesCents[i] = base_i + 1` for `0 <= i < rem` and `SharesCents[i] = base_i` for `i >= rem`.
- **REQ-4.3:** THE SYSTEM SHALL guarantee that `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-4.4:** THE SYSTEM SHALL NOT use floating-point arithmetic (`float32`, `float64`) anywhere in fee or split calculations.

---

## Acceptance Scenarios

#### Scenario: Retail tier fee and equal split with remainder
GIVEN `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`  
WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called  
THEN it returns `error == nil`  
AND `FeeCents == 35` (`(10000 * 35) / 10000`)  
AND `NetCents == 9965` (`10000 - 35`)  
AND `base_i = 9965 / 3 = 3321`, `rem = 9965 - 9963 = 2`  
AND `SharesCents` equals `[]int64{3322, 3322, 3321}`  
AND `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: Exact split with zero remainder across asymmetric weights
GIVEN `grossCents = 10000`, `tier = TierPlus` (20 bps), and `weights = []int64{1, 3}`  
WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called  
THEN it returns `error == nil`  
AND `FeeCents == 20`  
AND `NetCents == 9980`  
AND `SharesCents` equals `[]int64{2495, 7485}`  
AND `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: Prime, Sovereign, and Internal tier fee rates
GIVEN `grossCents = 100000` and `weights = []int64{1}`  
WHEN `AllocateBpsSplit` is called with `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps)  
THEN `TierPrime` produces `FeeCents == 100`, `NetCents == 99900`, `SharesCents == []int64{99900}`  
AND `TierSovereign` produces `FeeCents == 30`, `NetCents == 99970`, `SharesCents == []int64{99970}`  
AND `TierInternal` produces `FeeCents == 0`, `NetCents == 100000`, `SharesCents == []int64{100000}`.

#### Scenario: Zero gross amount
GIVEN `grossCents = 0`, `tier = TierRetail`, and `weights = []int64{2, 3}`  
WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called  
THEN it returns `error == nil`  
AND `FeeCents == 0`, `NetCents == 0`, and `SharesCents == []int64{0, 0}`.

#### Scenario: Negative grossCents rejected
GIVEN `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`  
WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called  
THEN it returns a non-nil `error`.

#### Scenario: Unknown FeeTier rejected
GIVEN `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`  
WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called  
THEN it returns a non-nil `error`.

#### Scenario: Empty or nil weights rejected
GIVEN `grossCents = 1000`, `tier = TierInternal`, and `weights = []int64{}` (or `nil`)  
WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called  
THEN it returns a non-nil `error`.

#### Scenario: Zero or negative weight rejected
GIVEN `grossCents = 1000`, `tier = TierInternal`, and `weights = []int64{2, 0}` or `[]int64{2, -1}`  
WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called  
THEN it returns a non-nil `error`.
