# Specification: `bpssplit` Basis-Point Fee & Pro-Rata Split Allocator

## 1. Overview

The `bpssplit` package provides deterministic, exact-integer basis-point (bps) fee deduction and weighted pro-rata cent allocation for Go 1.24+. All monetary calculations use `int64` arithmetic with zero floating-point operations so that total cents are strictly conserved (`FeeCents + sum(SharesCents) == grossCents`).

### Target Files
- `bpssplit/allocator.go`
- `bpssplit/allocator_test.go`

---

## 2. Public API Signatures

```go
package bpssplit

// FeeTier identifies a fee schedule tier in basis points.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown of a gross amount.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier basis-point fee from grossCents and splits
// the remaining NetCents across weights using exact int64 arithmetic.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

### Fee Tier Schedule

| Constant | String Value | Basis Points (`bps`) |
|---|---|---|
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

---

## 3. User Stories

- **US-1 (Settlement Engineer — Tiered Fee Deduction):** As a settlement engineer, I want to deduct a predefined basis-point fee from a gross cent amount using exact `int64` division, so that platform fees are deterministic and never suffer from floating-point rounding drift.
- **US-2 (Ledger Architect — Weighted Pro-Rata Split):** As a ledger architect, I want to distribute `NetCents` across positive integer weights with deterministic `+1` cent prefix remainder allocation, so that `FeeCents + sum(SharesCents) == grossCents` holds for every valid allocation.
- **US-3 (API Consumer — Strict Input Validation):** As an API consumer, I want `AllocateBpsSplit` to reject negative `grossCents`, unknown `FeeTier` values, empty `weights`, and non-positive weights (`<= 0`) with descriptive errors, so that invalid ledger entries fail fast before persistence.

---

## 4. Functional Requirements (EARS)

- **REQ-1 (Exact Fee Calculation):** WHEN `AllocateBpsSplit` is called with valid `grossCents >= 0`, a known `tier`, and valid `weights`, THE SYSTEM SHALL look up `bps` from the fee tier table and compute `FeeCents = (grossCents * bps) / 10_000` and `NetCents = grossCents - FeeCents` using exact `int64` arithmetic.
- **REQ-2 (Weighted Base Shares):** WHEN `NetCents` is computed, THE SYSTEM SHALL compute the total weight `W = sum(weights)` and each recipient's base share `base_i = (NetCents * weights[i]) / W` using exact `int64` integer division.
- **REQ-3 (Prefix Remainder Distribution):** WHEN `rem = NetCents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to `SharesCents[i]` for prefix indices `i` in `0 .. rem - 1`.
- **REQ-4 (Cent Conservation Invariant):** WHEN `AllocateBpsSplit` succeeds, THE SYSTEM SHALL guarantee `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- **REQ-5 (Negative Gross Rejection):** WHEN `grossCents < 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-6 (Unknown Tier Rejection):** WHEN `tier` is not one of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, or `TierInternal`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-7 (Empty Weights Rejection):** WHEN `weights` is `nil` or has length `0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-8 (Non-Positive Weight Rejection):** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero `SplitAllocation` and a non-nil `error`.
- **REQ-9 (No Floating-Point Arithmetic):** THE SYSTEM SHALL perform all fee, net, base share, and remainder calculations exclusively with `int64` integer arithmetic without using `float32` or `float64`.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and remainder distribution
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` is called
- **THEN** it returns `FeeCents = 35`, `NetCents = 9965`, and `SharesCents = []int64{3322, 3322, 3321}` with `err == nil`, and `FeeCents + sum(SharesCents) == 10000`.

#### Scenario: Internal tier with zero fee and unequal weights
- **GIVEN** `grossCents = 1000`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 2, 3}`
- **WHEN** `AllocateBpsSplit(1000, TierInternal, []int64{1, 2, 3})` is called
- **THEN** it returns `FeeCents = 0`, `NetCents = 1000`, and `SharesCents = []int64{167, 333, 500}` with `err == nil`, and `FeeCents + sum(SharesCents) == 1000`.

#### Scenario: Zero gross cents
- **GIVEN** `grossCents = 0`, `tier = TierPlus`, and `weights = []int64{2, 3}`
- **WHEN** `AllocateBpsSplit(0, TierPlus, []int64{2, 3})` is called
- **THEN** it returns `FeeCents = 0`, `NetCents = 0`, and `SharesCents = []int64{0, 0}` with `err == nil`.

#### Scenario: Negative gross cents rejected
- **GIVEN** `grossCents = -1`, `tier = TierPrime`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(-1, TierPrime, []int64{1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Unknown fee tier rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("gold")`, and `weights = []int64{1, 1}`
- **WHEN** `AllocateBpsSplit(1000, FeeTier("gold"), []int64{1, 1})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Empty weights slice rejected
- **GIVEN** `grossCents = 1000`, `tier = TierSovereign`, and `weights = []int64{}`
- **WHEN** `AllocateBpsSplit(1000, TierSovereign, []int64{})` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{3, 0, 2}` (or `[]int64{3, -1}`)
- **WHEN** `AllocateBpsSplit` is called
- **THEN** it returns a non-nil `error`.

---

## 6. Engineering & Verification Constraints

- Target Go 1.24+.
- Use a lookup map/table for `FeeTier` to basis points rather than long `if/else` chains.
- Do not discard errors.
- Author comprehensive unit tests in `bpssplit/allocator_test.go` covering all five `FeeTier` constants, remainder prefix distribution, zero gross cents, cent conservation across varied inputs, and all error paths.
