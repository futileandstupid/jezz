# tasks.md
# Implementation & Verification Tasks: `bps_split_rs`

## 1. Crate Setup & Public API Contract

- [ ] 1.1 Configure `Cargo.toml` for the `bps_split_rs` library crate targeting `edition = "2024"` with zero external runtime dependencies.
- [ ] 1.2 Create `src/lib.rs` and define `FeeTier` (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) deriving `Debug, Clone, Copy, PartialEq, Eq`.
- [ ] 1.3 Define `SplitAllocation` (`fee_cents: i128`, `net_cents: i128`, `shares_cents: Vec<i128>`) deriving `Debug, Clone, PartialEq, Eq`.
- [ ] 1.4 Define `SplitError` (`NegativeGrossAmount`, `EmptyWeights`, `NonPositiveWeight`, `ArithmeticOverflow`) deriving `Debug, Clone, PartialEq, Eq`.
- [ ] 1.5 Implement `BPS_DENOMINATOR: i128 = 10_000` and `FeeTier::bps(self) -> i128` mapping `Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, and `Internal => 0`.

## 2. Core Split Algorithm & Panic-Free Arithmetic (`src/lib.rs`)

- [ ] 2.1 Implement `allocate_bps_split(gross_cents: i128, tier: FeeTier, weights: &[i128]) -> Result<SplitAllocation, SplitError>` input validation in deterministic order: reject `gross_cents < 0` with `SplitError::NegativeGrossAmount`, reject `weights.is_empty()` with `SplitError::EmptyWeights`, and reject any weight `<= 0` with `SplitError::NonPositiveWeight` while accumulating `total_weight` via `checked_add`.
- [ ] 2.2 Implement checked fee and net calculation using `checked_mul`, `checked_div(BPS_DENOMINATOR)`, and `checked_sub`, returning `SplitError::ArithmeticOverflow` on overflow.
- [ ] 2.3 Implement checked pro-rata base share calculation (`(net_cents * w) / total_weight`) and accumulate `allocated_sum` using `checked_mul`, `checked_div`, and `checked_add`.
- [ ] 2.4 Implement deterministic remainder distribution: compute `rem = net_cents - allocated_sum`, convert via `usize::try_from`, and add `+1` cent to the first `rem_count` entries of `shares_cents` using `iter_mut().take(rem_count)` and `checked_add(1)` without direct indexing.
- [ ] 2.5 Audit `src/lib.rs` to confirm zero floating-point operations and zero occurrences of `unwrap()`, `expect()`, or `panic!`.

## 3. Integration Tests & Verification (`tests/bps_split_test.rs`)

- [ ] 3.1 Create `tests/bps_split_test.rs` and add tests for all five `FeeTier` mappings (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) at `gross_cents = 100_000`.
- [ ] 3.2 Add tests for remainder distribution on equal weights (`gross_cents = 10_000`, `FeeTier::Retail`, `weights = &[1, 1, 1]`) and unequal weights (`gross_cents = 100`, `FeeTier::Internal`, `weights = &[1, 2, 3]`).
- [ ] 3.3 Add tests for boundary and zero-value inputs (`gross_cents = 0` returning `fee_cents = 0`, `net_cents = 0`, and all-zero `shares_cents`).
- [ ] 3.4 Add tests for all validation error variants and precedence: `NegativeGrossAmount`, `EmptyWeights`, and `NonPositiveWeight` (both zero and negative weights).
- [ ] 3.5 Add tests for `ArithmeticOverflow` handling: `gross_cents = i128::MAX` with `FeeTier::Retail`, `weights` summing beyond `i128::MAX`, and `net_cents * w` overflowing `i128`.
- [ ] 3.6 Assert the cent conservation invariant (`fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.len() == weights.len()`) across all valid test scenarios and run `cargo test` to verify all tests pass.
