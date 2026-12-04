# Design Document: bps_split_rs

## 1. Overview & Module Architecture

`bps_split_rs` is a standalone Rust 2024 edition library crate with zero external dependencies. It provides deterministic, exact `i128` basis-point (bps) fee deduction and pro-rata cent allocation across positive integer weights.

### Crate Layout

- `Cargo.toml`: Defines package `bps_split_rs` with `edition = "2024"` and no external runtime dependencies.
- `src/lib.rs`: Contains all public types (`FeeTier`, `SplitAllocation`, `SplitError`), the public entry point (`allocate_bps_split`), and private pure helper functions. Contains zero floating-point operations, zero `unsafe` blocks, and zero panicking constructs (`unwrap()`, `expect()`, `panic!`, or unchecked slice indexing).
- `tests/bps_split_test.rs`: Integration test suite (`#[test]`) exercising all acceptance scenarios, fee tier mappings, error conditions, overflow boundaries, and the cent-conservation invariant.

## 2. Public API & Type Definitions

All public symbols in `src/lib.rs` match `spec.md` verbatim:

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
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

### Internal Constants & Helpers

- `const BPS_DENOMINATOR: i128 = 10_000;`
- `fn tier_bps(tier: FeeTier) -> i128`: Maps each `FeeTier` variant to its exact integer basis points via an exhaustive `match`:
  - `FeeTier::Retail => 35`
  - `FeeTier::Plus => 20`
  - `FeeTier::Prime => 10`
  - `FeeTier::Sovereign => 3`
  - `FeeTier::Internal => 0`

## 3. Input Validation & Error-Handling Strategy

`allocate_bps_split` validates inputs in a deterministic order before performing any fee or pro-rata arithmetic:

1. **Gross Amount Check (REQ-2):**
   - If `gross_cents < 0`, return `Err(SplitError::NegativeGross)`.
2. **Empty Weights Check (REQ-3):**
   - If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. **Weight Positivity Check (REQ-4):**
   - Scan `weights` first; if any `&w <= 0`, return `Err(SplitError::NonPositiveWeight)`.
   - Validating all weights for positivity before summing ensures that an invalid negative/zero weight later in the slice is never masked by an earlier overflow.
4. **Total Weight Summation (REQ-6, REQ-8):**
   - Fold `weights` using `checked_add`: `weights.iter().try_fold(0_i128, |acc, &w| acc.checked_add(w).ok_or(SplitError::Overflow))?`.

## 4. Exact Arithmetic & Allocation Algorithm

### Step 1: Fee & Net Computation (REQ-1, REQ-5)

```rust
let bps = tier_bps(tier);
let fee_cents = gross_cents
    .checked_mul(bps)
    .ok_or(SplitError::Overflow)?
    / BPS_DENOMINATOR;
let net_cents = gross_cents
    .checked_sub(fee_cents)
    .ok_or(SplitError::Overflow)?;
```

- Since `gross_cents >= 0` and `0 <= bps <= 35`, `gross_cents * bps` is non-negative and integer division by `BPS_DENOMINATOR` (`10_000`) truncates toward zero.
- `BPS_DENOMINATOR` is a non-zero positive constant, so division cannot divide by zero or overflow.
- `0 <= fee_cents <= gross_cents`, so `net_cents >= 0`.

### Step 2: Pro-Rata Base Calculation (REQ-6)

```rust
let mut shares_cents = Vec::with_capacity(weights.len());
let mut allocated_sum: i128 = 0;

for &w in weights {
    let numerator = net_cents
        .checked_mul(w)
        .ok_or(SplitError::Overflow)?;
    let base = numerator / total_weight;
    shares_cents.push(base);
    allocated_sum = allocated_sum
        .checked_add(base)
        .ok_or(SplitError::Overflow)?;
}
```

- Because `total_weight > 0` and `net_cents >= 0`, `numerator / total_weight` cannot divide by zero or overflow.

### Step 3: Prefix Remainder Distribution (REQ-6, REQ-7, REQ-8)

```rust
let rem = net_cents
    .checked_sub(allocated_sum)
    .ok_or(SplitError::Overflow)?;
let rem_count = usize::try_from(rem).map_err(|_| SplitError::Overflow)?;

for share in shares_cents.iter_mut().take(rem_count) {
    *share = share.checked_add(1).ok_or(SplitError::Overflow)?;
}
```

- Mathematically, since `base_i = floor(net_cents * w_i / total_weight)` and `sum(w_i) = total_weight`, the remainder satisfies `0 <= rem < weights.len()`.
- Using `usize::try_from(rem)` and `.iter_mut().take(rem_count)` avoids both `unwrap()` and unchecked slice indexing.

### Step 4: Return Value

Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

## 5. Invariants & Correctness Guarantees

- **Conservation of Cents (REQ-7):** `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` holds for all `Ok` results because `sum(shares_cents) == allocated_sum + rem == net_cents` and `fee_cents + net_cents == gross_cents`.
- **Length Invariant (REQ-7):** `shares_cents.len() == weights.len()`.
- **Panic-Free Guarantee (REQ-8):** All arithmetic uses `checked_mul`, `checked_add`, `checked_sub`, or division by a proven-positive denominator (`10_000` or `total_weight > 0`), and all conversions/iterations avoid `unwrap()`, `expect()`, `panic!`, and direct indexing.

## 6. Verification Plan (`tests/bps_split_test.rs`)

Integration tests will verify:
1. **Acceptance Scenarios:**
   - Retail tier (`35` bps) on `10_000` cents with `&[1, 1, 1]` -> `fee_cents: 35`, `net_cents: 9_965`, `shares_cents: vec![3_322, 3_322, 3_321]`.
   - Internal tier (`0` bps) on `1_000` cents with `&[1, 2, 3]` -> `fee_cents: 0`, `net_cents: 1_000`, `shares_cents: vec![167, 333, 500]`.
   - Zero gross (`0` cents) with Prime tier (`10` bps) and `&[5, 10]` -> `fee_cents: 0`, `net_cents: 0`, `shares_cents: vec![0, 0]`.
   - All five `FeeTier` variants on `999` cents with `&[1]` yielding exact truncated fees (`3`, `1`, `0`, `0`, `0`) and conserving `999` cents.
2. **Validation Errors:**
   - Negative `gross_cents` (`-1`, `i128::MIN`) -> `Err(SplitError::NegativeGross)`.
   - Empty `weights` (`&[]`) -> `Err(SplitError::EmptyWeights)`.
   - Zero or negative weight (`&[2, 0]`, `&[2, -3]`, `&[i128::MAX, 1, -1]`) -> `Err(SplitError::NonPositiveWeight)`.
3. **Overflow Handling:**
   - `gross_cents = i128::MAX` with `FeeTier::Retail` -> `Err(SplitError::Overflow)` in fee multiplication.
   - `weights = &[i128::MAX, 1]` -> `Err(SplitError::Overflow)` in `total_weight` summation.
   - Large `net_cents` and `w` where `net_cents * w > i128::MAX` -> `Err(SplitError::Overflow)` in pro-rata numerator multiplication.
