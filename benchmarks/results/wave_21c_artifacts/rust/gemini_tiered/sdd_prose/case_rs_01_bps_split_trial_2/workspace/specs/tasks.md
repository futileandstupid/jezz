# Tasks: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Crate Setup
- [x] 1.1 Create `Cargo.toml` for crate `bps_split_rs` targeting Rust edition `2024` with zero external dependencies.

## 2. Domain Types & Error Model (`src/lib.rs`)
- [x] 2.1 Define `BPS_DENOMINATOR: i128 = 10_000` and `pub enum FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) deriving `Debug, Clone, Copy, PartialEq, Eq, Hash`, with `pub const fn bps(self) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, `Internal => 0`.
- [x] 2.2 Define `pub struct SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`) deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.3 Define `pub enum SplitError` (`NegativeGrossCents { gross_cents: i128 }`, `EmptyWeights`, `NonPositiveWeight { index: usize, weight: i128 }`, `ArithmeticOverflow`) deriving `Debug, Clone, PartialEq, Eq`, and implement `std::fmt::Display` and `std::error::Error`.

## 3. Exact Allocation Algorithm (`src/lib.rs`)
- [x] 3.1 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` Stage 1 validation: reject `gross_cents < 0` with `NegativeGrossCents`, empty `weights` with `EmptyWeights`, any `weight <= 0` with `NonPositiveWeight { index, weight }`, and aggregate `total_weight` via `checked_add` returning `ArithmeticOverflow` on overflow.
- [x] 3.2 Implement Stage 2 exact integer fee and net computation using `checked_mul`, truncating integer division by `BPS_DENOMINATOR`, and `checked_sub` (`fee_cents = (gross_cents * tier.bps()) / 10_000`, `net_cents = gross_cents - fee_cents`).
- [x] 3.3 Implement Stage 3 pro-rata base share calculation (`base_i = (net_cents * weights[i]) / total_weight` via `checked_mul` and `checked_add`) and Stage 4 remainder prefix distribution (`rem = net_cents - base_sum`, `usize::try_from(rem)`, and `+1` cent via `shares_cents.iter_mut().take(rem_count)` with `checked_add`), with no `f32`/`f64`, no unchecked indexing, and no `unwrap()`/`expect()`/`panic!`.

## 4. Integration Tests (`tests/bps_split_test.rs`)
- [x] 4.1 Write tests verifying `FeeTier::bps()` and `allocate_bps_split` across all five `FeeTier` variants (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) at `gross_cents = 100_000` plus trait derive checks (`Debug`, `Clone`, `Copy`, `PartialEq`, `Eq`, `Hash`).
- [x] 4.2 Write tests for remainder prefix distribution (`gross_cents = 10_000`, `FeeTier::Retail`, `&[1, 1, 1]` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = [3_322, 3_322, 3_321]`), exact division with zero remainder (`&[1, 3, 6]`), `gross_cents = 0` (`shares_cents = [0, 0]`), single-recipient splits, and small `gross_cents = 5` truncating fee to zero (`shares_cents = [1, 2, 2]`).
- [x] 4.3 Write tests for all input validation errors (`NegativeGrossCents`, `EmptyWeights`, `NonPositiveWeight` for both `0` and negative weights with exact `index` and `weight`, validation precedence) and `Display` + `std::error::Error` trait compliance for every `SplitError` variant.
- [x] 4.4 Write tests for `ArithmeticOverflow` without panicking (fee multiplication overflow with `i128::MAX`, weight sum overflow with `&[i128::MAX, 1]`, pro-rata multiplication overflow with `i128::MAX` and `&[2, 2]`) and a cent-conservation property matrix verifying `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`, `shares_cents.iter().sum::<i128>() == net_cents`, and `shares_cents.len() == weights.len()`.

## 5. Verification
- [x] 5.1 Run `cargo test` to confirm all tests in `tests/bps_split_test.rs` pass cleanly, and audit `src/lib.rs` to verify zero floating-point types and zero `unwrap()`/`expect()`/`panic!` calls.
