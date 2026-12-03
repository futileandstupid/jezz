# Tasks: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Crate & Project Scaffolding
- [ ] 1.1 Create `Cargo.toml` configuring package `name = "bps_split_rs"`, `edition = "2024"`, and zero external dependencies.
- [ ] 1.2 Initialize `src/lib.rs` with `const BPS_DENOMINATOR: i128 = 10_000;` and module scaffolding adhering strictly to zero floating-point and panic-free library rules.

## 2. Public API Types & Error Trait Implementations (`src/lib.rs`)
- [ ] 2.1 Define `pub enum FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) with `#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]` and `pub const fn bps(self) -> i128` using an exhaustive `match` lookup (`35`, `20`, `10`, `3`, `0`).
- [ ] 2.2 Define `pub struct SplitAllocation` (`pub fee_cents: i128`, `pub net_cents: i128`, `pub shares_cents: Vec<i128>`) with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [ ] 2.3 Define `pub enum SplitError` (`NegativeGrossCents(i128)`, `EmptyWeights`, `NonPositiveWeight { index: usize, weight: i128 }`, `ArithmeticOverflow`) with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [ ] 2.4 Implement `core::fmt::Display` and `core::error::Error` for `SplitError` with clear, descriptive diagnostic messages for every variant.

## 3. Core Allocation Algorithm (`allocate_bps_split` in `src/lib.rs`)
- [ ] 3.1 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` Stage 1 validation: reject `gross_cents < 0` with `NegativeGrossCents(gross_cents)`, reject empty `weights` with `EmptyWeights`, scan all elements for `weight <= 0` returning `NonPositiveWeight { index, weight }` on the first invalid entry, and compute `weight_sum` via `try_fold` with `checked_add` returning `ArithmeticOverflow` on overflow.
- [ ] 3.2 Implement Stage 2 exact basis-point fee and net computation using `checked_mul(tier.bps())`, `checked_div(BPS_DENOMINATOR)`, and `checked_sub(fee_cents)`, mapping any `None` to `SplitError::ArithmeticOverflow`.
- [ ] 3.3 Implement Stage 3 pro-rata base share calculation (`base_i = (net_cents * w_i) / weight_sum`) into `Vec::with_capacity(weights.len())` while accumulating `base_sum` using checked `i128` arithmetic.
- [ ] 3.4 Implement Stage 4 remainder calculation (`rem = net_cents - base_sum`), convert `rem` with `usize::try_from`, distribute `+1` cent across `shares_cents.iter_mut().take(rem_usize)` using `checked_add(1)` without unchecked indexing, and return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

## 4. Integration Test Suite (`tests/bps_split_test.rs`)
- [ ] 4.1 Add tests covering normal and boundary allocation scenarios: Retail tier with prefix remainder (`10_000`, `FeeTier::Retail`, `&[1, 1, 1]` -> `fee = 35`, `net = 9_965`, `shares = [3_322, 3_322, 3_321]`), uneven weights with exact division (`1_000`, `FeeTier::Internal`, `&[1, 3, 6]` -> `[100, 300, 600]`), sub-basis-point fee truncation (`100`, `FeeTier::Retail`, `&[2, 5]` -> `fee = 0`, `shares = [29, 71]`), and zero gross cents (`0`, `FeeTier::Prime`, `&[10, 20, 30]` -> `[0, 0, 0]`).
- [ ] 4.2 Add tests verifying all five `FeeTier` variants (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) at `gross_cents = 100_000` and `weights = &[1]`, plus direct `FeeTier::bps()` assertions.
- [ ] 4.3 Add error-handling tests for `NegativeGrossCents` (including precedence over empty weights), `EmptyWeights`, `NonPositiveWeight` (zero weight, negative weight, and precedence over weight-sum overflow), and `ArithmeticOverflow` (fee multiplication overflow, weight summation overflow, and share multiplication overflow).
- [ ] 4.4 Add a conservation invariant sweep test across diverse `gross_cents` values, all `FeeTier` variants, and varied weight vectors asserting `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.
- [ ] 4.5 Add tests verifying `Display` formatting and `std::error::Error` / `core::error::Error` trait conformance for all four `SplitError` variants.

## 5. Verification & Compliance Checks
- [ ] 5.1 Audit `src/lib.rs` to confirm zero floating-point types (`f32`, `f64`) and zero `unwrap()`, `expect()`, `panic!()`, `todo!()`, `unimplemented!()`, or unchecked slice indexing.
- [ ] 5.2 Run `cargo test` to verify compilation under Rust 2024 edition and confirm all integration tests in `tests/bps_split_test.rs` pass cleanly.
