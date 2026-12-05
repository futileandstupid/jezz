# Design Document: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Architecture & Crate Layout

`bps_split_rs` is a zero-dependency Rust library crate targeting the **Rust 2024 edition** (`edition = "2024"`). It has a single, cohesive library module focused exclusively on exact `i128` basis-point fee deduction and deterministic pro-rata cent allocation, paired with an integration test suite verifying the public API.

### File Layout

```
bps_split_rs/
├── Cargo.toml                # Package metadata: name = "bps_split_rs", edition = "2024"
├── src/
│   └── lib.rs                # Public types, error trait impls, and allocate_bps_split
└── tests/
    └── bps_split_test.rs     # Black-box integration tests against the public crate API
```

### Design Principles

- **Single Responsibility:** `src/lib.rs` encapsulates only fee-tier lookup, input validation, checked integer arithmetic, and allocation construction.
- **Zero Floating-Point Arithmetic:** All monetary and weight calculations use `i128` exclusively; `f32` and `f64` are forbidden.
- **Strict Panic-Freedom:** No `unwrap()`, `expect()`, `panic!()`, `todo!()`, `unimplemented!()`, unchecked arithmetic, or unchecked slice indexing anywhere in `src/lib.rs`.
- **No External Dependencies:** Uses only the Rust standard library (`core::fmt`, `core::error::Error`, `std::vec::Vec`).

---

## 2. Public API Definitions

All public items live at the crate root in `src/lib.rs` and match `spec.md` verbatim.

### Internal Constant

```rust
const BPS_DENOMINATOR: i128 = 10_000;
```

### `FeeTier`

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, //  3 bps
    Internal,  //  0 bps
}

impl FeeTier {
    /// Returns the exact basis-point integer rate for this fee tier.
    pub const fn bps(self) -> i128 {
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

- Uses a single exhaustive `match` lookup table (no `if/else` chains).
- `const fn` enables compile-time evaluation and guarantees zero runtime overhead.

### `SplitAllocation`

```rust
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}
```

### `SplitError`

```rust
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents(i128),
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}
```

#### Trait Implementations for `SplitError`

- `core::fmt::Display`: Formats each variant with clear, actionable diagnostics:
  - `NegativeGrossCents(v)` -> `"gross_cents must be non-negative, got {v}"`
  - `EmptyWeights` -> `"weights slice must not be empty"`
  - `NonPositiveWeight { index, weight }` -> `"weight at index {index} must be positive, got {weight}"`
  - `ArithmeticOverflow` -> `"i128 arithmetic overflow during fee or pro-rata split calculation"`
- `core::error::Error`: Implemented via `impl core::error::Error for SplitError {}` (which also satisfies `std::error::Error` in Rust 2024).

### `allocate_bps_split`

```rust
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

---

## 3. Algorithm & Control Flow

`allocate_bps_split` executes in five deterministic, linear-time stages:

### Stage 1: Input Validation & Weight Summation

Validation proceeds in strict deterministic order so callers observe predictable errors when multiple inputs are invalid:

1. **Gross amount check (`REQ-VAL-01`):**
   ```rust
   if gross_cents < 0 {
       return Err(SplitError::NegativeGrossCents(gross_cents));
   }
   ```
2. **Non-empty weights check (`REQ-VAL-02`):**
   ```rust
   if weights.is_empty() {
       return Err(SplitError::EmptyWeights);
   }
   ```
3. **Positive weights & checked sum (`REQ-VAL-03`, `REQ-VAL-04`, `REQ-SPLIT-01`):**
   Validate all weights first, then accumulate `weight_sum` (or validate each weight before adding it to `weight_sum`). To ensure a later non-positive weight is never masked by an earlier overflow—or equivalently, to keep validation and summation clean:
   - First pass (or combined pass): check every `(index, &weight)` in `weights.iter().enumerate()` for `weight <= 0`, returning `Err(SplitError::NonPositiveWeight { index, weight })` on the first offending element.
   - Summation pass: `weights.iter().try_fold(0_i128, |acc, &w| acc.checked_add(w)).ok_or(SplitError::ArithmeticOverflow)?`.
   - Separating the non-positive check from `try_fold` guarantees that invalid inputs like `&[i128::MAX, 1, 0]` consistently report `NonPositiveWeight { index: 2, weight: 0 }` rather than `ArithmeticOverflow`, while preserving `O(n)` runtime.
   - Postcondition: `weight_sum >= weights.len() as i128 >= 1` (strictly positive, so division by `weight_sum` can never divide by zero).

### Stage 2: Basis-Point Fee & Net Calculation (`REQ-FEE-01`, `REQ-FEE-02`, `REQ-FEE-03`)

```rust
let fee_numerator = gross_cents
    .checked_mul(tier.bps())
    .ok_or(SplitError::ArithmeticOverflow)?;
let fee_cents = fee_numerator
    .checked_div(BPS_DENOMINATOR)
    .ok_or(SplitError::ArithmeticOverflow)?;
let net_cents = gross_cents
    .checked_sub(fee_cents)
    .ok_or(SplitError::ArithmeticOverflow)?;
```

- Because `gross_cents >= 0` and `0 <= tier.bps() <= 35 < 10_000`, integer truncation toward zero equals floor division: `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.
- Note: When `tier == FeeTier::Internal` (`bps == 0`), `gross_cents.checked_mul(0)` yields `Some(0)` even for `gross_cents == i128::MAX`, so `fee_cents == 0` and `net_cents == gross_cents`.

### Stage 3: Pro-Rata Base Share Calculation (`REQ-SPLIT-02`)

```rust
let mut shares_cents = Vec::with_capacity(weights.len());
let mut base_sum: i128 = 0;

for &w in weights {
    let numerator = net_cents
        .checked_mul(w)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let base = numerator
        .checked_div(weight_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    base_sum = base_sum
        .checked_add(base)
        .ok_or(SplitError::ArithmeticOverflow)?;
    shares_cents.push(base);
}
```

- Since `net_cents >= 0`, `w > 0`, and `weight_sum > 0`, each `base_i = floor((net_cents * w_i) / weight_sum) >= 0`.
- `base_sum <= net_cents` holds mathematically because `sum(floor(net * w_i / W)) <= sum(net * w_i / W) = net`.

### Stage 4: Remainder Computation & Deterministic Prefix Distribution (`REQ-SPLIT-03`, `REQ-SPLIT-04`)

```rust
let rem = net_cents
    .checked_sub(base_sum)
    .ok_or(SplitError::ArithmeticOverflow)?;
let rem_usize = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;

for share in shares_cents.iter_mut().take(rem_usize) {
    *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
}
```

#### Mathematical Proof of Bounded Remainder

For each `i` in `0..n` (where `n = weights.len()`):
- Let `r_i = (net_cents * w_i) % weight_sum`, so `0 <= r_i <= weight_sum - 1`.
- Then `net_cents * w_i = base_i * weight_sum + r_i`.
- Summing over all `i`: `net_cents * weight_sum = base_sum * weight_sum + sum(r_i)`.
- Dividing by `weight_sum`: `rem = net_cents - base_sum = sum(r_i) / weight_sum`.
- Since `0 <= sum(r_i) <= n * (weight_sum - 1) < n * weight_sum`, it follows strictly that `0 <= rem < n`.

Because `0 <= rem < weights.len() <= usize::MAX`, `usize::try_from(rem)` always succeeds and `rem_usize < shares_cents.len()`. Using `shares_cents.iter_mut().take(rem_usize)` avoids all direct slice indexing (`shares_cents[i]`), making out-of-bounds panics structurally impossible.

### Stage 5: Return Result & Conservation Invariant (`REQ-SPLIT-05`)

```rust
Ok(SplitAllocation {
    fee_cents,
    net_cents,
    shares_cents,
})
```

#### Invariants Guaranteed on Every `Ok(SplitAllocation)`

1. `shares_cents.len() == weights.len()`
2. `fee_cents >= 0`, `net_cents >= 0`, and every `s` in `shares_cents` satisfies `s >= 0`.
3. `shares_cents.iter().sum::<i128>() == base_sum + rem == net_cents`.
4. `fee_cents + net_cents == gross_cents`, therefore `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.

---

## 4. Error Handling Matrix

| Condition | Returned Error | Notes |
| --- | --- | --- |
| `gross_cents < 0` | `Err(SplitError::NegativeGrossCents(gross_cents))` | Checked first before inspecting `weights` |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` | Checked second |
| First `i` with `weights[i] <= 0` | `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })` | Checked across entire slice before summation |
| `sum(weights) > i128::MAX` | `Err(SplitError::ArithmeticOverflow)` | Caught by `checked_add` |
| `gross_cents * tier.bps() > i128::MAX` | `Err(SplitError::ArithmeticOverflow)` | Caught by `checked_mul` |
| `net_cents * weights[i] > i128::MAX` | `Err(SplitError::ArithmeticOverflow)` | Caught by `checked_mul` |
| Any other checked op returns `None` | `Err(SplitError::ArithmeticOverflow)` | Defensive completeness; zero panics |

---

## 5. Complexity Analysis

- **Time Complexity:** `O(n)` where `n = weights.len()` (one validation pass, one summation pass, one base-share pass, and one prefix remainder pass of at most `n - 1` elements).
- **Space Complexity:** `O(n)` for the returned `shares_cents: Vec<i128>`, pre-allocated with `Vec::with_capacity(weights.len())` to avoid reallocations.

---

## 6. Verification & Integration Test Plan (`tests/bps_split_test.rs`)

All tests live in `tests/bps_split_test.rs` and exercise only the public API of `bps_split_rs`:

1. **Retail tier with prefix remainder distribution:** `gross_cents = 10_000`, `FeeTier::Retail`, `weights = &[1, 1, 1]` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = vec![3_322, 3_322, 3_321]`, conservation holds.
2. **All five `FeeTier` variants:** `gross_cents = 100_000`, `weights = &[1]` across `Retail` (350), `Plus` (200), `Prime` (100), `Sovereign` (30), and `Internal` (0), plus direct `FeeTier::bps()` verification.
3. **Uneven weights with exact division (zero remainder):** `gross_cents = 1_000`, `FeeTier::Internal`, `weights = &[1, 3, 6]` -> `shares_cents = vec![100, 300, 600]`.
4. **Sub-basis-point fee truncation:** `gross_cents = 100`, `FeeTier::Retail`, `weights = &[2, 5]` -> `fee_cents = 0`, `net_cents = 100`, `shares_cents = vec![29, 71]`.
5. **Zero gross cents:** `gross_cents = 0`, `FeeTier::Prime`, `weights = &[10, 20, 30]` -> `fee_cents = 0`, `net_cents = 0`, `shares_cents = vec![0, 0, 0]`.
6. **Negative gross cents error:** `gross_cents = -1` -> `Err(SplitError::NegativeGrossCents(-1))`, including precedence over empty weights (`gross_cents = -5`, `weights = &[]`).
7. **Empty weights error:** `weights = &[]` -> `Err(SplitError::EmptyWeights)`.
8. **Zero and negative weight errors:** `weights = &[5, 0, 3]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })`; `weights = &[5, -2, 3]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: -2 })`; non-positive weight takes precedence over weight-sum overflow (`&[i128::MAX, 1, 0]`).
9. **Overflow handling:**
   - Fee multiplication overflow: `gross_cents = i128::MAX`, `FeeTier::Retail`, `weights = &[1, 1]` -> `Err(SplitError::ArithmeticOverflow)`.
   - Weight summation overflow: `gross_cents = 100`, `FeeTier::Internal`, `weights = &[i128::MAX, 1]` -> `Err(SplitError::ArithmeticOverflow)`.
   - Share multiplication overflow: `gross_cents = i128::MAX`, `FeeTier::Internal`, `weights = &[2, 2]` -> `Err(SplitError::ArithmeticOverflow)`.
10. **Conservation invariant sweep:** Table-driven / loop test across diverse `gross_cents`, all `FeeTier` variants, and varied weight vectors asserting `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`, `shares_cents.iter().sum::<i128>() == net_cents`, and `shares_cents.len() == weights.len()`.
11. **`Display` & `Error` trait verification:** Assert non-empty descriptive `to_string()` output and `std::error::Error` compatibility for all four `SplitError` variants.
