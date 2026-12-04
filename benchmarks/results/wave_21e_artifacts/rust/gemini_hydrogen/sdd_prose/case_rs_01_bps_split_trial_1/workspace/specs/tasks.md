# Tasks: bps_split_rs

## 1. Crate Configuration

- [x] 1.1 Create `Cargo.toml` defining package `bps_split_rs` with `edition = "2024"` and zero external runtime dependencies.

## 2. Public API & Data Types (`src/lib.rs`)

- [x] 2.1 Define `FeeTier` enum (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) deriving `Debug, Clone, Copy, PartialEq, Eq`.
- [x] 2.2 Define `SplitAllocation` struct (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`) deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.3 Define `SplitError` enum (`NegativeGross`, `EmptyWeights`, `NonPositiveWeight`, `Overflow`) deriving `Debug, Clone, PartialEq, Eq`.
- [x] 2.4 Define `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` signature.

## 3. Fee Lookup & Input Validation (`src/lib.rs`)

- [x] 3.1 Define `const BPS_DENOMINATOR: i128 = 10_000;` and `fn tier_bps(tier: FeeTier) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0`.
- [x] 3.2 Implement deterministic input validation in `allocate_bps_split`: return `Err(SplitError::NegativeGross)` if `gross_cents < 0`, `Err(SplitError::EmptyWeights)` if `weights.is_empty()`, and `Err(SplitError::NonPositiveWeight)` if any weight `<= 0`.
- [x] 3.3 Compute `total_weight` using `try_fold` with `checked_add`, returning `Err(SplitError::Overflow)` on `i128` overflow.

## 4. Exact Integer Fee & Pro-Rata Allocation (`src/lib.rs`)

- [x] 4.1 Compute `fee_cents = (gross_cents.checked_mul(bps)? / BPS_DENOMINATOR)` and `net_cents = gross_cents.checked_sub(fee_cents)?` returning `Err(SplitError::Overflow)` on overflow.
- [x] 4.2 Compute per-recipient base shares `(net_cents.checked_mul(w)?) / total_weight` and accumulate `allocated_sum` with `checked_add`, returning `Err(SplitError::Overflow)` on overflow.
- [x] 4.3 Compute `rem = net_cents.checked_sub(allocated_sum)?`, convert `rem` via `usize::try_from(rem)`, and distribute `+1` cent to the first `rem` entries using `shares_cents.iter_mut().take(rem_count)` with `checked_add(1)`.
- [x] 4.4 Verify `src/lib.rs` contains zero floating-point operations, zero `unsafe` blocks, and zero panicking constructs (`unwrap()`, `expect()`, `panic!`, or unchecked slice indexing).

## 5. Integration Tests (`tests/bps_split_test.rs`)

- [x] 5.1 Add acceptance tests for `FeeTier::Retail` (`10_000` cents, `&[1, 1, 1]`), `FeeTier::Internal` (`1_000` cents, `&[1, 2, 3]`), and zero gross (`0` cents, `FeeTier::Prime`, `&[5, 10]`).
- [x] 5.2 Add tests verifying exact integer truncation across all five `FeeTier` variants (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) on `999` cents with `&[1]`.
- [x] 5.3 Add validation error tests for `NegativeGross` (`-1`, `i128::MIN`), `EmptyWeights` (`&[]`), and `NonPositiveWeight` (`&[2, 0]`, `&[2, -3]`, `&[i128::MAX, 1, -1]`).
- [x] 5.4 Add overflow tests for fee multiplication (`i128::MAX` with `FeeTier::Retail`), `total_weight` summation (`&[i128::MAX, 1]`), and pro-rata numerator multiplication (`net_cents * w > i128::MAX`).
- [x] 5.5 Assert the conservation invariant (`fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`) and length invariant (`shares_cents.len() == weights.len()`) across all valid test cases.

## 6. Verification

- [x] 6.1 Run `cargo test` and verify all unit and integration tests pass without warnings or panics.