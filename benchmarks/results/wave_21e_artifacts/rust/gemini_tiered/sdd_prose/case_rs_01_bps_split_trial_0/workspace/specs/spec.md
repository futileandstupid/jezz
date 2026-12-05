# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Overview

The `bps_split_rs` Rust crate (Rust 2024 edition) provides deterministic, exact integer financial arithmetic for deducting a tier-based basis-point (bps) fee from a gross monetary amount in cents and distributing the resulting net cents across weighted recipients with strict cent conservation.

### Target Layout
- Crate name: `bps_split_rs`
- Library implementation: `src/lib.rs`
- Integration test suite: `tests/bps_split_test.rs`

### Governance & Non-Functional Constraints
- **Rust 2024 Edition**: All crate code targets Rust edition `2024`.
- **Panic-Free Library Code**: `src/lib.rs` MUST NOT use `unwrap()`, `expect()`, `panic!`, `unreachable!`, `todo!`, or unchecked indexing/division that can panic at runtime.
- **Exact Integer Arithmetic**: All monetary computations MUST use `i128` exact integer arithmetic with checked operations; floating-point types (`f32`, `f64`) MUST NOT be used.
- **Strict Cent Conservation**: For every successful allocation, `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.iter().sum::<i128>() == net_cents`.

---

## 2. Public API Contract

The crate `bps_split_rs` MUST expose the following exact public items in `src/lib.rs`:

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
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
    NegativeGross { gross_cents: i128 },
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>;
```

`SplitError` SHOULD implement `std::fmt::Display` and `std::error::Error` for idiomatic Rust error handling. `FeeTier` MAY expose a helper method (e.g., `pub const fn bps(self) -> i128`) mapping each variant via a match/lookup table to its exact basis points:

| `FeeTier` Variant | Basis Points (`bps`) |
| --- | --- |
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

---

## 3. User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a payment settlement engineer, I want to compute the exact integer fee and net amount for a gross cent value according to a `FeeTier`, so that fee deductions are deterministic and never suffer from floating-point rounding drift.

### US-2: Weighted Pro-Rata Net Distribution with Deterministic Remainder
As a ledger developer, I want to split the net cents across a slice of positive integer weights and distribute any indivisible remainder cents sequentially to the leading recipients (`0 .. rem - 1`), so that every single cent is conserved and outputs are reproducible.

### US-3: Safe Validation and Structured Error Reporting
As an API consumer, I want invalid inputs (negative gross amounts, empty weight slices, non-positive weights, or integer overflows) to return descriptive `Result::Err(SplitError)` values without panicking, so that upstream settlement pipelines can handle faults gracefully.

### US-4: Comprehensive Integration Verification
As a QA engineer, I want an integration test suite in `tests/bps_split_test.rs` exercising all fee tiers, remainder edge cases, zero-cent allocations, large `i128` values, and all error paths, so that compliance with conservation and safety invariants is continuously verified.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Basis-Point Mapping
- **REQ-1.1**: THE SYSTEM SHALL define `pub enum FeeTier { Retail, Plus, Prime, Sovereign, Internal }` where `Retail = 35`, `Plus = 20`, `Prime = 10`, `Sovereign = 3`, and `Internal = 0` basis points.
- **REQ-1.2**: WHEN `allocate_bps_split` computes the fee for a valid `gross_cents` and `tier`, THE SYSTEM SHALL calculate `fee_cents = (gross_cents * bps) / 10_000` using exact integer division (truncating toward zero) and `net_cents = gross_cents - fee_cents`.

### REQ-2: Input Validation
- **REQ-2.1**: WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGross { gross_cents })`.
- **REQ-2.2**: WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-2.3**: WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })`.
- **REQ-2.4**: WHEN any intermediate integer addition, multiplication, subtraction, or conversion overflows `i128` (or `usize` where indexing is required), THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` instead of panicking or wrapping.

### REQ-3: Exact Pro-Rata Split & Remainder Distribution
- **REQ-3.1**: WHEN inputs are valid, THE SYSTEM SHALL compute `total_weight = sum(weights)` using checked `i128` addition.
- **REQ-3.2**: WHEN computing each recipient's base share for index `i` in `0..weights.len()`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) / total_weight` using exact integer arithmetic.
- **REQ-3.3**: WHEN `rem = net_cents - sum(base_i)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each share at prefix indices `0 .. rem - 1` (i.e., the first `rem` entries of `shares_cents`).
- **REQ-3.4**: THE SYSTEM SHALL guarantee that `shares_cents.len() == weights.len()`, every `share >= 0`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

### REQ-4: Panic-Free & Float-Free Implementation
- **REQ-4.1**: THE SYSTEM SHALL NOT invoke `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.
- **REQ-4.2**: THE SYSTEM SHALL NOT use floating-point types or floating-point arithmetic anywhere in `src/lib.rs`.

### REQ-5: Integration Testing
- **REQ-5.1**: THE SYSTEM SHALL provide `#[test]` integration tests in `tests/bps_split_test.rs` covering every `FeeTier`, exact and remainder-bearing pro-rata splits, zero gross amounts, single-weight allocations, large `i128` amounts, all `SplitError` conditions, and the cent-conservation invariant.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with exact pro-rata split and no remainder
- **GIVEN** `gross_cents = 100_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 3]`
- **WHEN** `allocate_bps_split(100_000, FeeTier::Retail, &[1, 3])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 350, net_cents: 99_650, shares_cents: vec![24_913, 74_737] })`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 100_000`

#### Scenario: Remainder cents distributed to prefix indices `0 .. rem - 1`
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** `fee_cents == 0`, `net_cents == 100`, base shares are `[33, 33, 33]`, and `rem == 1`
- **AND** index `0` receives `+1`, yielding `shares_cents == vec![34, 33, 33]`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 100`

#### Scenario: Multi-cent remainder distributed across prefix indices
- **GIVEN** `gross_cents = 101`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(101, FeeTier::Internal, &[1, 1, 1])` is called
- **THEN** base shares are `[33, 33, 33]` and `rem == 2`
- **AND** indices `0` and `1` each receive `+1`, yielding `shares_cents == vec![34, 34, 33]`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 101`

#### Scenario: All five fee tiers apply exact basis-point schedules
- **GIVEN** `gross_cents = 1_000_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called for each `FeeTier`
- **THEN** `Retail` produces `fee_cents = 3_500`, `Plus` produces `fee_cents = 2_000`, `Prime` produces `fee_cents = 1_000`, `Sovereign` produces `fee_cents = 300`, and `Internal` produces `fee_cents = 0`
- **AND** for every tier, `net_cents == gross_cents - fee_cents` and `shares_cents == vec![net_cents]`

#### Scenario: Zero gross amount
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Plus`, and `weights = &[2, 5, 3]`
- **WHEN** `allocate_bps_split(0, FeeTier::Plus, &[2, 5, 3])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0, 0] })`

#### Scenario: Negative gross amount rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Prime, &[1, 1])` is called
- **THEN** it returns `Err(SplitError::NegativeGross { gross_cents: -1 })`

#### Scenario: Empty weights slice rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`

#### Scenario: Zero or negative weight rejected
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Retail`, and `weights = &[10, 0, 5]` (or `&[10, -2, 5]`)
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })` (or `weight: -2`)

#### Scenario: Arithmetic overflow handled without panic
- **GIVEN** `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]` (or weights whose sum overflows `i128`)
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::ArithmeticOverflow)` without panicking
