# Design Document: `bps_split_rs`

## 1. Architecture & Crate Layout

`bps_split_rs` is a zero-dependency Rust 2024 edition library crate providing exact integer basis-point fee deduction and pro-rata cent allocation. All financial calculations use checked `i128` arithmetic with strict cent conservation and zero panicking operations in library code.

### Directory & Module Structure

```
bps_split_rs/
├── Cargo.toml               # Package manifest (name = "bps_split_rs", edition = "2024")
├── src/
│   └── lib.rs               # Public API types, FeeTier lookup, SplitError traits, allocate_bps_split
└── tests/
    └── bps_split_test.rs    # Black-box integration test suite covering REQ-001..REQ-011
```

### Design Principles
- **Single-module cohesion (`src/lib.rs`)**: The domain surface is compact and self-contained; keeping types, fee-tier lookup, error formatting, and the allocation algorithm in `src/lib.rs` avoids unnecessary module indirection while preserving clean internal helper boundaries.
- **Zero floating-point usage**: Every arithmetic step operates exclusively on `i128` integers.
- **Panic-free library guarantee**: `src/lib.rs` forbids `unwrap()`, `expect()`, `panic!`, unchecked indexing, and unchecked arithmetic (`+`, `-`, `*`, `/`) that could overflow or divide by zero.
- **Zero external dependencies**: Uses only Rust `std` (`std::fmt`, `std::error::Error`).

---

## 2. Exact Public API & Data Model Definitions

All public items live at the crate root in `src/lib.rs` and strictly match `spec.md`.

```rust
use std::error::Error;
use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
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
    NegativeGross { gross_cents: i128 },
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

### Trait Implementations

- `FeeTier`: `Debug`, `Clone`, `Copy`, `PartialEq`, `Eq`, `Hash` (derived), plus an internal `const fn bps(self) -> i128` helper.
- `SplitAllocation`: `Debug`, `Clone`, `PartialEq`, `Eq` (derived).
- `SplitError`: `Debug`, `Clone`, `PartialEq`, `Eq` (derived), plus explicit `std::fmt::Display` and `std::error::Error` implementations (REQ-010):
  - `NegativeGross { gross_cents }` -> `"gross_cents must be non-negative, got {gross_cents}"`
  - `EmptyWeights` -> `"weights must not be empty"`
  - `NonPositiveWeight { index, weight }` -> `"weight at index {index} must be positive, got {weight}"`
  - `ArithmeticOverflow` -> `"arithmetic overflow during split calculation"`

---

## 3. Tier Basis-Point Lookup Design

Basis-point rates are mapped via an exhaustive `const fn` lookup on `FeeTier`, guaranteeing compile-time completeness if variants are ever added:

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

| Variant | Basis Points (`i128`) | Rate |
| --- | --- | --- |
| `FeeTier::Retail` | `35` | 0.35% |
| `FeeTier::Plus` | `20` | 0.20% |
| `FeeTier::Prime` | `10` | 0.10% |
| `FeeTier::Sovereign` | `3` | 0.03% |
| `FeeTier::Internal` | `0` | 0.00% |

---

## 4. Core Algorithm & Exact Arithmetic (`allocate_bps_split`)

### Step-by-Step Execution Flow

1. **Validate `gross_cents` (REQ-006)**
   - If `gross_cents < 0`, return `Err(SplitError::NegativeGross { gross_cents })`.

2. **Validate `weights` is non-empty (REQ-007)**
   - If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.

3. **Validate each weight and compute `total_weight` (REQ-008, REQ-009)**
   - Initialize `let mut total_weight: i128 = 0;`.
   - Iterate `for (index, &weight) in weights.iter().enumerate()`:
     - If `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })`.
     - `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?;`
   - Post-condition: `total_weight >= weights.len() as i128 >= 1`, guaranteeing division by `total_weight` can never divide by zero.

4. **Compute `fee_cents` and `net_cents` (REQ-001, REQ-002, REQ-009)**
   - `let bps = tier.bps();`
   - `let fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?;`
   - `let fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?;`
   - `let net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?;`
   - Post-condition: Since `0 <= bps <= 35 < 10_000` and `gross_cents >= 0`, we have `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

5. **Compute pro-rata base shares (REQ-003, REQ-009)**
   - `let mut shares_cents = Vec::with_capacity(weights.len());`
   - `let mut base_sum: i128 = 0;`
   - Iterate `for &weight in weights`:
     - `let weighted_net = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?;`
     - `let base = weighted_net.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?;`
     - `base_sum = base_sum.checked_add(base).ok_or(SplitError::ArithmeticOverflow)?;`
     - `shares_cents.push(base);`

6. **Distribute remainder cents to prefix indices `0 .. rem - 1` (REQ-004, REQ-005, REQ-009)**
   - `let rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?;`
   - Convert remainder count safely:
     `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`
   - Retrieve the prefix slice without panicking:
     `let prefix = shares_cents.get_mut(..rem_count).ok_or(SplitError::ArithmeticOverflow)?;`
   - Iterate `for share in prefix`:
     `*share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;`

7. **Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`**

### Correctness & Conservation Proof

- Let $N = \text{net\_cents} \ge 0$, $w_i \ge 1$, and $W = \sum_{i=0}^{k-1} w_i \ge k \ge 1$.
- For each index $i$, exact integer division produces $b_i = \lfloor N \cdot w_i / W \rfloor$, satisfying:
  $$\frac{N \cdot w_i}{W} - 1 < b_i \le \frac{N \cdot w_i}{W}$$
- Summing over all $k$ weights:
  $$N - k < \sum_{i=0}^{k-1} b_i \le N \implies 0 \le \text{rem} = N - \sum_{i=0}^{k-1} b_i < k$$
- Therefore, `rem` is always strictly in `0..weights.len()`, so `shares_cents.get_mut(..rem_count)` always succeeds for valid non-overflowing inputs, and adding `1` to each of the first `rem` elements yields:
  - `shares_cents.len() == weights.len()`
  - `shares_cents.iter().sum::<i128>() == base_sum + rem == net_cents`
  - `fee_cents + shares_cents.iter().sum::<i128>() == fee_cents + net_cents == gross_cents`

### Complexity

- **Time complexity**: $O(k)$ where $k = \text{weights.len()}$ (two linear passes over `weights` plus one prefix pass of length $\text{rem} < k$).
- **Space complexity**: $O(k)$ for the output `shares_cents: Vec<i128>`.

---

## 5. Error Handling & Panic-Free Guarantees

| Condition | Returned Error | Check Location |
| --- | --- | --- |
| `gross_cents < 0` | `Err(SplitError::NegativeGross { gross_cents })` | Step 1 (fail-fast before inspecting `weights`) |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` | Step 2 |
| Any `weights[i] <= 0` | `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })` | Step 3 (reports first invalid index) |
| `total_weight` addition overflow | `Err(SplitError::ArithmeticOverflow)` | Step 3 (`checked_add`) |
| `gross_cents * bps` overflow | `Err(SplitError::ArithmeticOverflow)` | Step 4 (`checked_mul`) |
| `net_cents * weights[i]` overflow | `Err(SplitError::ArithmeticOverflow)` | Step 5 (`checked_mul`) |
| `base_sum` or `+1` remainder overflow | `Err(SplitError::ArithmeticOverflow)` | Steps 5–6 (`checked_add`) |

### Validation Precedence
1. `NegativeGross` is checked first.
2. `EmptyWeights` is checked second.
3. `NonPositiveWeight` is checked during the weight summation pass (returning the first offending `(index, weight)`).
4. `ArithmeticOverflow` is returned on any overflowing `checked_*` operation.

### Static Safety Rules
- No `unwrap()`, `expect()`, `panic!`, `unreachable!`, `todo!`, or `unimplemented!` in `src/lib.rs`.
- No unchecked slice indexing (`slice[i]`); use iterators and `.get_mut(..rem_count)`.
- No `as` narrowing casts from `i128` to `usize`; use `usize::try_from`.

---

## 6. Verification & Integration Test Strategy

Integration tests in `tests/bps_split_test.rs` will import only the public crate API (`bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError}`) and verify:

1. **Retail tier & weighted split**: `gross_cents = 100_000`, `FeeTier::Retail`, `&[1, 3]` -> `fee_cents = 350`, `net_cents = 99_650`, `shares_cents = vec![24_913, 74_737]`, conservation holds.
2. **All five fee tiers**: `gross_cents = 10_000`, `&[1]` across `Retail` (`35`), `Plus` (`20`), `Prime` (`10`), `Sovereign` (`3`), `Internal` (`0`).
3. **Prefix remainder distribution**:
   - `gross_cents = 10`, `Internal`, `&[1, 1, 1]` -> `vec![4, 3, 3]`.
   - `gross_cents = 101`, `Internal`, `&[1, 1, 1, 1]` -> `vec![26, 25, 25, 25]`.
   - `gross_cents = 103`, `Internal`, `&[1, 1, 1, 1]` -> `vec![26, 26, 26, 25]`.
4. **Boundary & degenerate valid inputs**:
   - `gross_cents = 0`, `Retail`, `&[2, 5, 3]` -> `fee_cents = 0`, `net_cents = 0`, `shares_cents = vec![0, 0, 0]`.
   - Single recipient (`weights = &[42]`) receives full `net_cents`.
   - Small `gross_cents` where `gross_cents * bps < 10_000` produces `fee_cents = 0` via integer floor division.
5. **Error paths**:
   - `gross_cents = -1` -> `Err(SplitError::NegativeGross { gross_cents: -1 })`.
   - `weights = &[]` -> `Err(SplitError::EmptyWeights)`.
   - `weights = &[5, 0, 2]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })`.
   - `weights = &[5, -3, 2]` -> `Err(SplitError::NonPositiveWeight { index: 1, weight: -3 })`.
   - Overflow on `gross_cents * bps` (`i128::MAX`, `FeeTier::Retail`, `&[1]`) -> `Err(SplitError::ArithmeticOverflow)`.
   - Overflow on `total_weight` (`&[i128::MAX, 1]`) -> `Err(SplitError::ArithmeticOverflow)`.
   - Overflow on `net_cents * weight` (`i128::MAX`, `FeeTier::Internal`, `&[2, 1]`) -> `Err(SplitError::ArithmeticOverflow)`.
6. **Trait & error formatting checks**:
   - Verify `Display` output is non-empty and descriptive for every `SplitError` variant and that `SplitError` implements `std::error::Error`.
7. **Invariant helper**:
   - Every `Ok` test asserts `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + net_cents == gross_cents`.

---

## 7. Requirements Traceability Matrix

| Requirement | Design Coverage |
| --- | --- |
| REQ-001 (Fee Tier Mapping) | Section 3 (`FeeTier::bps`) |
| REQ-002 (Exact Integer Fee Computation) | Section 4 Step 4 (`checked_mul`, `checked_div`, `checked_sub`) |
| REQ-003 (Pro-Rata Base Shares) | Section 4 Step 5 |
| REQ-004 (Prefix Remainder Distribution) | Section 4 Step 6 (`get_mut(..rem_count)`) |
| REQ-005 (Strict Cent Conservation) | Section 4 Conservation Proof & Section 6 Test #7 |
| REQ-006 (Negative Gross Rejection) | Section 4 Step 1 & Section 5 (`NegativeGross`) |
| REQ-007 (Empty Weights Rejection) | Section 4 Step 2 & Section 5 (`EmptyWeights`) |
| REQ-008 (Non-Positive Weight Rejection) | Section 4 Step 3 & Section 5 (`NonPositiveWeight`) |
| REQ-009 (Panic-Free Checked Arithmetic) | Section 4 & Section 5 Static Safety Rules (`ArithmeticOverflow`) |
| REQ-010 (Standard Error Trait Support) | Section 2 (`Display` & `std::error::Error` for `SplitError`) |
| REQ-011 (Integration Test Coverage) | Section 6 (`tests/bps_split_test.rs`) |
