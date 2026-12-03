# Design Document: `bps_split_rs`

## 1. Architecture & Crate Layout

`bps_split_rs` is a standalone Rust library crate targeting the **Rust 2024 edition** (`edition = "2024"` in `Cargo.toml`). It has zero external runtime dependencies, relying solely on the Rust standard library (`std`) for `i128` checked integer arithmetic and `Vec<i128>`.

### File Structure

- `Cargo.toml`: Package manifest defining `name = "bps_split_rs"`, `edition = "2024"`, and no external dependencies.
- `src/lib.rs`: Core library module containing all public types (`FeeTier`, `SplitAllocation`, `SplitError`), internal helper functions, and the public entry point `allocate_bps_split`.
- `tests/bps_split_test.rs`: Integration test suite verifying all EARS requirements (`REQ-01` through `REQ-08`), acceptance scenarios, overflow boundaries, and cent conservation invariants.

### Design Principles

1. **Panic-Free Library Code (`REQ-08`)**: `src/lib.rs` MUST NOT contain `unwrap()`, `expect()`, `panic!()`, or unchecked slice indexing that could panic. All fallible conversions and arithmetic operations propagate `Result<_, SplitError>`.
2. **Exact Integer Arithmetic**: All monetary values and weights are represented as `i128`. Floating-point types (`f32`, `f64`) are strictly prohibited.
3. **Strict Cent Conservation (`REQ-07`)**: Every valid execution guarantees `fee_cents + net_cents == gross_cents` and `shares_cents.iter().sum::<i128>() == net_cents`.

---

## 2. Public API & Data Types

All public items are exported directly from the crate root (`src/lib.rs`) with exact names, derives, fields, and signatures:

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
    ArithmeticOverflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

### Internal Mapping Helper

A private method or `const fn` on `FeeTier` maps each variant to its exact basis-point rate (`REQ-01`):

```rust
impl FeeTier {
    const fn bps(self) -> i128 {
        match self {
            Self::Retail => 35,
            Self::Plus => 20,
            Self::Prime => 10,
            Self::Sovereign => 3,
            Self::Internal => 0,
        }
    }
}
```

---

## 3. Algorithms & Data Flow

`allocate_bps_split(gross_cents, tier, weights)` executes in five deterministic stages:

### Stage 1: Input Validation (`REQ-02`, `REQ-03`, `REQ-04`)
1. **Negative gross check**: If `gross_cents < 0`, return `Err(SplitError::NegativeGross)`.
2. **Empty weights check**: If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. **Non-positive weight & total weight accumulation**: Iterate over `weights`. For each `&w`:
   - If `w <= 0`, immediately return `Err(SplitError::NonPositiveWeight)`.
   - Accumulate `total_weight = total_weight.checked_add(w).ok_or(SplitError::ArithmeticOverflow)?`.

*Invariant after Stage 1*: `gross_cents >= 0`, `weights.len() >= 1`, every `w >= 1`, and `total_weight >= 1`.

### Stage 2: Fee & Net Computation (`REQ-05`)
Using `const BPS_DENOMINATOR: i128 = 10_000;` and `let bps = tier.bps();`:
1. `let fee_scaled = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?;`
2. `let fee_cents = fee_scaled.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?;`
3. `let net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?;`

*Invariant after Stage 2*: `0 <= fee_cents <= gross_cents`, `0 <= net_cents <= gross_cents`, and `fee_cents + net_cents == gross_cents`.

### Stage 3: Pro-Rata Base Share Allocation (`REQ-06`)
1. Pre-allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and initialize `let mut sum_base: i128 = 0;`.
2. For each `&w` in `weights`:
   - `let numer = net_cents.checked_mul(w).ok_or(SplitError::ArithmeticOverflow)?;`
   - `let base = numer.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?;`
   - `sum_base = sum_base.checked_add(base).ok_or(SplitError::ArithmeticOverflow)?;`
   - `shares_cents.push(base);`

### Stage 4: Deterministic Remainder Distribution (`REQ-06`, `REQ-07`)
1. Compute the remaining cents:
   `let rem = net_cents.checked_sub(sum_base).ok_or(SplitError::ArithmeticOverflow)?;`
2. Safely convert `rem` to `usize` without panicking:
   `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`
3. Distribute `+1` cent to the prefix `0 .. rem_count` using iterator `.take(rem_count)` (avoiding unchecked indexing):
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```

*Mathematical Guarantee*: Since each `base_i = floor(net_cents * w_i / total_weight)` and `sum(w_i) == total_weight`, `0 <= rem < weights.len()`, so `rem_count <= shares_cents.len()`. Adding `+1` to the first `rem_count` elements increases `sum(shares_cents)` from `sum_base` to `sum_base + rem == net_cents`.

### Stage 5: Return Value
Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

---

## 4. Error Handling & Edge Cases

| Condition | Returned Error | Notes |
| --- | --- | --- |
| `gross_cents < 0` | `SplitError::NegativeGross` | Checked before weights validation. |
| `weights.is_empty()` | `SplitError::EmptyWeights` | Checked after `gross_cents >= 0`. |
| Any `w <= 0` in `weights` | `SplitError::NonPositiveWeight` | Covers `0` and negative weights. |
| `i128` overflow in `checked_*` or `usize::try_from` | `SplitError::ArithmeticOverflow` | Triggered e.g. when `gross_cents * bps > i128::MAX`, `sum(weights) > i128::MAX`, or `net_cents * w > i128::MAX`. |

### Edge Cases
- **`gross_cents == 0`**: `fee_cents = 0`, `net_cents = 0`, `rem = 0`, `shares_cents` is all `0`s of length `weights.len()`.
- **`FeeTier::Internal` (0 bps)**: `fee_cents = 0`, `net_cents = gross_cents`.
- **Single weight (`weights = &[k]`)**: `total_weight = k`, `base_0 = (net_cents * k) / k = net_cents`, `rem = 0`, `shares_cents = vec![net_cents]`.
- **Large `i128` values**: Checked multiplication (`gross_cents * bps`, `net_cents * w`) and checked addition (`sum(weights)`) return `Err(SplitError::ArithmeticOverflow)` instead of wrapping or panicking.

---

## 5. Verification Plan (`tests/bps_split_test.rs`)

Integration tests in `tests/bps_split_test.rs` will verify:
1. **All Acceptance Scenarios**:
   - `10_000`, `FeeTier::Retail`, `&[1, 1, 1]` -> `fee_cents: 35`, `net_cents: 9_965`, `shares_cents: vec![3_322, 3_322, 3_321]`.
   - `1_000`, `FeeTier::Internal`, `&[1, 3]` -> `fee_cents: 0`, `net_cents: 1_000`, `shares_cents: vec![250, 750]`.
   - `0`, `FeeTier::Prime`, `&[2, 5]` -> `fee_cents: 0`, `net_cents: 0`, `shares_cents: vec![0, 0]`.
   - `-1`, `FeeTier::Plus`, `&[1]` -> `Err(SplitError::NegativeGross)`.
   - `500`, `FeeTier::Sovereign`, `&[]` -> `Err(SplitError::EmptyWeights)`.
   - `500`, `FeeTier::Sovereign`, `&[10, 0]` and `&[10, -5]` -> `Err(SplitError::NonPositiveWeight)`.
2. **All `FeeTier` Variants**: Explicit assertions for `Retail` (35), `Plus` (20), `Prime` (10), `Sovereign` (3), and `Internal` (0).
3. **Overflow Handling**: Inputs near `i128::MAX` for `gross_cents` (triggering `gross_cents * bps` overflow) and `weights` (triggering `total_weight` or `net_cents * w` overflow) returning `Err(SplitError::ArithmeticOverflow)`.
4. **Conservation Invariant Property Checks**: Across varied gross amounts, tiers, and weight slices, assert `fee_cents + net_cents == gross_cents`, `shares_cents.len() == weights.len()`, and `shares_cents.iter().sum::<i128>() == net_cents`.