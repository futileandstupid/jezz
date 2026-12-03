# Tasks: `bps_split_rs`

## Phase 1: Crate Setup & Public API

- [x] 1.1 Create `Cargo.toml` for the `bps_split_rs` library crate targeting `edition = "2024"` with zero external runtime dependencies.
- [x] 1.2 Define public types in `src/lib.rs` matching the specification exactly: `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal` with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]`), `SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>` with `#[derive(Debug, Clone, PartialEq, Eq)]`), and `SplitError` (`NegativeGross`, `EmptyWeights`, `NonPositiveWeight`, `ArithmeticOverflow` with `#[derive(Debug, Clone, PartialEq, Eq)]`).
- [x] 1.3 Implement `FeeTier::bps(self) -> i128` as a `const fn` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0` (`REQ-01`).

## Phase 2: Core `allocate_bps_split` Implementation (`src/lib.rs`)

- [x] 2.1 Implement `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` Stage 1 input validation: return `Err(SplitError::NegativeGross)` if `gross_cents < 0`, `Err(SplitError::EmptyWeights)` if `weights.is_empty()`, `Err(SplitError::NonPositiveWeight)` if any weight `<= 0`, and accumulate `total_weight` using `checked_add` (`REQ-02`, `REQ-03`, `REQ-04`, `REQ-08`).
- [x] 2.2 Implement Stage 2 exact fee and net computation using `BPS_DENOMINATOR = 10_000` and `checked_mul` / `checked_div` / `checked_sub`, returning `Err(SplitError::ArithmeticOverflow)` on overflow (`REQ-05`, `REQ-08`).
- [x] 2.3 Implement Stage 3 pro-rata base share allocation into `Vec::with_capacity(weights.len())`, computing `base = (net_cents * w) / total_weight` and `sum_base` via `checked_mul`, `checked_div`, and `checked_add` (`REQ-06`, `REQ-08`).
- [x] 2.4 Implement Stage 4 deterministic remainder distribution: compute `rem = net_cents.checked_sub(sum_base)`, convert via `usize::try_from(rem)`, and add `+1` cent to the prefix `shares_cents.iter_mut().take(rem_count)` using `checked_add`, returning `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })` (`REQ-06`, `REQ-07`, `REQ-08`).
- [x] 2.5 Audit `src/lib.rs` to verify zero occurrences of `unwrap()`, `expect()`, `panic!`, floating-point types, or unchecked slice indexing (`REQ-08`).

## Phase 3: Integration Tests & Verification (`tests/bps_split_test.rs`)

- [x] 3.1 Create `tests/bps_split_test.rs` with unit tests covering all acceptance scenarios: `Retail` remainder split (`10_000`, `&[1, 1, 1]`), `Internal` zero-fee split (`1_000`, `&[1, 3]`), and zero gross cents (`0`, `Prime`, `&[2, 5]`).
- [x] 3.2 Add tests verifying all error cases: `NegativeGross` (`gross_cents = -1`), `EmptyWeights` (`&[]`), and `NonPositiveWeight` (`&[10, 0]` and `&[10, -5]`).
- [x] 3.3 Add tests verifying all five `FeeTier` variants (`Retail` 35 bps, `Plus` 20 bps, `Prime` 10 bps, `Sovereign` 3 bps, `Internal` 0 bps) and single-weight edge cases.
- [x] 3.4 Add overflow boundary tests near `i128::MAX` triggering `Err(SplitError::ArithmeticOverflow)` for `gross_cents * bps`, `total_weight` summation, and `net_cents * w`.
- [x] 3.5 Add cent-conservation invariant tests across varied gross amounts, tiers, and weight slices asserting `fee_cents + net_cents == gross_cents`, `shares_cents.len() == weights.len()`, and `shares_cents.iter().sum::<i128>() == net_cents` (`REQ-07`).
- [x] 3.6 Run `cargo test` to confirm all tests in `tests/bps_split_test.rs` compile cleanly under Rust 2024 edition and pass without warnings or failures.
