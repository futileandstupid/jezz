# Design: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Architecture & Crate Layout

`bps_split_rs` is a zero-dependency Rust 2024 library crate organized around a single cohesive library module and an external integration test suite.

```
bps_split_rs/
├── Cargo.toml               # Crate manifest (edition = "2024", no external dependencies)
├── src/
│   └── lib.rs               # Public domain types, error types, and allocation algorithm
└── tests/
    └── bps_split_test.rs    # Integration tests covering all requirements and edge cases
```

### Design Principles
- **Zero floating-point arithmetic**: All monetary amounts, basis points, and weights use exact signed 128-bit integers (`i128`).
- **Panic-free library code**: `src/lib.rs` forbids `unwrap()`, `expect()`, `panic!`, `unreachable!`, and unchecked slice indexing. Every fallible arithmetic operation uses checked methods (`checked_mul`, `checked_add`, `checked_sub`) and `usize::try_from`, returning `Err(SplitError::ArithmeticOverflow)` on overflow.
- **Single cohesive responsibility**: `FeeTier` encapsulates tier-to-bps lookup, `SplitAllocation` holds the immutable result, `SplitError` enumerates all domain failure modes, and `allocate_bps_split` orchestrates validation and exact cent allocation.

---

## 2. Public API & Data Model (`src/lib.rs`)

### Constants

```rust
const BPS_DENOMINATOR: i128 = 10_000;
```

### Types & Traits

```rust
use std::error::Error;
use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, // 3 bps
    Internal,  // 0 bps
}

impl FeeTier {
    /// Returns the exact integer basis-point fee rate for this tier.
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

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossCents { gross_cents } => {
                write!(f, "gross_cents must be non-negative, got {gross_cents}")
            }
            Self::EmptyWeights => write!(f, "weights slice must not be empty"),
            Self::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            Self::ArithmeticOverflow => write!(f, "arithmetic overflow during bps split calculation"),
        }
    }
}

impl Error for SplitError {}
```

### Entry Point Signature

```rust
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

---

## 3. Algorithm & Control Flow

`allocate_bps_split` executes in four deterministic stages:

### Stage 1: Input Validation & Total Weight Aggregation
1. Reject negative gross amounts:
   - If `gross_cents < 0`, return `Err(SplitError::NegativeGrossCents { gross_cents })`.
2. Reject empty weight slices:
   - If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. Validate each weight and sum `total_weight` in a single pass (`for (index, &weight) in weights.iter().enumerate()`):
   - If `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })`.
   - Update `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.

*Postcondition*: `gross_cents >= 0`, `weights.len() >= 1`, every `weights[i] >= 1`, and `total_weight >= 1`.

Note that validation runs even when `gross_cents == 0`, ensuring invalid `weights` are never silently accepted.

### Stage 2: Exact Basis-Point Fee & Net Calculation
1. Look up `bps = tier.bps()` (exact integer in `{0, 3, 10, 20, 35}`).
2. Compute `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`.
3. Compute `fee_cents = fee_numerator / BPS_DENOMINATOR` (truncating integer division toward zero; since `fee_numerator >= 0` and `BPS_DENOMINATOR == 10_000 > 0`, division cannot panic or overflow).
4. Compute `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`.

*Postcondition*: `0 <= fee_cents <= gross_cents`, `0 <= net_cents <= gross_cents`, and `fee_cents + net_cents == gross_cents`.

### Stage 3: Pro-Rata Base Share Calculation
1. Preallocate `let mut shares_cents = Vec::with_capacity(weights.len());` and `let mut base_sum: i128 = 0;`.
2. For each `&weight` in `weights`:
   - `weighted_net = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?`
   - `base_share = weighted_net / total_weight` (safe because `total_weight >= 1` and `weighted_net >= 0`).
   - `base_sum = base_sum.checked_add(base_share).ok_or(SplitError::ArithmeticOverflow)?`
   - `shares_cents.push(base_share)`

### Stage 4: Remainder Prefix Distribution
1. Compute `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. Convert `rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?`.
3. Distribute `+1` cent to each of the first `rem_count` recipients using iterator slicing (zero unchecked indexing):
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```
4. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### Mathematical Invariants & Proof Sketch
- **Bounded remainder**: For each recipient $i$, $\text{base}_i = \lfloor \frac{\text{net} \cdot w_i}{W} \rfloor$ satisfies $0 \le \frac{\text{net} \cdot w_i}{W} - \text{base}_i < 1$. Summing over $n = \text{weights.len()}$ recipients gives:
  $$0 \le \text{net} - \sum_{i=0}^{n-1} \text{base}_i < n$$
  Therefore $0 \le \text{rem} < n$, so `rem_count < shares_cents.len()` always holds, and `take(rem_count)` adds exactly `rem` cents.
- **Strict cent conservation**:
  - $\sum_{i=0}^{n-1} \text{shares\_cents}[i] = \text{base\_sum} + \text{rem} = \text{net\_cents}$
  - $\text{fee\_cents} + \sum_{i=0}^{n-1} \text{shares\_cents}[i] = \text{fee\_cents} + \text{net\_cents} = \text{gross\_cents}$
- **Zero gross handling**: When `gross_cents == 0`, `fee_cents == 0`, `net_cents == 0`, every `base_share == 0`, `rem == 0`, yielding `shares_cents == vec![0; weights.len()]`.

### Complexity
- **Time**: $O(n)$ where $n = \text{weights.len()}$ (two linear passes over `weights` plus a prefix pass of at most $n - 1$ elements).
- **Space**: $O(n)$ for `shares_cents`, with a single heap allocation via `Vec::with_capacity(n)`.

---

## 4. Error Handling Matrix

| Condition | Returned Error | Evaluation Order |
| --- | --- | --- |
| `gross_cents < 0` | `Err(SplitError::NegativeGrossCents { gross_cents })` | 1st |
| `weights.is_empty()` | `Err(SplitError::EmptyWeights)` | 2nd |
| First `i` with `weights[i] <= 0` | `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })` | 3rd |
| `sum(weights)` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | 3rd (during pass) |
| `gross_cents * tier.bps()` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | 4th |
| `net_cents * weights[i]` overflows `i128` | `Err(SplitError::ArithmeticOverflow)` | 5th |
| Any checked add/sub or `usize::try_from` fails | `Err(SplitError::ArithmeticOverflow)` | 5th–6th |

---

## 5. Verification Strategy (`tests/bps_split_test.rs`)

Integration tests will validate the public crate API from the caller's perspective:
1. **Fee Tier Schedule**: Verify `FeeTier::bps()` and `allocate_bps_split` for all 5 tiers (`Retail`, `Plus`, `Prime`, `Sovereign`, `Internal`) at `gross_cents = 100_000`. Also verify trait derives (`Debug`, `Clone`, `Copy`, `PartialEq`, `Eq`, `Hash`).
2. **Remainder Prefix Distribution**: Verify `gross_cents = 10_000`, `FeeTier::Retail`, `weights = &[1, 1, 1]` -> `fee_cents = 35`, `net_cents = 9_965`, `shares_cents = [3_322, 3_322, 3_321]`, and `rem == 0` exact division (`weights = &[1, 3, 6]`).
3. **Boundary & Small Values**: Verify `gross_cents = 0` (`shares_cents = [0, 0]`), small gross amounts where fee truncates to zero (`gross_cents = 5`, `FeeTier::Retail`, `weights = &[1, 2, 3]` -> `shares_cents = [1, 2, 2]`), and single-recipient allocations.
4. **Input Validation Errors**: Verify `NegativeGrossCents`, `EmptyWeights`, `NonPositiveWeight` (both `0` and negative weights, verifying exact `index` and `weight`), and validation precedence (e.g., negative gross with empty weights returns `NegativeGrossCents`).
5. **Overflow Protection**: Verify `Err(SplitError::ArithmeticOverflow)` without panicking for:
   - Fee multiplication overflow (`gross_cents = i128::MAX`, `FeeTier::Retail`, `weights = &[1]`).
   - Weight sum overflow (`weights = &[i128::MAX, 1]`).
   - Pro-rata multiplication overflow (`gross_cents = i128::MAX`, `FeeTier::Internal`, `weights = &[2, 2]`).
6. **Error Trait Compliance**: Verify `Display` formatting and `std::error::Error` trait object coercion for every `SplitError` variant.
7. **Conservation Property Check**: Loop over a matrix of `gross_cents`, all `FeeTier` variants, and varied weight slices to assert `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`, `shares_cents.iter().sum::<i128>() == net_cents`, and `shares_cents.len() == weights.len()`.
