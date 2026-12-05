# Tasks: `bps_split_rs`

## 1. Crate Setup & Manifest

- [ ] 1.1 Create `Cargo.toml` for the `bps_split_rs` library crate targeting `edition = "2024"` with zero external dependencies.

## 2. Public API Types & Error Handling (`src/lib.rs`)

- [ ] 2.1 Define `BPS_DENOMINATOR: i128 = 10_000` and `pub enum FeeTier { Retail, Plus, Prime, Sovereign, Internal }` with `#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]` and `pub const fn bps(self) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, `Internal => 0`.
- [ ] 2.2 Define `pub struct SplitAllocation { pub fee_cents: i128, pub net_cents: i128, pub shares_cents: Vec<i128> }` with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [ ] 2.3 Define `pub enum SplitError { NegativeGross { gross_cents: i128 }, EmptyWeights, NonPositiveWeight { index: usize, weight: i128 }, ArithmeticOverflow }` with `#[derive(Debug, Clone, PartialEq, Eq)]`, and implement `std::fmt::Display` and `std::error::Error`.

## 3. Core Allocation Algorithm (`src/lib.rs`)

- [ ] 3.1 Implement Stage 1 input validation in `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` enforcing strict precedence: reject `gross_cents < 0` (`NegativeGross`), reject `weights.is_empty()` (`EmptyWeights`), reject any `weight <= 0` (`NonPositiveWeight { index, weight }`) before summing, and compute `total_weight` using `checked_add` (`ArithmeticOverflow`).
- [ ] 3.2 Implement Stage 2 exact basis-point fee calculation using checked `i128` arithmetic: `fee_cents = (gross_cents * tier.bps()) / 10_000` and `net_cents = gross_cents - fee_cents`, returning `SplitError::ArithmeticOverflow` on any overflow.
- [ ] 3.3 Implement Stage 3 base pro-rata share computation iterating over `weights` with `checked_mul`, `checked_div`, and `checked_add` to populate `shares_cents` and `allocated_base` without floating-point types or unchecked indexing.
- [ ] 3.4 Implement Stage 4 deterministic prefix remainder distribution computing `rem = net_cents - allocated_base`, converting safely via `usize::try_from`, guarding `rem_count <= shares_cents.len()`, and adding `+1` via `shares_cents.iter_mut().take(rem_count)` with `checked_add`.

## 4. Integration Tests (`tests/bps_split_test.rs`)

- [ ] 4.1 Add `#[test]` cases verifying all five `FeeTier` variants (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) on `gross_cents = 1_000_000` with `weights = &[1]`, `FeeTier::bps()` exact values, and sub-10,000 gross truncation yielding `fee_cents == 0`.
- [ ] 4.2 Add `#[test]` cases verifying exact and remainder-bearing pro-rata splits: Retail `100_000` across `&[1, 3]` (`fee = 350`, `net = 99_650`, `shares = [24_913, 74_737]`), single-cent remainder (`100`, `Internal`, `&[1, 1, 1]` -> `[34, 33, 33]`), multi-cent remainder (`101`, `Internal`, `&[1, 1, 1]` -> `[34, 34, 33]`), and asymmetric weights with prefix remainder distribution.
- [ ] 4.3 Add `#[test]` cases for boundary and scale inputs: zero gross amount (`0` across `&[2, 5, 3]`), single-weight allocation (`&[42]`), and large non-overflowing `i128` values (e.g., `10_000_000_000_000_000_000i128`) conserving total cents.
- [ ] 4.4 Add `#[test]` cases for all `SplitError` paths and precedence: negative gross (`-1`, `i128::MIN`), empty weights (`&[]`), zero/negative weight (`&[10, 0, 5]`, `&[10, -2, 5]`), validation precedence (negative gross with empty weights; overflowing weights followed by a zero weight), overflow cases (`gross_cents = i128::MAX` with `Retail`, `weights = &[i128::MAX, 1]`, `net_cents * weight` overflow), and `Display`/`Error` formatting checks.
- [ ] 4.5 Add a parameterized conservation invariant sweep test across all five tiers, varied gross amounts, and varied weight slices asserting `shares_cents.len() == weights.len()`, every share `>= 0`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + net_cents == gross_cents`.

## 5. Verification & Compliance Audit

- [ ] 5.1 Audit `src/lib.rs` to verify zero floating-point types/operations (`f32`, `f64`), zero panic-prone constructs (`unwrap`, `expect`, `panic!`, `unreachable!`, `todo!`, unchecked `[]` indexing), and exact adherence to the public API signatures in `spec.md`.
- [ ] 5.2 Run `cargo test` and verify all integration tests pass cleanly without warnings under Rust 2024 edition.
