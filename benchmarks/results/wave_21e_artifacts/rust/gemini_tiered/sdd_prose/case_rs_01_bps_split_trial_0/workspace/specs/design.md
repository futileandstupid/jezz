# Design Document: `bps_split_rs`

## 1. Architecture & Crate Layout

`bps_split_rs` is a zero-dependency Rust library crate targeting **Rust 2024 edition**. It provides deterministic, exact integer financial arithmetic for deducting a tier-based basis-point (bps) fee from a gross amount in cents and distributing the resulting net cents across weighted recipients with strict cent conservation.

### Directory & File Structure

```text
bps_split_rs/
├── Cargo.toml               # Crate manifest (name = "bps_split_rs", edition = "2024", no external deps)
├── src/
│   └── lib.rs               # Public API types, fee schedule lookup, and exact allocation algorithm
└── tests/
    └── bps_split_test.rs    # Integration test suite covering all requirements and invariants
```

### Design Principles
- **Single-Module Cohesion**: All public types (`FeeTier`, `SplitAllocation`, `SplitError`) and the entry point (`allocate_bps_split`) live cleanly in `src/lib.rs`, avoiding unnecessary module fragmentation while maintaining clear internal separation between validation, fee computation, and pro-rata distribution.
- **Zero External Dependencies**: Relies solely on the Rust standard library (`std::fmt`, `std::error::Error`), minimizing supply-chain surface and build latency.
- **Panic-Free & Float-Free**: `src/lib.rs` contains zero floating-point types/operations (`f32`, `f64`) and forbids `unwrap()`, `expect()`, `panic!`, `unreachable!`, `todo!`, and unchecked slice indexing or division.

---

## 2. Public API & Data Model

All public items in `src/lib.rs` preserve the exact names, fields, visibility, and signatures defined in `spec.md`.

### Constants

```rust
/// Number of basis points in 100% (1 bps = 0.01%).
const BPS_DENOMINATOR: i128 = 10_000;
```

### `FeeTier`

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

impl FeeTier {
    /// Returns the exact basis-point fee rate for this tier.
    #[must_use]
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
    NegativeGross { gross_cents: i128 },
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}
```

`SplitError` implements `std::fmt::Display` and `std::error::Error` with descriptive, context-rich messages:
- `NegativeGross { gross_cents }` -> `"gross_cents must be non-negative, got {gross_cents}"`
- `EmptyWeights` -> `"weights slice must not be empty"`
- `NonPositiveWeight { index, weight }` -> `"weight at index {index} must be positive, got {weight}"`
- `ArithmeticOverflow` -> `"arithmetic overflow during split calculation"`

### Entry-Point Function

```rust
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

---

## 3. Algorithm & Mathematical Invariants

`allocate_bps_split` executes a deterministic, 4-stage pipeline using checked `i128` integer arithmetic.

### Stage 1: Input Validation & Precedence

Inputs are validated in a strict, deterministic order before any arithmetic occurs:

1. **Non-Negative Gross Check**:
   - If `gross_cents < 0`, return `Err(SplitError::NegativeGross { gross_cents })`.
2. **Non-Empty Weights Check**:
   - If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. **Positive Weight Validation**:
   - Iterate over `weights.iter().enumerate()`.
   - For the first `(index, &weight)` where `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })`.
   - Validating all weights for positivity before summing ensures that an invalid weight later in the slice is always reported as `NonPositiveWeight` rather than masked by a summation overflow.
4. **Checked Total Weight Summation**:
   - Accumulate `total_weight: i128` starting at `0` using `checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.
   - Since `weights` is non-empty and every element is `>= 1`, `total_weight >= 1` is guaranteed.

### Stage 2: Exact Basis-Point Fee Calculation

1. Lookup `let bps = tier.bps();` (exact integer in `{0, 3, 10, 20, 35}`).
2. Compute `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?;`.
3. Compute `fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?;` (exact integer division truncating toward zero).
4. Compute `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?;`.

**Invariant**: Because `gross_cents >= 0` and `0 <= bps <= 35 < 10_000`, it holds that `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

### Stage 3: Base Pro-Rata Allocation

1. Preallocate `let mut shares_cents = Vec::with_capacity(weights.len());`.
2. Initialize `let mut allocated_base: i128 = 0;`.
3. For each `&weight` in `weights`:
   - `let numerator = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?;`
   - `let base_share = numerator.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?;`
   - `allocated_base = allocated_base.checked_add(base_share).ok_or(SplitError::ArithmeticOverflow)?;`
   - `shares_cents.push(base_share);`

### Stage 4: Deterministic Prefix Remainder Distribution

1. Compute `let rem = net_cents.checked_sub(allocated_base).ok_or(SplitError::ArithmeticOverflow)?;`.
2. Convert `rem` safely to `usize`: `let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;`.
3. Guard bounds defensively without panicking:
   - If `rem_count > shares_cents.len()`, return `Err(SplitError::ArithmeticOverflow)`.
4. Distribute `+1` cent to each prefix index `0..rem_count` via iterator slicing (no unchecked indexing):
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```
5. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### Mathematical Proof of Bounds & Conservation

Let $N = \text{net\_cents} \ge 0$, $n = \text{weights.len()} \ge 1$, $w_i \ge 1$, and $W = \sum_{i=0}^{n-1} w_i \ge n$.
- For each recipient $i$, exact integer division gives $\text{base}_i = \lfloor \frac{N \cdot w_i}{W} \rfloor$, which satisfies:
  $$\frac{N \cdot w_i}{W} - 1 < \text{base}_i \le \frac{N \cdot w_i}{W}$$
- Summing across all $n$ recipients:
  $$N - n < \sum_{i=0}^{n-1} \text{base}_i \le N$$
- Therefore, the remainder $\text{rem} = N - \sum_{i=0}^{n-1} \text{base}_i$ strictly satisfies:
  $$0 \le \text{rem} < n$$
- Adding `+1` to each of the first $\text{rem}$ entries yields:
  - $\text{shares\_cents.len()} = n$
  - $\forall i,\; \text{shares\_cents}[i] \ge 0$
  - $\sum_{i=0}^{n-1} \text{shares\_cents}[i] = \left(\sum_{i=0}^{n-1} \text{base}_i\right) + \text{rem} = N = \text{net\_cents}$
  - $\text{fee\_cents} + \sum_{i=0}^{n-1} \text{shares\_cents}[i] = \text{fee\_cents} + \text{net\_cents} = \text{gross\_cents}$

### Complexity
- **Time Complexity**: $O(n)$ where $n = \text{weights.len()}$ (three linear passes: validation, base allocation, and at most $n - 1$ remainder increments).
- **Space Complexity**: $O(n)$ for the output `shares_cents` vector; $O(1)$ auxiliary working memory.

---

## 4. Error Handling & Safety Guarantees

| Failure Condition | Returned Error | Panic Risk |
| --- | --- | --- |
| `gross_cents < 0` | `Err(SplitError::NegativeGross { gross_cents })` | None |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` | None |
| Any `weights[i] <= 0` | `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })` | None |
| `sum(weights)` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | None |
| `gross_cents * tier.bps()` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | None |
| `net_cents * weights[i]` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | None |
| Remainder conversion or `+1` overflows | `Err(SplitError::ArithmeticOverflow)` | None |

### Panic-Free Verification Rules
- No `.unwrap()`, `.expect()`, `panic!`, `unreachable!`, `todo!`, or `unimplemented!` in `src/lib.rs`.
- No `[]` indexing on slices or vectors; all accesses use iterators (`.iter()`, `.iter_mut().take(...)`).
- All arithmetic operations use `.checked_add()`, `.checked_sub()`, `.checked_mul()`, and `.checked_div()`.
- Crate-level lint attribute `#![deny(clippy::unwrap_used, clippy::expect_used, clippy::panic)]` MAY be added or verified via code review/tests to reinforce panic-free compliance.

---

## 5. Verification & Integration Test Strategy

Integration tests in `tests/bps_split_test.rs` will exercise the public API exclusively as an external consumer of `bps_split_rs`:

1. **Fee Tier Coverage (REQ-1)**:
   - Verify all five `FeeTier` variants (`Retail = 35`, `Plus = 20`, `Prime = 10`, `Sovereign = 3`, `Internal = 0`) against `gross_cents = 1_000_000` and `weights = &[1]`, plus `FeeTier::bps()` values.
   - Verify sub-10,000 gross amounts where integer truncation produces `fee_cents = 0`.
2. **Exact & Remainder Pro-Rata Splits (REQ-3)**:
   - Retail tier with `gross_cents = 100_000`, `weights = &[1, 3]` -> `fee_cents = 350`, `net_cents = 99_650`, `shares_cents = [24_913, 74_737]`.
   - Single-cent remainder: `gross_cents = 100`, `Internal`, `&[1, 1, 1]` -> `[34, 33, 33]`.
   - Multi-cent remainder: `gross_cents = 101`, `Internal`, `&[1, 1, 1]` -> `[34, 34, 33]`.
   - Asymmetric weights with remainder (e.g., `&[1, 2, 5, 7]`) verifying prefix distribution `0..rem`.
3. **Boundary & Scale Cases (REQ-3, REQ-5)**:
   - Zero gross amount (`gross_cents = 0`, `&[2, 5, 3]`) -> `fee = 0`, `net = 0`, `shares = [0, 0, 0]`.
   - Single recipient (`weights = &[42]`) -> `shares = [net_cents]`.
   - Large `i128` values that fit without overflow (e.g., `gross_cents = 10_000_000_000_000_000_000i128` across multiple weights) verifying conservation.
4. **Validation & Error Paths (REQ-2)**:
   - Negative gross (`-1`, `i128::MIN`) -> `Err(SplitError::NegativeGross { .. })`.
   - Empty weights (`&[]`) -> `Err(SplitError::EmptyWeights)`.
   - Zero weight (`&[10, 0, 5]`) and negative weight (`&[10, -2, 5]`) -> `Err(SplitError::NonPositiveWeight { index: 1, .. })`.
   - Validation precedence (e.g., negative gross with empty weights returns `NegativeGross`; overflowing weights followed by a zero weight returns `NonPositiveWeight`).
   - Overflow cases: `gross_cents = i128::MAX` with `Retail`; `weights = &[i128::MAX, 1]`; `net_cents * weight` overflowing `i128` -> `Err(SplitError::ArithmeticOverflow)`.
   - `Display` and `std::error::Error` trait formatting checks for every `SplitError` variant.
5. **Conservation Invariant Sweep (REQ-3.4)**:
   - Parameterized loop across all 5 tiers, varied gross amounts (including primes and small/large values), and varied weight distributions asserting `shares_cents.len() == weights.len()`, all shares `>= 0`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + net_cents == gross_cents`.
