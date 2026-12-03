# Specification: `bps_split_rs`

## Overview

The `bps_split_rs` Rust crate (targeting Rust 2024 edition) provides deterministic, exact integer basis-point (bps) fee deduction and weighted pro-rata cent allocation. Library code in `src/lib.rs` MUST NOT use `unwrap()`, `expect()`, or `panic!`, and MUST return explicit `Result<SplitAllocation, SplitError>` values. All monetary calculations use `i128` integer arithmetic so that total cents are strictly conserved.

## Public API Signatures

Crate: `bps_split_rs` (`src/lib.rs`), verified by integration tests in `tests/bps_split_test.rs`.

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
    ArithmeticOverflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

## User Stories

1. **Fee Tier Deduction**
   As a settlement engineer, I want to deduct a basis-point fee based on a discrete `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) using exact integer arithmetic, so that fee calculations are deterministic and free of floating-point rounding drift.

2. **Weighted Pro-Rata Allocation & Cent Conservation**
   As a ledger architect, I want the remaining net cents to be split across positive integer weights with any integer division remainder distributed deterministically (+1 cent to prefix indices `0 .. rem - 1`), so that `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` always holds.

3. **Panic-Free Input Validation**
   As a library consumer, I want invalid inputs (negative gross cents, empty weights, non-positive weights, or integer overflow) to return structured `Err(SplitError)` values without `unwrap()`, `expect()`, or `panic!`, so that calling services never crash on malformed requests.

## Requirements (EARS)

1. **REQ-01 (Fee Tier Mapping):** WHEN `allocate_bps_split` receives a `FeeTier`, THE SYSTEM SHALL map `FeeTier::Retail` to `35` bps, `FeeTier::Plus` to `20` bps, `FeeTier::Prime` to `10` bps, `FeeTier::Sovereign` to `3` bps, and `FeeTier::Internal` to `0` bps.
2. **REQ-02 (Negative Gross Validation):** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGross)` without panicking.
3. **REQ-03 (Empty Weights Validation):** WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)` without panicking.
4. **REQ-04 (Non-Positive Weight Validation):** WHEN any element in `weights` is `<= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight)` without panicking.
5. **REQ-05 (Exact Fee & Net Computation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact `i128` integer arithmetic.
6. **REQ-06 (Pro-Rata Base & Remainder Distribution):** WHEN distributing `net_cents` across `weights`, THE SYSTEM SHALL compute `total_weight = sum(weights)`, `base_i = (net_cents * weights[i]) / total_weight`, `rem = net_cents - sum(base_i)`, and add `+1` cent to `shares_cents[i]` for each prefix index `0 <= i < rem`.
7. **REQ-07 (Strict Cent Conservation):** WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.shares_cents.len() == weights.len()`, `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`, and `allocation.fee_cents + allocation.net_cents == gross_cents`.
8. **REQ-08 (Panic-Free & Overflow-Safe Execution):** WHEN executing any operation in `src/lib.rs`, THE SYSTEM SHALL NOT invoke `unwrap()`, `expect()`, or `panic!`, and SHALL return `Err(SplitError::ArithmeticOverflow)` if checked `i128` arithmetic overflows.

## Acceptance Scenarios

#### Scenario: Exact fee and pro-rata split with remainder distribution
GIVEN `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
WHEN `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
THEN it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![3_322, 3_322, 3_321] })`, where `rem = 2` is distributed as `+1` cent to indices `0` and `1`, and `35 + 3_322 + 3_322 + 3_321 == 10_000`.

#### Scenario: Zero fee tier (`Internal`) with weighted split
GIVEN `gross_cents = 1_000`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 3]`
WHEN `allocate_bps_split(1_000, FeeTier::Internal, &[1, 3])` is called
THEN it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 1_000, shares_cents: vec![250, 750] })`.

#### Scenario: Zero gross cents
GIVEN `gross_cents = 0`, `tier = FeeTier::Prime` (10 bps), and `weights = &[2, 5]`
WHEN `allocate_bps_split(0, FeeTier::Prime, &[2, 5])` is called
THEN it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Negative gross cents rejected
GIVEN `gross_cents = -1`, `tier = FeeTier::Plus`, and `weights = &[1]`
WHEN `allocate_bps_split(-1, FeeTier::Plus, &[1])` is called
THEN it returns `Err(SplitError::NegativeGross)`.

#### Scenario: Empty weights slice rejected
GIVEN `gross_cents = 500`, `tier = FeeTier::Sovereign`, and `weights = &[]`
WHEN `allocate_bps_split(500, FeeTier::Sovereign, &[])` is called
THEN it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative weight rejected
GIVEN `gross_cents = 500`, `tier = FeeTier::Sovereign`, and `weights = &[10, 0]` or `&[10, -5]`
WHEN `allocate_bps_split` is called
THEN it returns `Err(SplitError::NonPositiveWeight)`.
