# Tasks: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Split Allocator

## 1. Crate Manifest & Project Setup

- [x] 1.1 Create `Cargo.toml` for crate `bps_split_rs` targeting Rust 2024 edition (`edition = "2024"`) with zero external dependencies.
- [x] 1.2 Initialize the crate directory structure with `src/lib.rs` and `tests/bps_split_test.rs`.

## 2. Public API Types, Lookup Table, & Error Implementations (`src/lib.rs`)

- [x] 2.1 Define `BPS_DENOMINATOR: i128 = 10_000` and the constant lookup table `FEE_TIER_BPS: [i128; 5] = [35, 20, 10, 3, 0]`.
- [x] 2.2 Define `#[repr(usize)] pub enum FeeTier` (`Retail = 0`, `Plus = 1`, `Prime = 2`, `Sovereign = 3`, `Internal = 4`) deriving `Debug, Clone, Copy, PartialEq, Eq, Hash`, and implement `pub const fn bps(self) -> i128` backed by `FEE_TIER_BPS`.
- [x] 2.3 Define `pub struct SplitAllocation { pub fee_cents: i128, pub net_cents: i128, pub shares_cents: Vec<i128> }` deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.4 Define `pub enum SplitError` (`NegativeGrossAmount(i128)`, `EmptyWeights`, `NonPositiveWeight { index: usize, weight: i128 }`, `ArithmeticOverflow`) deriving `Debug, Clone, PartialEq, Eq`, and implement `std::fmt::Display` and `std::error::Error`.

## 3. Core Allocation Logic (`src/lib.rs`)

- [x] 3.1 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` with Stage 1 input validation in strict precedence: check `gross_cents < 0`, check `weights.is_empty()`, and validate `weight > 0` while summing `total_weight` via `checked_add`.
- [x] 3.2 Implement Stage 2 exact integer basis-point fee calculation (`fee_cents = (gross_cents * tier.bps()) / 10_000`, `net_cents = gross_cents - fee_cents`) using `checked_mul`, `checked_div`, and `checked_sub`.
- [x] 3.3 Implement Stage 3 pro-rata base share calculation (`base_i = (net_cents * weights[i]) / total_weight`) and accumulate `base_sum` using checked `i128` arithmetic.
- [x] 3.4 Implement Stage 4 prefix remainder distribution (`rem = net_cents - base_sum`, safe `usize::try_from(rem)`, incrementing `shares_cents.iter_mut().take(rem_count)` with `checked_add(1)`) and return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.
- [x] 3.5 Audit `src/lib.rs` to verify zero floating-point types (`f32`/`f64`) and zero calls to `unwrap()`, `expect()`, `panic!`, or `unreachable!`.

## 4. Integration Test Suite (`tests/bps_split_test.rs`)

- [x] 4.1 Add test for standard Retail fee deduction and even split (`gross_cents = 10_000`, `FeeTier::Retail`, `weights = &[1, 1]` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = vec![4_983, 4_982]`).
- [x] 4.2 Add tests for prefix remainder distribution (`100` with `&[1, 1, 1]` -> `vec![34, 33, 33]`, `101` with `&[1, 1, 1]` -> `vec![34, 34, 33]`, and uneven weighted splits with non-zero remainders).
- [x] 4.3 Add tests verifying all five `FeeTier` rates (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) via both `FeeTier::bps()` and `allocate_bps_split(100_000, tier, &[1])`.
- [x] 4.4 Add tests for zero `gross_cents` (`0`, `FeeTier::Prime`, `&[2, 3, 5]` -> `fee = 0`, `net = 0`, `shares = vec![0, 0, 0]`) and small truncating amounts where integer fee division produces `0`.
- [x] 4.5 Add tests for input validation errors (`NegativeGrossAmount(-1)`, `EmptyWeights`, `NonPositiveWeight` for both `0` and negative weights) and validation precedence.
- [x] 4.6 Add tests for checked arithmetic overflow protection (fee multiplication overflow, weight summation overflow, share numerator multiplication overflow) returning `Err(SplitError::ArithmeticOverflow)`.
- [x] 4.7 Add tests verifying `SplitError` implements `std::fmt::Display` with descriptive messages and `std::error::Error`.
- [x] 4.8 Add a conservation invariant sweep across varied `gross_cents`, all five `FeeTier` variants, and multiple weight vectors asserting `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

## 5. Verification

- [x] 5.1 Run `cargo test` and verify all integration tests pass cleanly on Rust 2024 edition without warnings.
- [x] 5.2 Verify all checklist items in `tasks.md` are implemented and marked complete (`- [x]`).
