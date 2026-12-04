# Specification: bps_split_rs

## Overview
The `bps_split_rs` Rust crate (targeting Rust 2024 edition) provides deterministic, exact integer basis-point (bps) fee deduction and pro-rata cent allocation across weighted recipients. All arithmetic uses `i128` without floating-point operations, `unwrap()`, `expect()`, or `panic!` in library code, strictly conserving total cents.

## Public API Contract

- Crate name: `bps_split_rs`
- Library source: `src/lib.rs`
- Integration tests: `tests/bps_split_test.rs`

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
    NegativeGross,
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

## User Stories

1. **Fee Tier Deduction**
   As a settlement engineer, I want to deduct a deterministic basis-point fee based on `FeeTier` (`Retail`: 35, `Plus`: 20, `Prime`: 10, `Sovereign`: 3, `Internal`: 0 bps) using exact integer division, so that fee calculations never suffer from floating-point rounding drift.

2. **Weighted Pro-Rata Distribution with Remainder Conservation**
   As a treasury operator, I want the remaining `net_cents` split across positive integer `weights` with any remainder cents distributed `+1` cent to prefix indices `0 .. rem - 1`, so that `fee_cents + shares_cents.iter().sum() == gross_cents` always holds.

3. **Strict Input Validation & Panic-Free Safety**
   As a library consumer, I want `allocate_bps_split` to return `Result<SplitAllocation, SplitError>` for invalid inputs (negative gross, empty weights, non-positive weights, or arithmetic overflow) without `unwrap()`, `expect()`, or `panic!`, so that production services never crash on malformed requests.

## EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `allocate_bps_split` receives a `FeeTier`, THE SYSTEM SHALL map `Retail` to `35`, `Plus` to `20`, `Prime` to `10`, `Sovereign` to `3`, and `Internal` to `0` basis points.
- **REQ-2 (Gross Validation):** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGross)`.
- **REQ-3 (Empty Weights Validation):** WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-4 (Weight Positivity Validation):** WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight)`.
- **REQ-5 (Exact Integer Fee & Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact integer arithmetic (returning `Err(SplitError::Overflow)` if checked arithmetic overflows).
- **REQ-6 (Pro-Rata Share & Remainder Allocation):** WHEN `net_cents` is split across `weights` with `total_weight = sum(weights)`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) / total_weight` for each index `i`, compute `rem = net_cents - sum(base)`, and add `1` cent to each index `i` in `0 .. rem - 1` (i.e., `i < rem`).
- **REQ-7 (Cent Conservation Invariant):** WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents` and `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`.
- **REQ-8 (No Panics in Library Code):** WHEN compiling and executing `src/lib.rs`, THE SYSTEM SHALL contain zero calls to `unwrap()`, `expect()`, or `panic!`.

## Acceptance Scenarios

#### Scenario: Exact split without remainder
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Plus` (20 bps), and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Plus, &[1, 1])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 20, net_cents: 9_980, shares_cents: vec![4_990, 4_990] })` and `20 + 4_990 + 4_990 == 10_000`.

#### Scenario: Pro-rata split with remainder distributed to prefix indices
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** `fee_cents == 0`, `net_cents == 1_000`, `base = [333, 333, 333]`, `rem = 1`, and `shares_cents == vec![334, 333, 333]`.

#### Scenario: Remainder greater than one cent distributed across prefix
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** `shares_cents == vec![34, 33, 33]`, and for `gross_cents = 101`, `shares_cents == vec![34, 34, 33]`.

#### Scenario: Zero gross cents
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Retail` (35 bps), and `weights = &[2, 3]`
- **WHEN** `allocate_bps_split(0, FeeTier::Retail, &[2, 3])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: All fee tiers apply exact bps rates
- **GIVEN** `gross_cents = 10_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called with `Retail`, `Plus`, `Prime`, `Sovereign`, and `Internal`
- **THEN** `fee_cents` equals `35`, `20`, `10`, `3`, and `0` respectively, and `shares_cents` equals `[net_cents]`.

#### Scenario: Negative gross cents rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = &[1, 2]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Prime, &[1, 2])` is called
- **THEN** it returns `Err(SplitError::NegativeGross)`.

#### Scenario: Empty weights slice rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Prime`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Prime, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Prime`, and `weights = &[5, 0]` or `&[5, -2]`
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight)`.
