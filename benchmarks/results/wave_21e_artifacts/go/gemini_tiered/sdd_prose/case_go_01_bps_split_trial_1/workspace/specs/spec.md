# Specification: Basis-Points Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Overview

The `bpssplit` Go package (targeting Go 1.24+) provides deterministic, exact integer (`int64`) financial fee deduction in basis points (bps) and pro-rata net amount allocation across weighted recipients. All monetary calculations strictly avoid floating-point arithmetic so that total cents are conserved (`FeeCents + sum(SharesCents) == grossCents`).

### Package & File Layout

- Package name: `bpssplit`
- Implementation file: `bpssplit/allocator.go`
- Unit test file: `bpssplit/allocator_test.go`

---

## 2. Public API Contract

All exported identifiers, types, constants, struct fields, and function signatures MUST match the following exact Go declarations:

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

### Fee Tier Schedule (Lookup Table)

| Constant | String Value | Basis Points (`bps`) |
| --- | --- | --- |
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

---

## 3. Persona User Stories

### US-1: Deterministic Basis-Points Fee Deduction
As a **payments settlement engineer**, I want to deduct a tier-specific basis-points fee from a gross cent amount using exact `int64` arithmetic, so that platform fees are computed deterministically without floating-point rounding drift.

### US-2: Exact Pro-Rata Net Split with Penny-Accurate Conservation
As a **ledger accounting developer**, I want to split the post-fee net cents across weighted participants and distribute any truncation remainder to the leading recipients, so that `FeeCents + sum(SharesCents)` always equals `grossCents` down to the single cent.

### US-3: Fail-Fast Input Validation
As a **billing service integrator**, I want `AllocateBpsSplit` to reject negative gross amounts, unrecognized fee tiers, empty weight slices, and non-positive weights with descriptive errors, so that invalid ledger instructions never corrupt financial balances.

### US-4: Automated Verification Suite
As a **platform QA engineer**, I want comprehensive unit tests in `bpssplit/allocator_test.go` covering all fee tiers, remainder distribution, boundary conditions, and error paths, so that regressions in cent conservation or validation are caught immediately.

---

## 4. Requirements (EARS)

### 4.1 Input Validation

- **REQ-VAL-01**: WHEN `AllocateBpsSplit` is called with `grossCents < 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-02**: WHEN `AllocateBpsSplit` is called with a `tier` not present in the defined `FeeTier` schedule (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-03**: WHEN `AllocateBpsSplit` is called with an empty or `nil` `weights` slice (`len(weights) == 0`), THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.
- **REQ-VAL-04**: WHEN `AllocateBpsSplit` is called with any element `weights[i] <= 0`, THE SYSTEM SHALL return a zero-value `SplitAllocation` and a non-nil descriptive `error`.

### 4.2 Fee & Net Calculation

- **REQ-FEE-01**: THE SYSTEM SHALL map each valid `FeeTier` to its basis-points rate via a cohesive lookup table rather than a long `if/else if` chain (`TierRetail`: 35, `TierPlus`: 20, `TierPrime`: 10, `TierSovereign`: 3, `TierInternal`: 0).
- **REQ-FEE-02**: WHEN inputs are valid, THE SYSTEM SHALL compute `FeeCents` using exact integer arithmetic as `FeeCents = (grossCents * bps) / 10_000`.
- **REQ-FEE-03**: WHEN inputs are valid, THE SYSTEM SHALL compute `NetCents` as `NetCents = grossCents - FeeCents`.

### 4.3 Pro-Rata Allocation & Remainder Distribution

- **REQ-SPLIT-01**: WHEN inputs are valid, THE SYSTEM SHALL compute the total weight `totalWeight = sum(weights)` using exact `int64` arithmetic.
- **REQ-SPLIT-02**: WHEN inputs are valid, THE SYSTEM SHALL compute each participant's base share as `base[i] = (NetCents * weights[i]) / totalWeight` using exact `int64` division.
- **REQ-SPLIT-03**: WHEN inputs are valid, THE SYSTEM SHALL compute the truncation remainder `rem = NetCents - sum(base)` and add `+1` cent to each prefix index `i` for `0 <= i < rem`, producing `SharesCents` of length `len(weights)`.
- **REQ-SPLIT-04**: WHEN `grossCents == 0` and `tier` and `weights` are valid, THE SYSTEM SHALL succeed and return `FeeCents = 0`, `NetCents = 0`, and `SharesCents` containing `len(weights)` zero entries.

### 4.4 Invariants & Engineering Constraints

- **REQ-INV-01**: THE SYSTEM SHALL NOT use floating-point types (`float32`, `float64`) anywhere in fee or split calculations.
- **REQ-INV-02**: FOR ALL valid invocations, THE SYSTEM SHALL guarantee `FeeCents + sum(SharesCents) == grossCents`, `sum(SharesCents) == NetCents`, and `len(SharesCents) == len(weights)`.
- **REQ-INV-03**: THE SYSTEM SHALL NOT mutate the caller's input `weights` slice.
- **REQ-INV-04**: THE SYSTEM SHALL target Go 1.24+, return explicit `error` values without discarding errors via `_`, and provide unit tests in `bpssplit/allocator_test.go`.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier (35 bps) split with remainder distributed to prefix indices
- **GIVEN** `grossCents = 10000`, `tier = TierRetail` (35 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns `err == nil`
- **AND** `FeeCents == 35` (`(10000 * 35) / 10_000`)
- **AND** `NetCents == 9965` (`10000 - 35`)
- **AND** `SharesCents` equals `[]int64{3322, 3322, 3321}` (base `3321` each, `rem = 2` added to indices `0` and `1`)
- **AND** `FeeCents + sum(SharesCents) == 10000`

#### Scenario: Plus tier (20 bps) uneven weighted split
- **GIVEN** `grossCents = 5000`, `tier = TierPlus` (20 bps), and `weights = []int64{3, 1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns `err == nil`
- **AND** `FeeCents == 10` (`(5000 * 20) / 10_000`)
- **AND** `NetCents == 4990`
- **AND** `SharesCents` equals `[]int64{3743, 1247}` (base `[3742, 1247]`, `rem = 1` added to index `0`)
- **AND** `FeeCents + sum(SharesCents) == 5000`

#### Scenario: Prime tier (10 bps) with integer truncation on fee and multi-way split
- **GIVEN** `grossCents = 12345`, `tier = TierPrime` (10 bps), and `weights = []int64{2, 3, 5}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns `err == nil`
- **AND** `FeeCents == 12` (`(12345 * 10) / 10_000 = 12`)
- **AND** `NetCents == 12333`
- **AND** `SharesCents` equals `[]int64{2467, 3700, 6166}` (base `[2466, 3699, 6166]`, `rem = 2` added to indices `0` and `1`)
- **AND** `FeeCents + sum(SharesCents) == 12345`

#### Scenario: Sovereign tier (3 bps) single recipient
- **GIVEN** `grossCents = 100000`, `tier = TierSovereign` (3 bps), and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns `err == nil`
- **AND** `FeeCents == 30`
- **AND** `NetCents == 99970`
- **AND** `SharesCents` equals `[]int64{99970}`
- **AND** `FeeCents + sum(SharesCents) == 100000`

#### Scenario: Internal tier (0 bps) incurs zero fee
- **GIVEN** `grossCents = 100`, `tier = TierInternal` (0 bps), and `weights = []int64{1, 1, 1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns `err == nil`
- **AND** `FeeCents == 0`
- **AND** `NetCents == 100`
- **AND** `SharesCents` equals `[]int64{34, 33, 33}`
- **AND** `FeeCents + sum(SharesCents) == 100`

#### Scenario: Zero gross amount is valid
- **GIVEN** `grossCents = 0`, `tier = TierRetail`, and `weights = []int64{5, 10}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns `err == nil`
- **AND** `FeeCents == 0`, `NetCents == 0`, and `SharesCents` equals `[]int64{0, 0}`

#### Scenario: Negative grossCents is rejected
- **GIVEN** `grossCents = -1`, `tier = TierRetail`, and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns a non-nil `error` and a zero-value `SplitAllocation`

#### Scenario: Unknown FeeTier is rejected
- **GIVEN** `grossCents = 1000`, `tier = FeeTier("enterprise")` (or `FeeTier("")`), and `weights = []int64{1}`
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns a non-nil `error` and a zero-value `SplitAllocation`

#### Scenario: Empty or nil weights slice is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPlus`, and `weights = []int64{}` (or `nil`)
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns a non-nil `error` and a zero-value `SplitAllocation`

#### Scenario: Zero or negative weight element is rejected
- **GIVEN** `grossCents = 1000`, `tier = TierPrime`, and `weights = []int64{2, 0, 3}` (or `[]int64{2, -1, 3}`)
- **WHEN** `AllocateBpsSplit(grossCents, tier, weights)` is called
- **THEN** it returns a non-nil `error` and a zero-value `SplitAllocation`

---

## 6. Edge Cases & Verification Checklist

- Small `grossCents` where `(grossCents * bps) < 10_000` yields `FeeCents = 0` and `NetCents = grossCents`.
- `NetCents` smaller than `len(weights)` (e.g., `NetCents = 2`, `weights = [1, 1, 1, 1]`) yields `base = [0, 0, 0, 0]`, `rem = 2`, `SharesCents = [1, 1, 0, 0]`.
- Exact divisibility (`rem == 0`) leaves all `SharesCents[i] == base[i]` without extra cents.
- Every `FeeTier` constant has the exact lowercase string literal required by the specification.
- Input `weights` slice remains unmodified after calling `AllocateBpsSplit`.
