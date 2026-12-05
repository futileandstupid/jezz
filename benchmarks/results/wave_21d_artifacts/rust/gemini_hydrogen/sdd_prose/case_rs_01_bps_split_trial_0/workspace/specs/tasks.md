# tasks.md
# Tasks: bps_split_rs

## 1. Crate & Manifest Setup

- [x] 1.1 Initialize `Cargo.toml` with `name = "bps_split_rs"`, `edition = "2024"`, and zero external dependencies.
- [x] 1.2 Create `src/lib.rs` and `tests/bps_split_test.rs` matching the crate layout in `design.md`.

## 2. Public API & Error Types (`src/lib.rs`)

- [x] 2.1 Define `pub enum FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]`.
- [x] 2.2 Define `pub struct SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`) with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [x] 2.3 Define `pub enum SplitError` (`NegativeGrossCents`, `EmptyWeights`, `NonPositiveWeight`, `Overflow`) with `#[derive(Debug, Clone, PartialEq, Eq)]` and implement `core::fmt::Display` and `core::error::Error`.
- [x] 2.4 Declare `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>`.

## 3. Core Arithmetic & Validation Implementation (`src/lib.rs`)

- [x] 3.1 Implement `const fn bps(self) -> i128` on `FeeTier` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0` (REQ-1).
- [x] 3.2 Implement `validate_and_sum_weights` to check `gross_cents < 0` (`NegativeGrossCents`), `weights.is_empty()` (`EmptyWeights`), any `w <= 0` (`NonPositiveWeight`), and accumulate `total_weight` using `checked_add` (`Overflow`) (REQ-2, REQ-3, REQ-4, REQ-8).
- [x] 3.3 Implement `compute_fee_and_net` with `BPS_DENOMINATOR: i128 = 10_000` using `checked_mul`, `checked_div`, and `checked_sub` to return `(fee_cents, net_cents)` or `SplitError::Overflow` (REQ-5, REQ-8).
- [x] 3.4 Implement `distribute_pro_rata` to compute `base_i = (net_cents * w) / total_weight`, `rem = net_cents - base_sum`, convert `rem` via `usize::try_from`, and distribute `+1` cent across `shares_cents.iter_mut().take(rem_count)` using checked `i128` arithmetic without raw indexing (REQ-6, REQ-7, REQ-8).
- [x] 3.5 Wire `validate_and_sum_weights`, `compute_fee_and_net`, and `distribute_pro_rata` inside `allocate_bps_split` ensuring zero uses of `f32`/`f64`, `unwrap()`, `expect()`, or `panic!` (REQ-8).

## 4. Integration Tests (`tests/bps_split_test.rs`)

- [x] 4.1 Add acceptance tests for `FeeTier::Retail` (`10_000`, `[1, 1]`), `FeeTier::Internal` multi-cent remainders (`100` and `101` across `[1, 1, 1]`), `Plus`/`Prime`/`Sovereign` tiers (`100_000`, `[3, 1]`), and zero `gross_cents` (`0`, `[2, 3]`).
- [x] 4.2 Add validation error tests for `NegativeGrossCents` (`-1`), `EmptyWeights` (`&[]`), `NonPositiveWeight` (`[10, 0]` and `[10, -5]`), and deterministic validation precedence.
- [x] 4.3 Add overflow safety tests triggering `SplitError::Overflow` during weight summation (`[i128::MAX, 1]`), fee multiplication (`i128::MAX` with `FeeTier::Retail`), and pro-rata multiplication (`i128::MAX` with `FeeTier::Internal` and `[2, 3]`).
- [x] 4.4 Assert the conservation invariants (`shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`) across all valid test cases (REQ-7).

## 5. Verification & Code Quality Audit

- [x] 5.1 Run `cargo test` and verify all integration tests in `tests/bps_split_test.rs` pass.
- [x] 5.2 Verify `src/lib.rs` contains no floating-point types, `unwrap()`, `expect()`, `panic!`, or unchecked indexing.
