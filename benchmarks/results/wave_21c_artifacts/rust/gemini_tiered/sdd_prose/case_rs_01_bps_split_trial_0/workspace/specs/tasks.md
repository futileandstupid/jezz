# Implementation Tasks: `bps_split_rs`

## 1. Crate Configuration & Project Layout

- [x] 1.1 Create or verify `Cargo.toml` for crate `bps_split_rs` targeting Rust `edition = "2024"` with zero runtime dependencies.
- [x] 1.2 Ensure `src/lib.rs` and `tests/bps_split_test.rs` directory layout matches `design.md`.

## 2. Public Types, Constants & Error Handling (`src/lib.rs`)

- [x] 2.1 Define `pub enum FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) deriving `Debug, Clone, Copy, PartialEq, Eq, Hash`.
- [x] 2.2 Define `pub struct SplitAllocation` (`pub fee_cents: i128`, `pub net_cents: i128`, `pub shares_cents: Vec<i128>`) deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.3 Define `pub enum SplitError` (`NegativeGross { gross_cents: i128 }`, `EmptyWeights`, `NonPositiveWeight { index: usize, weight: i128 }`, `ArithmeticOverflow`) deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.4 Implement `std::fmt::Display` and `std::error::Error` for `SplitError` with descriptive error messages for all four variants.
- [x] 2.5 Define `BPS_DENOMINATOR: i128 = 10_000` and deterministic helper `tier_bps(tier: FeeTier) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, `Internal => 0`.

## 3. Exact Fee & Pro-Rata Split Engine (`src/lib.rs`)

- [x] 3.1 Implement Stage 1 validation in `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>`: reject `gross_cents < 0` with `NegativeGross`, reject empty `weights` with `EmptyWeights`, validate each `weight > 0` returning `NonPositiveWeight { index, weight }` for the first invalid element, and accumulate `total_weight` via `checked_add`.
- [x] 3.2 Implement Stage 2 basis-point fee calculation using `checked_mul(bps)`, `checked_div(BPS_DENOMINATOR)`, and `checked_sub(fee_cents)` for `net_cents`, mapping any overflow to `SplitError::ArithmeticOverflow`.
- [x] 3.3 Implement Stage 3 base pro-rata share calculation for each weight using `checked_mul`, `checked_div(total_weight)`, and `checked_add` for `base_sum`.
- [x] 3.4 Implement Stage 4 deterministic remainder distribution: compute `rem = net_cents.checked_sub(base_sum)`, convert via `usize::try_from(rem)`, and add `+1` cent via `checked_add(1)` to prefix indices `0..rem` using `.iter_mut().take(rem_count)`.
- [x] 3.5 Audit `src/lib.rs` to verify zero floating-point types (`f32`/`f64`) and zero `unwrap()`, `expect()`, or `panic!()` calls.

## 4. Integration Tests (`tests/bps_split_test.rs`)

- [x] 4.1 Add a test helper verifying conservation invariants (`shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`).
- [x] 4.2 Add tests covering all five `FeeTier` variants (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`), including exact even splits and prefix remainder distribution (`0..rem`).
- [x] 4.3 Add edge-case tests for `gross_cents = 0`, single-recipient weights, and non-uniform weights with multi-cent remainders.
- [x] 4.4 Add error-handling tests for `NegativeGross`, `EmptyWeights`, `NonPositiveWeight` (zero and negative weights, verifying first invalid index), and `ArithmeticOverflow` (fee multiplication overflow, weight sum overflow, and `net_cents * weight` overflow).
- [x] 4.5 Add tests verifying `Display` formatting and `std::error::Error` trait object compatibility for all `SplitError` variants.

## 5. Verification

- [x] 5.1 Run `cargo test` and confirm all integration tests pass with zero warnings or failures.
- [x] 5.2 Confirm every checklist item in `tasks.md` is completed and updated to `- [x]`.
