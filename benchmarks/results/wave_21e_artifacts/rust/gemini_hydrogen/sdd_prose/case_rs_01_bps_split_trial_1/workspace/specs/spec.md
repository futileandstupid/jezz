# Specification: bps_split_rs

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) providing exact integer basis-point (bps) fee deduction and pro-rata cent allocation across weighted recipients. All monetary computations use exact `i128` integer arithmetic with zero floating-point operations and zero panicking constructs (`unwrap()`, `expect()`, `panic!`) in library code.

## 2. Public API & Signatures

Crate name: `bps_split_rs` (`src/lib.rs`)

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

### Fee Tier Basis Points Mapping
- `FeeTier::Retail` -> `35` bps
- `FeeTier::Plus` -> `20` bps
- `FeeTier::Prime` -> `10` bps
- `FeeTier::Sovereign` -> `3` bps
- `FeeTier::Internal` -> `0` bps

## 3. User Stories

### US-1: Basis-Point Fee Deduction
As a settlement platform engineer, I want to deduct a deterministic basis-point fee from a gross cent amount according to a `FeeTier`, so that fee revenue is computed without floating-point rounding drift.

### US-2: Exact Pro-Rata Remainder Distribution
As a treasury accountant, I want the net cents after fee deduction to be split across positive integer weights with any indivisible remainder cents distributed `+1` cent to the prefix indices `0 .. rem - 1`, so that `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` holds for every valid allocation.

### US-3: Non-Panicking Input Validation
As a library consumer, I want `allocate_bps_split` to return descriptive `Result<SplitAllocation, SplitError>` errors on negative gross amounts, empty weights, non-positive weights, or arithmetic overflow without ever calling `unwrap()`, `expect()`, or `panic!`, so that my production service remains fault-tolerant.

## 4. Functional Requirements (EARS)

- **REQ-1 (Fee Tier Lookup):** WHEN `allocate_bps_split` receives a `FeeTier` variant, THE SYSTEM SHALL map `Retail` to `35`, `Plus` to `20`, `Prime` to `10`, `Sovereign` to `3`, and `Internal` to `0` basis points.
- **REQ-2 (Gross Validation):** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGross)`.
- **REQ-3 (Empty Weights Validation):** WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-4 (Weight Positivity Validation):** WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight)`.
- **REQ-5 (Exact Fee & Net Computation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact checked `i128` integer arithmetic.
- **REQ-6 (Pro-Rata Base & Prefix Remainder Distribution):** WHEN `net_cents` and `weights` are valid, THE SYSTEM SHALL compute `total_weight = sum(weights)`, `base_i = (net_cents * weights[i]) / total_weight` for each index `i`, and `rem = net_cents - sum(base)`, and THE SYSTEM SHALL add `1` cent to each `shares_cents[i]` for `0 <= i < rem`.
- **REQ-7 (Conservation Invariant):** WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents` and `allocation.shares_cents.len() == weights.len()`.
- **REQ-8 (Overflow Safety & No Panics):** WHEN intermediate `i128` arithmetic overflows, THE SYSTEM SHALL return `Err(SplitError::Overflow)` without invoking `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and even split with remainder
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![3_322, 3_322, 3_321] })`, where `35 + 3_322 + 3_322 + 3_321 == 10_000`.

#### Scenario: Internal tier zero fee and weighted split
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 2, 3]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Internal, &[1, 2, 3])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 1_000, shares_cents: vec![167, 334, 499] })` (base `[166, 333, 500]`? Wait: `(1000*1)/6 = 166`, `(1000*2)/6 = 333`, `(1000*3)/6 = 500`; sum = `999`, `rem = 1`, prefix `+1` at index 0 -> `[167, 333, 500]`, sum = `1_000`).

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Prime`, and `weights = &[5, 10]`
- **WHEN** `allocate_bps_split(0, FeeTier::Prime, &[5, 10])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Negative gross amount rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Plus`, and `weights = &[1]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Plus, &[1])` is called
- **THEN** it returns `Err(SplitError::NegativeGross)`.

#### Scenario: Empty weights slice rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative weight rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Retail`, and `weights = &[2, 0]` or `&[2, -3]`
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight)`.

#### Scenario: All fee tiers apply exact integer truncation
- **GIVEN** `gross_cents = 999` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called for `Retail` (35), `Plus` (20), `Prime` (10), `Sovereign` (3), and `Internal` (0)
- **THEN** `fee_cents` equals `(999 * bps) / 10_000` (`3`, `1`, `0`, `0`, `0` respectively) and `fee_cents + shares_cents[0] == 999`.
