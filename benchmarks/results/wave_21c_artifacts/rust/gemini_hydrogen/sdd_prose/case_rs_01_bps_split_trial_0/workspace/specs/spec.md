# Specification: `bps_split_rs`

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes basis-point (bps) fee deductions and exact pro-rata integer cent distributions across weighted recipients. All monetary calculations use exact `i128` integer arithmetic to guarantee strict cent conservation without floating-point rounding errors or panics in library code.

## 2. Public API Contract (`src/lib.rs`)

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
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

## 3. Persona User Stories

- **Story 1 — Payment Settlement Engineer:** As a payment settlement engineer, I want to deduct a tiered basis-point fee from a gross cent amount using exact integer division, so that platform fees are deterministic and free of floating-point drift.
- **Story 2 — Treasury Allocation Developer:** As a treasury allocation developer, I want to split the net cent amount across weighted recipients with deterministic `+1` cent prefix remainder distribution, so that every cent of `gross_cents` is strictly conserved (`fee_cents + shares_cents.iter().sum() == gross_cents`).
- **Story 3 — Reliability & Risk Engineer:** As a reliability and risk engineer, I want invalid inputs (negative gross amounts, empty weight slices, or non-positive weights) to return explicit `Result::Err(SplitError)` values without `unwrap()`, `expect()`, or `panic!`, so that calling services never crash on malformed requests.

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `allocate_bps_split` is called with a `FeeTier`, THE SYSTEM SHALL map `FeeTier::Retail` to `35` bps, `FeeTier::Plus` to `20` bps, `FeeTier::Prime` to `10` bps, `FeeTier::Sovereign` to `3` bps, and `FeeTier::Internal` to `0` bps.
- **REQ-2 (Gross Amount Validation):** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError)` without computing a split.
- **REQ-3 (Empty Weights Validation):** WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError)` without computing a split.
- **REQ-4 (Weight Positivity Validation):** WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return `Err(SplitError)` without computing a split.
- **REQ-5 (Exact Fee & Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact `i128` integer arithmetic.
- **REQ-6 (Pro-Rata Base Shares & Prefix Remainder):** WHEN `net_cents` and `weights` are valid, THE SYSTEM SHALL compute `total_weight = weights.iter().sum()`, `base_i = (net_cents * weights[i]) / total_weight` for each index `i`, and `rem = net_cents - sum(base_i)`, and SHALL add `+1` cent to each share at prefix indices `0 .. rem` (i.e., `0` through `rem - 1` inclusive when `rem > 0`).
- **REQ-7 (Cent Conservation Invariant):** WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.shares_cents.len() == weights.len()`, `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`, and `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`.
- **REQ-8 (Panic-Free Library Implementation):** WHILE executing any function in `src/lib.rs`, THE SYSTEM SHALL NOT invoke `unwrap()`, `expect()`, or `panic!`, and SHALL return `Err(SplitError)` on any checked arithmetic overflow.
- **REQ-9 (Integration Test Coverage):** THE SYSTEM SHALL provide `#[test]` integration tests in `tests/bps_split_test.rs` verifying all `FeeTier` bps rates, zero-gross and remainder-prefix edge cases, conservation invariants, and all error conditions.

## 5. Acceptance Scenarios

#### Scenario: Standard Retail Fee with Remainder Prefix Distribution
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (`35` bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- **THEN** `fee_cents == 35`, `net_cents == 9_965`, `base_i == 3_321` for each index, `rem == 2`, and `shares_cents == vec![3_322, 3_322, 3_321]`, conserving `35 + 3_322 + 3_322 + 3_321 == 10_000`.

#### Scenario: Internal Tier Zero Fee with Weighted Split
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Internal` (`0` bps), and `weights = &[3, 7]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Internal, &[3, 7])` is called
- **THEN** `fee_cents == 0`, `net_cents == 1_000`, and `shares_cents == vec![300, 700]`.

#### Scenario: Zero Gross Cents
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Prime` (`10` bps), and `weights = &[2, 5]`
- **WHEN** `allocate_bps_split(0, FeeTier::Prime, &[2, 5])` is called
- **THEN** `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })` is returned.

#### Scenario: All FeeTier Rates Conserve Gross Cents
- **GIVEN** `gross_cents = 100_000` and `weights = &[1, 2, 3, 4]`
- **WHEN** `allocate_bps_split` is called for `Retail` (35 bps -> `fee_cents = 350`), `Plus` (20 bps -> `fee_cents = 200`), `Prime` (10 bps -> `fee_cents = 100`), `Sovereign` (3 bps -> `fee_cents = 30`), and `Internal` (0 bps -> `fee_cents = 0`)
- **THEN** each call returns `Ok(alloc)` with the expected `fee_cents` and `alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>() == 100_000`.

#### Scenario: Negative Gross Cents Rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Plus`, and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Plus, &[1, 1])` is called
- **THEN** `Err(SplitError)` is returned.

#### Scenario: Empty Weights Rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` is called
- **THEN** `Err(SplitError)` is returned.

#### Scenario: Zero or Negative Weight Rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Prime`, and `weights = &[1, 0, 2]` or `weights = &[1, -5, 2]`
- **WHEN** `allocate_bps_split` is called
- **THEN** `Err(SplitError)` is returned.
