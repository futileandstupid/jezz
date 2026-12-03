# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Split Crate

## 1. Overview & Scope

This specification defines the Rust 2024 edition library crate `bps_split_rs` (`src/lib.rs`) and its integration test suite (`tests/bps_split_test.rs`). The crate provides deterministic, exact integer basis-point (bps) fee deduction and weighted pro-rata cent allocation without floating-point arithmetic and without panicking constructs (`unwrap()`, `expect()`, `panic!`) in library code.

### Governance Alignment
- **Article I (Specification Primacy):** Exact crate name, file paths, enum/struct names, field names, and function signatures specified below are authoritative.
- **Article II (Type Safety & Data Modeling):** Targets Rust 2024 edition; uses explicit `Result<SplitAllocation, SplitError>` error handling with zero `unwrap()`/`expect()`/`panic!` in `src/lib.rs`; integration tests live in `tests/bps_split_test.rs`.
- **Article III (Exact Financial & Integer Arithmetic):** Uses exclusively exact `i128` integer arithmetic (checked operations where overflow is possible) so that `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` holds strictly for all valid inputs.
- **Article VI (Cohesion & Clean Control Flow):** Fee tier basis-point mapping is cohesive and deterministic via exhaustive `match` on `FeeTier`.

---

## 2. Public API Contract

Crate: `bps_split_rs`  
Library file: `src/lib.rs`  
Integration tests: `tests/bps_split_test.rs`

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, // 3 bps
    Internal,  // 0 bps
}

impl FeeTier {
    pub const fn bps(self) -> i128;
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount { gross_cents: i128 },
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

// SplitError implements std::fmt::Display and std::error::Error

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>;
```

---

## 3. Persona User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a **payments settlement engineer**, I want to compute exact integer platform fees according to a typed `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`), so that fee deductions are deterministic, auditable, and free from floating-point rounding drift.

### US-2: Exact Pro-Rata Net Distribution with Penny Conservation
As a **ledger reconciliation engineer**, I want the net amount after fees to be split across weighted recipients using integer division with any remainder cents distributed deterministically to prefix indices `0 .. rem - 1`, so that every single cent is strictly conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Panic-Free Validation & Explicit Error Reporting
As a **high-reliability Rust service developer**, I want invalid inputs (negative gross amounts, empty weights, non-positive weights, or integer overflows) to return descriptive `Err(SplitError)` values without ever panicking, so that upstream services can safely handle malformed settlement requests.

---

## 4. EARS Requirements

### 4.1 Fee Tier Mapping
- **REQ-01:** THE SYSTEM SHALL define `pub enum FeeTier { Retail, Plus, Prime, Sovereign, Internal }` mapping strictly to basis points: `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0`.
- **REQ-02:** WHEN `allocate_bps_split` computes `fee_cents`, THE SYSTEM SHALL evaluate exact integer arithmetic `fee_cents = (gross_cents * bps) / 10_000` (truncating toward zero, which for non-negative `gross_cents` is floor division) and `net_cents = gross_cents - fee_cents`.

### 4.2 Input Validation & Error Handling
- **REQ-03:** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossAmount { gross_cents })`.
- **REQ-04:** WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-05:** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })`.
- **REQ-06:** WHEN any intermediate `i128` multiplication, addition, or subtraction would overflow, THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` rather than panicking or wrapping.
- **REQ-07:** THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!()` anywhere in `src/lib.rs`.
- **REQ-08:** THE SYSTEM SHALL NOT use floating-point types (`f32`, `f64`) anywhere in `src/lib.rs`.

### 4.3 Pro-Rata Split & Remainder Conservation
- **REQ-09:** WHEN `gross_cents >= 0` and all `weights[i] > 0`, THE SYSTEM SHALL compute `total_weight = sum(weights)` and base share `base_i = (net_cents * weights[i]) / total_weight` for each index `i` in `0..weights.len()`.
- **REQ-10:** WHEN `rem = net_cents - sum(base_i)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each prefix index `0 .. rem - 1` (i.e., `shares_cents[idx] = base_idx + 1` for `0 <= idx < rem`, and `shares_cents[idx] = base_idx` for `idx >= rem`).
- **REQ-11:** THE SYSTEM SHALL guarantee for every `Ok(allocation)` result that:
  1. `allocation.shares_cents.len() == weights.len()`
  2. `allocation.fee_cents >= 0` and `allocation.net_cents >= 0`
  3. `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`
  4. `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`

---

## 5. Acceptance Criteria (OpenSpec Scenarios)

#### Scenario: Retail tier fee and equal-weight split with remainder
- GIVEN `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
- WHEN `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- THEN it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![3_322, 3_322, 3_321] })`
- AND `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`.

#### Scenario: All five FeeTier basis-point rates
- GIVEN `gross_cents = 100_000` and `weights = &[1]`
- WHEN `allocate_bps_split` is called for each `FeeTier` variant
- THEN `Retail` yields `fee_cents = 350, net_cents = 99_650`
- AND `Plus` yields `fee_cents = 200, net_cents = 99_800`
- AND `Prime` yields `fee_cents = 100, net_cents = 99_900`
- AND `Sovereign` yields `fee_cents = 30, net_cents = 99_970`
- AND `Internal` yields `fee_cents = 0, net_cents = 100_000`.

#### Scenario: Weighted pro-rata split with prefix remainder distribution
- GIVEN `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 2, 3, 4]` (sum = 10, or `weights = &[1, 1, 1, 1, 1, 1, 1]` with sum = 7)
- WHEN `allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1, 1, 1, 1, 1])` is called
- THEN `fee_cents == 0`, `net_cents == 100`, base share is `14` each (sum `98`), remainder `rem == 2`
- AND prefix indices `0` and `1` each receive `+1`, yielding `shares_cents == vec![15, 15, 14, 14, 14, 14, 14]`
- AND `shares_cents.iter().sum::<i128>() == 100`.

#### Scenario: Zero gross amount
- GIVEN `gross_cents = 0`, `tier = FeeTier::Retail`, and `weights = &[2, 3]`
- WHEN `allocate_bps_split(0, FeeTier::Retail, &[2, 3])` is called
- THEN it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Small gross amount where integer fee truncates to zero
- GIVEN `gross_cents = 50`, `tier = FeeTier::Plus` (20 bps), and `weights = &[1, 2]`
- WHEN `allocate_bps_split(50, FeeTier::Plus, &[1, 2])` is called
- THEN `fee_cents == (50 * 20) / 10_000 == 0`, `net_cents == 50`, base shares are `[16, 33]` (sum `49`), remainder `rem == 1`
- AND `shares_cents == vec![17, 33]`.

#### Scenario: Reject negative gross amount
- GIVEN `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = &[1, 1]`
- WHEN `allocate_bps_split(-1, FeeTier::Prime, &[1, 1])` is called
- THEN it returns `Err(SplitError::NegativeGrossAmount { gross_cents: -1 })`.

#### Scenario: Reject empty weights slice
- GIVEN `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
- WHEN `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` is called
- THEN it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Reject zero or negative weight
- GIVEN `gross_cents = 1_000`, `tier = FeeTier::Internal`, and `weights = &[5, 0, 3]` or `&[5, -2, 3]`
- WHEN `allocate_bps_split` is called
- THEN it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })` or `Err(SplitError::NonPositiveWeight { index: 1, weight: -2 })` respectively.

#### Scenario: Overflow protection on extreme i128 inputs
- GIVEN `gross_cents = i128::MAX`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1]`
- WHEN `allocate_bps_split(i128::MAX, FeeTier::Retail, &[1, 1])` is called
- THEN it returns `Err(SplitError::ArithmeticOverflow)` without panicking.
