# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Split Engine

## 1. Overview

`bps_split_rs` is a Rust 2024 library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes basis-point (bps) platform fees and deterministic pro-rata monetary cent allocations across weighted recipients using strictly exact `i128` integer arithmetic. All library code MUST operate without floating-point arithmetic (`f32`/`f64`) and without `unwrap()`, `expect()`, or `panic!()`.

---

## 2. Public API & Module Signatures

- **Crate Name**: `bps_split_rs`
- **Rust Edition**: `2024`
- **Library Source**: `src/lib.rs`
- **Integration Tests**: `tests/bps_split_test.rs`

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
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
    NegativeGross { gross_cents: i128 },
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

### Basis-Point Lookup Mapping

| `FeeTier` Variant | Basis Points (`bps`) |
| --- | ---: |
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

---

## 3. Persona User Stories

### US-1: Tiered Basis-Point Fee Deduction
**As a** settlement platform engineer,
**I want** to deduct a tier-specific basis-point fee from a gross cent amount using exact `i128` integer division,
**so that** fee calculations match contractual fee schedules (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) with zero floating-point rounding drift.

### US-2: Deterministic Pro-Rata Cent Allocation
**As a** treasury operations analyst,
**I want** the post-fee net cents to be split across weighted recipients with any remainder cents distributed as `+1` cent to prefix indices `0 .. rem - 1`,
**so that** every cent of `gross_cents` is strictly conserved (`fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`) and allocations are reproducible.

### US-3: Total & Panic-Free Input Validation
**As a** backend service developer integrating `bps_split_rs`,
**I want** invalid inputs (negative gross amounts, empty weights, non-positive weights, or integer overflows) to return descriptive `Err(SplitError)` values without panicking,
**so that** upstream payment pipelines can handle domain validation errors safely and gracefully.

---

## 4. EARS Requirements

### REQ-1: Basis-Point Fee Calculation
- **REQ-1.1**: WHEN `allocate_bps_split` is called with a valid `gross_cents >= 0` and a `FeeTier` variant, THE SYSTEM SHALL resolve the tier's basis-point rate (`Retail = 35`, `Plus = 20`, `Prime = 10`, `Sovereign = 3`, `Internal = 0`) using a deterministic mapping.
- **REQ-1.2**: WHEN computing the fee for a valid request, THE SYSTEM SHALL calculate `fee_cents = (gross_cents * bps) / 10_000` using exact `i128` integer arithmetic and compute `net_cents = gross_cents - fee_cents`.

### REQ-2: Pro-Rata Split & Remainder Distribution
- **REQ-2.1**: WHEN computing recipient shares from `net_cents` and valid `weights`, THE SYSTEM SHALL compute `total_weight = sum(weights)` and, for each index `i` in `0..weights.len()`, compute the base share `base_i = (net_cents * weights[i]) / total_weight` using exact `i128` integer arithmetic.
- **REQ-2.2**: WHEN `rem = net_cents - sum(base)` is greater than `0`, THE SYSTEM SHALL distribute `+1` cent to each prefix index `i` in `0 .. rem - 1` (i.e., the first `rem` entries of `shares_cents`).
- **REQ-2.3**: WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee that `allocation.shares_cents.len() == weights.len()`, `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`, and `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`.

### REQ-3: Input Validation & Error Reporting
- **REQ-3.1**: WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGross { gross_cents })`.
- **REQ-3.2**: WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-3.3**: WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })` for the first invalid element.
- **REQ-3.4**: WHEN any intermediate integer multiplication, addition, or subtraction would overflow `i128`, THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` instead of panicking or wrapping.
- **REQ-3.5**: THE SYSTEM SHALL implement `std::fmt::Display` and `std::error::Error` for `SplitError`.

### REQ-4: Safety, Arithmetic Purity & Governance
- **REQ-4.1**: THE SYSTEM SHALL NOT use floating-point types (`f32`, `f64`) anywhere in `src/lib.rs`.
- **REQ-4.2**: THE SYSTEM SHALL NOT invoke `unwrap()`, `expect()`, or `panic!()` anywhere in `src/lib.rs`.
- **REQ-4.3**: THE SYSTEM SHALL provide integration tests in `tests/bps_split_test.rs` exercising all fee tiers, remainder distribution, zero gross amount, error variants, and conservation invariants.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and exact even split with no remainder
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(100_000, FeeTier::Retail, &[1, 1])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 350, net_cents: 99_650, shares_cents: vec![49_825, 49_825] })`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 100_000`.

#### Scenario: Pro-rata split distributes remainder to prefix indices
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** `fee_cents = 0`, `net_cents = 100`, `base = [33, 33, 33]`, and `rem = 1`
- **AND** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 100, shares_cents: vec![34, 33, 33] })`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 100`.

#### Scenario: Multi-cent remainder distributes +1 cent across prefix `0 .. rem - 1`
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Plus` (20 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Plus, &[1, 1, 1])` is called
- **THEN** `fee_cents = 20`, `net_cents = 9_980`, `base = [3_326, 3_326, 3_326]`, and `rem = 2`
- **AND** indices `0` and `1` each receive `+1` cent, yielding `shares_cents = vec![3_327, 3_327, 3_326]`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`.

#### Scenario: Prime and Sovereign tier fee rates
- **GIVEN** `gross_cents = 1_000_000` and `weights = &[3, 7]`
- **WHEN** `allocate_bps_split` is called with `FeeTier::Prime` (10 bps)
- **THEN** `fee_cents = 1_000`, `net_cents = 999_000`, and `shares_cents = vec![299_700, 699_300]`
- **WHEN** `allocate_bps_split` is called with `FeeTier::Sovereign` (3 bps)
- **THEN** `fee_cents = 300`, `net_cents = 999_700`, and `shares_cents = vec![299_910, 699_790]`.

#### Scenario: Zero gross amount produces zero fee and zero shares
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Retail`, and `weights = &[2, 5, 3]`
- **WHEN** `allocate_bps_split(0, FeeTier::Retail, &[2, 5, 3])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0, 0] })`.

#### Scenario: Negative gross amount is rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Retail`, and `weights = &[1]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Retail, &[1])` is called
- **THEN** it returns `Err(SplitError::NegativeGross { gross_cents: -1 })`.

#### Scenario: Empty weights slice is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Prime`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Prime, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative recipient weight is rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Plus`, and `weights = &[5, 0, 2]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Plus, &[5, 0, 2])` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Plus, &[5, -3])` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: -3 })`.

#### Scenario: Arithmetic overflow returns error without panicking
- **GIVEN** `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]`
- **WHEN** `allocate_bps_split(i128::MAX, FeeTier::Retail, &[1])` is called
- **THEN** it returns `Err(SplitError::ArithmeticOverflow)` without panicking.
