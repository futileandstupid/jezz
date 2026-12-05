# Design Document: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Split Allocator

## 1. Architecture & Crate Layout

`bps_split_rs` is a minimal, zero-dependency Rust 2024 edition library crate designed for deterministic monetary cent calculations with strict integer conservation and panic-free error handling.

### Directory Structure

```
bps_split_rs/
├── Cargo.toml               # Crate manifest (name = "bps_split_rs", edition = "2024", no external dependencies)
├── src/
│   └── lib.rs               # Complete public API, lookup table, validation, and split allocation logic
└── tests/
    └── bps_split_test.rs    # Integration test suite covering all EARS requirements and edge cases
```

### Design Principles

- **Single Cohesive Module (`src/lib.rs`)**: The domain surface is compact and cohesive—fee schedule lookup, error taxonomy, allocation result, and the pure allocation function live together without unnecessary sub-module fragmentation or external dependencies.
- **Pure Exact Integer Arithmetic (`i128`)**: No floating-point types (`f32`, `f64`) appear anywhere in the crate. All arithmetic uses checked `i128` operations (`checked_add`, `checked_sub`, `checked_mul`, `checked_div`) to eliminate both rounding drift and overflow panics.
- **Panic-Free Library Code**: `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, `panic!`, `unreachable!`, or unchecked slice indexing where bounds are not statically proven.
- **Lookup Table Over Branch Chains**: `FeeTier::bps` uses a `const` lookup table indexed by the enum discriminant rather than an `if/else` chain.

---

## 2. Public API & Data Model (`src/lib.rs`)

All public types, fields, derives, trait implementations, and function signatures match `spec.md` verbatim.

### Constants

```rust
/// Basis points denominator (10,000 bps = 100%).
const BPS_DENOMINATOR: i128 = 10_000;

/// Constant lookup table mapping `FeeTier as usize` to its basis-point rate.
const FEE_TIER_BPS: [i128; 5] = [
    35, // FeeTier::Retail
    20, // FeeTier::Plus
    10, // FeeTier::Prime
    3,  // FeeTier::Sovereign
    0,  // FeeTier::Internal
];
```

### `FeeTier`

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
#[repr(usize)]
pub enum FeeTier {
    Retail = 0,    // 35 bps
    Plus = 1,      // 20 bps
    Prime = 2,     // 10 bps
    Sovereign = 3, // 3 bps
    Internal = 4,  // 0 bps
}

impl FeeTier {
    /// Returns the exact basis-point fee rate for this tier.
    pub const fn bps(self) -> i128 {
        FEE_TIER_BPS[self as usize]
    }
}
```

- `#[repr(usize)]` with explicit discriminants `0..=4` guarantees that `self as usize` is always within `0..5`, making the constant table index statically in-bounds and evaluable at compile time (`const fn`).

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
    NegativeGrossAmount(i128),
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}
```

#### Trait Implementations for `SplitError`

- `std::fmt::Display`: Formats clear, actionable diagnostic messages for each variant:
  - `NegativeGrossAmount(amount)` -> `"gross amount must be non-negative, got {amount}"`
  - `EmptyWeights` -> `"weights slice must not be empty"`
  - `NonPositiveWeight { index, weight }` -> `"weight at index {index} must be positive, got {weight}"`
  - `ArithmeticOverflow` -> `"arithmetic overflow during split calculation"`
- `std::error::Error`: Implemented for `SplitError` (empty `impl std::error::Error for SplitError {}`).

### Entry Point Function

```rust
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

---

## 3. Algorithm & Control Flow

`allocate_bps_split` executes in five sequential, deterministic stages:

### Stage 1: Input Validation (Strict Precedence)

1. **Gross amount check**:
   - If `gross_cents < 0`, return `Err(SplitError::NegativeGrossAmount(gross_cents))`.
2. **Weights emptiness check**:
   - If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. **Weight positivity & total weight summation (single pass)**:
   - Initialize `total_weight: i128 = 0`.
   - Iterate `(index, &weight)` over `weights.iter().enumerate()`:
     - If `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })`.
     - Update `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.

> **Validation Precedence**: Negative gross amount is checked first, followed by empty weights, followed by per-element positivity and overflow in index order (`0..weights.len()`). This ensures deterministic error reporting when multiple inputs are invalid.

### Stage 2: Exact Basis-Point Fee Calculation

1. Look up `bps = tier.bps()` (in `{0, 3, 10, 20, 35}`).
2. Compute `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`.
3. Compute `fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?`.
   - Because `gross_cents >= 0` and `0 <= bps <= 35 < 10_000`, integer division truncates toward zero and guarantees `0 <= fee_cents <= gross_cents`.
4. Compute `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`.
   - Guarantees `0 <= net_cents <= gross_cents` and `fee_cents + net_cents == gross_cents`.

### Stage 3: Pro-Rata Base Share Computation

1. Pre-allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and initialize `let mut base_sum: i128 = 0;`.
2. For each `&weight` in `weights`:
   - `numerator = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?`
   - `base = numerator.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?`
   - `base_sum = base_sum.checked_add(base).ok_or(SplitError::ArithmeticOverflow)?`
   - `shares_cents.push(base)`

### Stage 4: Prefix Remainder Distribution

1. Compute `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. **Mathematical Bound on `rem`**:
   - For each recipient $i \in [0, n)$, let $b_i = \lfloor \frac{\text{net} \cdot w_i}{W} \rfloor$ where $W = \sum_{j=0}^{n-1} w_j > 0$.
   - By definition of floor division, $\frac{\text{net} \cdot w_i}{W} - 1 < b_i \le \frac{\text{net} \cdot w_i}{W}$.
   - Summing over all $n$ recipients yields $\text{net} - n < \sum_{i=0}^{n-1} b_i \le \text{net}$, therefore $0 \le \text{rem} < n = \text{weights.len()}$.
3. Convert `rem` safely to `usize` without panicking:
   - `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`
   - Guard against any hypothetical mismatch using `shares_cents.iter_mut().take(rem_count)` (which never panics even if `rem_count` were out of bounds, though mathematically `rem_count < shares_cents.len()`):
     ```rust
     for share in shares_cents.iter_mut().take(rem_count) {
         *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
     }
     ```
   - This adds `+1` to indices `0..rem_count` (equivalently `0..=rem - 1` when `rem > 0`, and zero iterations when `rem == 0`).

### Stage 5: Return Value & Invariants

Return:
```rust
Ok(SplitAllocation {
    fee_cents,
    net_cents,
    shares_cents,
})
```

#### Conservation Invariants Guaranteed

- `shares_cents.len() == weights.len()`
- `shares_cents.iter().sum::<i128>() == base_sum + rem == net_cents`
- `fee_cents + shares_cents.iter().sum::<i128>() == fee_cents + net_cents == gross_cents`
- Every `share >= 0`

### Complexity

- **Time Complexity**: $O(n)$ where $n = \text{weights.len()}$ (two linear passes over `weights`/`shares_cents`, plus at most $n - 1$ remainder increments).
- **Space Complexity**: $O(n)$ solely for the output `Vec<i128>`.

---

## 4. Error Handling Matrix

| Condition | Returned Error | Panic Risk |
|---|---|---|
| `gross_cents < 0` | `Err(SplitError::NegativeGrossAmount(gross_cents))` | None |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` | None |
| `weights[i] <= 0` (first offending `i`) | `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })` | None |
| `sum(weights)` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | None |
| `gross_cents * tier.bps()` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | None |
| `net_cents * weights[i]` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | None |
| Any other checked arithmetic failure | `Err(SplitError::ArithmeticOverflow)` | None |

---

## 5. Verification & Integration Test Plan (`tests/bps_split_test.rs`)

Integration tests in `tests/bps_split_test.rs` will exercise the crate exclusively through its public API (`bps_split_rs::*`) and verify:

1. **Standard Retail Fee & Even Split**: `gross_cents = 10_000`, `FeeTier::Retail`, `weights = &[1, 1]` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = vec![4_983, 4_982]`, plus conservation check.
2. **Prefix Remainder Distribution**:
   - `gross_cents = 100`, `FeeTier::Internal`, `weights = &[1, 1, 1]` -> `vec![34, 33, 33]` (`rem = 1`).
   - `gross_cents = 101`, `FeeTier::Internal`, `weights = &[1, 1, 1]` -> `vec![34, 34, 33]` (`rem = 2`).
   - Uneven weights with non-zero remainder verifying exact prefix indices `0..rem` receive `+1`.
3. **All Five Fee Tiers**: `gross_cents = 100_000`, `weights = &[1]` across `Retail` (350), `Plus` (200), `Prime` (100), `Sovereign` (30), and `Internal` (0), plus direct `FeeTier::bps()` assertions.
4. **Zero Gross Amount & Small Truncating Amounts**:
   - `gross_cents = 0`, `FeeTier::Prime`, `weights = &[2, 3, 5]` -> `fee = 0`, `net = 0`, `shares = vec![0, 0, 0]`.
   - Small `gross_cents` (e.g. `1`, `10`, `285`) where `(gross_cents * bps) / 10_000 == 0` due to integer truncation.
5. **Input Validation Errors**:
   - `gross_cents = -1` -> `Err(SplitError::NegativeGrossAmount(-1))`.
   - `weights = &[]` -> `Err(SplitError::EmptyWeights)`.
   - `weights = &[5, 0, 3]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })`.
   - `weights = &[5, -2]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: -2 })`.
6. **Overflow Protection**:
   - Fee multiplication overflow: `gross_cents = i128::MAX`, `FeeTier::Retail`, `weights = &[1]` -> `Err(SplitError::ArithmeticOverflow)`.
   - Weight summation overflow: `gross_cents = 100`, `FeeTier::Internal`, `weights = &[i128::MAX, 1]` -> `Err(SplitError::ArithmeticOverflow)`.
   - Share numerator multiplication overflow: `gross_cents = i128::MAX / 2`, `FeeTier::Internal`, `weights = &[3, 1]` -> `Err(SplitError::ArithmeticOverflow)`.
7. **Error Trait Ergonomics**: Verify `SplitError` implements `std::fmt::Display` (non-empty descriptive strings) and `std::error::Error`.
8. **Conservation Property Loop**: Sweep a matrix of `gross_cents`, all 5 `FeeTier` variants, and varied weight vectors asserting `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.iter().sum::<i128>() == net_cents` on every case.
