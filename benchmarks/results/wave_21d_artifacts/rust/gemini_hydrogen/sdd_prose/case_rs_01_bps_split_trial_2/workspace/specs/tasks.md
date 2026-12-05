# tasks.md
# Implementation Tasks: `bps_split_rs`

## 1. Crate & Project Setup

- [x] 1.1 Create `Cargo.toml` with `name = "bps_split_rs"`, `edition = "2024"`, and zero external runtime dependencies.
- [x] 1.2 Create the module layout with `src/lib.rs` and `tests/bps_split_test.rs`.

## 2. Public API & Domain Types (`src/lib.rs`)

- [x] 2.1 Define `pub enum FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) deriving `Debug, Clone, Copy, PartialEq, Eq`.
- [x] 2.2 Define `pub struct SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`) deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.3 Define `pub enum SplitError` (`NegativeGrossAmount`, `EmptyWeights`, `NonPositiveWeight`, `ArithmeticOverflow`) deriving `Debug, Clone, PartialEq, Eq`, plus `core::fmt::Display` and `std::error::Error` implementations.
- [x] 2.4 Define `const BPS_DENOMINATOR: i128 = 10_000;` and `const fn tier_bps(tier: FeeTier) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, `Internal => 0`.

## 3. Core Allocation Implementation (`src/lib.rs`)

- [x] 3.1 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>`.
- [x] 3.2 Implement Stage 1 input validation in order: return `Err(SplitError::NegativeGrossAmount)` if `gross_cents < 0`, `Err(SplitError::EmptyWeights)` if `weights.is_empty()`, `Err(SplitError::NonPositiveWeight)` if any `w <= 0`, and accumulate `total_weight` with `checked_add` returning `Err(SplitError::ArithmeticOverflow)` on overflow.
- [x] 3.3 Implement Stage 2 exact integer fee and net calculation using `checked_mul`, `checked_div(BPS_DENOMINATOR)`, and `checked_sub` without floating-point arithmetic.
- [x] 3.4 Implement Stage 3 pro-rata base share calculation (`base_share = (net_cents * w) / total_weight`) and `base_sum` accumulation using `checked_mul`, `checked_div`, and `checked_add`.
- [x] 3.5 Implement Stage 4 deterministic prefix remainder distribution (`rem = net_cents - base_sum`) using `usize::try_from(rem)` and `.iter_mut().take(rem_count)` with `checked_add(1)`.
- [x] 3.6 Audit `src/lib.rs` to ensure zero uses of `unwrap()`, `expect()`, `panic!`, `unreachable!`, unchecked indexing, or `f32`/`f64`.

## 4. Integration Tests & Verification (`tests/bps_split_test.rs`)

- [x] 4.1 Add acceptance tests for `FeeTier::Retail` (`10_000`, `&[1, 1, 1]`), `FeeTier::Internal` (`1_000`, `&[3, 7]`), zero gross (`0`, `FeeTier::Prime`, `&[2, 5]`), and truncated fees for `FeeTier::Plus` and `FeeTier::Sovereign` (`1_234`, `&[1]`).
- [x] 4.2 Add validation error tests for `NegativeGrossAmount` (`gross_cents = -1`), `EmptyWeights` (`&[]`), and `NonPositiveWeight` (`&[5, 0]` and `&[5, -3]`).
- [x] 4.3 Add overflow boundary tests for `gross_cents = i128::MAX` with `FeeTier::Retail`, weight sum overflow (`&[i128::MAX, 1]`), and `net_cents * w` overflow returning `Err(SplitError::ArithmeticOverflow)`.
- [x] 4.4 Add strict cent conservation and length invariant tests verifying `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.len() == weights.len()` across varied tiers, weights, and amounts.
- [x] 4.5 Run `cargo test` and confirm all integration tests pass cleanly.
