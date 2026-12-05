# Specification: bps_split_rs

## 1. Overview

The `bps_split_rs` crate (targeting Rust 2024 edition) provides exact integer basis-point (bps) fee deduction and pro-rata weighted cent allocation in `src/lib.rs`, with integration tests in `tests/bps_split_test.rs`. All monetary calculations use `i128` integer arithmetic to strictly conserve total cents without floating-point arithmetic, `unwrap()`, `expect()`, or `panic!` in library code.

## 2. Persona User Stories

- **As a** payment settlement engineer, **I want** to deduct a tier-based basis-point fee from a gross cent amount using exact integer arithmetic, **so that** no fractional cents are lost or rounded inconsistently.
- **As a** treasury allocation service developer, **I want** to split net cents across weighted recipients with deterministic `+1` cent prefix remainder distribution, **so that** `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` always holds.
- **As a** library consumer, **I want** invalid inputs such as negative gross amounts, empty weight slices, or non-positive weights to return explicit `Result<SplitAllocation, SplitError>` errors, **so that** my application handles validation failures safely without panics.

## 3. Public API Signatures

Defined in `src/lib.rs` (crate `bps_split_rs`):

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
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
    NegativeGrossCents,
    EmptyWeights,
    NonPositiveWeight,
    Overflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `FeeTier` is evaluated for basis points, THE SYSTEM SHALL map `Retail` to `35`, `Plus` to `20`, `Prime` to `10`, `Sovereign` to `3`, and `Internal` to `0` bps.
- **REQ-2 (Input Validation — Gross Cents):** WHEN `allocate_bps_split` is called with `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossCents)` without panicking.
- **REQ-3 (Input Validation — Empty Weights):** WHEN `allocate_bps_split` is called with an empty `weights` slice (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)` without panicking.
- **REQ-4 (Input Validation — Non-Positive Weights):** WHEN `allocate_bps_split` is called with any element in `weights` where `weight <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight)` without panicking.
- **REQ-5 (Exact Fee & Net Computation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact `i128` integer arithmetic.
- **REQ-6 (Pro-Rata Base & Remainder Distribution):** WHEN distributing `net_cents` across `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) / sum(weights)` for each index `i`, compute `rem = net_cents - sum(base)`, and add `+1` cent to prefix indices `0 .. rem` (i.e., `0 ..= rem - 1` when `rem > 0`).
- **REQ-7 (Conservation Invariant):** WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.shares_cents.len() == weights.len()`, `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`, and `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`.
- **REQ-8 (No Panics & Overflow Safety):** WHEN any arithmetic operation in `src/lib.rs` is executed, THE SYSTEM SHALL NOT call `unwrap()`, `expect()`, or `panic!`, and SHALL return `Err(SplitError::Overflow)` if checked `i128` arithmetic overflows.

## 5. Acceptance Scenarios

#### Scenario: Exact Retail split with zero remainder
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = [1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![4_983, 4_982] })` where `rem = 1` adds `+1` cent to index `0`, and `35 + 4_983 + 4_982 == 10_000`.

#### Scenario: Internal tier with zero fee and multi-cent remainder
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = [1, 1, 1]`
- **WHEN** `allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 100, shares_cents: vec![34, 33, 33] })` where `base = [33, 33, 33]` and `rem = 1` adds `+1` to index `0`.

#### Scenario: Remainder distributed across multiple prefix indices
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Internal` (0 bps), and `weights = [1, 1, 1]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** `base = [333, 333, 333]`, `rem = 1`, and `shares_cents == vec![334, 333, 333]`; and for `gross_cents = 101`, `weights = [1, 1, 1]`, `rem = 2` yields `shares_cents == vec![35, 34, 33]`? Wait: `101 / 3 = 33`, `rem = 2`, so indices `0..2` get `+1` yielding `vec![34, 34, 33]` and `34 + 34 + 33 == 101`.

#### Scenario: Plus, Prime, and Sovereign fee tiers
- **GIVEN** `gross_cents = 100_000` and `weights = [3, 1]`
- **WHEN** `allocate_bps_split` is called with `FeeTier::Plus` (20 bps), `FeeTier::Prime` (10 bps), and `FeeTier::Sovereign` (3 bps)
- **THEN** `fee_cents` equals `200`, `100`, and `30` respectively, `net_cents` equals `99_800`, `99_900`, and `99_970` respectively, and `fee_cents + shares_cents.iter().sum::<i128>() == 100_000` in every case.

#### Scenario: Zero gross cents
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Retail`, and `weights = [2, 3]`
- **WHEN** `allocate_bps_split(0, FeeTier::Retail, &[2, 3])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Reject negative gross cents
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = [1, 2]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Prime, &[1, 2])` is called
- **THEN** it returns `Err(SplitError::NegativeGrossCents)`.

#### Scenario: Reject empty weights
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Plus`, and `weights = []`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Plus, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Reject zero or negative weight
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = [10, 0]` or `weights = [10, -5]`
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight)`.
