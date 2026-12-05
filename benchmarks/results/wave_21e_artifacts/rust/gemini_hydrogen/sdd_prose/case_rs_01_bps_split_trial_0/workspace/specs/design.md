# design.md
# Design: bps_split_rs

## 1. Crate & Module Architecture

- **Crate Name:** `bps_split_rs`
- **Edition:** Rust 2024 (`edition = "2024"` in `Cargo.toml`)
- **Dependencies:** Standard library only (zero external runtime dependencies).
- **File Layout:**
  - `Cargo.toml` — Package manifest targeting `edition = "2024"`.
  - `src/lib.rs` — Single-module library crate containing public types (`FeeTier`, `SplitAllocation`, `SplitError`), internal helper `FeeTier::bps`, and `allocate_bps_split`.
  - `tests/bps_split_test.rs` — Integration test suite covering all acceptance scenarios, boundary conditions, overflow handling, and cent conservation invariants.

## 2. Public Types, Enums, and Function Signatures

All public items are exported at the crate root (`src/lib.rs`) matching the exact specification:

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
    NegativeGross,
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

### Optional Trait Implementations
`SplitError` may also implement `std::fmt::Display` and `std::error::Error` for ergonomic `?` propagation in consumer applications while preserving `#[derive(Debug, Clone, PartialEq, Eq)]`.

## 3. Internal Helpers & Lookup Table

### `FeeTier::bps`
```rust
impl FeeTier {
    const fn bps(self) -> i128 {
        match self {
            FeeTier::Retail => 35,
            FeeTier::Plus => 20,
            FeeTier::Prime => 10,
            FeeTier::Sovereign => 3,
            FeeTier::Internal => 0,
        }
    }
}
```
Using a `const fn` `match` lookup table guarantees exhaustive compile-time coverage of all `FeeTier` variants with zero branching overhead.

## 4. Algorithms & Control Flow

`allocate_bps_split(gross_cents, tier, weights)` executes in four deterministic stages using checked `i128` arithmetic:

1. **Input Validation (Fail-Fast Order):**
   - If `gross_cents < 0`, return `Err(SplitError::NegativeGross)`.
   - If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
   - For each `&w` in `weights`: if `w <= 0`, return `Err(SplitError::NonPositiveWeight)`.

2. **Total Weight Aggregation:**
   - Compute `total_weight` by folding over `weights` with `i128::checked_add`.
   - On `None`, return `Err(SplitError::Overflow)`.
   - Because `weights` is non-empty and all elements are `> 0`, `total_weight >= 1` is guaranteed.

3. **Exact Integer Fee & Net Calculation:**
   - `const BPS_DENOMINATOR: i128 = 10_000;`
   - `fee_cents = gross_cents.checked_mul(tier.bps()).ok_or(SplitError::Overflow)? / BPS_DENOMINATOR;`
   - `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::Overflow)?;`
   - Note: `BPS_DENOMINATOR` is a non-zero positive constant (`10_000`), and `gross_cents >= 0`, so division cannot divide by zero or overflow `i128::MIN / -1`.

4. **Pro-Rata Base Share & Prefix Remainder Distribution:**
   - Pre-allocate `shares_cents = Vec::with_capacity(weights.len())` and track `base_sum: i128 = 0`.
   - For each `&w` in `weights`:
     - `numer = net_cents.checked_mul(w).ok_or(SplitError::Overflow)?;`
     - `base = numer / total_weight;` (safe: `total_weight >= 1`)
     - `base_sum = base_sum.checked_add(base).ok_or(SplitError::Overflow)?;`
     - `shares_cents.push(base);`
   - Compute `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::Overflow)?;`
   - Distribute remainder cents `+1` to prefix indices `0 .. rem - 1`:
     - Iterate `(idx, share)` over `shares_cents.iter_mut().enumerate()`:
       - If `(idx as i128) < rem` (or `i128::try_from(idx)` is `< rem`), compute `*share = share.checked_add(1).ok_or(SplitError::Overflow)?;`.
     - Mathematically, since `base_i = floor(net_cents * w_i / total_weight)`, each term loses strictly less than `1` cent, so `0 <= rem < weights.len()`. Iterating with an index check avoids any unchecked slice indexing or `usize` cast panics.

5. **Return Value:**
   - Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

## 5. Error-Handling & Safety Guarantees

- **Panic-Free Guarantee (REQ-8):** `src/lib.rs` uses zero calls to `unwrap()`, `expect()`, `panic!`, or unchecked indexing (`slice[i]`). All arithmetic that can exceed `i128::MAX` uses `checked_mul`, `checked_add`, or `checked_sub` mapped to `Err(SplitError::Overflow)`.
- **No Floating-Point Arithmetic:** All computations operate exclusively on `i128`.
- **Error Precedence:** Validation checks run before arithmetic (`NegativeGross` -> `EmptyWeights` -> `NonPositiveWeight` -> `Overflow`).
- **Cent Conservation Invariant (REQ-7):**
  - `base_sum + rem == net_cents`, and adding `+1` to exactly `rem` elements yields `shares_cents.iter().sum::<i128>() == net_cents`.
  - `fee_cents + net_cents == gross_cents`, so `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` holds for all `Ok` results.

## 6. Verification Plan (`tests/bps_split_test.rs`)

Integration tests in `tests/bps_split_test.rs` will verify:
- Exact split without remainder (`10_000`, `FeeTier::Plus`, `&[1, 1]`).
- Pro-rata split with 1-cent remainder (`1_000`, `FeeTier::Internal`, `&[1, 1, 1]`) and multi-cent remainder (`100` and `101`, `FeeTier::Internal`, `&[1, 1, 1]`).
- Zero gross cents (`0`, `FeeTier::Retail`, `&[2, 3]`).
- All five `FeeTier` rates (`Retail`: 35, `Plus`: 20, `Prime`: 10, `Sovereign`: 3, `Internal`: 0).
- Unequal weights and cent conservation invariant across varied inputs.
- Error cases: `NegativeGross`, `EmptyWeights`, `NonPositiveWeight` (both `0` and negative weights), and `Overflow` (e.g., `i128::MAX` with non-zero bps or large weights).