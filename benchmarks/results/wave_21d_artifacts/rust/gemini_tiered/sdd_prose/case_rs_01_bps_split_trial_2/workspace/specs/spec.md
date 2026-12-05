# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Overview & Governance

- **Crate Name:** `bps_split_rs`
- **Rust Edition:** Rust 2024
- **Library Entrypoint:** `src/lib.rs`
- **Integration Test Suite:** `tests/bps_split_test.rs`
- **Engineering Constraints:**
  - Strict exact integer arithmetic (`i128`) only; no floating-point types (`f32`/`f64`) anywhere in fee or pro-rata calculations.
  - Explicit `Result<SplitAllocation, SplitError>` error handling in library code with zero uses of `unwrap()`, `expect()`, or `panic!()`.
  - Strict monetary cent conservation: `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

---

## 2. Public API Specification

All public symbols MUST be exported at the crate root in `src/lib.rs` with the following exact names, visibility, fields, and signatures:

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
    NegativeGrossCents { gross_cents: i128 },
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

### Basis-Point Tier Schedule

| `FeeTier` Variant | Basis Points (`bps`) | Rate Equivalent |
| --- | ---: | ---: |
| `FeeTier::Retail` | `35` | 0.35% |
| `FeeTier::Plus` | `20` | 0.20% |
| `FeeTier::Prime` | `10` | 0.10% |
| `FeeTier::Sovereign` | `3` | 0.03% |
| `FeeTier::Internal` | `0` | 0.00% |

`SplitError` MUST implement `std::fmt::Display` and `std::error::Error`.

---

## 3. Persona User Stories

### US-1: Tiered Basis-Point Fee Deduction
**As a** settlement platform engineer,  
**I want** to deduct an exact integer basis-point fee from a gross cent amount according to a typed `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`),  
**so that** fee schedules are compile-time safe, deterministic, and free of floating-point rounding drift.

### US-2: Exact Pro-Rata Cent Allocation with Deterministic Remainder Distribution
**As a** treasury accounting developer,  
**I want** the post-fee net cents to be split across weighted recipients using exact integer division with any remainder cents distributed as `+1` cent to prefix indices `0 .. rem - 1`,  
**so that** every cent of `gross_cents` is strictly conserved (`fee_cents + sum(shares_cents) == gross_cents`) and results are reproducible.

### US-3: Total, Panic-Free Validation & Error Reporting
**As a** payments service maintainer,  
**I want** `allocate_bps_split` to reject invalid inputs (`gross_cents < 0`, empty `weights`, or any `weight <= 0`) and arithmetic overflow by returning `Err(SplitError)` without `unwrap()`, `expect()`, or `panic!`,  
**so that** upstream services never crash on malformed requests and can handle failures cleanly.

### US-4: Comprehensive Integration Verification
**As a** QA and release engineer,  
**I want** an integration test suite in `tests/bps_split_test.rs` validating all fee tiers, exact remainder allocation, boundary values, and error variants through the public crate API,  
**so that** regressions in financial invariants are caught automatically by `cargo test`.

---

## 4. EARS Requirements

### REQ-1: Fee Tier Basis-Point Mapping
- **REQ-1.1:** WHEN `FeeTier::Retail` is supplied, THE SYSTEM SHALL apply `35` basis points (`bps = 35`).
- **REQ-1.2:** WHEN `FeeTier::Plus` is supplied, THE SYSTEM SHALL apply `20` basis points (`bps = 20`).
- **REQ-1.3:** WHEN `FeeTier::Prime` is supplied, THE SYSTEM SHALL apply `10` basis points (`bps = 10`).
- **REQ-1.4:** WHEN `FeeTier::Sovereign` is supplied, THE SYSTEM SHALL apply `3` basis points (`bps = 3`).
- **REQ-1.5:** WHEN `FeeTier::Internal` is supplied, THE SYSTEM SHALL apply `0` basis points (`bps = 0`).
- **REQ-1.6:** THE SYSTEM SHALL resolve `FeeTier` basis points using a direct exhaustive mapping (e.g., `const` lookup/match method) without floating-point constants.

### REQ-2: Input Validation
- **REQ-2.1:** WHEN `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossCents { gross_cents })`.
- **REQ-2.2:** WHEN `weights` is empty (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-2.3:** WHEN any element `weights[i] <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })`.
- **REQ-2.4:** WHEN `gross_cents == 0` and all weights are strictly positive (`weights[i] > 0`), THE SYSTEM SHALL succeed and return `fee_cents = 0`, `net_cents = 0`, and `shares_cents` filled with `0` of length `weights.len()`.

### REQ-3: Exact Integer Fee & Pro-Rata Split Computation
- **REQ-3.1:** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` using exact integer arithmetic.
- **REQ-3.2:** WHEN `fee_cents` is computed, THE SYSTEM SHALL compute `net_cents = gross_cents - fee_cents`.
- **REQ-3.3:** WHEN `net_cents` and total weight `total_weight = sum(weights)` are computed, THE SYSTEM SHALL compute each recipient's base share as `base_i = (net_cents * weights[i]) / total_weight` using exact integer division.
- **REQ-3.4:** WHEN the remainder `rem = net_cents - sum(base_i)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each share at prefix indices `0 .. rem - 1` (i.e., `for idx in 0..rem_usize`).
- **REQ-3.5:** THE SYSTEM SHALL guarantee that `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

### REQ-4: Panic-Free & Overflow-Safe Library Implementation
- **REQ-4.1:** THE SYSTEM SHALL NOT contain any calls to `unwrap()`, `expect()`, or `panic!()` in `src/lib.rs`.
- **REQ-4.2:** WHEN any intermediate integer multiplication, addition, or subtraction overflows `i128`, THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` instead of panicking or wrapping.
- **REQ-4.3:** THE SYSTEM SHALL NOT use floating-point types (`f32`, `f64`) in any calculation in `src/lib.rs`.

### REQ-5: Integration Test Coverage
- **REQ-5.1:** THE SYSTEM SHALL provide integration tests in `tests/bps_split_test.rs` exercising the public API of `bps_split_rs` across all `FeeTier` variants, exact remainder prefix distribution, zero gross amount, single-recipient splits, unequal weights, conservation invariants, and every `SplitError` condition.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with exact pro-rata remainder distributed to prefix indices
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (`35` bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 35, net_cents: 9_965, shares_cents: vec![3_322, 3_322, 3_321] })`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`.

#### Scenario: All five fee tiers apply their exact basis-point rates
- **GIVEN** `gross_cents = 100_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called for `Retail`, `Plus`, `Prime`, `Sovereign`, and `Internal`
- **THEN** `fee_cents` equals `350`, `200`, `100`, `30`, and `0` respectively
- **AND** `net_cents` equals `99_650`, `99_800`, `99_900`, `99_970`, and `100_000` respectively
- **AND** `shares_cents` equals `[net_cents]` in each case.

#### Scenario: Unequal weights with non-zero remainder distributed to prefix `0 .. rem - 1`
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Internal` (`0` bps), and `weights = &[1, 2, 4]` (`total_weight = 7`)
- **WHEN** `allocate_bps_split(1_000, FeeTier::Internal, &[1, 2, 4])` is called
- **THEN** base shares are `[142, 285, 571]` (sum `998`, remainder `2`)
- **AND** `+1` cent is added to indices `0` and `1` (`0 .. 2 - 1`)
- **AND** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 1_000, shares_cents: vec![143, 286, 571] })`
- **AND** `fee_cents + shares_cents.iter().sum::<i128>() == 1_000`.

#### Scenario: Zero gross cents produces zero fee and zero shares
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Plus`, and `weights = &[5, 10]`
- **WHEN** `allocate_bps_split(0, FeeTier::Plus, &[5, 10])` is called
- **THEN** it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0] })`.

#### Scenario: Integer truncation on small gross amount yields zero fee
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Retail` (`35` bps), and `weights = &[1, 1]`
- **WHEN** `allocate_bps_split(100, FeeTier::Retail, &[1, 1])` is called
- **THEN** `fee_cents = (100 * 35) / 10_000 = 0`, `net_cents = 100`, and `shares_cents = vec![50, 50]`.

#### Scenario: Negative gross cents returns an error
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = &[1, 2]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Prime, &[1, 2])` is called
- **THEN** it returns `Err(SplitError::NegativeGrossCents { gross_cents: -1 })`.

#### Scenario: Empty weights slice returns an error
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Sovereign`, and `weights = &[]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Sovereign, &[])` is called
- **THEN** it returns `Err(SplitError::EmptyWeights)`.

#### Scenario: Zero or negative weight returns an error
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail`, and `weights = &[10, 0, 5]` (or `&[10, -3, 5]`)
- **WHEN** `allocate_bps_split` is called
- **THEN** it returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })` (or `weight: -3`).

#### Scenario: Arithmetic overflow returns an error instead of panicking
- **GIVEN** `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]`
- **WHEN** `allocate_bps_split(i128::MAX, FeeTier::Retail, &[1])` is called
- **THEN** it returns `Err(SplitError::ArithmeticOverflow)` without panicking.
