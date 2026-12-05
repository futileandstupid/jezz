# design.md
# Architecture & Design: `bps_split_rs`

## 1. Overview & Crate Structure

`bps_split_rs` is a zero-dependency Rust 2024 edition library crate designed for exact basis-point (bps) fee deduction and pro-rata cent allocation. All calculations use checked `i128` integer arithmetic, guaranteeing strict cent conservation and panic-free execution.

### File Layout

- `Cargo.toml` — Package manifest (`name = "bps_split_rs"`, `edition = "2024"`, no external runtime dependencies).
- `src/lib.rs` — Public types (`FeeTier`, `SplitAllocation`, `SplitError`), private helper functions (`tier_bps`), and the public entry point `allocate_bps_split`.
- `tests/bps_split_test.rs` — Integration test suite verifying all acceptance scenarios, error variants, overflow boundaries, and strict cent conservation invariants.

---

## 2. Public API & Data Types (`src/lib.rs`)

The crate exposes the exact types and function signature defined in `spec.md`:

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
    NegativeGrossAmount,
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

### Optional Trait Implementations
- `SplitError` may additionally implement `core::fmt::Display` and `std::error::Error` for ergonomic integration with `?` in caller applications, without altering its derived traits (`Debug, Clone, PartialEq, Eq`).

### Basis-Point Lookup (`tier_bps`)

A private `const fn tier_bps(tier: FeeTier) -> i128` maps each `FeeTier` variant via an exhaustive `match` expression:

| `FeeTier` Variant | Basis Points (`i128`) |
|---|---|
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

Using `const BPS_DENOMINATOR: i128 = 10_000;` avoids magic numbers.

---

## 3. Algorithms & Execution Flow

`allocate_bps_split(gross_cents, tier, weights)` executes in four sequential stages, failing fast on invalid input or arithmetic overflow:

### Stage 1: Input Validation
1. **Gross amount check:** If `gross_cents < 0`, return `Err(SplitError::NegativeGrossAmount)`.
2. **Empty weights check:** If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. **Weight positivity & total weight accumulation:**
   Initialize `total_weight: i128 = 0`. Iterate `&w` in `weights`:
   - If `w <= 0`, return `Err(SplitError::NonPositiveWeight)`.
   - Update `total_weight = total_weight.checked_add(w).ok_or(SplitError::ArithmeticOverflow)?`.

### Stage 2: Exact Fee & Net Calculation
1. Look up `bps = tier_bps(tier)`.
2. Compute `fee_cents` using checked integer arithmetic:
   ```rust
   let fee_cents = gross_cents
       .checked_mul(bps)
       .and_then(|v| v.checked_div(BPS_DENOMINATOR))
       .ok_or(SplitError::ArithmeticOverflow)?;
   ```
   Because `gross_cents >= 0` and `bps >= 0`, integer division truncates toward zero, matching `(gross_cents * bps) / 10_000`.
3. Compute `net_cents`:
   ```rust
   let net_cents = gross_cents
       .checked_sub(fee_cents)
       .ok_or(SplitError::ArithmeticOverflow)?;
   ```

### Stage 3: Pro-Rata Base Share Calculation
1. Pre-allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and `let mut base_sum: i128 = 0;`.
2. For each `&w` in `weights`:
   - Compute `base_share = net_cents.checked_mul(w).and_then(|v| v.checked_div(total_weight)).ok_or(SplitError::ArithmeticOverflow)?`.
   - Update `base_sum = base_sum.checked_add(base_share).ok_or(SplitError::ArithmeticOverflow)?`.
   - Push `base_share` to `shares_cents`.

### Stage 4: Deterministic Prefix Remainder Distribution
1. Compute `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. If `rem > 0`:
   - Convert `rem` to `usize` safely: `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`.
   - Distribute `+1` cent across the prefix `0..rem_count` without direct indexing:
     ```rust
     for share in shares_cents.iter_mut().take(rem_count) {
         *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
     }
     ```
   - Mathematical invariant: Since `net_cents >= 0`, `w > 0`, and `total_weight = sum(weights)`, each truncated base share satisfies `base_i > (net_cents * w_i) / total_weight - 1`, so `0 <= rem < weights.len()`. Using `.iter_mut().take(rem_count)` ensures zero possibility of out-of-bounds panics.
3. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

---

## 4. Error Handling & Safety Guarantees

- **Zero Panics:** `src/lib.rs` contains no `unwrap()`, `expect()`, `panic!`, `unreachable!`, or unchecked slice indexing (`shares_cents[i]`).
- **Zero Floating-Point:** No `f32` or `f64` types or casts are used anywhere.
- **Overflow Containment:** Every `i128` multiplication, division, addition, and subtraction uses `checked_*` methods, mapping `None` to `Err(SplitError::ArithmeticOverflow)`.
- **Precedence of Validation Errors:**
  1. `NegativeGrossAmount` is checked first.
  2. `EmptyWeights` is checked second.
  3. `NonPositiveWeight` is checked across all elements before any `gross_cents * bps` or `net_cents * w` multiplication.
  4. `ArithmeticOverflow` is returned if `total_weight` summation, fee calculation, or share calculation exceeds `i128::MAX`.

---

## 5. Verification Plan (`tests/bps_split_test.rs`)

Integration tests in `tests/bps_split_test.rs` will verify:
1. **Acceptance Scenarios:**
   - Retail tier (`35` bps) on `10_000` with `&[1, 1, 1]` -> `fee_cents: 35`, `net_cents: 9_965`, `shares_cents: [3_322, 3_322, 3_321]`.
   - Internal tier (`0` bps) on `1_000` with `&[3, 7]` -> `fee_cents: 0`, `net_cents: 1_000`, `shares_cents: [300, 700]`.
   - Zero gross (`0`) with Prime tier (`10` bps) and `&[2, 5]` -> `fee_cents: 0`, `net_cents: 0`, `shares_cents: [0, 0]`.
   - Truncated fees for Plus (`20` bps -> `2` cents) and Sovereign (`3` bps -> `0` cents) on `1_234` with `&[1]`.
2. **Validation Errors:**
   - Negative gross (`-1`) -> `Err(SplitError::NegativeGrossAmount)`.
   - Empty weights (`&[]`) -> `Err(SplitError::EmptyWeights)`.
   - Zero or negative weight (`&[5, 0]`, `&[5, -3]`) -> `Err(SplitError::NonPositiveWeight)`.
3. **Overflow & Conservation Invariants:**
   - `gross_cents = i128::MAX` with `FeeTier::Retail` -> `Err(SplitError::ArithmeticOverflow)`.
   - Weight sum exceeding `i128::MAX` (`&[i128::MAX, 1]`) -> `Err(SplitError::ArithmeticOverflow)`.
   - `net_cents * w` exceeding `i128::MAX` -> `Err(SplitError::ArithmeticOverflow)`.
   - Conservation check across varied tiers, weights, and amounts: `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents` and `allocation.shares_cents.len() == weights.len()`.
