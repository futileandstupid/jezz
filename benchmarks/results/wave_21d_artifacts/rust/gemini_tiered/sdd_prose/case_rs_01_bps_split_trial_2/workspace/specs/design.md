# Design Document: `bps_split_rs`

## 1. Architectural Overview

`bps_split_rs` is a zero-dependency Rust 2024 library crate that performs exact integer basis-point fee deduction and deterministic pro-rata cent allocation. All calculations use checked `i128` integer arithmetic to guarantee monetary cent conservation (`fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`), overflow safety, and complete absence of floating-point operations or panics.

### Crate Layout

```
bps_split_rs/
├── Cargo.toml              # Package manifest (edition = "2024", no external dependencies)
├── src/
│   └── lib.rs              # Crate root: public types, error impls, and allocate_bps_split
└── tests/
    └── bps_split_test.rs   # Public API integration test suite
```

### Module & Responsibility Design

Because the domain is cohesive and self-contained, all library logic resides in `src/lib.rs` with clear internal separation of concerns:

1. **Constants & Tier Schedule (`BPS_DENOMINATOR`, `FeeTier::bps`)**: Encapsulates the basis-point denominator (`10_000_i128`) and an exhaustive `const fn` lookup mapping each `FeeTier` variant to its exact integer basis points.
2. **Domain Types (`FeeTier`, `SplitAllocation`, `SplitError`)**: Exact public data structures and error representation, including `std::fmt::Display` and `std::error::Error` implementations for `SplitError`.
3. **Validation Helper (`validate_and_sum_weights`)**: Validates `gross_cents` and `weights`, computing `total_weight` with checked addition in a single pass.
4. **Fee Calculation Helper (`compute_fee_and_net`)**: Computes exact integer `fee_cents` and `net_cents` using checked arithmetic.
5. **Allocation Engine (`allocate_bps_split`)**: Orchestrates validation, fee deduction, pro-rata base share calculation, and prefix `+1` cent remainder distribution.

---

## 2. Public API Definitions

All public symbols are exported directly at the crate root in `src/lib.rs`, preserving exact names, derives, field names, visibility, and signatures from `spec.md`:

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
    NegativeGrossCents { gross_cents: i128 },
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

### Basis-Point Lookup Mapping

`FeeTier` resolves its basis points via a private exhaustive `const fn` (compile-time checked, no floating-point constants, no `if/else` chains):

```rust
impl FeeTier {
    const fn bps(self) -> i128 {
        match self {
            FeeTier::Retail => 35,
            FeeTier::Plus => 20,
            FeeTier::Prime => 10,
            FeeTier::Sovereign => 3,
            FeeTier::Internal => 0,
        }
    }
}
```

---

## 3. Algorithms & Mathematical Invariants

### Step 1: Input Validation & Total Weight Summation

Inputs are validated in deterministic precedence order:

1. **Gross amount check**:
   - If `gross_cents < 0`, immediately return `Err(SplitError::NegativeGrossCents { gross_cents })`.
2. **Non-empty weights check**:
   - If `weights.is_empty()`, immediately return `Err(SplitError::EmptyWeights)`.
3. **Positive weights & checked total weight**:
   - Initialize `total_weight: i128 = 0`.
   - Iterate `(index, &weight)` over `weights.iter().enumerate()`:
     - If `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })` (reporting the first offending index).
     - Update `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.

*Postcondition*: `gross_cents >= 0`, `weights.len() >= 1`, `weight > 0` for all `weight` in `weights`, and `total_weight >= weights.len() as i128 > 0`.

### Step 2: Basis-Point Fee & Net Cent Calculation

Using exact integer arithmetic with truncation toward zero (equivalent to floor for non-negative operands):

1. `bps = tier.bps()` (guaranteed `0 <= bps <= 35`).
2. `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`.
3. `fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?`.
4. `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`.

*Postcondition*: `0 <= fee_cents <= gross_cents`, `0 <= net_cents <= gross_cents`, and `fee_cents + net_cents == gross_cents`.

### Step 3: Pro-Rata Base Share Allocation

Allocate `shares_cents = Vec::with_capacity(weights.len())` and `base_sum: i128 = 0`.

For each `&weight` in `weights`:
1. `scaled = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?`.
2. `base_share = scaled.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?`.
3. `base_sum = base_sum.checked_add(base_share).ok_or(SplitError::ArithmeticOverflow)?`.
4. `shares_cents.push(base_share)`.

### Step 4: Deterministic Prefix Remainder Distribution

1. Compute `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. Convert `rem` safely to `usize`: `rem_usize = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?`.
3. Verify `rem_usize <= shares_cents.len()` (if violated, return `Err(SplitError::ArithmeticOverflow)`).
4. Distribute `+1` cent to each prefix index `0..rem_usize` using an iterator (avoiding unchecked indexing):
   ```rust
   for share in shares_cents.iter_mut().take(rem_usize) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```
5. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### Conservation & Bound Proof

Let $N = \text{net\_cents} \ge 0$, $n = \text{weights.len()} \ge 1$, $w_i > 0$, and $W = \sum_{i=0}^{n-1} w_i > 0$.

For each recipient $i$:
$$N \cdot w_i = q_i \cdot W + r_i, \quad 0 \le r_i \le W - 1$$
where $q_i = \lfloor (N \cdot w_i) / W \rfloor = \text{base\_share}_i$.

Summing over all $i \in [0, n-1]$:
$$N \cdot W = W \cdot \sum_{i=0}^{n-1} q_i + \sum_{i=0}^{n-1} r_i$$

Therefore:
$$\text{rem} = N - \sum_{i=0}^{n-1} q_i = \frac{1}{W} \sum_{i=0}^{n-1} r_i$$

Since $0 \le r_i \le W - 1$ for all $i$:
$$0 \le \sum_{i=0}^{n-1} r_i \le n(W - 1) < nW \implies 0 \le \text{rem} \le n - 1 < n$$

Adding `+1` to indices `0..rem` increases the sum of `shares_cents` by exactly `rem`, yielding:
- `shares_cents.len() == weights.len()`
- `shares_cents.iter().sum::<i128>() == base_sum + rem == net_cents`
- `fee_cents + shares_cents.iter().sum::<i128>() == fee_cents + net_cents == gross_cents`

### Complexity

- **Time Complexity**: $O(n)$ where $n = \text{weights.len()}$ (one pass for validation/summation, one pass for base shares, and at most $n - 1$ increments for remainder distribution).
- **Space Complexity**: $O(n)$ for the returned `shares_cents: Vec<i128>` (no auxiliary allocations).

---

## 4. Error Handling & Panic-Free Guarantees

### Error Variant Semantics

| `SplitError` Variant | Trigger Condition | `Display` Message Format |
| --- | --- | --- |
| `NegativeGrossCents { gross_cents }` | `gross_cents < 0` | `"gross_cents must be non-negative, got {gross_cents}"` |
| `EmptyWeights` | `weights.is_empty()` | `"weights must not be empty"` |
| `NonPositiveWeight { index, weight }` | First `weights[index] <= 0` | `"weight at index {index} must be positive, got {weight}"` |
| `ArithmeticOverflow` | Any `checked_add`, `checked_sub`, `checked_mul`, `checked_div`, or `usize::try_from` fails | `"arithmetic overflow during split calculation"` |

`impl Error for SplitError {}` is provided so `SplitError` integrates with standard Rust error propagation (`?`, `Box<dyn Error>`, etc.).

### Panic-Free & Overflow Safety Audit

- **No `unwrap()`, `expect()`, or `panic!()`** anywhere in `src/lib.rs`.
- **No floating-point types** (`f32`/`f64`) anywhere in `src/lib.rs`.
- **No unchecked arithmetic**: Every `+`, `-`, `*`, and `/` on `i128` uses `checked_add`, `checked_sub`, `checked_mul`, and `checked_div`.
- **No unchecked indexing**: Slices are traversed via `.iter().enumerate()`, `.iter()`, and `.iter_mut().take(rem_usize)`.
- **Edge-case overflow coverage**:
  - `gross_cents = i128::MAX` with `FeeTier::Retail` (`35` bps) fails cleanly on `gross_cents.checked_mul(35)` -> `Err(SplitError::ArithmeticOverflow)`.
  - `weights = &[i128::MAX, 1]` fails cleanly on `total_weight.checked_add(1)` -> `Err(SplitError::ArithmeticOverflow)`.
  - Large `net_cents * weight` exceeding `i128::MAX` fails cleanly on `net_cents.checked_mul(weight)` -> `Err(SplitError::ArithmeticOverflow)`.

---

## 5. Verification & Integration Test Plan (`tests/bps_split_test.rs`)

All tests live in `tests/bps_split_test.rs` and import only the public API of `bps_split_rs`:

1. **All Fee Tiers (`REQ-1.1`–`REQ-1.6`)**: Verify `Retail` (35 bps), `Plus` (20 bps), `Prime` (10 bps), `Sovereign` (3 bps), and `Internal` (0 bps) on `gross_cents = 100_000` with `&[1]`.
2. **Equal Weights & Prefix Remainder (`REQ-3.1`–`REQ-3.5`)**: Verify `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` yields `fee_cents: 35`, `net_cents: 9_965`, `shares_cents: vec![3_322, 3_322, 3_321]`.
3. **Unequal Weights & Prefix Remainder (`REQ-3.3`–`REQ-3.5`)**: Verify `allocate_bps_split(1_000, FeeTier::Internal, &[1, 2, 4])` yields `fee_cents: 0`, `net_cents: 1_000`, `shares_cents: vec![143, 286, 571]`.
4. **Zero Gross Cents (`REQ-2.4`)**: Verify `allocate_bps_split(0, FeeTier::Plus, &[5, 10])` yields `fee_cents: 0`, `net_cents: 0`, `shares_cents: vec![0, 0]`.
5. **Small Gross Truncation (`REQ-3.1`)**: Verify `allocate_bps_split(100, FeeTier::Retail, &[1, 1])` yields `fee_cents: 0`, `net_cents: 100`, `shares_cents: vec![50, 50]`.
6. **Validation Errors (`REQ-2.1`–`REQ-2.3`)**:
   - Negative `gross_cents` (`-1`) -> `Err(SplitError::NegativeGrossCents { gross_cents: -1 })`.
   - Empty weights (`&[]`) -> `Err(SplitError::EmptyWeights)`.
   - Zero weight (`&[10, 0, 5]`) -> `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })`.
   - Negative weight (`&[10, -3, 5]`) -> `Err(SplitError::NonPositiveWeight { index: 1, weight: -3 })`.
7. **Overflow Handling (`REQ-4.2`)**:
   - `gross_cents = i128::MAX`, `FeeTier::Retail`, `&[1]` -> `Err(SplitError::ArithmeticOverflow)`.
   - `weights = &[i128::MAX, 1]` -> `Err(SplitError::ArithmeticOverflow)`.
   - `net_cents * weight` overflow (`gross_cents = i128::MAX`, `FeeTier::Internal`, `&[2, 3]`) -> `Err(SplitError::ArithmeticOverflow)`.
8. **Error Trait Compliance**: Verify `SplitError` implements `Display` (non-empty descriptive message for each variant) and `std::error::Error`.
9. **Conservation Invariant Sweep**: Assert `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` and `shares_cents.len() == weights.len()` across a range of gross amounts, tiers, and weight vectors.
