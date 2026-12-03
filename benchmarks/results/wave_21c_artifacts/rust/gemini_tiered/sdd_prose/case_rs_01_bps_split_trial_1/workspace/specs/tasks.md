# Implementation Tasks: `bps_split_rs`

## Phase 1: Crate Setup

- [x] 1.1 Create `Cargo.toml` with package name `bps_split_rs`, Rust edition `2024`, and zero external dependencies.

## Phase 2: Public API Types & Error Trait Implementations (`src/lib.rs`)

- [x] 2.1 Define `const BPS_DENOMINATOR: i128 = 10_000;` and `pub enum FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) deriving `Debug, Clone, Copy, PartialEq, Eq` with an internal `const fn bps(self) -> i128` exhaustive `match` lookup (`35`, `20`, `10`, `3`, `0`).
- [x] 2.2 Define `pub struct SplitAllocation` with public fields `fee_cents: i128`, `net_cents: i128`, and `shares_cents: Vec<i128>`, deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.3 Define `pub enum SplitError` (`NegativeGrossAmount(i128)`, `EmptyWeights`, `NonPositiveWeight { index: usize, weight: i128 }`, `ArithmeticOverflow`) deriving `Debug, Clone, PartialEq, Eq`, and implement `std::fmt::Display` and `std::error::Error`.

## Phase 3: Core Allocation Logic (`src/lib.rs`)

- [x] 3.1 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` Stage 1 validation: return `Err(SplitError::NegativeGrossAmount(gross_cents))` if `gross_cents < 0`, `Err(SplitError::EmptyWeights)` if `weights.is_empty()`, `Err(SplitError::NonPositiveWeight { index, weight })` for the first `weight <= 0`, and sum `total_weight` via `checked_add`.
- [x] 3.2 Implement Stage 2 basis-point fee calculation using `checked_mul`, integer division by `BPS_DENOMINATOR` (truncating toward zero), and `checked_sub` to compute `fee_cents` and `net_cents`.
- [x] 3.3 Implement Stage 3 pro-rata base allocation by iterating `weights`, computing `base_share = net_cents.checked_mul(weight)? / total_weight`, accumulating `allocated_base` with `checked_add`, and pushing each base share into `shares_cents`.
- [x] 3.4 Implement Stage 4 exact remainder distribution: compute `rem = net_cents.checked_sub(allocated_base)?`, convert via `usize::try_from`, verify `rem_count <= shares_cents.len()`, add `+1` cent to prefix indices `0..rem_count` using `shares_cents.iter_mut().take(rem_count)` with `checked_add`, and return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.
- [x] 3.5 Audit `src/lib.rs` to confirm zero floating-point types (`f32`, `f64`) and zero uses of `unwrap()`, `expect()`, `panic!()`, or unchecked slice indexing.

## Phase 4: Integration Tests (`tests/bps_split_test.rs`)

- [x] 4.1 Add integration tests for normal flows and cent conservation: Retail tier with equal weights and remainder (`10_000`, `FeeTier::Retail`, `&[1, 1, 1]`), Internal tier zero fee with uneven weights (`100`, `FeeTier::Internal`, `&[1, 2, 3]`), all five fee tiers (`100_000`, `&[1]`), and zero gross amount (`0`, `FeeTier::Prime`, `&[2, 5]`).
- [x] 4.2 Add integration tests for input validation error cases: negative gross amount (`-1`), empty weights (`&[]`), zero weight (`&[3, 0, 2]`), and negative weight (`&[3, -5, 2]`).
- [x] 4.3 Add integration tests for `SplitError::ArithmeticOverflow` covering fee numerator overflow (`i128::MAX`, `FeeTier::Retail`, `&[1]`), weight sum overflow (`100`, `FeeTier::Internal`, `&[i128::MAX, 1]`), and pro-rata numerator overflow (`i128::MAX / 2`, `FeeTier::Internal`, `&[4, 1]`).
- [x] 4.4 Add integration tests verifying `std::fmt::Display` output and `std::error::Error` trait conformance for all `SplitError` variants.

## Phase 5: Verification

- [x] 5.1 Run `cargo test` and verify all tests pass cleanly under Rust 2024 edition with zero compiler warnings.
