# Design: Basis-Points Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Architecture & Package Layout

The `bpssplit` package targets **Go 1.24+** and implements a self-contained, stateless, zero-dependency financial calculation module using only the Go standard library (`fmt`, `testing`).

### Directory & File Structure

```
bpssplit/
├── allocator.go       # Public types, FeeTier schedule lookup table, and AllocateBpsSplit implementation
└── allocator_test.go  # Comprehensive table-driven unit tests and invariant checks
```

### Design Principles

- **Single Cohesive Responsibility**: `bpssplit/allocator.go` encapsulates fee-tier lookup, input validation, basis-points fee deduction, and pro-rata remainder distribution with no extraneous state or dependencies.
- **Exact Integer Arithmetic**: All monetary and weight calculations use `int64` exclusively. Floating-point types (`float32`, `float64`) are strictly forbidden.
- **Lookup Table over Branching**: Fee tier rates are resolved via an unexported package-level map (`tierBpsTable`) rather than an `if`/`else if` chain.
- **Immutability & Determinism**: `AllocateBpsSplit` allocates a fresh `SharesCents` slice and never mutates the caller's `weights` slice.

---

## 2. Exact Public API Definitions

All exported identifiers in `bpssplit/allocator.go` match `spec.md` verbatim:

```go
package bpssplit

// FeeTier identifies a basis-points fee schedule tier.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown of a gross amount after fee deduction.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier's basis-points fee from grossCents and allocates
// the remaining net cents pro-rata across weights using exact int64 arithmetic.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

### Internal Constants & Lookup Table

```go
const bpsDenominator int64 = 10_000

var tierBpsTable = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}
```

| Constant | String Value | Lookup Value (`bps`) |
| --- | --- | --- |
| `TierRetail` | `"retail"` | `35` |
| `TierPlus` | `"plus"` | `20` |
| `TierPrime` | `"prime"` | `10` |
| `TierSovereign` | `"sovereign"` | `3` |
| `TierInternal` | `"internal"` | `0` |

---

## 3. Algorithms & Data Flow

`AllocateBpsSplit(grossCents, tier, weights)` executes in four sequential stages with `O(n)` time complexity and `O(n)` space complexity (where `n = len(weights)`).

### Stage 1: Fail-Fast Input Validation

1. **Gross amount check (`REQ-VAL-01`)**:
   - If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf(...)`.
2. **Fee tier lookup (`REQ-VAL-02`, `REQ-FEE-01`)**:
   - Look up `bps, ok := tierBpsTable[tier]`.
   - If `!ok`, return `SplitAllocation{}, fmt.Errorf(...)`.
3. **Weights non-empty check (`REQ-VAL-03`)**:
   - If `len(weights) == 0` (covers both `nil` and empty `[]int64{}`), return `SplitAllocation{}, fmt.Errorf(...)`.
4. **Weight positivity & total weight summation (`REQ-VAL-04`, `REQ-SPLIT-01`)**:
   - Initialize `var totalWeight int64 = 0`.
   - Iterate `for i, w := range weights`:
     - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf(...)`.
     - `totalWeight += w`.

### Stage 2: Exact Basis-Points Fee & Net Calculation

Using exact `int64` truncation toward zero (for non-negative operands, equivalent to floor division):

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

- Satisfies `REQ-FEE-02` and `REQ-FEE-03`.
- Since `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.
- When `grossCents == 0` or `(grossCents * bps) < 10_000`, `feeCents == 0` and `netCents == grossCents`.

### Stage 3: Pro-Rata Base Share Computation

Allocate the output slice without modifying `weights` (`REQ-INV-03`, `REQ-SPLIT-02`):

```go
shares := make([]int64, len(weights))
var baseSum int64
for i, w := range weights {
	base := (netCents * w) / totalWeight
	shares[i] = base
	baseSum += base
}
```

### Stage 4: Remainder Distribution

Compute the truncation remainder and distribute `+1` cent to the leading `rem` indices (`REQ-SPLIT-03`):

```go
rem := netCents - baseSum
for i := int64(0); i < rem; i++ {
	shares[i]++
}
```

#### Correctness & Bounds Proof

For each `i` in `0..n-1`, write `netCents * w[i] = q[i] * totalWeight + r[i]` with `0 <= r[i] < totalWeight` and `q[i] = base[i]`.
Summing over all `i`:

- `netCents * sum(w[i]) = totalWeight * sum(base[i]) + sum(r[i])`
- Since `sum(w[i]) == totalWeight`, dividing by `totalWeight` gives `rem = netCents - sum(base[i]) = sum(r[i]) / totalWeight`.
- Because `0 <= r[i] < totalWeight` for each of the `n` elements, `0 <= sum(r[i]) < n * totalWeight`, which guarantees `0 <= rem < n = len(weights)`.
- Therefore, the loop `0 <= i < rem` is strictly in-bounds for `shares`, never panics, and guarantees `sum(shares) == baseSum + rem == netCents`.
- Combining with `netCents == grossCents - feeCents` yields `feeCents + sum(shares) == grossCents` (`REQ-INV-02`).

### Return Value

```go
return SplitAllocation{
	FeeCents:    feeCents,
	NetCents:    netCents,
	SharesCents: shares,
}, nil
```

---

## 4. Error-Handling Behavior

All invalid inputs fail fast before any allocation of `SharesCents`, returning the zero-value `SplitAllocation{}` (`FeeCents: 0, NetCents: 0, SharesCents: nil`) and a descriptive `error`:

| Condition | Requirement | Returned Error Description |
| --- | --- | --- |
| `grossCents < 0` | `REQ-VAL-01` | `fmt.Errorf("grossCents must be non-negative, got %d", grossCents)` |
| `tier` not in `tierBpsTable` | `REQ-VAL-02` | `fmt.Errorf("unknown fee tier: %q", tier)` |
| `len(weights) == 0` (`nil` or empty) | `REQ-VAL-03` | `fmt.Errorf("weights must be non-empty")` |
| `weights[i] <= 0` | `REQ-VAL-04` | `fmt.Errorf("weights[%d] must be positive, got %d", i, w)` |

- Errors are always returned explicitly and never discarded via `_`.
- Validation runs in deterministic order (`grossCents` -> `tier` -> `len(weights)` -> `weights[i]`).

---

## 5. Verification & Test Plan (`bpssplit/allocator_test.go`)

Unit tests use Go's standard `testing` package (`go test ./...`) and validate every requirement and acceptance scenario:

1. **Fee Tier Constant Literals**: Assert exact string values for `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`.
2. **Acceptance Scenarios (Table-Driven)**:
   - `TierRetail` (35 bps): `grossCents = 10000`, `weights = [1, 1, 1]` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = [3322, 3322, 3321]`.
   - `TierPlus` (20 bps): `grossCents = 5000`, `weights = [3, 1]` -> `FeeCents = 10`, `NetCents = 4990`, `SharesCents = [3743, 1247]`.
   - `TierPrime` (10 bps): `grossCents = 12345`, `weights = [2, 3, 5]` -> `FeeCents = 12`, `NetCents = 12333`, `SharesCents = [2467, 3700, 6166]`.
   - `TierSovereign` (3 bps): `grossCents = 100000`, `weights = [1]` -> `FeeCents = 30`, `NetCents = 99970`, `SharesCents = [99970]`.
   - `TierInternal` (0 bps): `grossCents = 100`, `weights = [1, 1, 1]` -> `FeeCents = 0`, `NetCents = 100`, `SharesCents = [34, 33, 33]`.
3. **Boundary & Edge Cases**:
   - `grossCents = 0` with valid tier and weights -> `FeeCents = 0`, `NetCents = 0`, `SharesCents = [0, 0]`.
   - Sub-fee `grossCents` where `(grossCents * bps) < 10_000` (e.g., `grossCents = 100`, `TierRetail`) -> `FeeCents = 0`, `NetCents = 100`.
   - `NetCents < len(weights)` (e.g., `grossCents = 2`, `TierInternal`, `weights = [1, 1, 1, 1]`) -> `SharesCents = [1, 1, 0, 0]`.
   - Exact divisibility (`rem == 0`) -> no extra remainder cents added.
4. **Invariant Assertions**:
   - For every valid test case, assert `alloc.FeeCents + sum(alloc.SharesCents) == grossCents`, `sum(alloc.SharesCents) == alloc.NetCents`, and `len(alloc.SharesCents) == len(weights)`.
5. **Input Immutability**:
   - Copy `weights` before invoking `AllocateBpsSplit` and assert the original slice is unchanged afterward.
6. **Validation Error Paths (Table-Driven)**:
   - Negative `grossCents` (`-1`, `-1000`).
   - Unknown and empty `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`, `FeeTier("RETAIL")`).
   - `nil` and empty `[]int64{}` `weights`.
   - Zero and negative weight elements (`[]int64{2, 0, 3}`, `[]int64{2, -1, 3}`, `[]int64{0}`).
   - Assert each returns a non-nil `error` and a zero-value `SplitAllocation` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`).
