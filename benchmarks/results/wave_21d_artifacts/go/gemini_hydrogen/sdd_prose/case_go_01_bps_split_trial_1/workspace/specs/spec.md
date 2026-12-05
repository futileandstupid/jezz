# Specification: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Overview

The `bpssplit` Go package (`bpssplit/allocator.go` and `bpssplit/allocator_test.go`, targeting Go 1.24+) provides exact integer (`int64`) basis-points fee deduction and weighted pro-rata cent allocation without floating-point arithmetic. Total cents are strictly conserved across every valid allocation such that `FeeCents + sum(SharesCents) == grossCents`.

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

## 3. Persona User Stories

### US-1: Platform Billing Engineer — Exact Tiered Fee Calculation
As a platform billing engineer, I want to compute platform fees in basis points using exact `int64` integer arithmetic for each supported `FeeTier`, so that fee deductions never suffer from floating-point rounding drift.

### US-2: Treasury Operations Lead — Deterministic Pro-Rata Remainder Distribution
As a treasury operations lead, I want net cents after fees to be split pro-rata by integer weights with any remainder cents distributed `+1` cent to prefix indices `0 .. rem - 1`, so that every cent of `grossCents` is conserved and accounted for.

### US-3: Payment Gateway Integrator — Strict Input Validation
As a payment gateway integrator, I want `AllocateBpsSplit` to return descriptive errors on negative `grossCents`, unknown `FeeTier` values, empty `weights`, or non-positive weights (`<= 0`), so that invalid settlement requests fail fast and explicitly.

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** THE SYSTEM SHALL define `type FeeTier string` with constants `TierRetail = "retail"` (35 bps), `TierPlus = "plus"` (20 bps), `TierPrime = "prime"` (10 bps), `TierSovereign = "sovereign"` (3 bps), and `TierInternal = "internal"` (0 bps).
- **REQ-2 (Exact Fee & Net Computation):** WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called with valid inputs, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` integer arithmetic.
- **REQ-3 (Pro-Rata Share & Remainder Allocation):** WHEN `NetCents` is split across `weights`, THE SYSTEM SHALL compute `base_i = (NetCents * weights[i]) / sum(weights)` for each index `i`, compute `rem = NetCents - sum(base)`, and add `+1` cent to `SharesCents[i]` for prefix indices `0 <= i < rem`.
- **REQ-4 (Strict Cent Conservation):** WHEN `AllocateBpsSplit` succeeds, THE SYSTEM SHALL guarantee `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-5 (Negative Gross Rejection):** IF `grossCents < 0`, THEN THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-6 (Unknown Tier Rejection):** IF `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THEN THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-7 (Empty Weights Rejection):** IF `len(weights) == 0`, THEN THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-8 (Non-Positive Weight Rejection):** IF any element `w` in `weights` satisfies `w <= 0`, THEN THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.

## 5. Acceptance Scenarios

#### Scenario: Standard tiered fee and even pro-rata split
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1})` is called
- **THEN** it returns `FeeCents = 35`, `NetCents = 9965`, and `SharesCents = []int64{4983, 4982}` with `error == nil`
- **AND** `FeeCents + sum(SharesCents) == 10000`

#### Scenario: Remainder distributed across prefix indices
- **GIVEN** `grossCents = 100`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(100, TierInternal, []int64{1, 1, 1})` is called
- **THEN** `FeeCents = 0`, `NetCents = 100`, `base = [33, 33, 33]`, `rem = 1`
- **AND** `SharesCents = []int64{34, 33, 33}` with `error == nil`

#### Scenario: Zero gross amount
- **GIVEN** `grossCents = 0`, `tier = TierSovereign` (3 bps), and `weights = []int64{2, 3}`
- **WHEN** `AllocateBpsSplit(0, TierSovereign, []int64{2, 3})` is called
- **THEN** it returns `FeeCents = 0`, `NetCents = 0`, `SharesCents = []int64{0, 0}`, and `error == nil`

#### Scenario: Negative gross cents rejected
- **GIVEN** `grossCents = -1`, `tier = TierPlus`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierPlus, []int64{1})` is called
- **THEN** it returns a non-nil `error`

#### Scenario: Unknown fee tier rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("enterprise"), []int64{1})` is called
- **THEN** it returns a non-nil `error`

#### Scenario: Empty weights slice rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(1000, TierPrime, weights)` is called
- **THEN** it returns a non-nil `error`

#### Scenario: Zero or negative weight rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = []int64{3, 0, 2}`
- **WHEN** `AllocateBpsSplit(1000, TierPrime, []int64{3, 0, 2})` is called
- **THEN** it returns a non-nil `error`
