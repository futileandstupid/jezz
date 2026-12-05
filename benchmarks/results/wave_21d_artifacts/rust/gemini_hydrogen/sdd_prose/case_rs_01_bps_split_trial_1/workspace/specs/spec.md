# Specification: `bps_split_rs`

## Overview

`bps_split_rs` is a Rust (2024 edition) library crate that computes deterministic, exact integer basis-point (bps) fee deductions and pro-rata cent allocations across weighted recipients. All monetary calculations use `i128` integer arithmetic to guarantee strict cent conservation without floating-point rounding drift, and all public library APIs return `Result<T, SplitError>` without `unwrap()`, `expect()`, or `panic!`.

## Target Artifacts

- Library crate: `src/lib.rs` (crate name: `bps_split_rs`, Rust 2024 edition)
- Integration test suite: `tests/bps_split_test.rs`

## Public API Signatures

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
    NegativeGrossCents,
    EmptyWeights,
    NonPositiveWeight,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

### Fee Tier Basis Points Mapping

| `FeeTier` Variant | Basis Points (`bps`) |
| --- | --- |
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

---

## User Stories

### Story 1: Deterministic Basis-Point Fee Deduction
As a payment settlement engineer, I want to deduct a tier-based basis-point fee from a gross cent amount using exact integer arithmetic, so that platform fees are predictable and never suffer from floating-point precision errors.

### Story 2: Exact Pro-Rata Weighted Distribution with Remainder Allocation
As a ledger reconciliation service, I want the net cents after fee deduction to be split pro-rata according to positive integer weights with any indivisible remainder distributed deterministically to prefix recipients, so that every single cent is conserved (`fee_cents + sum(shares_cents) == gross_cents`).

### Story 3: Explicit Error Handling on Invalid Inputs
As a downstream Rust consumer, I want invalid inputs such as negative gross amounts, empty weight slices, or non-positive weights to return structured `Err(SplitError)` values without panicking, so that caller services remain fault-tolerant and never crash on bad input.

---

## EARS Requirements

### REQ-1: Fee Tier Basis Points Resolution
- **WHEN** `allocate_bps_split` is called with `FeeTier::Retail`, **THE SYSTEM SHALL** apply `35` basis points (`bps = 35`).
- **WHEN** `allocate_bps_split` is called with `FeeTier::Plus`, **THE SYSTEM SHALL** apply `20` basis points (`bps = 20`).
- **WHEN** `allocate_bps_split` is called with `FeeTier::Prime`, **THE SYSTEM SHALL** apply `10` basis points (`bps = 10`).
- **WHEN** `allocate_bps_split` is called with `FeeTier::Sovereign`, **THE SYSTEM SHALL** apply `3` basis points (`bps = 3`).
- **WHEN** `allocate_bps_split` is called with `FeeTier::Internal`, **THE SYSTEM SHALL** apply `0` basis points (`bps = 0`).

### REQ-2: Input Validation
- **WHEN** `gross_cents < 0`, **THE SYSTEM SHALL** return `Err(SplitError::NegativeGrossCents)` without panicking.
- **WHEN** `weights` is empty (`weights.is_empty()`), **THE SYSTEM SHALL** return `Err(SplitError::EmptyWeights)` without panicking.
- **WHEN** any element `w` in `weights` satisfies `w <= 0`, **THE SYSTEM SHALL** return `Err(SplitError::NonPositiveWeight)` without panicking.

### REQ-3: Exact Fee and Net Calculation
- **WHEN** inputs are valid, **THE SYSTEM SHALL** compute `fee_cents = (gross_cents * bps) / 10_000` using exact integer division.
- **WHEN** inputs are valid, **THE SYSTEM SHALL** compute `net_cents = gross_cents - fee_cents`.

### REQ-4: Pro-Rata Weighted Split and Prefix Remainder Distribution
- **WHEN** inputs are valid, **THE SYSTEM SHALL** compute `total_weight = sum(weights)` and each base share `base_i = (net_cents * weights[i]) / total_weight` using exact integer division.
- **WHEN** `rem = net_cents - sum(base_i)` is greater than zero, **THE SYSTEM SHALL** add `+1` cent to each index `i` in `0..rem` (prefix indices `0 .. rem - 1`).
- **THE SYSTEM SHALL** guarantee that `shares_cents.len() == weights.len()`.
- **THE SYSTEM SHALL** guarantee the conservation invariant `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.iter().sum::<i128>() == net_cents`.

### REQ-5: Panic-Free Library Implementation
- **THE SYSTEM SHALL** implement all logic in `src/lib.rs` without `unwrap()`, `expect()`, `panic!`, or floating-point arithmetic.

---

## Acceptance Scenarios

#### Scenario: Retail fee split with exact division
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (`35` bps), and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1])` is called
- **THEN** the function returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![4_983, 4_982] })`
- **AND** `35 + 4_983 + 4_982 == 10_000`.

#### Scenario: Internal tier (0 bps) with uneven weights and prefix remainder
- **GIVEN** `gross_cents = 10`, `tier = FeeTier::Internal` (`0` bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** `fee_cents` is `0`, `net_cents` is `10`, base shares are `[3, 3, 3]` with `rem = 1`
- **AND** `shares_cents` is `vec![4, 3, 3]`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 10`.

#### Scenario: All FeeTier basis points rates
- **GIVEN** `gross_cents = 100_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called for each `FeeTier`
- **THEN** `Retail` yields `fee_cents = 350`, `Plus` yields `fee_cents = 200`, `Prime` yields `fee_cents = 100`, `Sovereign` yields `fee_cents = 30`, and `Internal` yields `fee_cents = 0`.

#### Scenario: Zero gross cents with valid weights
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Plus`, and `weights = &[2, 3]`
- **WHEN** `allocate_bps_split(0, FeeTier::Plus, &[2, 3])` is called
- **THEN** the function returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Negative gross cents rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = &[1, 2]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Prime, &[1, 2])` is called
- **THEN** the function returns `Err(SplitError::NegativeGrossCents)`.

#### Scenario: Empty weights slice rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` is called
- **THEN** the function returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Retail`, and `weights = &[5, 0, 3]` (or `&[5, -2]`) 
- **WHEN** `allocate_bps_split` is called
- **THEN** the function returns `Err(SplitError::NonPositiveWeight)`.
