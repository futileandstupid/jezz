# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Split Allocator

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes basis-point (bps) platform fees and exact integer pro-rata splits across weighted recipients. All monetary calculations use exact `i128` integer arithmetic—never floating-point—and strictly conserve total cents so that `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

Library code MUST return explicit `Result<SplitAllocation, SplitError>` values and MUST NOT contain `unwrap()`, `expect()`, or `panic!`.

---

## 2. Public API Contract

- **Crate**: `bps_split_rs` (Rust 2024 edition)
- **Library entry point**: `src/lib.rs`
- **Integration test suite**: `tests/bps_split_test.rs`

### Exact Public Signatures

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, // 3 bps
    Internal,  // 0 bps
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount(i128),
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

- `FeeTier` MUST provide a basis-point lookup (e.g., `pub const fn bps(self) -> i128` backed by a constant lookup table or exhaustive match mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, `Internal => 0`).
- `SplitError` MUST implement `std::fmt::Display` and `std::error::Error`.

---

## 3. Persona User Stories

### US-1: Fee Tier Deduction
As a payment settlement engineer, I want to deduct a deterministic basis-point fee based on a customer's `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, or `Internal`), so that fee revenue is calculated consistently with zero floating-point rounding drift.

### US-2: Exact Pro-Rata Split with Remainder Conservation
As a treasury reconciliation analyst, I want the net amount after fees to be split pro-rata by positive integer weights with any remainder cents deterministically assigned to the first `rem` recipients (`0..rem`), so that every cent of `gross_cents` is accounted for (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Safe Input Validation Without Panics
As a backend service developer integrating `bps_split_rs`, I want invalid inputs (negative `gross_cents`, empty `weights`, or any `weight <= 0`) and arithmetic overflows to return a structured `Err(SplitError)` without ever panicking, so that malformed requests cannot crash the settlement process.

---

## 4. EARS Requirements

### REQ-1: Basis-Point Fee Schedule
- **REQ-1.1**: THE SYSTEM SHALL define `pub enum FeeTier { Retail, Plus, Prime, Sovereign, Internal }` with exact basis-point rates: `Retail = 35`, `Plus = 20`, `Prime = 10`, `Sovereign = 3`, and `Internal = 0`.
- **REQ-1.2**: WHEN `allocate_bps_split` receives a valid `gross_cents >= 0` and a `FeeTier`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` using exact integer division (truncating toward zero) and `net_cents = gross_cents - fee_cents`.

### REQ-2: Pro-Rata Base Share & Prefix Remainder Distribution
- **REQ-2.1**: WHEN `weights` is non-empty and every element satisfies `weight > 0`, THE SYSTEM SHALL compute `total_weight = sum(weights)` using exact `i128` arithmetic.
- **REQ-2.2**: WHEN `net_cents` and `total_weight` are computed, THE SYSTEM SHALL compute each recipient's base share as `base_i = (net_cents * weights[i]) / total_weight` using exact integer division.
- **REQ-2.3**: WHEN `rem = net_cents - sum(base_i)` is greater than `0`, THE SYSTEM SHALL distribute `+1` cent to each prefix index `i` in `0..rem` (equivalently indices `0 ..= rem - 1`) so that `shares_cents[i] = base_i + 1` for `i < rem` and `shares_cents[i] = base_i` for `i >= rem`.
- **REQ-2.4**: THE SYSTEM SHALL strictly preserve the cent conservation invariants: `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

### REQ-3: Input Validation & Error Handling
- **REQ-3.1**: WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossAmount(gross_cents))`.
- **REQ-3.2**: WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-3.3**: WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })`.
- **REQ-3.4**: IF any intermediate `i128` addition, subtraction, or multiplication overflows, THEN THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)`.

### REQ-4: Engineering & Safety Constraints
- **REQ-4.1**: THE SYSTEM SHALL NOT use floating-point types (`f32`, `f64`) anywhere in fee or split calculations.
- **REQ-4.2**: THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.
- **REQ-4.3**: THE SYSTEM SHALL target Rust 2024 edition and include comprehensive integration tests in `tests/bps_split_test.rs`.

---

## 5. Acceptance Scenarios

#### Scenario: Standard Retail fee deduction and exact even split
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![4_983, 4_982] })`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`

#### Scenario: Uneven weighted split with multi-cent prefix remainder distribution
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0`, `net_cents == 100`, `base = [33, 33, 33]`, and `rem = 1`
- **AND** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 100, shares_cents: vec![34, 33, 33] })`

#### Scenario: Remainder of 2 cents distributed to prefix indices 0 and 1
- **GIVEN** `gross_cents = 101`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** `base = [33, 33, 33]` and `rem = 2`
- **AND** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 101, shares_cents: vec![34, 34, 33] })`

#### Scenario: All five fee tiers apply their exact basis-point rates
- **GIVEN** `gross_cents = 100_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called for each `FeeTier`
- **THEN** `Retail` produces `fee_cents = 350`, `Plus` produces `fee_cents = 200`, `Prime` produces `fee_cents = 100`, `Sovereign` produces `fee_cents = 30`, and `Internal` produces `fee_cents = 0`
- **AND** in every case `net_cents == gross_cents - fee_cents` and `shares_cents == vec![net_cents]`

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Prime`, and `weights = &[2, 3, 5]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0, 0] })`

#### Scenario: Negative gross amount returns error
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Retail`, and `weights = &[1, 2]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::NegativeGrossAmount(-1))`

#### Scenario: Empty weights slice returns error
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Plus`, and `weights = &[]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`

#### Scenario: Zero or negative weight returns error
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Sovereign`, and `weights = &[5, 0, 3]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })`
- **AND** calling with `weights = &[5, -2]` returns `Err(SplitError::NonPositiveWeight { index: 1, weight: -2 })`

#### Scenario: Checked arithmetic prevents overflow panic
- **GIVEN** `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::ArithmeticOverflow)` without panicking
