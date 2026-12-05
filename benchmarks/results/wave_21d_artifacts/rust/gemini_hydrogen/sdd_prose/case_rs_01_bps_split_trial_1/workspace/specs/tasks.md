# Tasks: `bps_split_rs`

## Phase 1: Crate Setup & Public API Types

- [x] 1.1 Create `Cargo.toml` for crate `bps_split_rs` targeting Rust `edition = "2024"` with zero external runtime dependencies.
- [x] 1.2 Define public types `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`), `SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`), and `SplitError` (`NegativeGrossCents`, `EmptyWeights`, `NonPositiveWeight`) with required `#[derive(...)]` traits in `src/lib.rs`.

## Phase 2: Core Fee & Pro-Rata Split Implementation

- [x] 2.1 Implement private helper `fn tier_bps(tier: FeeTier) -> i128` in `src/lib.rs` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0`.
- [x] 2.2 Implement deterministic input validation in `pub fn allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` checking `gross_cents < 0` (`NegativeGrossCents`), `weights.is_empty()` (`EmptyWeights`), and any `w <= 0` (`NonPositiveWeight`) while accumulating `total_weight`.
- [x] 2.3 Implement exact `i128` fee and net calculation (`fee_cents = (gross_cents * bps) / 10_000`, `net_cents = gross_cents - fee_cents`) and pro-rata weighted split with deterministic prefix remainder distribution (`rem = net_cents - allocated_sum` added via `shares_cents.iter_mut().take(rem as usize)`) in `src/lib.rs` without `unwrap()`, `expect()`, `panic!`, or floating-point arithmetic.

## Phase 3: Integration Testing & Verification

- [x] 3.1 Create `tests/bps_split_test.rs` with `#[test]` functions covering the Retail fee split (`10_000`, `FeeTier::Retail`, `&[1, 1]`), Internal tier uneven split (`10`, `FeeTier::Internal`, `&[1, 1, 1]`), all five `FeeTier` basis-point rates (`100_000` gross cents), and zero gross cents (`0`, `FeeTier::Plus`, `&[2, 3]`).
- [x] 3.2 Add `#[test]` functions in `tests/bps_split_test.rs` covering `Err(SplitError::NegativeGrossCents)`, `Err(SplitError::EmptyWeights)`, `Err(SplitError::NonPositiveWeight)` (both `0` and negative weights), and the strict conservation invariant (`fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.len() == weights.len()`) across varied weights and remainders.
- [x] 3.3 Run `cargo test` to verify all `tests/bps_split_test.rs` tests pass and confirm `src/lib.rs` contains no `unwrap()`, `expect()`, `panic!`, or floating-point types.