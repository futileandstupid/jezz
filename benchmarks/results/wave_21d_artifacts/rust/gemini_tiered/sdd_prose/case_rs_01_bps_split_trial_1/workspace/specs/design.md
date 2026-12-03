# Design Document: `bps_split_rs`

## 1. Architecture & Crate Layout

`bps_split_rs` is a zero-dependency Rust 2024 edition library crate implementing deterministic basis-point (bps) fee deduction and weighted pro-rata cent allocation using exact `i128` checked integer arithmetic.

### File Structure

```text
bps_split_rs/
├── Cargo.toml               # Crate manifest (edition = "2024", no external dependencies)
├── src/
│   └── lib.rs               # Public API: FeeTier, SplitAllocation, SplitError, allocate_bps_split
└── tests/
    └── bps_split_test.rs    # Integration test suite covering all EARS requirements & OpenSpec scenarios
```

### Architectural Principles
- **Single-Module Cohesion (`src/lib.rs`):** All domain types (`FeeTier`, `SplitAllocation`, `SplitError`) and the core pure function (`allocate_bps_split`) reside in `src/lib.rs` with no global state, I/O, or external dependencies.
- **Panic-Free Library Code:** `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, `panic!()`, `unreachable!()`, or unchecked indexing (`slice[i]`). All arithmetic uses `checked_*` methods, and prefix remainder updates use iterator traversal (`iter_mut().take(rem_count)`).
- **Exact Integer Arithmetic:** No floating-point types (`f32`, `f64`) appear anywhere in the crate. All monetary quantities and weights are represented as `i128`.
- **Exhaustive Lookup:** `FeeTier::bps` uses an exhaustive `match` expression so every tier maps deterministically to its exact basis-point integer constant.

---

## 2. Public API Definitions

All public symbols in `src/lib.rs` preserve the exact names, derives, fields, and signatures defined in `spec.md`.

```rust
use std::error::Error;
use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, // 3 bps
    Internal,  // 0 bps
}

impl FeeTier {
    pub const fn bps(self) -> i128 {
        match self {
            FeeTier::Retail => 35,
            FeeTier::Plus => 20,
            FeeTier::Prime => 10,
            FeeTier::Sovereign => 3,
            FeeTier::Internal => 0,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount { gross_cents: i128 },
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { /* ... */ }
}

impl Error for SplitError {}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>;
```

---

## 3. Algorithm Design (`allocate_bps_split`)

### Step 1: Deterministic Input Validation
Validation executes in a strict, deterministic order before any allocation work:
1. **Gross amount check:** If `gross_cents < 0`, return `Err(SplitError::NegativeGrossAmount { gross_cents })`.
2. **Non-empty weights check:** If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. **Positive weights & total weight accumulation:** Iterate over `weights.iter().copied().enumerate()`:
   - If `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })` immediately (reporting the first offending index).
   - Accumulate `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.

### Step 2: Exact Basis-Point Fee & Net Calculation
Using `BPS_DENOMINATOR = 10_000`:
1. `fee_numerator = gross_cents.checked_mul(tier.bps()).ok_or(SplitError::ArithmeticOverflow)?`
2. `fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?`
   - Because `gross_cents >= 0` and `tier.bps() >= 0`, integer division truncates toward zero (equivalent to floor division).
3. `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`
   - Since `0 <= tier.bps() <= 35 < 10_000`, `0 <= fee_cents <= gross_cents`, guaranteeing `net_cents >= 0`.

### Step 3: Pro-Rata Base Shares
Allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and `let mut base_sum: i128 = 0;`.
For each `&weight` in `weights`:
1. `weighted_net = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?`
2. `base_share = weighted_net.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?`
3. `base_sum = base_sum.checked_add(base_share).ok_or(SplitError::ArithmeticOverflow)?`
4. `shares_cents.push(base_share)`

### Step 4: Prefix Remainder Distribution & Conservation Proof
1. Compute `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. **Mathematical Bound (`0 <= rem < weights.len()`):**
   For each index $i \in \{0, \dots, n - 1\}$, Euclidean division gives:
   $$\text{net\_cents} \cdot w_i = \text{base}_i \cdot W + r_i, \quad 0 \le r_i < W$$
   where $W = \sum_{i=0}^{n-1} w_i > 0$. Summing over all $n$ weights yields:
   $$\text{net\_cents} \cdot W = \left(\sum_{i=0}^{n-1} \text{base}_i\right) \cdot W + \sum_{i=0}^{n-1} r_i \implies \text{rem} = \frac{\sum_{i=0}^{n-1} r_i}{W}$$
   Since $0 \le r_i < W$ for each of the $n$ terms, $0 \le \sum r_i < n \cdot W$, and therefore $0 \le \text{rem} < n$.
3. Convert `rem` safely via `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`.
4. Distribute `+1` cent to each prefix index `0..rem_count` without unchecked indexing:
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```
5. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### Complexity
- **Time Complexity:** $O(n)$ where $n = \text{weights.len()}$ (two linear passes over weights plus one prefix pass of length $\text{rem} < n$).
- **Space Complexity:** $O(n)$ for the output `shares_cents` vector.

---

## 4. Error Handling & Display Formatting

| Error Variant | Trigger Condition | `Display` Message |
|---|---|---|
| `SplitError::NegativeGrossAmount { gross_cents }` | `gross_cents < 0` | `"gross amount must be non-negative, got {gross_cents}"` |
| `SplitError::EmptyWeights` | `weights.is_empty()` | `"weights slice must not be empty"` |
| `SplitError::NonPositiveWeight { index, weight }` | `weights[index] <= 0` | `"weight at index {index} must be positive, got {weight}"` |
| `SplitError::ArithmeticOverflow` | Any `checked_add`, `checked_sub`, `checked_mul`, `checked_div`, or `usize::try_from` fails | `"arithmetic overflow during split calculation"` |

### Precedence Rules
When multiple invalid conditions exist simultaneously:
1. `NegativeGrossAmount` takes precedence over `EmptyWeights` and `NonPositiveWeight`.
2. `EmptyWeights` takes precedence over weight iteration.
3. During weight iteration, validation checks `weight <= 0` before adding to `total_weight`, so `NonPositiveWeight` is reported at the first offending index unless an earlier prefix sum already triggered `ArithmeticOverflow`.

---

## 5. Invariants & Verification Strategy

### Guaranteed Postconditions (for every `Ok(allocation)`)
1. `allocation.shares_cents.len() == weights.len()`
2. `allocation.fee_cents >= 0` and `allocation.net_cents >= 0`
3. `allocation.shares_cents.iter().all(|&s| s >= 0)`
4. `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`
5. `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`

### Integration Test Matrix (`tests/bps_split_test.rs`)
- **Nominal & Tier Coverage:**
  - Retail tier (`35 bps`) with `gross_cents = 10_000` and `weights = &[1, 1, 1]` -> `fee = 35`, `net = 9_965`, `shares = [3_322, 3_322, 3_321]`.
  - All five `FeeTier` variants (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) against `gross_cents = 100_000`, verifying both `FeeTier::bps()` and `allocate_bps_split`.
- **Pro-Rata & Remainder Edge Cases:**
  - Equal weights with multi-cent prefix remainder (`gross_cents = 100`, `Internal`, 7 equal weights -> `[15, 15, 14, 14, 14, 14, 14]`).
  - Unequal weights (`&[1, 2, 3, 4]` and non-divisible combinations) verifying exact prefix distribution and strict penny conservation.
  - Zero gross amount (`gross_cents = 0`) -> all zeros.
  - Small gross amount where integer fee truncates to `0` (`gross_cents = 50`, `Plus`, `&[1, 2]` -> `fee = 0`, `net = 50`, `shares = [17, 33]`).
- **Validation & Overflow Errors:**
  - Negative gross amount (`-1`, `i128::MIN`) -> `SplitError::NegativeGrossAmount`.
  - Empty weights (`&[]`) -> `SplitError::EmptyWeights`.
  - Zero weight (`&[5, 0, 3]`) and negative weight (`&[5, -2, 3]`) -> `SplitError::NonPositiveWeight` with exact `index` and `weight`.
  - Overflow during fee multiplication (`gross_cents = i128::MAX`, `FeeTier::Retail`).
  - Overflow during weight summation (`weights = &[i128::MAX, 1]`).
  - Overflow during pro-rata multiplication (`gross_cents = i128::MAX`, `FeeTier::Internal`, `weights = &[2, 3]`).
- **Trait Conformance:**
  - Verify `SplitError` implements `std::fmt::Display` (non-empty descriptive strings) and `std::error::Error`.
