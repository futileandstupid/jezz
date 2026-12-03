# Design Document: Basis-Point Fee Deduction and Pro-Rata Cent Split (`bpssplit`)

## 1. Architecture & Package Layout

The `bpssplit` package is a self-contained, zero-dependency Go 1.24+ library responsible for deducting a tier-based basis-point fee from a gross monetary amount in integer cents and splitting the net amount pro-rata across weighted recipients using exact `int64` arithmetic.

### File Structure

- `bpssplit/allocator.go` — Public types, tier constants, package-level basis-point lookup table, sentinel errors, and `AllocateBpsSplit` implementation.
- `bpssplit/allocator_test.go` — Unit test suite (`package bpssplit`) covering all fee tiers, exact cent conservation, prefix remainder distribution, boundary cases, and all error paths.

### Design Principles

- **Exact Integer Arithmetic (Article III):** All fee and pro-rata calculations use `int64` integer division and subtraction exclusively; no `float32` or `float64` values or conversions are permitted anywhere in the package.
- **Lookup Table over Branching (Article VI):** Fee tier basis-point rates are resolved via a package-private `map[FeeTier]int64` lookup table (`tierBpsRates`) rather than `if/else` or `switch` chains.
- **Single Cohesive Responsibility (Article VI):** All exported symbols belong directly to the fee-deduction and pro-rata split domain with no extraneous helpers or stateful abstractions.
- **Explicit Error Handling (Article II & V):** Every invalid input returns a zero `SplitAllocation{}` and a descriptive wrapped sentinel `error`. No errors are ignored.

---

## 2. Public API Definitions

All exported identifiers in `bpssplit/allocator.go` match `spec.md` verbatim:

```go
package bpssplit

import (
	"errors"
	"fmt"
)

const bpsDenominator int64 = 10_000

// FeeTier identifies the fee schedule tier applied to a gross cent amount.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown after fee deduction and pro-rata splitting.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier basis-point fee from grossCents and distributes
// the remaining net cents across recipients proportionally to weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

### Internal Lookup Table

```go
var tierBpsRates = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}
```

This satisfies **REQ-001** in O(1) time and cleanly distinguishes known tiers (including `TierInternal` with `0` bps) from unknown tiers using the two-value map lookup `bps, ok := tierBpsRates[tier]`.

---

## 3. Algorithm Design

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` executes in four sequential stages:

### Stage 1: Input Validation (Fail-Fast)

Validation runs before any allocation or arithmetic so invalid calls return `SplitAllocation{}, err` immediately:

1. **Gross amount check (REQ-005):** If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("%w: got %d", ErrNegativeGrossCents, grossCents)`.
2. **Tier lookup (REQ-001, REQ-006):** Look up `bps, ok := tierBpsRates[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("%w: %q", ErrUnknownFeeTier, tier)`.
3. **Weights non-empty check (REQ-007):** If `len(weights) == 0` (covers both `nil` and empty slice `[]int64{}`), return `SplitAllocation{}, ErrEmptyWeights`.
4. **Positive weights & total weight accumulation (REQ-008):** Iterate over `i, w := range weights`:
   - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("%w: index %d has value %d", ErrNonPositiveWeight, i, w)`.
   - Accumulate `totalWeight += w`.

### Stage 2: Exact Fee & Net Computation (REQ-002, REQ-009)

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

- Because `grossCents >= 0` and `0 <= bps <= 35 < 10_000`, Go's truncating integer division matches floor division (`0 <= feeCents <= grossCents`), guaranteeing `0 <= netCents <= grossCents`.
- When `grossCents == 0`, `feeCents == 0` and `netCents == 0`.

### Stage 3: Pro-Rata Base Share Calculation (REQ-003)

Allocate `shares := make([]int64, len(weights))` and initialize `var allocated int64`:

```go
for i, w := range weights {
	base := (netCents * w) / totalWeight
	shares[i] = base
	allocated += base
}
```

- Because `netCents >= 0`, `w > 0`, and `totalWeight = sum(weights) >= w`, each `base >= 0` and `sum(base) <= netCents`.
- When `netCents == 0` (including `grossCents == 0`), every `shares[i]` is `0` and `allocated == 0` (**REQ-009**).

### Stage 4: Prefix Remainder Distribution (REQ-003, REQ-004)

```go
rem := netCents - allocated
for i := int64(0); i < rem; i++ {
	shares[i]++
}
```

#### Remainder Bound Proof

For each `i`, let `netCents * weights[i] = base[i] * totalWeight + r[i]` where `0 <= r[i] < totalWeight`. Summing over all `n = len(weights)` recipients:

- `netCents * totalWeight = (sum(base)) * totalWeight + sum(r[i])`
- `rem = netCents - sum(base) = sum(r[i]) / totalWeight`
- Since `0 <= r[i] <= totalWeight - 1`, we have `0 <= sum(r[i]) <= n * (totalWeight - 1) < n * totalWeight`.
- Therefore `0 <= rem < n = len(weights)`, guaranteeing `shares[i]` is always in-bounds for `0 <= i < rem`.

#### Conservation Invariant (REQ-004)

After distributing `rem` cents across indices `0 .. rem-1`:

- `sum(shares) == allocated + rem == netCents`
- `feeCents + sum(shares) == feeCents + netCents == grossCents`
- `len(shares) == len(weights)`

Return:

```go
return SplitAllocation{
	FeeCents:    feeCents,
	NetCents:    netCents,
	SharesCents: shares,
}, nil
```

### Complexity

- **Time Complexity:** O(N) where `N = len(weights)` (two linear passes over `weights`, plus at most `N - 1` increments for remainder distribution).
- **Space Complexity:** O(N) for the returned `SharesCents` slice; O(1) auxiliary space.

---

## 4. Error-Handling Behavior

Sentinel errors are defined at package level (exported or unexported; using exported `Err*` sentinel errors wrapped via `fmt.Errorf("%w: ...")` supports both `errors.Is` inspection and human-readable diagnostics without violating the normative API contract):

| Condition | Requirement | Sentinel Error | Returned `SplitAllocation` |
| --- | --- | --- | --- |
| `grossCents < 0` | REQ-005 | `ErrNegativeGrossCents` (`"grossCents must be non-negative"`) | `SplitAllocation{}` (zero value) |
| `tier` not in `tierBpsRates` | REQ-006 | `ErrUnknownFeeTier` (`"unknown fee tier"`) | `SplitAllocation{}` (zero value) |
| `weights == nil` or `len(weights) == 0` | REQ-007 | `ErrEmptyWeights` (`"weights must not be empty"`) | `SplitAllocation{}` (zero value) |
| Any `weights[i] <= 0` | REQ-008 | `ErrNonPositiveWeight` (`"weights must all be positive"`) | `SplitAllocation{}` (zero value) |

### Validation Precedence

Validation checks execute in deterministic order: `grossCents < 0` -> unknown `tier` -> empty `weights` -> non-positive element in `weights`. Every error path returns the exact zero value `SplitAllocation{}` (with `FeeCents: 0`, `NetCents: 0`, `SharesCents: nil`) and a non-nil descriptive error.

### Input Immutability

`AllocateBpsSplit` never mutates the caller's `weights` slice and always allocates a fresh `SharesCents` slice.

---

## 5. Verification Strategy (`bpssplit/allocator_test.go`)

To satisfy **REQ-010**, `bpssplit/allocator_test.go` will use table-driven tests and property checks run via `go test ./...`:

1. **All Fee Tiers & Acceptance Scenarios:**
   - `TierRetail` (35 bps): `grossCents = 10000`, `weights = []int64{1, 1, 1}` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = [3322, 3322, 3321]`.
   - `TierPlus` (20 bps): non-zero gross and zero gross (`grossCents = 0`, `weights = [2, 3]` -> `FeeCents = 0`, `NetCents = 0`, `SharesCents = [0, 0]`).
   - `TierPrime` (10 bps): `grossCents = 100000`, `weights = []int64{1, 3}` -> `FeeCents = 100`, `NetCents = 99900`, `SharesCents = [24975, 74925]`.
   - `TierSovereign` (3 bps): `grossCents = 10000`, `weights = []int64{1}` -> `FeeCents = 3`, `NetCents = 9997`, `SharesCents = [9997]`.
   - `TierInternal` (0 bps): `grossCents = 50000`, `weights = []int64{2, 3, 5}` -> `FeeCents = 0`, `NetCents = 50000`, `SharesCents = [10000, 15000, 25000]`.
2. **Boundary & Remainder Distribution Cases:**
   - Small gross with integer floor truncation (`grossCents = 250`, `TierRetail`, `weights = [1, 2]` -> `FeeCents = 0`, `NetCents = 250`, `SharesCents = [84, 166]`).
   - Remainder `rem = len(weights) - 1` (e.g., `grossCents = 99`, `TierInternal`, `weights = [1, 1, 1, 1]` -> `[25, 25, 25, 24]`).
   - Single-cent gross (`grossCents = 1`) across multiple weights (`[1, 1, 1]` -> `[1, 0, 0]`).
   - Large gross amounts ensuring `int64` accuracy without floating-point precision loss.
3. **Conservation Invariant Sweep:**
   - Loop across all five tiers, varied gross amounts (`0`, `1`, `7`, `250`, `9999`, `10000`, `123456789`), and varied weight vectors asserting `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
4. **Error Paths:**
   - Negative `grossCents` (`-1`, `-10000`).
   - Unknown `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`, `FeeTier("RETAIL")`).
   - Empty (`[]int64{}`) and `nil` `weights`.
   - Zero and negative weight elements (`[]int64{5, 0}`, `[]int64{5, -2}`, `[]int64{0}`).
   - Verify every error case returns a zero `SplitAllocation{}` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`) and a non-nil `error`.
