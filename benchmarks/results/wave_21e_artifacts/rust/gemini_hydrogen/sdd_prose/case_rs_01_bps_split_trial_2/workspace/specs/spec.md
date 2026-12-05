# Specification: `bps_split_rs` — Exact Basis-Points Fee & Pro-Rata Cent Split

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes a basis-points (bps) fee deduction and an exact integer pro-rata distribution across weighted recipients. All monetary calculations use `i128` integer arithmetic with strict conservation of cents and zero panicking paths (`unwrap()`, `expect()`, `panic!`) in library code.

## 2. Public API Contract

Crate name: `bps_split_rs` (`src/lib.rs`)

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

## 3. Persona User Stories

### Story 1: Platform Billing Engineer
As a platform billing engineer, I want to deduct a tiered basis-points fee from a gross cent amount and split the net proceeds across weighted recipients using exact integer arithmetic, so that no fractional cents are lost or created.

### Story 2: Treasury & Settlement Auditor
As a treasury and settlement auditor, I want every allocation to satisfy `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`, so that ledger reconciliation always balances to zero discrepancy.

### Story 3: Reliability Engineer
As a reliability engineer, I want `allocate_bps_split` to return typed `Result<SplitAllocation, SplitError>` values without `unwrap()`, `expect()`, or `panic!`, so that invalid inputs or extreme `i128` values never crash the host service.

## 4. Functional Requirements (EARS)

- **REQ-01 (Fee Tier Mapping)**: WHEN `allocate_bps_split` is called with a `FeeTier`, THE SYSTEM SHALL map `FeeTier::Retail` to `35` bps, `FeeTier::Plus` to `20` bps, `FeeTier::Prime` to `10` bps, `FeeTier::Sovereign` to `3` bps, and `FeeTier::Internal` to `0` bps.
- **REQ-02 (Negative Gross Validation)**: WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossAmount)`.
- **REQ-03 (Empty Weights Validation)**: WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-04 (Non-Positive Weight Validation)**: WHEN any element in `weights` is `<= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight)`.
- **REQ-05 (Fee & Net Calculation)**: WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact integer division truncating toward zero (for non-negative values, floor division).
- **REQ-06 (Pro-Rata Base Shares)**: WHEN `net_cents` and `weights` are valid, THE SYSTEM SHALL compute `total_weight = sum(weights)` and for each index `i` compute `base_i = (net_cents * weights[i]) / total_weight`.
- **REQ-07 (Deterministic Remainder Distribution)**: WHEN `rem = net_cents - sum(base_i)` is greater than zero, THE SYSTEM SHALL add `+1` cent to each prefix share at indices `0 .. rem` (i.e., `0 ..= rem - 1`).
- **REQ-08 (Strict Cent Conservation)**: WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.shares_cents.len() == weights.len()`, `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`, and `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`.
- **REQ-09 (Panic-Free & Checked Arithmetic)**: WHEN intermediate integer operations (`gross_cents * bps`, `sum(weights)`, `net_cents * weights[i]`) would overflow `i128`, THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` and SHALL NOT use `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.

## 5. Acceptance Scenarios

#### Scenario: Exact Retail Fee and Equal Split with Remainder
GIVEN `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![3_322, 3_322, 3_321] })`
AND `35 + 3_322 + 3_322 + 3_321 == 10_000`.

#### Scenario: Internal Tier Zero Fee and Weighted Split
GIVEN `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 2, 3]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN `fee_cents == 0`, `net_cents == 100`, `total_weight == 6`
AND base shares `[16, 33, 50]` have `rem = 1`, yielding `shares_cents = vec![17, 33, 50]`
AND `0 + 17 + 33 + 50 == 100`.

#### Scenario: All Fee Tiers Applied to 100_000 Cents
GIVEN `gross_cents = 100_000` and `weights = &[1]`
WHEN `allocate_bps_split` is called for `Retail`, `Plus`, `Prime`, `Sovereign`, and `Internal`
THEN `fee_cents` equals `350`, `200`, `100`, `30`, and `0` respectively
AND `net_cents` equals `99_650`, `99_800`, `99_900`, `99_970`, and `100_000` respectively.

#### Scenario: Zero Gross Amount
GIVEN `gross_cents = 0`, `tier = FeeTier::Plus`, and `weights = &[2, 3]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Negative Gross Amount Rejected
GIVEN `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = &[1, 1]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError::NegativeGrossAmount)`.

#### Scenario: Empty Weights Slice Rejected
GIVEN `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or Negative Weight Rejected
GIVEN `gross_cents = 1_000`, `tier = FeeTier::Retail`, and `weights = &[5, 0, 3]` (or `&[5, -2]`)
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError::NonPositiveWeight)`.

#### Scenario: Arithmetic Overflow Handled Gracefully
GIVEN `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError::ArithmeticOverflow)` without panicking.
