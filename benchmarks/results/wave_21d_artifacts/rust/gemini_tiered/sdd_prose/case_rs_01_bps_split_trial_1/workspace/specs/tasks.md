# Tasks: `bps_split_rs`

Implementation and verification checklist derived from `spec.md` and `design.md`.

## Phase 1: Crate Setup & Core Domain Types

- [x] 1.1 Create `Cargo.toml` for the `bps_split_rs` library crate targeting Rust `edition = "2024"` with zero external dependencies.
- [x] 1.2 Implement `BPS_DENOMINATOR` (`10_000_i128`) and `pub enum FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]` and `pub const fn bps(self) -> i128` using an exhaustive `match` (`35`, `20`, `10`, `3`, `0`) in `src/lib.rs`.
- [x] 1.3 Define `pub struct SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`) with `#[derive(Debug, Clone, PartialEq, Eq)]` in `src/lib.rs`.
- [x] 1.4 Define `pub enum SplitError` (`NegativeGrossAmount { gross_cents: i128 }`, `EmptyWeights`, `NonPositiveWeight { index: usize, weight: i128 }`, `ArithmeticOverflow`) with `#[derive(Debug, Clone, PartialEq, Eq)]`, and implement `std::fmt::Display` and `std::error::Error` in `src/lib.rs`.

## Phase 2: Allocation Algorithm Implementation (`src/lib.rs`)

- [x] 2.1 Implement deterministic input validation in `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>`: reject `gross_cents < 0` with `SplitError::NegativeGrossAmount`, reject `weights.is_empty()` with `SplitError::EmptyWeights`, reject any `weight <= 0` with `SplitError::NonPositiveWeight { index, weight }`, and accumulate `total_weight` via `checked_add` returning `SplitError::ArithmeticOverflow` on overflow.
- [x] 2.2 Implement exact `i128` basis-point fee and net calculation using `checked_mul`, `checked_div(BPS_DENOMINATOR)`, and `checked_sub` so `fee_cents = (gross_cents * tier.bps()) / 10_000` and `net_cents = gross_cents - fee_cents`.
- [x] 2.3 Implement weighted pro-rata base share calculation (`base_i = (net_cents * weight_i) / total_weight`) and `base_sum` accumulation using `checked_mul`, `checked_div`, and `checked_add`.
- [x] 2.4 Implement deterministic prefix remainder distribution (`rem = net_cents - base_sum`, `usize::try_from(rem)`, and `+1` cent via `checked_add(1)` over `shares_cents.iter_mut().take(rem_count)`) so `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` holds strictly, ensuring zero `unwrap()`, `expect()`, `panic!()`, `unreachable!()`, unchecked indexing, or floating-point types in `src/lib.rs`.

## Phase 3: Integration Test Suite (`tests/bps_split_test.rs`)

- [x] 3.1 Add nominal and tier tests in `tests/bps_split_test.rs` verifying `FeeTier::bps()` and `allocate_bps_split` for `FeeTier::Retail` (`gross_cents = 10_000`, `weights = &[1, 1, 1]` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = vec![3_322, 3_322, 3_321]`) and all five `FeeTier` variants at `gross_cents = 100_000`.
- [x] 3.2 Add pro-rata and remainder edge-case tests in `tests/bps_split_test.rs` covering equal weights with multi-cent prefix remainder (`gross_cents = 100`, `FeeTier::Internal`, 7 equal weights -> `vec![15, 15, 14, 14, 14, 14, 14]`), unequal weights (`&[1, 2, 3, 4]` and non-divisible combinations), zero gross amount (`gross_cents = 0`), and small gross amount where integer fee truncates to zero (`gross_cents = 50`, `FeeTier::Plus`, `&[1, 2]` -> `fee_cents = 0`, `net_cents = 50`, `shares_cents = vec![17, 33]`), asserting strict cent conservation on every case.
- [x] 3.3 Add validation and overflow error tests in `tests/bps_split_test.rs` covering negative gross amounts (`-1`, `i128::MIN`), empty weights (`&[]`), zero and negative weights (`&[5, 0, 3]`, `&[5, -2, 3]`), error precedence, and `SplitError::ArithmeticOverflow` during fee multiplication (`i128::MAX`, `FeeTier::Retail`), weight summation (`&[i128::MAX, 1]`), and pro-rata multiplication (`i128::MAX`, `FeeTier::Internal`, `&[2, 3]`).
- [x] 3.4 Add trait conformance tests in `tests/bps_split_test.rs` verifying `SplitError` implements `std::fmt::Display` with descriptive non-empty messages for all four variants and `std::error::Error`.

## Phase 4: Verification & Governance Audit

- [x] 4.1 Run `cargo test` and verify the crate compiles cleanly under Rust 2024 edition with all integration tests passing.
- [x] 4.2 Audit `src/lib.rs` and `tests/bps_split_test.rs` against `spec.md`, `design.md`, and the Project Engineering Constitution (exact public API names/signatures, zero `unwrap()`/`expect()`/`panic!`, zero floating-point types) and mark all checklist items complete.
