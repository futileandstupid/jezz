# Tasks: `bps_split_rs`

## 1. Crate Setup & Public API

- [x] 1.1 Create `Cargo.toml` for crate `bps_split_rs` targeting Rust 2024 edition (`edition = "2024"`) with zero external runtime dependencies.
- [x] 1.2 Define `FeeTier`, `SplitAllocation`, and `SplitError` in `src/lib.rs` matching the exact public API contract in `spec.md`.
- [x] 1.3 Define `const BPS_DENOMINATOR: i128 = 10_000` and `const fn tier_bps(tier: FeeTier) -> i128` in `src/lib.rs` mapping `Retail` (35), `Plus` (20), `Prime` (10), `Sovereign` (3), and `Internal` (0).

## 2. Core `allocate_bps_split` Implementation (`src/lib.rs`)

- [x] 2.1 Implement Stage 1 input validation in `allocate_bps_split`: return `Err(SplitError::NegativeGrossCents)` when `gross_cents < 0`, `Err(SplitError::EmptyWeights)` when `weights.is_empty()`, and `Err(SplitError::NonPositiveWeight { index, weight })` on the first `weight <= 0`, while accumulating `total_weight` via `checked_add`.
- [x] 2.2 Implement Stage 2 exact fee and net calculation using `checked_mul`, `BPS_DENOMINATOR` integer division, and `checked_sub` (`ArithmeticOverflow` on overflow).
- [x] 2.3 Implement Stage 3 pro-rata base share calculation (`(net_cents * weight) / total_weight`) using `checked_mul` and `checked_add` to track `allocated_sum`.
- [x] 2.4 Implement Stage 4 prefix remainder distribution (`rem = net_cents - allocated_sum`) using `usize::try_from`, a non-panicking bounds guard, and `shares_cents.iter_mut().take(rem_count)` with `checked_add(1)`.
- [x] 2.5 Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })` and verify `src/lib.rs` contains no `unwrap()`, `expect()`, `panic!`, floating-point arithmetic, or unchecked slice indexing.

## 3. Integration Tests & Verification (`tests/bps_split_test.rs`)

- [x] 3.1 Create `tests/bps_split_test.rs` with `#[test]` cases verifying all five `FeeTier` rates (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) at `gross_cents = 100_000` and asserting cent conservation.
- [x] 3.2 Add `#[test]` cases for remainder prefix distribution (`10_000`, `FeeTier::Retail`, `&[1, 1, 1]` -> `vec![3_322, 3_322, 3_321]`) and exact weighted splits (`1_000`, `FeeTier::Internal`, `&[3, 7]` -> `vec![300, 700]`).
- [x] 3.3 Add `#[test]` cases for boundary inputs (`gross_cents == 0`, single recipient `&[1]`) and assert `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.
- [x] 3.4 Add `#[test]` cases for all error paths: `NegativeGrossCents`, `EmptyWeights`, `NonPositiveWeight { index, weight }` (both zero and negative weights), and `ArithmeticOverflow` on `i128::MAX` inputs.
- [x] 3.5 Run `cargo test` to confirm the crate compiles cleanly under Rust 2024 edition and all tests in `tests/bps_split_test.rs` pass.
