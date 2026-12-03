# Specification: `bps_split_rs` Basis-Point Fee & Pro-Rata Split Allocator

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes basis-point (bps) fees and pro-rata integer cent distributions using exact `i128` arithmetic. All monetary calculations strictly conserve total cents without floating-point arithmetic, and library code forbids `unwrap()`, `expect()`, and `panic!`.

---

## 2. Public API Contract

Target file: `src/lib.rs` (crate `bps_split_rs`, Rust 2024 edition).

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount,
    EmptyWeights,
    NonPositiveWeight,
    ArithmeticOverflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

---

## 3. Persona User Stories

- **US-1 (Treasury & Settlement Engineer):** As a settlement engineer, I want to deduct a tiered basis-point fee from a gross cent amount using exact integer arithmetic, so that fee calculations never introduce floating-point rounding drift.
- **US-2 (Ledger Accountant):** As a ledger accountant, I want the net amount to be split pro-rata across weighted recipients with any remainder cents distributed deterministically to the leading indices, so that `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` always holds.
- **US-3 (Platform Reliability Engineer):** As a reliability engineer, I want `allocate_bps_split` to return explicit `Result<SplitAllocation, SplitError>` values on invalid inputs or overflow without `unwrap()`, `expect()`, or `panic!`, so that production services never crash on malformed requests.

---

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `tier` is `FeeTier::Retail`, `FeeTier::Plus`, `FeeTier::Prime`, `FeeTier::Sovereign`, or `FeeTier::Internal`, THE SYSTEM SHALL map the tier to `35`, `20`, `10`, `3`, or `0` basis points respectively.
- **REQ-2 (Non-Negative Gross Validation):** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossAmount)` without panicking.
- **REQ-3 (Non-Empty Weights Validation):** WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)` without panicking.
- **REQ-4 (Positive Weight Validation):** WHEN any element in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight)` without panicking.
- **REQ-5 (Exact Fee and Net Computation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact checked integer arithmetic.
- **REQ-6 (Pro-Rata Share and Remainder Distribution):** WHEN inputs are valid, THE SYSTEM SHALL compute `total_weight = sum(weights)`, `base_i = (net_cents * weights[i]) / total_weight` for each index `i`, and `rem = net_cents - sum(base_i)`, and SHALL add `+1` cent to each prefix index `0..rem` so that `shares_cents.len() == weights.len()` and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.
- **REQ-7 (Overflow Containment & Panic-Free Library):** WHEN any intermediate multiplication or summation overflows `i128`, THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)`, and THE SYSTEM SHALL NOT contain `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.

---

## 5. Acceptance Scenarios

#### Scenario: Standard fee deduction and exact pro-rata split with remainder
- GIVEN `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = [1, 1, 1]`
- WHEN `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- THEN `Ok(SplitAllocation)` is returned with `fee_cents == 35`, `net_cents == 9_965`, and `shares_cents == vec![3_322, 3_322, 3_321]`
- AND `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`

#### Scenario: Zero-fee Internal tier with single and multiple weights
- GIVEN `gross_cents = 1_005`, `tier = FeeTier::Internal` (0 bps), and `weights = [2, 3]`
- WHEN `allocate_bps_split(1_005, FeeTier::Internal, &[2, 3])` is called
- THEN `Ok(SplitAllocation)` is returned with `fee_cents == 0`, `net_cents == 1_005`, and `shares_cents == vec![402, 603]`
- AND `fee_cents + shares_cents.iter().sum::<i128>() == 1_005`

#### Scenario: All fee tiers apply exact basis points
- GIVEN `gross_cents = 100_000` and `weights = [1]`
- WHEN `allocate_bps_split` is called for `Retail`, `Plus`, `Prime`, `Sovereign`, and `Internal`
- THEN `fee_cents` equals `350`, `200`, `100`, `30`, and `0` respectively, and `net_cents == 100_000 - fee_cents`

#### Scenario: Zero gross amount succeeds with zero fee and zero shares
- GIVEN `gross_cents = 0`, `tier = FeeTier::Plus`, and `weights = [10, 20]`
- WHEN `allocate_bps_split(0, FeeTier::Plus, &[10, 20])` is called
- THEN `Ok(SplitAllocation)` is returned with `fee_cents == 0`, `net_cents == 0`, and `shares_cents == vec![0, 0]`

#### Scenario: Negative gross amount rejected
- GIVEN `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = [1, 2]`
- WHEN `allocate_bps_split(-1, FeeTier::Prime, &[1, 2])` is called
- THEN `Err(SplitError::NegativeGrossAmount)` is returned

#### Scenario: Empty weights slice rejected
- GIVEN `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = []`
- WHEN `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` is called
- THEN `Err(SplitError::EmptyWeights)` is returned

#### Scenario: Zero or negative weight rejected
- GIVEN `gross_cents = 1_000`, `tier = FeeTier::Retail`, and `weights = [5, 0]` or `weights = [5, -2]`
- WHEN `allocate_bps_split` is called
- THEN `Err(SplitError::NonPositiveWeight)` is returned

#### Scenario: Checked arithmetic prevents panic on i128 overflow
- GIVEN `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = [1]`
- WHEN `allocate_bps_split(i128::MAX, FeeTier::Retail, &[1])` is called
- THEN `Err(SplitError::ArithmeticOverflow)` is returned without panicking
