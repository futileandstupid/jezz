# tasks.md
# Implementation Tasks: `bps_split_rs`

## Phase 1: Crate Initialization & Public API Contract

- [x] 1.1 Configure `Cargo.toml` for package `bps_split_rs` targeting Rust `edition = "2024"` with zero external runtime dependencies.
- [x] 1.2 Create `src/lib.rs` defining the public types `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`), `SplitAllocation` (`fee_cents`, `net_cents`, `shares_cents`), and `SplitError` (`NegativeGrossAmount`, `EmptyWeights`, `NonPositiveWeight`, `ArithmeticOverflow`) with their required `#[derive(...)]` traits.
- [x] 1.3 Declare the public function signature `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` in `src/lib.rs`.

## Phase 2: Validation & Exact Checked Arithmetic Implementation

- [x] 2.1 Implement `const fn tier_bps(tier: FeeTier) -> i128` in `src/lib.rs` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0`.
- [x] 2.2 Implement `validate_and_sum_weights(gross_cents: i128, weights: &[i128]) -> Result<i128, SplitError>` in `src/lib.rs` to reject `gross_cents < 0` (`NegativeGrossAmount`), empty `weights` (`EmptyWeights`), and any `w <= 0` (`NonPositiveWeight`) prior to summing weights with `checked_add` (`ArithmeticOverflow`).
- [x] 2.3 Implement `compute_fee_and_net(gross_cents: i128, bps: i128) -> Result<(i128, i128), SplitError>` in `src/lib.rs` using `checked_mul`, `checked_div` by `10_000`, and `checked_sub`.
- [x] 2.4 Implement `distribute_pro_rata(net_cents: i128, weights: &[i128], total_weight: i128) -> Result<Vec<i128>, SplitError>` in `src/lib.rs` using checked arithmetic to compute base shares, remainder `rem = net_cents - base_sum`, safe `usize::try_from(rem)`, and `+1` cent distribution across the leading `rem` shares without unchecked indexing.
- [x] 2.5 Wire `allocate_bps_split` in `src/lib.rs` to compose the helpers and return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`, ensuring zero occurrences of `unwrap()`, `expect()`, `panic!`, or floating-point arithmetic.

## Phase 3: Integration Tests (`tests/bps_split_test.rs`)

- [x] 3.1 Create `tests/bps_split_test.rs` with tests for standard fee deduction and pro-rata remainder distribution (`(10_000, FeeTier::Retail, &[1, 1, 1])` -> `fee_cents == 35`, `net_cents == 9_965`, `shares_cents == vec![3_322, 3_322, 3_321]`).
- [x] 3.2 Add tests in `tests/bps_split_test.rs` covering `FeeTier::Internal` zero-fee splits (`(1_005, FeeTier::Internal, &[2, 3])`), all five `FeeTier` mappings at `gross_cents = 100_000`, and `gross_cents = 0`.
- [x] 3.3 Add validation error tests in `tests/bps_split_test.rs` for `NegativeGrossAmount` (`gross_cents = -1`), `EmptyWeights` (`weights = &[]`), and `NonPositiveWeight` (`weights = &[5, 0]`, `weights = &[5, -2]`, and `[i128::MAX, i128::MAX, -1]`).
- [x] 3.4 Add overflow containment tests in `tests/bps_split_test.rs` verifying `Err(SplitError::ArithmeticOverflow)` without panicking for fee multiplication overflow (`(i128::MAX, FeeTier::Retail, &[1])`), weight sum overflow (`&[i128::MAX, 1]`), and pro-rata multiplication overflow (`(i128::MAX / 2, FeeTier::Internal, &[3, 1])`).
- [x] 3.5 Add conservation-invariant tests in `tests/bps_split_test.rs` asserting `alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>() == gross_cents` and `alloc.shares_cents.len() == weights.len()` across varied odd and prime inputs.

## Phase 4: Verification & Compliance Audit

- [x] 4.1 Run `cargo test` and verify all unit/integration tests in `tests/bps_split_test.rs` pass.
- [x] 4.2 Audit `src/lib.rs` to confirm no `unwrap()`, `expect()`, `panic!`, or floating-point types/operations are present and all public symbols match `spec.md` verbatim.
