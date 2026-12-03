# design.md
# Architecture & Design: `bps_split_rs`

## 1. Module Architecture & Crate Layout

`bps_split_rs` is a single-crate Rust 2024 edition library with zero external runtime dependencies. All public types and allocation logic reside in `src/lib.rs`, and all acceptance and edge-case tests reside in `tests/bps_split_test.rs`.

```
bps_split_rs/
├── Cargo.toml               # package name = "bps_split_rs", edition = "2024"
├── src/
│   └── lib.rs               # Public API + private checked-arithmetic helpers
└── tests/
    └── bps_split_test.rs    # Integration test suite covering REQ-1..REQ-7
```

### Design Principles
- **No Floating-Point Arithmetic:** All fee deductions and pro-rata splits use exact `i128` integer arithmetic.
- **Panic-Free Library Code:** `src/lib.rs` contains zero occurrences of `unwrap()`, `expect()`, `panic!`, or unchecked slice indexing.
- **Strict Conservation:** `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` holds as an invariant for every `Ok(SplitAllocation)` result.

---

## 2. Public API & Data Types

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

### Trait & Error Ergonomics
- `FeeTier` derives `Debug, Clone, Copy, PartialEq, Eq`.
- `SplitAllocation` derives `Debug, Clone, PartialEq, Eq`.
- `SplitError` derives `Debug, Clone, PartialEq, Eq` and may optionally implement `std::fmt::Display` and `std::error::Error` without affecting the required contract.

---

## 3. Internal Helper Decomposition

To keep `allocate_bps_split` concise and single-purpose with shallow nesting, `src/lib.rs` is structured around small private helpers:

1. `const fn tier_bps(tier: FeeTier) -> i128`
   - Exhaustive `match` mapping:
     - `FeeTier::Retail => 35`
     - `FeeTier::Plus => 20`
     - `FeeTier::Prime => 10`
     - `FeeTier::Sovereign => 3`
     - `FeeTier::Internal => 0`
2. `fn validate_and_sum_weights(gross_cents: i128, weights: &[i128]) -> Result<i128, SplitError>`
   - Validates `gross_cents >= 0`, `!weights.is_empty()`, and all `w > 0` before/during summation, returning `total_weight: i128` via `checked_add`.
3. `fn compute_fee_and_net(gross_cents: i128, bps: i128) -> Result<(i128, i128), SplitError>`
   - Computes `(fee_cents, net_cents)` using `checked_mul`, `checked_div`, and `checked_sub`.
4. `fn distribute_pro_rata(net_cents: i128, weights: &[i128], total_weight: i128) -> Result<Vec<i128>, SplitError>`
   - Computes base shares, tracks `base_sum`, computes remainder `rem`, and distributes `+1` cent to the leading `rem` shares.

---

## 4. Algorithms & Exact Arithmetic

### 4.1 Input Validation Order
1. If `gross_cents < 0`, return `Err(SplitError::NegativeGrossAmount)`.
2. If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. Scan `weights` to verify every `&w` satisfies `w > 0`. If any `w <= 0`, return `Err(SplitError::NonPositiveWeight)`.
   - Validating all weights prior to summation ensures `[i128::MAX, i128::MAX, -1]` deterministically returns `NonPositiveWeight` rather than `ArithmeticOverflow`.
4. Sum `weights` with `try_fold(0_i128, |acc, &w| acc.checked_add(w))`, mapping `None` to `Err(SplitError::ArithmeticOverflow)`.

### 4.2 Fee & Net Calculation (`REQ-1`, `REQ-5`)
Let `BPS_DENOMINATOR: i128 = 10_000` and `bps = tier_bps(tier)`:
1. `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`
2. `fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?`
3. `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`

Since `gross_cents >= 0` and `0 <= bps <= 35`, `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

### 4.3 Pro-Rata Share & Remainder Distribution (`REQ-6`)
1. Pre-allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and `let mut base_sum: i128 = 0;`.
2. For each `&w` in `weights`:
   - `numerator = net_cents.checked_mul(w).ok_or(SplitError::ArithmeticOverflow)?`
   - `base = numerator.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?`
   - `base_sum = base_sum.checked_add(base).ok_or(SplitError::ArithmeticOverflow)?`
   - `shares_cents.push(base)`
3. Compute remainder:
   - `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?`
   - Mathematically, because each `base = floor(net_cents * w / total_weight)` and `sum(w) == total_weight`, `0 <= rem < weights.len()`.
4. Convert `rem` to `usize` safely:
   - `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`
5. Distribute `+1` cent to the leading `rem_count` entries using iterator combinators (avoiding unchecked indexing):
   - `for share in shares_cents.iter_mut().take(rem_count) { *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?; }`
6. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### 4.4 Conservation Invariant Proof Sketch
- `net_cents == gross_cents - fee_cents`, so `fee_cents + net_cents == gross_cents`.
- Each `base_i` sums to `base_sum`, and `rem == net_cents - base_sum` with `0 <= rem < weights.len()`.
- Adding `1` to `rem` distinct elements yields `shares_cents.iter().sum::<i128>() == base_sum + rem == net_cents`.
- Therefore `fee_cents + shares_cents.iter().sum::<i128>() == fee_cents + net_cents == gross_cents`.

---

## 5. Error Handling Behavior

| Condition | Returned Error |
|---|---|
| `gross_cents < 0` | `Err(SplitError::NegativeGrossAmount)` |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` |
| Any `w <= 0` in `weights` | `Err(SplitError::NonPositiveWeight)` |
| Any `checked_mul`, `checked_div`, `checked_sub`, `checked_add`, or `usize::try_from` fails | `Err(SplitError::ArithmeticOverflow)` |

No operation in `src/lib.rs` can panic under any input.

---

## 6. Verification Plan (`tests/bps_split_test.rs`)

Integration tests will verify:
1. **Standard split with remainder:** `(10_000, Retail, &[1, 1, 1])` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = [3_322, 3_322, 3_321]`.
2. **Zero-fee `Internal` tier:** `(1_005, Internal, &[2, 3])` -> `fee_cents = 0`, `net_cents = 1_005`, `shares_cents = [402, 603]`.
3. **All five fee tiers:** `(100_000, tier, &[1])` -> `350`, `200`, `100`, `30`, `0`.
4. **Zero gross amount:** `(0, Plus, &[10, 20])` -> `fee_cents = 0`, `net_cents = 0`, `shares_cents = [0, 0]`.
5. **Validation errors:**
   - `gross_cents = -1` -> `Err(SplitError::NegativeGrossAmount)`
   - `weights = &[]` -> `Err(SplitError::EmptyWeights)`
   - `weights = &[5, 0]` and `&[5, -2]` -> `Err(SplitError::NonPositiveWeight)`
6. **Overflow containment:**
   - `(i128::MAX, Retail, &[1])` -> `Err(SplitError::ArithmeticOverflow)`
   - Weight sum overflow (`&[i128::MAX, 1]`) -> `Err(SplitError::ArithmeticOverflow)`
   - Pro-rata multiplication overflow (`(i128::MAX / 2, Internal, &[3, 1])`) -> `Err(SplitError::ArithmeticOverflow)`
7. **Conservation property:** Assert `alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>() == gross_cents` across varied odd/prime gross amounts and weight vectors.