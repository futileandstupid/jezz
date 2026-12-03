# Implementation Tasks: `bps_split_rs`

## Phase 1: Crate Setup & Public API Types

- [x] 1.1 Configure `Cargo.toml` for the `bps_split_rs` library crate targeting Rust `edition = "2024"` with zero external dependencies.
- [x] 1.2 Define public crate-root types in `src/lib.rs` matching `spec.md` exactly: `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`), `SplitAllocation` (`fee_cents`, `net_cents`, `shares_cents`), and `SplitError` (`NegativeGrossCents`, `EmptyWeights`, `NonPositiveWeight`, `ArithmeticOverflow`) with required derives.
- [x] 1.3 Implement `std::fmt::Display` and `std::error::Error` for `SplitError` in `src/lib.rs` with clear, descriptive messages for every variant.
- [x] 1.4 Define `const BPS_DENOMINATOR: i128 = 10_000;` and an exhaustive `const fn FeeTier::bps(self) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0` (`REQ-1.1`–`REQ-1.6`).

## Phase 2: Validation, Fee Deduction & Pro-Rata Allocation Engine

- [x] 2.1 Implement `validate_and_sum_weights` in `src/lib.rs` to reject `gross_cents < 0` (`NegativeGrossCents`), empty `weights` (`EmptyWeights`), and any `weight <= 0` (`NonPositiveWeight { index, weight }`), while accumulating `total_weight` via `checked_add` (`REQ-2.1`–`REQ-2.3`, `REQ-4.2`).
- [x] 2.2 Implement `compute_fee_and_net` in `src/lib.rs` using checked `i128` arithmetic (`checked_mul`, `checked_div`, `checked_sub`) to compute `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents` (`REQ-3.1`–`REQ-3.2`, `REQ-4.2`–`REQ-4.3`).
- [x] 2.3 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` in `src/lib.rs` to compute pro-rata base shares, derive `rem = net_cents - base_sum`, and distribute `+1` cent to prefix indices `0..rem` using checked arithmetic and safe iterators with zero `unwrap()`, `expect()`, or `panic!()` (`REQ-2.4`, `REQ-3.3`–`REQ-3.5`, `REQ-4.1`–`REQ-4.3`).

## Phase 3: Integration Test Suite (`tests/bps_split_test.rs`)

- [x] 3.1 Add integration tests in `tests/bps_split_test.rs` verifying all five `FeeTier` variants (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) on `gross_cents = 100_000` and `weights = &[1]` (`REQ-1.1`–`REQ-1.6`).
- [x] 3.2 Add integration tests verifying equal-weight and unequal-weight pro-rata splits with `+1` prefix remainder distribution, including `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` and `allocate_bps_split(1_000, FeeTier::Internal, &[1, 2, 4])` (`REQ-3.1`–`REQ-3.5`).
- [x] 3.3 Add integration tests for boundary inputs: `gross_cents = 0` (`FeeTier::Plus`, `&[5, 10]`) and integer truncation on small gross amounts (`gross_cents = 100`, `FeeTier::Retail`, `&[1, 1]`) (`REQ-2.4`, `REQ-3.1`).
- [x] 3.4 Add integration tests covering all validation errors: negative `gross_cents`, empty `weights`, zero weight, and negative weight (verifying exact `index` and `weight` fields) (`REQ-2.1`–`REQ-2.3`).
- [x] 3.5 Add integration tests covering `SplitError::ArithmeticOverflow` for fee multiplication overflow (`i128::MAX`, `FeeTier::Retail`, `&[1]`), total weight summation overflow (`&[i128::MAX, 1]`), and pro-rata scaling overflow (`i128::MAX`, `FeeTier::Internal`, `&[2, 3]`) (`REQ-4.2`).
- [x] 3.6 Add integration tests verifying `SplitError` implements `std::fmt::Display` and `std::error::Error`, plus a conservation invariant sweep asserting `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.len() == weights.len()` across varied inputs (`REQ-3.5`, `REQ-5.1`).

## Phase 4: Verification & Governance Audit

- [x] 4.1 Audit `src/lib.rs` to confirm zero occurrences of `unwrap()`, `expect()`, `panic!()`, `f32`, or `f64`, and verify all exported symbols match `spec.md` (`REQ-4.1`, `REQ-4.3`).
- [x] 4.2 Run `cargo test` and verify that all integration tests in `tests/bps_split_test.rs` pass cleanly with no compiler warnings.