# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes basis-point (bps) fees and exact pro-rata integer cent splits across weighted recipients without floating-point arithmetic or panicking code paths (`unwrap()`, `expect()`, `panic!`). Total monetary cents are strictly conserved: `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

---

## 2. Public API Contract

- **Crate**: `bps_split_rs` (Rust edition `2024`)
- **Library module**: `src/lib.rs`
- **Integration test suite**: `tests/bps_split_test.rs`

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
    NegativeGrossCents { gross_cents: i128 },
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

- `SplitError` SHALL implement `std::fmt::Display` and `std::error::Error`.
- `FeeTier` MAY expose a helper method `pub const fn bps(self) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, `Internal => 0`.

---

## 3. Persona User Stories

### US-1: Deterministic Fee Calculation by Tier
**As a** settlement platform engineer,  
**I want** to deduct a tier-specific basis-point fee using exact integer math,  
**so that** fee revenue is predictable across all customer tiers without floating-point rounding drift.

### US-2: Cent-Conserving Pro-Rata Split
**As a** treasury operations analyst,  
**I want** the post-fee net amount to be split across weighted recipients with any integer division remainder distributed as `+1` cent to the first `rem` recipients,  
**so that** every cent of the gross amount is accounted for (`fee_cents + sum(shares_cents) == gross_cents`).

### US-3: Strict Input Validation & Panic-Free Safety
**As a** risk and reliability engineer,  
**I want** invalid inputs (negative gross amounts, empty weight slices, non-positive weights, or arithmetic overflows) to return typed `Result::Err(SplitError)` values without panicking,  
**so that** upstream payment services can handle malformed requests gracefully.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Basis-Point Schedule
- **REQ-1.1**: THE SYSTEM SHALL map `FeeTier` variants to exact integer basis points: `FeeTier::Retail` -> `35`, `FeeTier::Plus` -> `20`, `FeeTier::Prime` -> `10`, `FeeTier::Sovereign` -> `3`, and `FeeTier::Internal` -> `0`.
- **REQ-1.2**: WHEN `allocate_bps_split` receives valid inputs, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact `i128` integer arithmetic (no floating-point types).

### REQ-2: Pro-Rata Allocation & Remainder Distribution
- **REQ-2.1**: WHEN `allocate_bps_split` receives valid inputs with `weights` of length `n` and `total_weight = sum(weights)`, THE SYSTEM SHALL compute each recipient's base share as `base_i = (net_cents * weights[i]) / total_weight` for `0 <= i < n`.
- **REQ-2.2**: WHEN `rem = net_cents - sum(base_i)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each prefix index `i` in `0..rem` (i.e., `0 ..= rem - 1`) such that `shares_cents[i] = base_i + 1` for `i < rem` and `shares_cents[i] = base_i` for `i >= rem`.
- **REQ-2.3**: THE SYSTEM SHALL preserve the invariant `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.iter().sum::<i128>() == net_cents` and `shares_cents.len() == weights.len()` for every `Ok(SplitAllocation)` result.
- **REQ-2.4**: WHEN `gross_cents == 0` and `weights` is valid, THE SYSTEM SHALL return `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0; weights.len()] })`.

### REQ-3: Input Validation & Error Handling
- **REQ-3.1**: IF `gross_cents < 0`, THEN THE SYSTEM SHALL return `Err(SplitError::NegativeGrossCents { gross_cents })`.
- **REQ-3.2**: IF `weights.is_empty()`, THEN THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-3.3**: IF any element `weights[i] <= 0`, THEN THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })`.
- **REQ-3.4**: IF any intermediate `i128` multiplication, addition, or subtraction overflows, THEN THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` rather than panicking or wrapping.

### REQ-4: Code Quality, Safety & Verification
- **REQ-4.1**: THE SYSTEM SHALL target Rust edition `2024` and SHALL NOT contain `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.
- **REQ-4.2**: THE SYSTEM SHALL NOT use `f32` or `f64` floating-point arithmetic anywhere in `src/lib.rs`.
- **REQ-4.3**: THE SYSTEM SHALL include comprehensive integration tests in `tests/bps_split_test.rs` verifying all `FeeTier` rates, exact cent conservation, remainder prefix distribution, boundary values, and every `SplitError` condition.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and pro-rata split with remainder distribution
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Ok(SplitAllocation)` with:
  - `fee_cents == 35`
  - `net_cents == 9_965`
  - `base_i == 3_321` for all 3 entries (`sum(base) == 9_963`, `rem == 2`)
  - `shares_cents == vec![3_322, 3_322, 3_321]`
  - `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`

#### Scenario: All fee tiers apply exact basis-point schedules
- **GIVEN** `gross_cents = 100_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called for each `FeeTier` variant
- **THEN**:
  - `FeeTier::Retail` yields `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == vec![99_650]`
  - `FeeTier::Plus` yields `fee_cents == 200`, `net_cents == 99_800`, `shares_cents == vec![99_800]`
  - `FeeTier::Prime` yields `fee_cents == 100`, `net_cents == 99_900`, `shares_cents == vec![99_900]`
  - `FeeTier::Sovereign` yields `fee_cents == 30`, `net_cents == 99_970`, `shares_cents == vec![99_970]`
  - `FeeTier::Internal` yields `fee_cents == 0`, `net_cents == 100_000`, `shares_cents == vec![100_000]`

#### Scenario: Unequal weights with exact division (zero remainder)
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 3, 6]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 10_000, shares_cents: vec![1_000, 3_000, 6_000] })`

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Retail`, and `weights = &[2, 5]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`

#### Scenario: Small gross amount truncates fee to zero
- **GIVEN** `gross_cents = 5`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 2, 3]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** `fee_cents == 0` (`(5 * 35) / 10_000 == 0`), `net_cents == 5`, `base = [0, 1, 2]`, `rem = 2`, and `shares_cents == vec![1, 2, 2]` with `fee_cents + shares_cents.iter().sum::<i128>() == 5`

#### Scenario: Reject negative gross amount
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Plus`, and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::NegativeGrossCents { gross_cents: -1 })`

#### Scenario: Reject empty weights slice
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Prime`, and `weights = &[]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[5, 0, 3]` (or `&[5, -2, 3]`)
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })` (or `weight: -2`)

#### Scenario: Handle arithmetic overflow without panicking
- **GIVEN** `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]`
- **WHEN** `allocate_bps_split(gross_cents, tier, weights)` is called
- **THEN** it returns `Err(SplitError::ArithmeticOverflow)` without panicking
