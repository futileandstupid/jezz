# Specification: `bps_split_rs`

## 1. Overview

`bps_split_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/bps_split_test.rs`) that computes basis-point (bps) tiered platform fees and exact integer pro-rata cent allocations across weighted recipients. All monetary calculations use exact `i128` integer arithmetic with strict cent conservation and zero panicking operations (`unwrap()`, `expect()`, `panic!`) in library code.

## 2. Public API Contract

Crate name: `bps_split_rs`
Library source: `src/lib.rs`
Integration tests: `tests/bps_split_test.rs`
Edition: Rust 2024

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
) -> Result<SplitAllocation, SplitError>
```

### Basis-Point Tier Mapping

| `FeeTier` Variant | Basis Points (`bps: i128`) |
| --- | --- |
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

### Exact Arithmetic Formulas & Invariants

1. `fee_cents = (gross_cents * bps) / 10_000`
2. `net_cents = gross_cents - fee_cents`
3. `total_weight = weights.iter().sum::<i128>()`
4. `base_i = (net_cents * weights[i]) / total_weight` for each index `i` in `0..weights.len()`
5. `rem = net_cents - base.iter().sum::<i128>()`
6. For each index `i` in `0..rem` (prefix indices `0 .. rem - 1` inclusive when `rem > 0`), `shares_cents[i] = base_i + 1`; for all remaining indices, `shares_cents[i] = base_i`.
7. Conservation invariants:
   - `shares_cents.len() == weights.len()`
   - `shares_cents.iter().sum::<i128>() == net_cents`
   - `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`

## 3. User Stories

### US-1: Tiered Basis-Point Fee Calculation
As a billing platform engineer, I want to calculate a platform fee in exact integer cents from a gross cent amount and a `FeeTier`, so that fee deductions are deterministic and free of floating-point rounding drift.

### US-2: Exact Pro-Rata Split with Deterministic Remainder Distribution
As a treasury settlement specialist, I want the post-fee net cents split proportionally across positive integer weights with any leftover remainder cents distributed as `+1` cent to prefix indices `0 .. rem - 1`, so that every single cent of `gross_cents` is strictly accounted for and conserved.

### US-3: Safe Input Validation and Panic-Free Library Execution
As a backend service integrator, I want invalid inputs (negative gross amounts, empty weight slices, non-positive weights, or arithmetic overflow) to return a structured `Result<SplitAllocation, SplitError>` without ever panicking, so that caller services can handle errors gracefully.

### US-4: Automated Integration Verification
As a QA engineer, I want a comprehensive Rust integration test suite in `tests/bps_split_test.rs` exercising every fee tier, remainder edge case, zero-gross case, and error condition, so that regressions in financial arithmetic are caught automatically.

## 4. EARS Requirements

- **REQ-001 (Fee Tier Mapping):** WHEN `allocate_bps_split` is called with a `FeeTier`, THE SYSTEM SHALL map `FeeTier::Retail` to `35` bps, `FeeTier::Plus` to `20` bps, `FeeTier::Prime` to `10` bps, `FeeTier::Sovereign` to `3` bps, and `FeeTier::Internal` to `0` bps.
- **REQ-002 (Exact Integer Fee Computation):** WHEN `gross_cents >= 0` and `weights` is valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` using exact `i128` integer arithmetic without floating-point types.
- **REQ-003 (Pro-Rata Base Shares):** WHEN computing recipient shares from `net_cents` and valid `weights`, THE SYSTEM SHALL compute `base_i = (net_cents * weights[i]) / sum(weights)` for every index `i` in `0..weights.len()` using exact `i128` integer division.
- **REQ-004 (Prefix Remainder Distribution):** WHEN `rem = net_cents - sum(base)` is greater than `0`, THE SYSTEM SHALL add `+1` cent to each share at prefix indices `0 .. rem - 1` inclusive, leaving indices `rem .. weights.len() - 1` at `base_i`.
- **REQ-005 (Strict Cent Conservation):** WHEN `allocate_bps_split` returns `Ok(allocation)`, THE SYSTEM SHALL guarantee `allocation.shares_cents.len() == weights.len()`, `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`, and `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`.
- **REQ-006 (Negative Gross Rejection):** IF `gross_cents < 0`, THEN THE SYSTEM SHALL return `Err(SplitError)` without mutating state or panicking.
- **REQ-007 (Empty Weights Rejection):** IF `weights.is_empty()`, THEN THE SYSTEM SHALL return `Err(SplitError)` without dividing by zero or panicking.
- **REQ-008 (Non-Positive Weight Rejection):** IF any element `w` in `weights` satisfies `w <= 0`, THEN THE SYSTEM SHALL return `Err(SplitError)` without panicking.
- **REQ-009 (Panic-Free Checked Arithmetic):** THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`, and IF any intermediate `i128` multiplication or addition overflows, THEN THE SYSTEM SHALL return `Err(SplitError)`.
- **REQ-010 (Standard Error Trait Support):** THE SYSTEM SHALL implement `std::fmt::Display` and `std::error::Error` for `SplitError` so it integrates cleanly with idiomatic Rust error handling.
- **REQ-011 (Integration Test Coverage):** THE SYSTEM SHALL provide `#[test]` integration tests in `tests/bps_split_test.rs` verifying all five fee tiers, exact splits, prefix remainder distribution, `gross_cents == 0`, single-weight splits, overflow handling, and all invalid-input error paths.

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee and exact divisible split
GIVEN `gross_cents = 100_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 3]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Ok(SplitAllocation { fee_cents: 350, net_cents: 99_650, shares_cents: vec![24_913, 74_737] })`
AND `fee_cents + shares_cents.iter().sum::<i128>() == 100_000`.

#### Scenario: All five fee tiers apply exact basis points
GIVEN `gross_cents = 10_000` and `weights = &[1]`
WHEN `allocate_bps_split` is called for `Retail`, `Plus`, `Prime`, `Sovereign`, and `Internal`
THEN the returned `fee_cents` are `35`, `20`, `10`, `3`, and `0` respectively
AND the returned `net_cents` are `9_965`, `9_980`, `9_990`, `9_997`, and `10_000` respectively.

#### Scenario: Remainder cents are distributed to prefix indices 0 .. rem - 1
GIVEN `gross_cents = 10`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN `fee_cents == 0`, `net_cents == 10`, `base = [3, 3, 3]`, and `rem == 1`
AND `shares_cents == vec![4, 3, 3]`
AND `fee_cents + shares_cents.iter().sum::<i128>() == 10`.

#### Scenario: Multi-cent remainder distributes +1 across prefix indices
GIVEN `gross_cents = 101`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 1, 1, 1]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN `shares_cents == vec![26, 25, 25, 25]`
AND GIVEN `gross_cents = 103`, `tier = FeeTier::Internal`, and `weights = &[1, 1, 1, 1]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN `shares_cents == vec![26, 26, 26, 25]`.

#### Scenario: Zero gross amount produces zero fee and zero shares
GIVEN `gross_cents = 0`, `tier = FeeTier::Retail`, and `weights = &[2, 5, 3]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Ok(SplitAllocation { fee_cents: 0, net_cents: 0, shares_cents: vec![0, 0, 0] })`.

#### Scenario: Negative gross amount returns an error
GIVEN `gross_cents = -1`, `tier = FeeTier::Prime`, and `weights = &[1, 2]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError)` without panicking.

#### Scenario: Empty weights slice returns an error
GIVEN `gross_cents = 1_000`, `tier = FeeTier::Plus`, and `weights = &[]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError)` without panicking.

#### Scenario: Zero or negative weight returns an error
GIVEN `gross_cents = 1_000`, `tier = FeeTier::Sovereign`, and `weights = &[5, 0, 2]` (or `&[5, -3, 2]`)
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError)` without panicking.

#### Scenario: Arithmetic overflow returns an error instead of panicking
GIVEN `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1]`
WHEN `allocate_bps_split(gross_cents, tier, weights)` is called
THEN it returns `Err(SplitError)` without panicking.
