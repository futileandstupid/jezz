# Specification: `bpssplit` — Basis-Points Fee & Pro-Rata Split Allocator

## 1. Overview

The `bpssplit` package provides deterministic, exact-integer financial allocation in Go 1.24+. Given a gross monetary amount in cents, a fee tier expressed in basis points (bps), and a slice of positive integer weights, the allocator computes the platform fee, net distributable cents, and pro-rata shares with strict cent conservation (`FeeCents + sum(SharesCents) == grossCents`).

### Target Files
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

### US-1: Basis-Points Fee Deduction
**As a** settlement platform engineer,
**I want** to deduct a tier-based basis-points fee using exact `int64` integer division,
**so that** fee calculations are deterministic and free from floating-point rounding drift.

### US-2: Exact Pro-Rata Split with Remainder Distribution
**As a** treasury accountant,
**I want** net cents to be split across weighted recipients with any remainder cents distributed `+1` cent to prefix indices `0 .. rem - 1`,
**so that** `FeeCents + sum(SharesCents)` always equals `grossCents` down to the single cent.

### US-3: Strict Input Validation
**As a** payment API consumer,
**I want** `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weight slices, and non-positive weights with explicit errors,
**so that** invalid financial instructions fail fast before ledger posting.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Lookup & Basis Points Mapping
- **REQ-1.1:** WHEN `AllocateBpsSplit` is called with `tier` equal to `TierRetail`, THE SYSTEM SHALL apply `35` basis points.
- **REQ-1.2:** WHEN `AllocateBpsSplit` is called with `tier` equal to `TierPlus`, THE SYSTEM SHALL apply `20` basis points.
- **REQ-1.3:** WHEN `AllocateBpsSplit` is called with `tier` equal to `TierPrime`, THE SYSTEM SHALL apply `10` basis points.
- **REQ-1.4:** WHEN `AllocateBpsSplit` is called with `tier` equal to `TierSovereign`, THE SYSTEM SHALL apply `3` basis points.
- **REQ-1.5:** WHEN `AllocateBpsSplit` is called with `tier` equal to `TierInternal`, THE SYSTEM SHALL apply `0` basis points.

### REQ-2: Exact Integer Fee & Net Calculation
- **REQ-2.1:** WHEN valid inputs are provided, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` using exact `int64` arithmetic with no floating-point operations.
- **REQ-2.2:** WHEN `FeeCents` is computed, THE SYSTEM SHALL compute `NetCents = grossCents - FeeCents`.

### REQ-3: Pro-Rata Share Calculation & Prefix Remainder Allocation
- **REQ-3.1:** WHEN `NetCents` and `weights` are valid, THE SYSTEM SHALL compute `sumWeights = sum(weights)` and for each index `i` compute `base_i = (NetCents * weights[i]) / sumWeights` using exact `int64` arithmetic.
- **REQ-3.2:** WHEN `rem = NetCents - sum(base)` is greater than zero, THE SYSTEM SHALL add `+1` cent to `SharesCents[i]` for each prefix index `i` in `0 .. rem - 1`.
- **REQ-3.3:** WHEN `AllocateBpsSplit` returns a `SplitAllocation` without error, THE SYSTEM SHALL guarantee `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.

### REQ-4: Input Validation & Error Handling
- **REQ-4.1:** WHEN `grossCents < 0`, THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.
- **REQ-4.2:** WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.
- **REQ-4.3:** WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.
- **REQ-4.4:** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a non-nil `error` and a zero-value `SplitAllocation`.

### REQ-5: Engineering & Verification Standards
- **REQ-5.1:** WHEN implementing `bpssplit`, THE SYSTEM SHALL target Go 1.24+, return explicit `error` values without discarding errors via `_`, and avoid any floating-point types or arithmetic.
- **REQ-5.2:** WHEN verifying `bpssplit`, THE SYSTEM SHALL provide unit tests in `bpssplit/allocator_test.go` covering all fee tiers, zero gross amount, remainder distribution, cent conservation, and all error conditions.

---

## 5. Acceptance Scenarios

#### Scenario: Standard retail fee with remainder distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `err` is `nil`, `FeeCents` is `35` (`(10000 * 35) / 10000`), `NetCents` is `9965`, `base` shares are `[3321, 3321, 3321]` with `rem = 2`, and `SharesCents` is `[3322, 3322, 3321]` such that `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: Internal tier with zero fee and unequal weights
- **GIVEN** `grossCents = 1000`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 2, 3}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `err` is `nil`, `FeeCents` is `0`, `NetCents` is `1000`, `base` shares are `[166, 333, 500]` with `rem = 1`, and `SharesCents` is `[167, 333, 500]` such that `FeeCents + sum(SharesCents) == 1000`.

#### Scenario: All defined fee tiers apply exact basis points
- **GIVEN** `grossCents = 100000` and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit` is called for `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`
- **THEN** `FeeCents` equals `350`, `200`, `100`, `30`, and `0` respectively, and `SharesCents[0]` equals `grossCents - FeeCents`.

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0`, `tier = TierPlus`, and `weights = []int64{2, 3}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** `err` is `nil`, `FeeCents` is `0`, `NetCents` is `0`, and `SharesCents` is `[0, 0]`.

#### Scenario: Negative gross cents rejected
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** a non-nil `error` is returned.

#### Scenario: Unknown fee tier rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("gold")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** a non-nil `error` is returned.

#### Scenario: Empty or nil weights rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** a non-nil `error` is returned.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{5, 0}` or `[]int64{5, -2}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** a non-nil `error` is returned.
