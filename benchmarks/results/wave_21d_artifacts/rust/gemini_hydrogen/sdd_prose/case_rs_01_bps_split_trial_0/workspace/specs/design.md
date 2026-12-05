# design.md
# Design: bps_split_rs

## 1. Architecture & Crate Layout

The `bps_split_rs` crate targets **Rust 2024 edition** (`edition = "2024"` in `Cargo.toml`) and is organized as a focused, zero-dependency library crate with an external integration test suite:

- `Cargo.toml`: Package manifest defining `name = "bps_split_rs"` and `edition = "2024"`.
- `src/lib.rs`: Public API types (`FeeTier`, `SplitAllocation`, `SplitError`), the entry point `allocate_bps_split`, and cohesive private helpers for tier mapping, input validation, fee calculation, and pro-rata remainder distribution.
- `tests/bps_split_test.rs`: Integration tests (`#[test]`) verifying all EARS requirements, acceptance scenarios, error paths, overflow safety, and cent conservation invariants.

## 2. Public Types & Function Signatures

All public items are exported at the crate root in `src/lib.rs`, preserving exact names, derives, field names, and signatures from `spec.md`:

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, // 3 bps
    Internal,  // 0 bps
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents,
    EmptyWeights,
    NonPositiveWeight,
    Overflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

`SplitError` may also implement `core::fmt::Display` and `core::error::Error` for ergonomic integration while preserving the exact enum variants and derives.

## 3. Internal Design & Algorithms

All monetary and weight calculations use exact `i128` checked integer arithmetic (`checked_add`, `checked_sub`, `checked_mul`, `checked_div`). Floating-point types (`f32`, `f64`), `unwrap()`, `expect()`, `panic!`, and unchecked indexing are strictly prohibited in `src/lib.rs`.

### 3.1 Basis-Point Mapping (`FeeTier::bps`)

A `const fn bps(self) -> i128` method on `FeeTier` maps each variant deterministically via `match`:

| Variant | Basis Points (`i128`) |
| --- | --- |
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

### 3.2 Input Validation & Weight Summation (`validate_and_sum_weights`)

Validation executes in deterministic order before any allocation:

1. If `gross_cents < 0`, return `Err(SplitError::NegativeGrossCents)`.
2. If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. Iterate over `weights`:
   - If any `w <= 0`, return `Err(SplitError::NonPositiveWeight)`.
   - Accumulate `total_weight = total_weight.checked_add(w).ok_or(SplitError::Overflow)?`.

### 3.3 Exact Fee & Net Computation (`compute_fee_and_net`)

With `BPS_DENOMINATOR: i128 = 10_000`:

1. `let bps = tier.bps();`
2. `let fee_cents = gross_cents.checked_mul(bps).ok_or(SplitError::Overflow)?.checked_div(BPS_DENOMINATOR).ok_or(SplitError::Overflow)?;`
3. `let net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::Overflow)?;`

Because `gross_cents >= 0` and `0 <= bps <= 35`, `0 <= fee_cents <= gross_cents` and `net_cents >= 0`.

### 3.4 Pro-Rata Split & Prefix Remainder Distribution (`distribute_pro_rata`)

Given `net_cents >= 0`, `weights: &[i128]`, and `total_weight > 0`:

1. Allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and `let mut base_sum: i128 = 0;`.
2. For each `&w` in `weights`:
   - `let base = net_cents.checked_mul(w).ok_or(SplitError::Overflow)?.checked_div(total_weight).ok_or(SplitError::Overflow)?;`
   - `shares_cents.push(base);`
   - `base_sum = base_sum.checked_add(base).ok_or(SplitError::Overflow)?;`
3. Compute remainder:
   - `let rem = net_cents.checked_sub(base_sum).ok_or(SplitError::Overflow)?;`
   - Convert `rem` to `usize` safely without panicking: `let rem_count = usize::try_from(rem).map_err(|_| SplitError::Overflow)?;`.
4. Distribute `+1` cent deterministically across the prefix `0..rem_count` using iterator bounds rather than raw indexing:
   - `for share in shares_cents.iter_mut().take(rem_count) { *share = share.checked_add(1).ok_or(SplitError::Overflow)?; }`

### 3.5 Conservation Invariant

By construction:
- Every `base_i = floor(net_cents * w_i / total_weight)`, so `0 <= rem < weights.len()`.
- Adding `+1` to `rem` distinct prefix elements guarantees `shares_cents.len() == weights.len()` and `shares_cents.iter().sum::<i128>() == base_sum + rem == net_cents`.
- Combined with `net_cents == gross_cents - fee_cents`, `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` always holds.

## 4. Error-Handling Matrix

| Condition | Returned Error | Panic Risk |
| --- | --- | --- |
| `gross_cents < 0` | `Err(SplitError::NegativeGrossCents)` | None |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` | None |
| Any `weight <= 0` | `Err(SplitError::NonPositiveWeight)` | None |
| Checked `i128` overflow in `total_weight`, `gross_cents * bps`, `net_cents * w`, or sums | `Err(SplitError::Overflow)` | None |

Note on validation precedence: `NegativeGrossCents` is checked first, followed by `EmptyWeights`, followed by `NonPositiveWeight` / `Overflow` during weight traversal.

## 5. Verification Plan (`tests/bps_split_test.rs`)

Integration tests in `tests/bps_split_test.rs` will verify:
1. **All Acceptance Scenarios:** Exact Retail (`10_000`, `[1, 1]`), Internal multi-cent remainders (`100` and `101` across `[1, 1, 1]`), Plus/Prime/Sovereign tiers (`100_000`, `[3, 1]`), and zero gross cents (`0`, `[2, 3]`).
2. **Validation Errors:** Negative `gross_cents` (`-1`), empty `weights` (`&[]`), zero weight (`[10, 0]`), and negative weight (`[10, -5]`).
3. **Overflow Safety:** Large `i128` inputs triggering `SplitError::Overflow` during weight summation (`[i128::MAX, 1]`), fee multiplication (`i128::MAX` with `FeeTier::Retail`), and pro-rata multiplication (`i128::MAX` with `FeeTier::Internal` and weights `[2, 3]`).
4. **Conservation Invariant:** Asserting `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` across all valid test cases.