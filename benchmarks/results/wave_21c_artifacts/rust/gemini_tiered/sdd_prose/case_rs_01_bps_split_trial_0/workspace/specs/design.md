# Design Document: `bps_split_rs`

## 1. Architecture & Crate Layout

`bps_split_rs` is a zero-dependency Rust 2024 library crate focused on exact basis-point fee calculation and deterministic pro-rata cent allocation.

```
bps_split_rs/
├── Cargo.toml               # edition = "2024", no runtime dependencies
├── src/
│   └── lib.rs               # Public API types, error definitions, fee lookup, and split engine
└── tests/
    └── bps_split_test.rs    # Integration test suite covering all requirements and invariants
```

### Design Principles
- **Zero Floating-Point Arithmetic**: All calculations use `i128` integer arithmetic exclusively (`f32`/`f64` are forbidden).
- **Panic-Free Library Code**: All arithmetic uses checked operations (`checked_mul`, `checked_div`, `checked_add`, `checked_sub`) and slice iteration uses safe iterators (`.iter()`, `.iter_mut().take(...)`). `unwrap()`, `expect()`, and `panic!()` are never called in `src/lib.rs`.
- **Single Cohesive Responsibility**: `src/lib.rs` encapsulates domain types (`FeeTier`, `SplitAllocation`, `SplitError`), tier-to-bps resolution, and the `allocate_bps_split` computation pipeline.

---

## 2. Public API & Type Definitions

All public symbols reside at the crate root (`src/lib.rs`) and match `spec.md` verbatim:

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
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

### Internal Constants & Lookup Table

```rust
const BPS_DENOMINATOR: i128 = 10_000;

const FEE_TIER_BPS: [(FeeTier, i128); 5] = [
    (FeeTier::Retail, 35),
    (FeeTier::Plus, 20),
    (FeeTier::Prime, 10),
    (FeeTier::Sovereign, 3),
    (FeeTier::Internal, 0),
];
```

An internal helper `fn tier_bps(tier: FeeTier) -> i128` resolves the basis-point rate from `FeeTier` deterministically:
- `FeeTier::Retail => 35`
- `FeeTier::Plus => 20`
- `FeeTier::Prime => 10`
- `FeeTier::Sovereign => 3`
- `FeeTier::Internal => 0`

Using an exhaustive `match` backed by the named constants guarantees compile-time exhaustiveness if variants change while compiling to a direct constant lookup.

---

## 3. Core Algorithm (`allocate_bps_split`)

The algorithm executes in four sequential stages, failing fast with `Err(SplitError)` on any validation or overflow condition.

### Stage 1: Input Validation & Weight Summation
1. Reject negative gross amounts:
   - If `gross_cents < 0`, return `Err(SplitError::NegativeGross { gross_cents })`.
2. Reject empty weight slices:
   - If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. Validate each weight and accumulate `total_weight: i128 = 0`:
   - Iterate `(index, &weight)` over `weights.iter().enumerate()`:
     - If `weight <= 0`, return `Err(SplitError::NonPositiveWeight { index, weight })` immediately (preserving first-offending-index semantics).
     - Update `total_weight = total_weight.checked_add(weight).ok_or(SplitError::ArithmeticOverflow)?`.

### Stage 2: Basis-Point Fee Deduction
1. Resolve `bps = tier_bps(tier)`.
2. Compute `fee_numerator = gross_cents.checked_mul(bps).ok_or(SplitError::ArithmeticOverflow)?`.
3. Compute `fee_cents = fee_numerator.checked_div(BPS_DENOMINATOR).ok_or(SplitError::ArithmeticOverflow)?`.
   - Because `gross_cents >= 0` and `bps >= 0`, integer division truncates toward zero, matching `(gross_cents * bps) / 10_000`.
4. Compute `net_cents = gross_cents.checked_sub(fee_cents).ok_or(SplitError::ArithmeticOverflow)?`.

### Stage 3: Base Pro-Rata Allocation
1. Allocate `let mut shares_cents = Vec::with_capacity(weights.len());` and initialize `let mut base_sum: i128 = 0;`.
2. For each `&weight` in `weights`:
   - `numerator = net_cents.checked_mul(weight).ok_or(SplitError::ArithmeticOverflow)?`
   - `base = numerator.checked_div(total_weight).ok_or(SplitError::ArithmeticOverflow)?`
   - `base_sum = base_sum.checked_add(base).ok_or(SplitError::ArithmeticOverflow)?`
   - `shares_cents.push(base)`

### Stage 4: Deterministic Remainder Distribution
1. Compute `rem = net_cents.checked_sub(base_sum).ok_or(SplitError::ArithmeticOverflow)?`.
2. Convert `rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?`.
3. Distribute `+1` cent to each prefix index `0..rem_count`:
   ```rust
   for share in shares_cents.iter_mut().take(rem_count) {
       *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
   }
   ```
4. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### Mathematical Invariants & Complexity
- **Remainder Bound**: Since each `base_i = floor(net_cents * w_i / total_weight)` satisfies `0 <= (net_cents * w_i / total_weight) - base_i < 1`, summing over all `n = weights.len()` terms yields `0 <= rem < n`. Thus `rem_count` is strictly less than `shares_cents.len()`, and `.take(rem_count)` updates exactly `rem` elements.
- **Cent Conservation**:
  - `shares_cents.iter().sum::<i128>() == base_sum + rem == net_cents`.
  - `fee_cents + net_cents == gross_cents`.
- **Time Complexity**: $O(n)$ where $n = \text{weights.len()}$.
- **Space Complexity**: $O(n)$ for the output `shares_cents` vector.

---

## 4. Error Handling & Trait Implementations

`SplitError` implements `std::fmt::Display` and `std::error::Error`:

| Variant | Trigger Condition | `Display` Message |
| --- | --- | --- |
| `NegativeGross { gross_cents }` | `gross_cents < 0` | `"gross_cents must be non-negative, got {gross_cents}"` |
| `EmptyWeights` | `weights.is_empty()` | `"weights must not be empty"` |
| `NonPositiveWeight { index, weight }` | First `weights[index] <= 0` | `"weight at index {index} must be positive, got {weight}"` |
| `ArithmeticOverflow` | Any checked `i128` op or `usize::try_from` fails | `"arithmetic overflow during split calculation"` |

### Validation Precedence
1. `NegativeGross` is checked before `weights` inspection.
2. `EmptyWeights` is checked before element iteration.
3. `NonPositiveWeight` is checked left-to-right during weight summation; if an earlier weight overflows `total_weight` before a later invalid weight, `ArithmeticOverflow` is returned on the overflowing addition.

---

## 5. Verification Strategy (`tests/bps_split_test.rs`)

Integration tests will validate all requirements and acceptance scenarios from `spec.md`:

1. **Tier Coverage**:
   - `FeeTier::Retail` (35 bps): `gross = 100_000`, `weights = &[1, 1]` -> `fee = 350`, `net = 99_650`, `shares = [49_825, 49_825]`.
   - `FeeTier::Plus` (20 bps): `gross = 10_000`, `weights = &[1, 1, 1]` -> `fee = 20`, `net = 9_980`, `shares = [3_327, 3_327, 3_326]`.
   - `FeeTier::Prime` (10 bps): `gross = 1_000_000`, `weights = &[3, 7]` -> `fee = 1_000`, `net = 999_000`, `shares = [299_700, 699_300]`.
   - `FeeTier::Sovereign` (3 bps): `gross = 1_000_000`, `weights = &[3, 7]` -> `fee = 300`, `net = 999_700`, `shares = [299_910, 699_790]`.
   - `FeeTier::Internal` (0 bps): `gross = 100`, `weights = &[1, 1, 1]` -> `fee = 0`, `net = 100`, `shares = [34, 33, 33]`.
2. **Edge Cases**:
   - `gross_cents = 0` yields zero fee, zero net, and all-zero shares.
   - Single-recipient weight (`&[42]`) assigns full `net_cents` to index `0`.
   - Non-uniform weights producing multi-cent remainders verify `+1` distribution strictly to `0..rem`.
3. **Error Handling**:
   - `NegativeGross { gross_cents: -1 }`.
   - `EmptyWeights` for `&[]`.
   - `NonPositiveWeight` for zero (`&[5, 0, 2]`) and negative (`&[5, -3]`) weights, confirming first invalid index reporting.
   - `ArithmeticOverflow` for `gross_cents = i128::MAX` with `FeeTier::Retail`, weight sum overflow (`&[i128::MAX, 1]`), and `net_cents * weight` overflow (`gross = i128::MAX / 2`, `Internal`, `&[3, 1]`).
   - `Display` formatting and `std::error::Error` trait object compatibility (`&dyn std::error::Error`).
4. **Conservation Invariant Helper**:
   - Every success test asserts `allocation.shares_cents.len() == weights.len()`, `allocation.shares_cents.iter().sum::<i128>() == allocation.net_cents`, and `allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>() == gross_cents`.
