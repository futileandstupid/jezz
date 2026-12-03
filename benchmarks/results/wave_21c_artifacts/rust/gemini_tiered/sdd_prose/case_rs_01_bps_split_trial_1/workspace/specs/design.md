# Design Document: `bps_split_rs`

## 1. Architectural Overview

`bps_split_rs` is a minimal, dependency-free Rust 2024 library crate that computes deterministic basis-point (bps) fees and exact integer pro-rata splits across weighted recipients.

### Design Goals & Governance Alignment
- **Specification Primacy**: All public crate names, types, enum variants, struct fields, and function signatures match `spec.md` verbatim.
- **Exact Integer Arithmetic**: All monetary and weight calculations use `i128` integer arithmetic exclusively; no floating-point types (`f32`, `f64`) appear anywhere in the crate.
- **Total Panic-Freedom**: Library code (`src/lib.rs`) avoids `unwrap()`, `expect()`, `panic!()`, and unchecked slice indexing. Every fallible operation uses checked arithmetic (`checked_add`, `checked_sub`, `checked_mul`), `TryFrom`, and explicit `Result<T, SplitError>` propagation.
- **Strict Cent Conservation**: For every `Ok(allocation)` returned, `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents` holds identically.

---

## 2. Crate & Module Structure

```text
bps_split_rs/
├── Cargo.toml               # Crate manifest (name = "bps_split_rs", edition = "2024", no deps)
├── src/
│   └── lib.rs               # Public API types, SplitError Display/Error impls, and allocate_bps_split
└── tests/
    └── bps_split_test.rs    # Integration tests covering all acceptance scenarios and edge cases
```

Because the crate has a single cohesive responsibility (fee deduction + pro-rata split), all library items live directly in `src/lib.rs` with private helper constants/functions to keep the public surface clean and focused.

---

## 3. Exact Public API Definitions

### 3.1 Constants (Internal)

```rust
const BPS_DENOMINATOR: i128 = 10_000;
```

### 3.2 `FeeTier`

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}
```

#### Internal Basis-Point Lookup

Implemented as an exhaustive `const fn` `match` lookup (no `if/else` chains):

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

### 3.3 `SplitAllocation`

```rust
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}
```

### 3.4 `SplitError`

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

- `std::fmt::Display`: Formats each variant into a descriptive, human-readable message:
  - `NegativeGrossAmount(amount)` -> `"gross amount must be non-negative, got {amount}"`
  - `EmptyWeights` -> `"weights slice must not be empty"`
  - `NonPositiveWeight { index, weight }` -> `"weight at index {index} must be positive, got {weight}"`
  - `ArithmeticOverflow` -> `"arithmetic overflow during split calculation"`
- `std::error::Error`: Standard empty implementation relying on `Debug + Display`.

### 3.5 Primary Entrypoint

```rust
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

---

## 4. Algorithm & Mathematical Guarantees

`allocate_bps_split` executes in five sequential stages:

### Stage 1: Input Validation & Weight Summation
1. Check `if gross_cents < 0`, returning `Err(SplitError::NegativeGrossAmount(gross_cents))`.
2. Check `if weights.is_empty()`, returning `Err(SplitError::EmptyWeights)`.
3. Initialize `total_weight: i128 = 0` and iterate `(index, &weight)` over `weights.iter().enumerate()`:
   - If `weight <= 0`, immediately return `Err(SplitError::NonPositiveWeight { index, weight })`.
   - Update `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.

**Postconditions of Stage 1**: `gross_cents >= 0`, `weights.len() >= 1`, every `w` in `weights` satisfies `w > 0`, and `total_weight > 0`.

### Stage 2: Basis-Point Fee Calculation
1. Look up `bps = tier.bps()` (in `{0, 3, 10, 20, 35}`).
2. Compute `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`.
3. Compute `fee_cents = fee_numerator / BPS_DENOMINATOR`.
   - Because `fee_numerator >= 0` and `BPS_DENOMINATOR == 10_000 > 0`, integer division truncates toward zero, cannot divide by zero, and cannot overflow.
   - Because `bps <= 35 < 10_000`, `0 <= fee_cents <= gross_cents`.
4. Compute `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`.

### Stage 3: Pro-Rata Base Allocation
1. Allocate `shares_cents = Vec::with_capacity(weights.len())` and `allocated_base: i128 = 0`.
2. For each `&weight` in `weights`:
   - `numerator = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?`
   - `base_share = numerator / total_weight` (non-negative dividend, strictly positive divisor -> exact truncation toward zero, panic-free).
   - `allocated_base = allocated_base.checked_add(base_share).ok_or(SplitError::ArithmeticOverflow)?`
   - `shares_cents.push(base_share)`

### Stage 4: Exact Remainder Distribution
1. Compute `rem = net_cents.checked_sub(allocated_base).ok_or(SplitError::ArithmeticOverflow)?`.
2. **Conservation Bound Proof**:
   - For each recipient $i \in [0, n-1]$, $\text{base}_i = \lfloor \frac{N \cdot w_i}{W} \rfloor$, which satisfies:
     $$\frac{N \cdot w_i}{W} - 1 < \text{base}_i \le \frac{N \cdot w_i}{W}$$
   - Summing over all $n$ recipients where $\sum w_i = W$:
     $$N - n < \sum_{i=0}^{n-1} \text{base}_i \le N \implies 0 \le \text{rem} < n$$
3. Convert `rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?`.
4. Defensively verify `if rem_count > shares_cents.len() { return Err(SplitError::ArithmeticOverflow); }`.
5. Distribute `+1` cent to prefix indices `0 .. rem_count` without raw indexing:
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```

### Stage 5: Result Construction
Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### Complexity
- **Time**: $O(n)$ where $n = \text{weights.len()}$ (two linear passes plus at most $n - 1$ remainder increments).
- **Space**: $O(n)$ for the output `Vec<i128>`.

---

## 5. Error-Handling Matrix

| Condition | Returned Error | Notes |
|---|---|---|
| `gross_cents < 0` | `Err(SplitError::NegativeGrossAmount(gross_cents))` | Checked first, before inspecting `weights`. |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` | Checked second. |
| Any `weights[i] <= 0` | `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })` | Reports the first offending index `i`. |
| `total_weight` sum exceeds `i128::MAX` | `Err(SplitError::ArithmeticOverflow)` | Caught by `checked_add`. |
| `gross_cents * bps` exceeds `i128::MAX` | `Err(SplitError::ArithmeticOverflow)` | Caught by `checked_mul`. |
| `net_cents * weights[i]` exceeds `i128::MAX` | `Err(SplitError::ArithmeticOverflow)` | Caught by `checked_mul`. |
| Any intermediate add/sub/conversion overflow | `Err(SplitError::ArithmeticOverflow)` | Caught by `checked_*` / `usize::try_from`. |

---

## 6. Verification & Integration Test Plan (`tests/bps_split_test.rs`)

Integration tests will import `bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError}` and verify:
1. **Retail tier with equal weights and remainder**: `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = vec![3_322, 3_322, 3_321]`, total conserved (`10_000`).
2. **Internal tier zero fee with uneven weights**: `allocate_bps_split(100, FeeTier::Internal, &[1, 2, 3])` -> `fee_cents = 0`, `net_cents = 100`, `shares_cents = vec![17, 33, 50]`, total conserved (`100`).
3. **All five fee tiers**: `gross_cents = 100_000`, `weights = &[1]` across `Retail` (`350`), `Plus` (`200`), `Prime` (`100`), `Sovereign` (`30`), and `Internal` (`0`), checking `net_cents` and single-element `shares_cents`.
4. **Zero gross amount**: `allocate_bps_split(0, FeeTier::Prime, &[2, 5])` -> `fee_cents = 0`, `net_cents = 0`, `shares_cents = vec![0, 0]`.
5. **Negative gross amount**: `allocate_bps_split(-1, FeeTier::Plus, &[1, 1])` -> `Err(SplitError::NegativeGrossAmount(-1))`.
6. **Empty weights**: `allocate_bps_split(1_000, FeeTier::Sovereign, &[])` -> `Err(SplitError::EmptyWeights)`.
7. **Zero and negative weights**: `&[3, 0, 2]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })` and `&[3, -5, 2]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: -5 })`.
8. **Arithmetic overflow paths**:
   - Fee numerator overflow: `allocate_bps_split(i128::MAX, FeeTier::Retail, &[1])` -> `Err(SplitError::ArithmeticOverflow)`.
   - Weight sum overflow: `allocate_bps_split(100, FeeTier::Internal, &[i128::MAX, 1])` -> `Err(SplitError::ArithmeticOverflow)`.
   - Pro-rata numerator overflow: `allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[4, 1])` -> `Err(SplitError::ArithmeticOverflow)`.
9. **Error trait conformance**: Verify `SplitError` implements `std::fmt::Display` (non-empty descriptive strings for all variants) and `std::error::Error`.
