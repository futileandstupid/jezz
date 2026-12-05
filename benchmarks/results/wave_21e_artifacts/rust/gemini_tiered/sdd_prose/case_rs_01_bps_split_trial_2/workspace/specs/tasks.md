# Implementation Tasks: `bps_split_rs`

## Phase 1: Crate Setup & Public API Types

- [ ] 1.1 Initialize or verify `Cargo.toml` with package `name = "bps_split_rs"`, `edition = "2024"`, and zero external dependencies.
- [ ] 1.2 Define public types in `src/lib.rs` matching `spec.md`: `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal` with `Debug, Clone, Copy, PartialEq, Eq, Hash`), `SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>` with `Debug, Clone, PartialEq, Eq`), and `SplitError` (`NegativeGross { gross_cents: i128 }`, `EmptyWeights`, `NonPositiveWeight { index: usize, weight: i128 }`, `ArithmeticOverflow` with `Debug, Clone, PartialEq, Eq`).
- [ ] 1.3 Implement `BPS_DENOMINATOR: i128 = 10_000` and `FeeTier::bps(self) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0` (REQ-001).
- [ ] 1.4 Implement `std::fmt::Display` and `std::error::Error` for `SplitError` with descriptive messages for every variant (REQ-010).

## Phase 2: Core Allocation Algorithm (`src/lib.rs`)

- [ ] 2.1 Implement input validation in `allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>`: reject `gross_cents < 0` with `SplitError::NegativeGross { gross_cents }` (REQ-006), reject `weights.is_empty()` with `SplitError::EmptyWeights` (REQ-007), and validate every `(index, &weight)` for `weight <= 0` with `SplitError::NonPositiveWeight { index, weight }` while accumulating `total_weight` via `checked_add` (REQ-008, REQ-009).
- [ ] 2.2 Implement exact `i128` fee and net computation using `checked_mul`, `checked_div` by `10_000`, and `checked_sub` so `fee_cents = (gross_cents * bps) / 10_000` and `net_cents = gross_cents - fee_cents`, returning `SplitError::ArithmeticOverflow` on overflow (REQ-002, REQ-009).
- [ ] 2.3 Implement pro-rata base share calculation `base_i = (net_cents * weights[i]) / total_weight` and `base_sum` accumulation using checked `i128` arithmetic (REQ-003, REQ-009).
- [ ] 2.4 Implement prefix remainder distribution: compute `rem = net_cents - base_sum`, convert `rem` with `usize::try_from`, obtain `shares_cents.get_mut(..rem_count)`, and add `1` via `checked_add(1)` to prefix indices `0 .. rem - 1` inclusive, guaranteeing strict cent conservation (REQ-004, REQ-005, REQ-009).
- [ ] 2.5 Audit `src/lib.rs` to verify zero floating-point types, zero `unwrap()`/`expect()`/`panic!`/`unreachable!`, zero unchecked slice indexing, and zero narrowing `as` casts (REQ-009).

## Phase 3: Integration Test Suite (`tests/bps_split_test.rs`)

- [ ] 3.1 Create `tests/bps_split_test.rs` importing `bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError}` and add a conservation assertion helper checking `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + net_cents == gross_cents` (REQ-005, REQ-011).
- [ ] 3.2 Add tests verifying the Retail tier weighted split (`gross_cents = 100_000`, `FeeTier::Retail`, `&[1, 3]` -> `fee_cents = 350`, `net_cents = 99_650`, `shares_cents = vec![24_913, 74_737]`) and all five `FeeTier` basis-point rates (`10_000` gross, `&[1]` -> `35`, `20`, `10`, `3`, `0`) (REQ-001, REQ-002, REQ-011).
- [ ] 3.3 Add tests verifying prefix remainder distribution (`gross_cents = 10`, `Internal`, `&[1, 1, 1]` -> `vec![4, 3, 3]`; `101` with `&[1, 1, 1, 1]` -> `vec![26, 25, 25, 25]`; `103` with `&[1, 1, 1, 1]` -> `vec![26, 26, 26, 25]`) and boundary valid cases (`gross_cents = 0`, single weight `&[42]`, small gross where `fee_cents == 0`) (REQ-003, REQ-004, REQ-005, REQ-011).
- [ ] 3.4 Add tests verifying all error paths: negative gross (`-1`), empty weights (`&[]`), zero weight (`&[5, 0, 2]`), negative weight (`&[5, -3, 2]`), fee multiplication overflow (`i128::MAX`, `Retail`, `&[1]`), total weight overflow (`&[i128::MAX, 1]`), and share multiplication overflow (`i128::MAX`, `Internal`, `&[2, 1]`) (REQ-006, REQ-007, REQ-008, REQ-009, REQ-011).
- [ ] 3.5 Add tests verifying `Display` formatting and `std::error::Error` trait implementation for every `SplitError` variant (REQ-010, REQ-011).

## Phase 4: Verification

- [ ] 4.1 Run `cargo test` and verify all integration tests compile and pass cleanly under Rust 2024 edition with no warnings.
