# Design Specification: `bps_split_rs`

## 1. Module Architecture & Crate Layout

`bps_split_rs` is a standalone Rust library crate targeting the **2024 edition** (`edition = "2024"` in `Cargo.toml`) with zero external runtime dependencies.

```
bps_split_rs/
├── Cargo.toml
├── src/
│   └── lib.rs              # Public types, error enum, bps lookup, and allocate_bps_split
└── tests/
    └── bps_split_test.rs   # Integration test suite (#[test]) covering all scenarios
```

### Design Principles
- **Zero-Panic Guarantee**: No `unwrap()`, `expect()`, `panic!`, or out-of-bounds indexing anywhere in `src/lib.rs`.
- **Exact Integer Arithmetic**: All monetary values and weights use `i128` exclusively; floating-point types (`f32`, `f64`) are strictly forbidden.
- **Strict Conservation**: Every cent of `gross_cents` is accounted for in `fee_cents + shares_cents.iter().sum::<i128>()`.

---

## 2. Public Types, Enums, and Function Signatures

All public items are exported directly from `src/lib.rs`.

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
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
    NegativeGrossCents,
    EmptyWeights,
    NonPositiveWeight,
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError>
```

### Basis-Point Resolution Table

Implemented via an exhaustive `match` in a private helper `fn tier_bps(tier: FeeTier) -> i128`:

| `FeeTier` Variant | Basis Points (`bps`) |
| --- | --- |
| `FeeTier::Retail` | `35` |
| `FeeTier::Plus` | `20` |
| `FeeTier::Prime` | `10` |
| `FeeTier::Sovereign` | `3` |
| `FeeTier::Internal` | `0` |

---

## 3. Algorithms & Data Flow

### Step 1: Input Validation
Inputs are validated in deterministic order before any allocation or arithmetic:
1. If `gross_cents < 0`, return `Err(SplitError::NegativeGrossCents)`.
2. If `weights.is_empty()`, return `Err(SplitError::EmptyWeights)`.
3. Iterate over `weights`, accumulating `total_weight`: if any `w <= 0`, return `Err(SplitError::NonPositiveWeight)` immediately.

### Step 2: Basis-Point Fee & Net Calculation
Let `bps = tier_bps(tier)` and `BPS_DENOMINATOR: i128 = 10_000`:
- `fee_cents = (gross_cents * bps) / BPS_DENOMINATOR`
- `net_cents = gross_cents - fee_cents`

Because `0 <= bps <= 35 < 10_000` and `gross_cents >= 0`, integer division truncates toward zero, ensuring `0 <= fee_cents <= gross_cents` and `0 <= net_cents <= gross_cents`.

### Step 3: Pro-Rata Weighted Split & Prefix Remainder Distribution
1. Allocate `shares_cents` with capacity `weights.len()`.
2. Track `allocated_sum: i128 = 0`.
3. For each `&w` in `weights`:
   - `base = (net_cents * w) / total_weight`
   - Push `base` into `shares_cents`.
   - Add `base` to `allocated_sum`.
4. Compute remainder: `rem = net_cents - allocated_sum`.
   - Mathematical bound: Since each `base_i = floor(net_cents * w_i / total_weight)` and `sum(w_i) == total_weight`, `0 <= rem < weights.len() as i128`.
5. Distribute `rem` deterministically to the prefix recipients without unchecked indexing:
   ```rust
   for share in shares_cents.iter_mut().take(rem as usize) {
       *share += 1;
   }
   ```
6. Return `Ok(SplitAllocation { fee_cents, net_cents, shares_cents })`.

### Invariants Guaranteed
- `shares_cents.len() == weights.len()`
- `shares_cents.iter().sum::<i128>() == net_cents`
- `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`

---

## 4. Error Handling Behavior

| Condition | Returned `Err` Variant | Notes |
| --- | --- | --- |
| `gross_cents < 0` | `SplitError::NegativeGrossCents` | Checked first; prevents negative fee/net amounts. |
| `weights.is_empty()` | `SplitError::EmptyWeights` | Checked second; prevents division by zero (`total_weight == 0`). |
| Any `w <= 0` in `weights` | `SplitError::NonPositiveWeight` | Checked third; prevents zero/negative shares or cancelling weights. |

---

## 5. Verification Plan (`tests/bps_split_test.rs`)

Integration tests will use `#[test]` functions importing `bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split}` to verify:
- Retail fee split with exact division and prefix remainder (`10_000`, `Retail`, `&[1, 1]` -> `fee: 35, net: 9_965, shares: [4_983, 4_982]`).
- Internal tier (`0` bps) uneven split (`10`, `Internal`, `&[1, 1, 1]` -> `fee: 0, net: 10, shares: [4, 3, 3]`).
- All five `FeeTier` basis-point rates against `100_000` gross cents.
- Zero gross cents (`0`, `Plus`, `&[2, 3]` -> `fee: 0, net: 0, shares: [0, 0]`).
- Error variants for negative `gross_cents`, empty `weights`, and zero/negative weights.
- Conservation invariant (`fee_cents + sum(shares_cents) == gross_cents`) across varied weights and remainders.
