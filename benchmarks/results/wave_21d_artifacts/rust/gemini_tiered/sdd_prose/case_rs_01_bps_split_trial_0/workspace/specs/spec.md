# Specification: `bps_split_rs` — Exact Basis-Point Fee & Pro-Rata Cent Allocation

## 1. Overview

The `bps_split_rs` Rust crate (Rust 2024 edition) provides deterministic, panic-free, exact integer financial arithmetic for deducting a tier-based basis-point (bps) fee from a gross monetary amount in cents (`i128`) and allocating the resulting net cents across weighted recipients using integer pro-rata division with deterministic prefix remainder distribution. Every cent is strictly conserved with zero floating-point operations.

### Target Crate & File Layout

- **Crate Name:** `bps_split_rs` (`edition = "2024"`)
- **Library Module:** `src/lib.rs`
- **Integration Test Suite:** `tests/bps_split_test.rs`

---

## 2. Exact Public API Signatures

The crate `bps_split_rs` (`src/lib.rs`) SHALL expose the following exact public items:

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, //  3 bps
    Internal,  //  0 bps
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents(i128),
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

### Additional Trait & Method Expectations
- `SplitError` SHALL implement `core::fmt::Display` and `core::error::Error` (or `std::error::Error`) with clear, descriptive error messages.
- `FeeTier` MAY expose a pure helper method `pub const fn bps(self) -> i128` mapping each variant to its exact basis-point integer (`Retail => 35`, `Plus => 20`, `Prime => 10`, `Sovereign => 3`, `Internal => 0`).
- Library code in `src/lib.rs` MUST NOT contain `unwrap()`, `expect()`, `panic!()`, `todo!()`, `unimplemented!()`, or unchecked indexing/arithmetic that can panic at runtime.

---

## 3. Persona User Stories

### US-1: Tiered Basis-Point Fee Deduction
**As a** payments platform engineer,  
**I want** to deduct a tier-specific basis-point fee (`Retail`: 35 bps, `Plus`: 20 bps, `Prime`: 10 bps, `Sovereign`: 3 bps, `Internal`: 0 bps) from a gross cent amount using exact integer arithmetic,  
**so that** fee revenue is computed deterministically with zero floating-point rounding drift.

### US-2: Exact Pro-Rata Split with Strict Cent Conservation
**As a** settlement ledger architect,  
**I want** the post-fee net cents to be split proportionally by positive integer weights with any integer-division remainder distributed as `+1` cent to prefix indices `0 .. rem - 1`,  
**so that** `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` always holds without losing or creating a single cent.

### US-3: Explicit, Panic-Free Validation & Fault Reporting
**As a** reliability engineer integrating `bps_split_rs` into a high-throughput settlement service,  
**I want** invalid inputs (`gross_cents < 0`, empty `weights`, any `weight <= 0`, or `i128` arithmetic overflow) to return a structured `Err(SplitError)` without ever panicking,  
**so that** upstream callers can safely reject malformed requests and preserve service availability.

### US-4: Comprehensive Integration Verification
**As a** QA and compliance reviewer,  
**I want** an integration test suite in `tests/bps_split_test.rs` exercising every fee tier, remainder distribution edge case, conservation invariant, and error path,  
**so that** financial correctness is continuously verified against the public crate API.

---

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Input Validation
- **REQ-VAL-01:** WHEN `allocate_bps_split` is called with `gross_cents < 0`, THE SYSTEM SHALL return `Err(SplitError::NegativeGrossCents(gross_cents))` without performing fee or split calculations.
- **REQ-VAL-02:** WHEN `allocate_bps_split` is called with an empty `weights` slice (`weights.is_empty()`), THE SYSTEM SHALL return `Err(SplitError::EmptyWeights)`.
- **REQ-VAL-03:** WHEN `allocate_bps_split` is called with any element `weights[i] <= 0`, THE SYSTEM SHALL return `Err(SplitError::NonPositiveWeight { index: i, weight: weights[i] })`.
- **REQ-VAL-04:** WHEN intermediate `i128` additions or multiplications (such as `gross_cents * bps`, summing `weights`, or `net_cents * weights[i]`) exceed `i128::MAX`, THE SYSTEM SHALL return `Err(SplitError::ArithmeticOverflow)` rather than overflowing or panicking.

### 4.2 Fee Tier Mapping & Fee Calculation
- **REQ-FEE-01:** THE SYSTEM SHALL map `FeeTier` variants to exact basis-point integer values using a single cohesive lookup/`match`: `FeeTier::Retail => 35`, `FeeTier::Plus => 20`, `FeeTier::Prime => 10`, `FeeTier::Sovereign => 3`, `FeeTier::Internal => 0`.
- **REQ-FEE-02:** WHEN inputs are valid, THE SYSTEM SHALL compute `fee_cents = (gross_cents * bps) / 10_000` using exact checked `i128` integer arithmetic.
- **REQ-FEE-03:** WHEN `fee_cents` has been computed, THE SYSTEM SHALL compute `net_cents = gross_cents - fee_cents`.

### 4.3 Pro-Rata Allocation & Remainder Distribution
- **REQ-SPLIT-01:** WHEN inputs are valid, THE SYSTEM SHALL compute `weight_sum = weights.iter().try_fold(0i128, |acc, &w| acc.checked_add(w))`.
- **REQ-SPLIT-02:** WHEN `weight_sum` is computed, THE SYSTEM SHALL compute each recipient's base share as `base_i = (net_cents * weights[i]) / weight_sum` using exact checked `i128` integer arithmetic.
- **REQ-SPLIT-03:** WHEN all `base_i` values are computed, THE SYSTEM SHALL compute `rem = net_cents - sum(base_i)` where `0 <= rem < weights.len() as i128`.
- **REQ-SPLIT-04:** WHEN `rem > 0`, THE SYSTEM SHALL add `+1` cent to each prefix index `i` in `0 .. rem` (i.e., indices `0` through `rem - 1` inclusive) so that `shares_cents[i] = base_i + 1` for `i < rem` and `shares_cents[i] = base_i` for `i >= rem`.
- **REQ-SPLIT-05:** THE SYSTEM SHALL guarantee that `shares_cents.len() == weights.len()`, `shares_cents.iter().sum::<i128>() == net_cents`, and `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents` for every `Ok(SplitAllocation)` result.

### 4.4 Engineering & Safety Constraints
- **REQ-SAFE-01:** THE SYSTEM SHALL NOT use floating-point types (`f32`, `f64`) anywhere in `src/lib.rs`.
- **REQ-SAFE-02:** THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!()` anywhere in `src/lib.rs`.
- **REQ-SAFE-03:** THE SYSTEM SHALL target Rust 2024 edition and expose all unit/integration verification tests in `tests/bps_split_test.rs`.

---

## 5. Acceptance Scenarios

#### Scenario: Retail tier fee with prefix remainder distribution across equal weights
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Retail` (35 bps), and `weights = &[1, 1, 1]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])` is called
- **THEN** the function returns `Ok(SplitAllocation)` with:
  - `fee_cents == 35` (`(10_000 * 35) / 10_000`)
  - `net_cents == 9_965` (`10_000 - 35`)
  - base shares `[3_321, 3_321, 3_321]` with `rem == 2`
  - `shares_cents == vec![3_322, 3_322, 3_321]` (prefix indices `0..=1` receive `+1`)
  - `fee_cents + shares_cents.iter().sum::<i128>() == 10_000`

#### Scenario: All five FeeTier basis-point rates compute exact integer fees
- **GIVEN** `gross_cents = 100_000` and `weights = &[1]`
- **WHEN** `allocate_bps_split` is called for each `FeeTier` variant
- **THEN** the results are:
  - `FeeTier::Retail` -> `fee_cents == 350`, `net_cents == 99_650`, `shares_cents == vec![99_650]`
  - `FeeTier::Plus` -> `fee_cents == 200`, `net_cents == 99_800`, `shares_cents == vec![99_800]`
  - `FeeTier::Prime` -> `fee_cents == 100`, `net_cents == 99_900`, `shares_cents == vec![99_900]`
  - `FeeTier::Sovereign` -> `fee_cents == 30`, `net_cents == 99_970`, `shares_cents == vec![99_970]`
  - `FeeTier::Internal` -> `fee_cents == 0`, `net_cents == 100_000`, `shares_cents == vec![100_000]`

#### Scenario: Uneven weights with exact division (zero remainder)
- **GIVEN** `gross_cents = 1_000`, `tier = FeeTier::Internal` (0 bps), and `weights = &[1, 3, 6]`
- **WHEN** `allocate_bps_split(1_000, FeeTier::Internal, &[1, 3, 6])` is called
- **THEN** the function returns `Ok(SplitAllocation)` with:
  - `fee_cents == 0`
  - `net_cents == 1_000`
  - `shares_cents == vec![100, 300, 600]`
  - `fee_cents + shares_cents.iter().sum::<i128>() == 1_000`

#### Scenario: Sub-basis-point fee truncation on small gross amount
- **GIVEN** `gross_cents = 100`, `tier = FeeTier::Retail` (35 bps), and `weights = &[2, 5]`
- **WHEN** `allocate_bps_split(100, FeeTier::Retail, &[2, 5])` is called
- **THEN** the function returns `Ok(SplitAllocation)` with:
  - `fee_cents == 0` (`(100 * 35) / 10_000 == 0`)
  - `net_cents == 100`
  - base shares `[28, 71]`, `rem == 1`
  - `shares_cents == vec![29, 71]` (index `0` receives `+1`)
  - `fee_cents + shares_cents.iter().sum::<i128>() == 100`

#### Scenario: Zero gross cents with valid weights
- **GIVEN** `gross_cents = 0`, `tier = FeeTier::Prime`, and `weights = &[10, 20, 30]`
- **WHEN** `allocate_bps_split(0, FeeTier::Prime, &[10, 20, 30])` is called
- **THEN** the function returns `Ok(SplitAllocation)` with `fee_cents == 0`, `net_cents == 0`, and `shares_cents == vec![0, 0, 0]`

#### Scenario: Negative gross cents rejected
- **GIVEN** `gross_cents = -1`, `tier = FeeTier::Retail`, and `weights = &[1, 2]`
- **WHEN** `allocate_bps_split(-1, FeeTier::Retail, &[1, 2])` is called
- **THEN** the function returns `Err(SplitError::NegativeGrossCents(-1))`

#### Scenario: Empty weights slice rejected
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Plus`, and `weights = &[]`
- **WHEN** `allocate_bps_split(10_000, FeeTier::Plus, &[])` is called
- **THEN** the function returns `Err(SplitError::EmptyWeights)`

#### Scenario: Zero or negative weight rejected
- **GIVEN** `gross_cents = 10_000`, `tier = FeeTier::Sovereign`, and `weights = &[5, 0, 3]` (or `&[5, -2, 3]`)
- **WHEN** `allocate_bps_split` is called
- **THEN** the function returns `Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })` (or `weight: -2`)

#### Scenario: Overflow-safe handling of extreme i128 values
- **GIVEN** `gross_cents = i128::MAX`, `tier = FeeTier::Retail`, and `weights = &[1, 1]` (or `weights = &[i128::MAX, 1]`)
- **WHEN** `allocate_bps_split` is called
- **THEN** the function does not panic and returns `Err(SplitError::ArithmeticOverflow)`
