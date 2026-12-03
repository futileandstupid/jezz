# Design Document: `bps_split_rs`

## 1. Architecture & Crate Layout

`bps_split_rs` is a pure-Rust library crate targeting **Rust 2024 edition** (`edition = "2024"` in `Cargo.toml`) with zero external runtime dependencies.

### File Structure

- `Cargo.toml`: Crate manifest (`name = "bps_split_rs"`, `edition = "2024"`).
- `src/lib.rs`: Core library module exposing the public types and `allocate_bps_split` function, plus private helper functions for basis-point lookup and checked arithmetic.
- `tests/bps_split_test.rs`: Integration test suite exercising the public API against all EARS requirements, acceptance scenarios, conservation invariants, and error conditions.

### Design Principles

- **Specification Primacy:** All public type names, enum variants, struct fields, and function signatures match `spec.md` verbatim.
- **Exact Integer Arithmetic:** All monetary and weight computations use `i128` with checked arithmetic (`checked_mul`, `checked_add`, `checked_sub`) and integer division (`/`). No floating-point types (`f32`, `f64`) are used.
- **Panic-Free Library Code:** `src/lib.rs` contains no `unwrap()`, `expect()`, `panic!`, or unchecked slice indexing.

---

## 2. Public API Definitions (`src/lib.rs`)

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
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

### Internal Constants & Helpers

- `const BPS_DENOMINATOR: i128 = 10_000;` — Represents `100%` in basis points (`1 bps = 0.01% = 1 / 10_000`).
- `const fn tier_bps(tier: FeeTier) -> i128`: Exhaustive `match` mapping each `FeeTier` variant to its integer basis-point rate:
  - `FeeTier::Retail => 35`
  - `FeeTier::Plus => 20`
  - `FeeTier::Prime => 10`
  - `FeeTier::Sovereign => 3`
  - `FeeTier::Internal => 0`

---

## 3. Algorithms & Control Flow

`allocate_bps_split(gross_cents, tier, weights)` executes in five deterministic stages:

### Stage 1: Input Validation (REQ-2, REQ-3, REQ-4)

1. **Gross amount check:** If `gross_cents < 0`, return `Err(SplitError::NegativeGrossCents)` immediately.
2. **Empty weights check:** If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)` immediately.
3. **Weight positivity & total weight accumulation:** Iterate `(index, &weight)` over `weights.iter().enumerate()`:
   - If `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })`.
   - Accumulate `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.

### Stage 2: Exact Fee & Net Calculation (REQ-1, REQ-5)

1. Resolve `bps = tier_bps(tier)`.
2. Compute `fee_scaled = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`.
3. Compute `fee_cents = fee_scaled / BPS_DENOMINATOR` (exact truncating `i128` division; `BPS_DENOMINATOR` is non-zero and positive, and `gross_cents >= 0`, `bps >= 0`).
4. Compute `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`.

### Stage 3: Pro-Rata Base Share Calculation (REQ-6)

1. Pre-allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and `let mut allocated_sum: i128 = 0;`.
2. For each `&weight` in `weights`:
   - Compute `numerator = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?`.
   - Compute `base = numerator / total_weight` (exact truncating `i128` division; `total_weight > 0`).
   - Update `allocated_sum = allocated_sum.checked_add(base).ok_or(SplitError::ArithmeticOverflow)?`.
   - Push `base` into `shares_cents`.

### Stage 4: Prefix Remainder Distribution (REQ-6, REQ-7)

1. Compute `rem = net_cents.checked_sub(allocated_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. Because `base_i = floor(net_cents * w_i / total_weight)` for non-negative `net_cents` and positive `w_i`, the truncation remainder satisfies `0 <= rem < weights.len() as i128`.
3. Convert `rem` safely via `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`.
4. Guard against out-of-bounds invariant violation without panicking: if `rem_count > shares_cents.len()`, return `Err(SplitError::ArithmeticOverflow)`.
5. Distribute `+1` cent to the prefix `0..rem_count` using iterator access (avoiding raw indexing):
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```

### Stage 5: Return Result (REQ-7)

Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`, which satisfies:
- `shares_cents.len() == weights.len()`
- `shares_cents.iter().sum::<i128>() == net_cents`
- `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`

---

## 4. Error-Handling Behavior

| Condition | Error Variant Returned | Notes |
| :--- | :--- | :--- |
| `gross_cents < 0` | `SplitError::NegativeGrossCents` | Checked first before inspecting `weights` |
| `weights.is_empty()` | `SplitError::EmptyWeights` | Checked before weight iteration |
| `weights[i] <= 0` | `SplitError::NonPositiveWeight { index: i, weight: weights[i] }` | Fails fast on first non-positive weight |
| Any `checked_add`, `checked_sub`, `checked_mul`, or `usize::try_from` failure | `SplitError::ArithmeticOverflow` | Prevents wrap-around and panics on extreme `i128` inputs |

---

## 5. Verification Strategy (`tests/bps_split_test.rs`)

Integration tests in `tests/bps_split_test.rs` will verify:
1. **All `FeeTier` rates:** `Retail` (35 bps), `Plus` (20 bps), `Prime` (10 bps), `Sovereign` (3 bps), `Internal` (0 bps) against expected `fee_cents`, `net_cents`, and cent conservation.
2. **Prefix remainder distribution:** Equal weights (`&[1, 1, 1]`) and uneven weights where `rem > 0` verify `+1` cent is added to indices `0..rem`.
3. **Boundary & zero cases:** `gross_cents == 0`, single recipient (`weights = &[1]`), and exact multiples with `rem == 0`.
4. **Error cases:** Negative `gross_cents`, empty `weights`, zero weight, negative weight (verifying `index` and `weight` fields), and `i128::MAX` overflow returning `Err(SplitError::ArithmeticOverflow)` without panicking.
5. **Conservation invariant:** Across all valid test cases, assert `alloc.shares_cents.len() == weights.len()`, `alloc.shares_cents.iter().sum::<i128>() == alloc.net_cents`, and `alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>() == gross_cents`.