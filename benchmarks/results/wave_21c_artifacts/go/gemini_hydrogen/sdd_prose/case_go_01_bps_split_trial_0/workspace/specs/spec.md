# Specification: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Overview

The `bpssplit` Go package (targeting Go 1.24+) provides exact, integer-only monetary fee calculation in basis points (bps) and deterministic pro-rata cent distribution across weighted recipients. All calculations strictly conserve total cents without floating-point arithmetic.

---

## 2. Public Package & API Signatures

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

## 3. User Stories

- **US-1 (Fee Tier Calculation):** As a billing service engineer, I want to compute platform fees in basis points using named `FeeTier` constants and exact `int64` arithmetic, so that fee deductions are deterministic and free of floating-point rounding drift.
- **US-2 (Pro-Rata Weighted Split):** As a settlement processor, I want to split the net amount after fees across weighted recipients with deterministic `+1` cent prefix remainder allocation, so that `FeeCents + sum(SharesCents) == grossCents` is always strictly conserved.
- **US-3 (Input Validation):** As a downstream API caller, I want `AllocateBpsSplit` to reject negative gross amounts, unknown fee tiers, empty weights, and non-positive weights with explicit `error` values, so that invalid financial instructions fail fast before ledger posting.

---

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `AllocateBpsSplit` is called with a recognized `FeeTier`, THE SYSTEM SHALL map `TierRetail` to `35` bps, `TierPlus` to `20` bps, `TierPrime` to `10` bps, `TierSovereign` to `3` bps, and `TierInternal` to `0` bps using a lookup table.
- **REQ-2 (Exact Fee & Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` integer arithmetic.
- **REQ-3 (Exact Pro-Rata Split & Prefix Remainder):** WHEN `NetCents` is distributed across `weights`, THE SYSTEM SHALL compute `base_i = (NetCents * weights[i]) / sum(weights)` for each index `i`, compute `rem = NetCents - sum(base)`, and add `+1` cent to each index `0 .. rem - 1` so that `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-4 (Negative Gross Rejection):** WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.
- **REQ-5 (Unknown Tier Rejection):** WHEN `tier` is not one of the five defined `FeeTier` constants, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.
- **REQ-6 (Empty Weights Rejection):** WHEN `len(weights) == 0` (including `nil`), THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.
- **REQ-7 (Non-Positive Weight Rejection):** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a descriptive non-nil `error`.
- **REQ-8 (Zero Gross Amount):** WHEN `grossCents == 0` and `tier` and `weights` are valid, THE SYSTEM SHALL return `FeeCents == 0`, `NetCents == 0`, and `SharesCents` of length `len(weights)` with all elements equal to `0`.

---

## 5. Acceptance Scenarios

#### Scenario: Exact retail fee and even split without remainder
- GIVEN `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1}`
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN it returns `err == nil`, `FeeCents == 35`, `NetCents == 9965`... wait: `(9965 * 1) / 2 = 4982` with `rem = 1`, so index 0 receives `4983` and index 1 receives `4982` (`4983 + 4982 + 35 == 10000`).

#### Scenario: Even split with zero remainder
- GIVEN `grossCents = 10000`, `tier = TierPlus` (20 bps), and `weights = []int64{1, 1}`
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN it returns `err == nil`, `FeeCents == 20`, `NetCents == 9980`, and `SharesCents == []int64{4990, 4990}`, satisfying `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: Prefix remainder distribution across unequal weights
- GIVEN `grossCents = 1000`, `tier = TierPrime` (10 bps), and `weights = []int64{1, 1, 1}`
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN `FeeCents == (1000 * 10) / 10_000 == 1`, `NetCents == 999`... wait: with `grossCents = 10000`, `tier = TierSovereign` (3 bps), `FeeCents == 3`, `NetCents == 9997`, `weights = []int64{1, 1, 1}` gives `base_i == 3332`, `rem == 1`, so `SharesCents == []int64{3333, 3332, 3332}` and `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: Internal tier applies zero fee
- GIVEN `grossCents = 505`, `tier = TierInternal` (0 bps), and `weights = []int64{2, 3}`
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN `FeeCents == 0`, `NetCents == 505`, `SharesCents == []int64{202, 303}`, and `err == nil`.

#### Scenario: Zero gross amount
- GIVEN `grossCents = 0`, `tier = TierRetail`, and `weights = []int64{10, 20, 30}`
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN `FeeCents == 0`, `NetCents == 0`, `SharesCents == []int64{0, 0, 0}`, and `err == nil`.

#### Scenario: Negative gross amount rejected
- GIVEN `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN it returns a non-nil `error`.

#### Scenario: Unknown fee tier rejected
- GIVEN `grossCents = 1000`, `tier = FeeTier("vip")`, and `weights = []int64{1, 2}`
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN it returns a non-nil `error`.

#### Scenario: Empty or nil weights rejected
- GIVEN `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{}` (or `nil`)
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN it returns a non-nil `error`.

#### Scenario: Non-positive weight rejected
- GIVEN `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{3, 0, 2}` (or `[]int64{3, -1}`)
- WHEN `AllocateBpsSplit(grossCents, tier, weights)` is called
- THEN it returns a non-nil `error`.
