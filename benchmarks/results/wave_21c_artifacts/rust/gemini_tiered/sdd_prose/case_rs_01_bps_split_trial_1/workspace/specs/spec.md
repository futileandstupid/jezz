# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Split Allocator

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes basis-point (bps) fees and exact integer pro-rata allocations across weighted recipients. All monetary calculations use exact `i128` integer arithmetic without floating-point operations, and all library code uses explicit `Result<T, E>` error handling without `unwrap()`, `expect()`, or `panic!`.

---

## 2. Public API & Module Signatures

- **Crate Name**: `bps_split_rs`
- **Edition**: Rust `2024`
- **Library Entrypoint**: `src/lib.rs`
- **Integration Test Suite**: `tests/bps_split_test.rs`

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
    NegativeGrossAmount(i128),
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

### Fee Tier Basis-Point Schedule

| `FeeTier` Variant | Basis Points (`bps`) |
|---|---|
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

---

## 3. Persona User Stories

### US-1: Tiered Basis-Point Fee Deduction
- **As a** payment settlement engineer,
- **I want** to deduct a tier-specific basis-point fee (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) from a gross amount in integer cents,
- **so that** fee revenue is computed deterministically without floating-point rounding drift.

### US-2: Exact Pro-Rata Split with Remainder Conservation
- **As a** financial ledger maintainer,
- **I want** the post-fee net cents to be distributed across positive integer weights with any indivisible remainder allocated as `+1` cent to prefix indices `0 .. rem - 1`,
- **so that** `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` always holds down to the single cent.

### US-3: Explicit, Panic-Free Input Validation
- **As a** downstream Rust service developer,
- **I want** invalid inputs (negative gross amounts, empty weight slices, non-positive weights, or integer overflows) to return descriptive `Err(SplitError)` values without panicking,
- **so that** my settlement pipeline can safely reject malformed requests and remain resilient in production.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Mapping
- **REQ-1.1**: THE SYSTEM SHALL map `FeeTier` variants to exact integer basis points via a lookup/match expression: `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0`.
- **REQ-1.2**: WHEN `allocate_bps_split` receives a valid `gross_cents` and `tier`, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` using integer truncation toward zero and `net_cents = gross_cents - fee_cents`.

### REQ-2: Pro-Rata Allocation & Remainder Distribution
- **REQ-2.1**: WHEN `weights` is non-empty and all weights are strictly positive (`> 0`), THE SYSTEM SHALL compute `total_weight = sum(weights)` and for each index `i`, compute `base_i = (net_cents * weights[i]) / total_weight`.
- **REQ-2.2**: WHEN `rem = net_cents - sum(base)` is greater than zero, THE SYSTEM SHALL add `+1` cent to each share at prefix indices `0 .. rem` (i.e., indices `0` through `rem - 1` inclusive).
- **REQ-2.3**: THE SYSTEM SHALL guarantee that `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

### REQ-3: Input Validation & Fault Handling
- **REQ-3.1**: WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossAmount(gross_cents))`.
- **REQ-3.2**: WHEN `weights.is_empty()`, THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-3.3**: WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })`.
- **REQ-3.4**: WHEN intermediate checked `i128` arithmetic overflows, THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` instead of panicking or wrapping.
- **REQ-3.5**: THE SYSTEM SHALL implement `std::fmt::Display` and `std::error::Error` for `SplitError`.

### REQ-4: Implementation & Safety Constraints
- **REQ-4.1**: THE SYSTEM SHALL NOT use floating-point types (`f32`, `f64`) anywhere in `src/lib.rs`.
- **REQ-4.2**: THE SYSTEM SHALL NOT call `unwrap()`, `expect()`, or `panic!()` anywhere in library code (`src/lib.rs`).
- **REQ-4.3**: THE SYSTEM SHALL verify all normal flows, fee tiers, conservation invariants, and error cases via Rust `#[test]` integration tests in `tests/bps_split_test.rs`.

---

## 5. Acceptance Scenarios

#### Scenario: Retail fee tier with equal weights and remainder distribution
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- **THEN** `fee_cents` is `35`, `net_cents` is `9_965`, base shares are `[3_321, 3_321, 3_321]` with `rem = 2`, prefix indices `0..2` receive `+1`, resulting in `shares_cents == vec![3_322, 3_322, 3_321]`, and `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`.

#### Scenario: Internal fee tier applies zero fee
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 2, 3]`
- **WHEN** `allocate_bps_split(100, FeeTier::Internal, &[1, 2, 3])` is called
- **THEN** `fee_cents` is `0`, `net_cents` is `100`, base shares are `[16, 33, 50]` with `rem = 1`, prefix index `0` receives `+1`, resulting in `shares_cents == vec![17, 33, 50]`, and total cents equal `100`.

#### Scenario: All five fee tiers compute exact basis-point fees
- **GIVEN** `gross_cents = 100_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is invoked for `Retail`, `Plus`, `Prime`, `Sovereign`, and `Internal`
- **THEN** `fee_cents` equals `350`, `200`, `100`, `30`, and `0` respectively, and `shares_cents` equals `vec![net_cents]` in each case.

#### Scenario: Zero gross amount succeeds with zero fee and zero shares
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Prime`, and `weights = &[2, 5]`
- **WHEN** `allocate_bps_split(0, FeeTier::Prime, &[2, 5])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Negative gross amount is rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Plus`, and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Plus, &[1, 1])` is called
- **THEN** it returns `Err(SplitError::NegativeGrossAmount(-1))`.

#### Scenario: Empty weights slice is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative weight is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Retail`, and `weights = &[3, 0, 2]` (or `&[3, -5, 2]`)
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })` (or `weight: -5`).

#### Scenario: Integer overflow returns ArithmeticOverflow without panicking
- **GIVEN** `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]`
- **WHEN** `allocate_bps_split(i128::MAX, FeeTier::Retail, &[1])` is called
- **THEN** it returns `Err(SplitError::ArithmeticOverflow)` without panicking.
