# Specification: `bps_split_rs`

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes exact integer basis-point (bps) fees and pro-rata weighted cent allocations without floating-point arithmetic or panicking calls (`unwrap()`, `expect()`, `panic!`).

---

## 2. Persona User Stories

- **US-1 (Treasury Engineer):** As a treasury engineer, I want to deduct a tiered basis-point fee from a gross integer cent amount using exact integer division, so that fee calculations never suffer from floating-point rounding drift.
- **US-2 (Settlement Service Developer):** As a settlement service developer, I want to split the net cents across participants according to positive integer weights with deterministic prefix remainder distribution, so that every cent is strictly conserved (`fee_cents + sum(shares_cents) == gross_cents`).
- **US-3 (Platform Reliability Engineer):** As a platform reliability engineer, I want invalid inputs (negative gross amounts, empty weights, non-positive weights, or arithmetic overflow) to return typed `Result<SplitAllocation, SplitError>` errors without `unwrap()`, `expect()`, or `panic!`, so that calling services never crash on malformed requests.

---

## 3. Public API Contract (`src/lib.rs`)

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

### Basis-Point Mapping

| `FeeTier` Variant | Basis Points (`bps`) |
|---|---|
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

---

## 4. EARS Requirements

- **REQ-1 (Fee Tier Mapping):** WHEN `allocate_bps_split` is called with a `FeeTier`, THE SYSTEM SHALL map `Retail` to 35 bps, `Plus` to 20 bps, `Prime` to 10 bps, `Sovereign` to 3 bps, and `Internal` to 0 bps.
- **REQ-2 (Negative Gross Validation):** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossAmount)`.
- **REQ-3 (Empty Weights Validation):** WHEN `weights.is_empty()`, THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-4 (Non-Positive Weight Validation):** WHEN any element `w` in `weights` satisfies `w <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight)`.
- **REQ-5 (Exact Integer Fee and Net Calculation):** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact `i128` integer arithmetic without floating-point operations.
- **REQ-6 (Exact Pro-Rata Base Shares):** WHEN inputs are valid, THE SYSTEM SHALL compute `total_weight = sum(weights)` and each base share `base_i = (net_cents * weights[i]) / total_weight` using exact `i128` integer arithmetic.
- **REQ-7 (Deterministic Prefix Remainder Distribution):** WHEN `rem = net_cents - sum(base)` is non-zero, THE SYSTEM SHALL add `+1` cent to each share at prefix indices `0 .. rem` (i.e., `0 ..= rem - 1`) so that `shares_cents.iter().sum::<i128>() == net_cents`.
- **REQ-8 (Strict Cent Conservation):** WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents` and `allocation.shares_cents.len() == weights.len()`.
- **REQ-9 (Panic-Free Library Code):** THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`, and SHALL use checked arithmetic returning `Err(SplitError::ArithmeticOverflow)` if intermediate `i128` operations overflow.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier split with exact remainder distribution
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![3_322, 3_322, 3_321] })`, where `rem = 2` is distributed as `+1` to indices `0` and `1`, and `35 + 3_322 + 3_322 + 3_321 == 10_000`.

#### Scenario: Internal tier applies zero fee
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Internal` (0 bps), and `weights = &[3, 7]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Internal, &[3, 7])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 1_000, shares_cents: vec![300, 700] })`.

#### Scenario: Zero gross amount is accepted
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Prime` (10 bps), and `weights = &[2, 5]`
- **WHEN** `allocate_bps_split(0, FeeTier::Prime, &[2, 5])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Plus and Sovereign tiers compute exact truncated fees
- **GIVEN** `gross_cents = 1_234` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called with `FeeTier::Plus` (20 bps) and `FeeTier::Sovereign` (3 bps)
- **THEN** `Plus` yields `fee_cents = (1_234 * 20) / 10_000 = 2` and `net_cents = 1_232`, and `Sovereign` yields `fee_cents = (1_234 * 3) / 10_000 = 0` and `net_cents = 1_234`.

#### Scenario: Negative gross amount is rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Retail`, and `weights = &[1, 2]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Retail, &[1, 2])` is called
- **THEN** it returns `Err(SplitError::NegativeGrossAmount)`.

#### Scenario: Empty weights slice is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Plus`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Plus, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative weight is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Prime`, and `weights = &[5, 0]` or `weights = &[5, -3]`
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight)`.
