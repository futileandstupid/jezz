# Tasks: bps_split_rs

## Phase 1: Crate Setup & Public API Types

- [x] 1.1 Create `Cargo.toml` for crate `bps_split_rs` targeting `edition = "2024"` with zero external runtime dependencies.
- [x] 1.2 Define public types in `src/lib.rs` matching `spec.md`: `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`), `SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`), and `SplitError` (`NegativeGross`, `EmptyWeights`, `NonPositiveWeight`, `Overflow`), deriving `Debug, Clone, PartialEq, Eq` (and `Copy` on `FeeTier`).
- [x] 1.3 Implement `std::fmt::Display` and `std::error::Error` for `SplitError` in `src/lib.rs`.
- [x] 1.4 Implement `const fn FeeTier::bps(self) -> i128` lookup table mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0`.

## Phase 2: Core Allocation Logic (`allocate_bps_split`)

- [x] 2.1 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` in `src/lib.rs` with fail-fast input validation: return `Err(SplitError::NegativeGross)` if `gross_cents < 0`, `Err(SplitError::EmptyWeights)` if `weights.is_empty()`, and `Err(SplitError::NonPositiveWeight)` if any weight `<= 0`.
- [x] 2.2 Implement checked `total_weight` aggregation over `weights` using `i128::checked_add`, returning `Err(SplitError::Overflow)` on overflow.
- [x] 2.3 Implement exact integer fee and net calculation using `BPS_DENOMINATOR = 10_000`, `checked_mul`, and `checked_sub`, returning `Err(SplitError::Overflow)` on overflow.
- [x] 2.4 Implement pro-rata base share calculation (`(net_cents * w) / total_weight`) and remainder distribution (`rem = net_cents - base_sum`), adding `+1` cent to prefix indices `0 .. rem - 1` via `iter_mut().enumerate()` and `checked_add(1)` without unchecked indexing.
- [x] 2.5 Audit `src/lib.rs` to ensure zero floating-point operations and zero calls to `unwrap()`, `expect()`, or `panic!`.

## Phase 3: Integration Tests (`tests/bps_split_test.rs`)

- [x] 3.1 Create `tests/bps_split_test.rs` with tests for exact splits without remainder (`gross_cents = 10_000`, `FeeTier::Plus`, `weights = &[1, 1]`) and zero gross cents (`gross_cents = 0`, `FeeTier::Retail`, `weights = &[2, 3]`).
- [x] 3.2 Add tests for pro-rata splits with 1-cent and multi-cent remainders distributed to prefix indices (`1_000`, `100`, and `101` with `FeeTier::Internal` and `&[1, 1, 1]`).
- [x] 3.3 Add tests verifying all five `FeeTier` rates (`Retail`: 35, `Plus`: 20, `Prime`: 10, `Sovereign`: 3, `Internal`: 0 bps) and unequal weights.
- [x] 3.4 Add tests asserting the cent conservation invariant (`fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.iter().sum::<i128>() == net_cents`) across varied inputs.
- [x] 3.5 Add error-case tests for `SplitError::NegativeGross`, `SplitError::EmptyWeights`, `SplitError::NonPositiveWeight` (zero and negative weights), and `Overflow` (e.g., `i128::MAX` with non-zero bps or overflowing weight sums).
- [x] 3.6 Run `cargo test` and verify all tests in `tests/bps_split_test.rs` pass with zero warnings.
