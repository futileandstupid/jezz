# design.md
# Architecture & Design: `bps_split_rs`

## 1. Module Architecture & Crate Layout

`bps_split_rs` is a pure-Rust library crate targeting the **Rust 2024 edition** with zero external runtime dependencies.

```text
bps_split_rs/
├── Cargo.toml
├── src/
│   └── lib.rs          # Public API types, error enum, and exact split implementation
└── tests/
    └── bps_split_test.rs # Integration tests covering all EARS requirements & edge cases
```

### Design Principles
- **Single-Responsibility Cohesion**: `src/lib.rs` separates input validation, tier-to-bps mapping, checked fee deduction, and checked pro-rata remainder distribution into small, focused helper functions.
- **Panic-Free Guarantee**: All arithmetic uses `i128` checked operations (`checked_mul`, `checked_div`, `checked_add`, `checked_sub`) and `usize::try_from`. Neither `unwrap()`, `expect()`, `panic!`, nor out-of-bounds slice indexing is used anywhere in `src/lib.rs`.
- **Exact Integer Arithmetic**: No floating-point (`f32`/`f64`) types or operations are used; all monetary values are represented in integer cents (`i128`).

---

## 2. Exact Public API Definitions (`src/lib.rs`)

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

### Internal Helper Methods

```rust
impl FeeTier {
    /// Returns the basis-points fee rate for this tier.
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

- `const BPS_DENOMINATOR: i128 = 10_000;` — divisor for basis-points calculations.

---

## 3. Algorithms & Control Flow

### 3.1 Input Validation (REQ-02, REQ-03, REQ-04)
Validation runs in deterministic order before any arithmetic:
1. If `gross_cents < 0`, return `Err(SplitError::NegativeGrossAmount)`.
2. If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. Iterate over `weights` and compute `total_weight`: for each `&w` in `weights`:
   - If `w <= 0`, return `Err(SplitError::NonPositiveWeight)`.
   - Accumulate `total_weight = total_weight.checked_add(w).ok_or(SplitError::ArithmeticOverflow)?`.

> Note: Checking `w <= 0` for every element before/during summation guarantees `total_weight >= weights.len() as i128 >= 1`, so division by zero is impossible.

### 3.2 Fee & Net Calculation (REQ-01, REQ-05, REQ-09)
With `bps = tier.bps()`:
1. Compute `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`.
2. Compute `fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?`.
   - Since `gross_cents >= 0` and `bps >= 0`, truncating integer division equals floor division.
3. Compute `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`.
   - Because `0 <= bps <= 35 < 10_000`, `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

### 3.3 Pro-Rata Base Shares (REQ-06, REQ-09)
Allocate `shares_cents = Vec::with_capacity(weights.len())` and track `allocated_sum: i128 = 0`:
For each `&w` in `weights`:
1. `weighted_net = net_cents.checked_mul(w).ok_or(SplitError::ArithmeticOverflow)?`.
2. `base_share = weighted_net.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?`.
3. `allocated_sum = allocated_sum.checked_add(base_share).ok_or(SplitError::ArithmeticOverflow)?`.
4. Push `base_share` to `shares_cents`.

### 3.4 Deterministic Remainder Distribution (REQ-07, REQ-08)
1. Compute `rem = net_cents.checked_sub(allocated_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. Mathematical bound: since each `base_i = floor(net_cents * w_i / total_weight)` satisfies `base_i > (net_cents * w_i / total_weight) - 1`, summing over all `n = weights.len()` recipients yields `net_cents - n < allocated_sum <= net_cents`, so `0 <= rem < n`.
3. Convert `rem` to `usize` safely: `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`.
4. Distribute `+1` cent to the first `rem_count` entries without direct indexing:
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```
5. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### 3.5 Strict Cent Conservation Proof (REQ-08)
- After remainder distribution, `shares_cents.iter().sum::<i128>() == allocated_sum + rem == net_cents`.
- Since `net_cents == gross_cents - fee_cents`, we have `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` for all valid inputs.
- `shares_cents.len() == weights.len()` by construction.

---

## 4. Error-Handling Matrix

| Condition | Returned `Err` Variant | Notes |
|---|---|---|
| `gross_cents < 0` | `SplitError::NegativeGrossAmount` | Checked first |
| `weights.is_empty()` | `SplitError::EmptyWeights` | Checked second |
| Any `w <= 0` in `weights` | `SplitError::NonPositiveWeight` | Checked across all weights |
| `gross_cents * bps` overflows `i128` | `SplitError::ArithmeticOverflow` | E.g. `gross_cents = i128::MAX`, `Retail` |
| `sum(weights)` overflows `i128` | `SplitError::ArithmeticOverflow` | Checked via `checked_add` |
| `net_cents * w` overflows `i128` | `SplitError::ArithmeticOverflow` | Checked via `checked_mul` |
| Any `checked_div`/`checked_sub`/`checked_add`/`try_from` fails | `SplitError::ArithmeticOverflow` | Eliminates all panic paths |

---

## 5. Verification Strategy (`tests/bps_split_test.rs`)

Integration tests in `tests/bps_split_test.rs` will verify:
1. **All 5 `FeeTier` mappings**: `Retail` (35), `Plus` (20), `Prime` (10), `Sovereign` (3), `Internal` (0) on `100_000` cents.
2. **Remainder distribution**: equal weights (`&[1, 1, 1]` on `10_000` Retail) and unequal weights (`&[1, 2, 3]` on `100` Internal).
3. **Zero gross amount**: `gross_cents = 0` yields `fee_cents = 0`, `net_cents = 0`, and all-zero `shares_cents`.
4. **Validation errors**: negative `gross_cents`, empty `weights`, zero weight, negative weight, and error precedence.
5. **Overflow handling**: `i128::MAX` with non-zero fee tier, `weights` summing past `i128::MAX`, and `net_cents * w` overflowing `i128`.
6. **Conservation invariant**: assert `fee_cents + shares.iter().sum::<i128>() == gross_cents` and `shares.len() == weights.len()` across all positive test cases.
