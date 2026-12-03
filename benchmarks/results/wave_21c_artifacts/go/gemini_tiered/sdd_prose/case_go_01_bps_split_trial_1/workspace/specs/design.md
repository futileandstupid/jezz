# Design Document: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Architecture & Module Layout

The `bpssplit` package is a self-contained, zero-external-dependency Go package targeting **Go 1.24+**. It isolates basis-point fee deduction and cent-conserving pro-rata split allocation into a single cohesive module using strictly exact `int64` integer arithmetic.

### File Layout

```
bpssplit/
├── allocator.go       # Public types, tier constants, lookup table, and AllocateBpsSplit implementation
└── allocator_test.go  # Table-driven unit tests covering tiers, splits, invariants, and error cases
```

### Design Principles
- **Exact Integer Arithmetic:** All monetary and weight calculations use `int64` exclusively; floating-point types (`float32`, `float64`) are forbidden.
- **Table-Driven Rate Lookup:** Fee rates are resolved via an unexported package-level map (`tierBpsRates`) rather than conditional chains.
- **Immutability:** Caller-supplied `weights` slices are strictly read-only; `SharesCents` is freshly allocated per call.
- **Fail-Fast Validation:** All input invariants are validated before performing fee or split computations, returning a zero-value `SplitAllocation{}` and a descriptive `error` on failure.

---

## 2. Public API & Data Model

All exported identifiers in `bpssplit/allocator.go` strictly match `spec.md`:

```go
package bpssplit

// FeeTier identifies a fee schedule tier for basis-point fee calculation.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown of a gross amount into
// the deducted fee, remaining net amount, and per-recipient shares.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier's basis-point fee from grossCents and
// distributes the resulting net cents across recipients in proportion to weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

---

## 3. Internal Constants & Lookup Table

To avoid magic numbers and conditional branching, the package defines an unexported basis-point denominator and a read-only lookup table:

```go
const bpsDenominator int64 = 10_000

var tierBpsRates = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}
```

- `tierBpsRates` is never mutated after package initialization, making `AllocateBpsSplit` safe for concurrent use by multiple goroutines.
- Lookup via `bps, ok := tierBpsRates[tier]` executes in $O(1)$ time and cleanly detects unrecognized tiers.

---

## 4. Algorithms & Control Flow

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64)` executes in four deterministic stages:

### Stage 1: Input Validation
1. **Gross amount check:** If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)`.
2. **Tier lookup:** Look up `bps, ok := tierBpsRates[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)`.
3. **Weights presence check:** If `len(weights) == 0` (covers both `nil` and empty slice), return `SplitAllocation{}, errors.New("bpssplit: weights must not be empty")`.
4. **Weight positivity & total weight accumulation:** Iterate over `i, w := range weights`:
   - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)`.
   - Accumulate `totalWeight += w`.

### Stage 2: Exact Basis-Point Fee Calculation (REQ-001)
```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```
- Because `grossCents >= 0` and `0 <= bps <= 35 < 10_000`, integer division truncates toward zero, guaranteeing `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.
- When `grossCents == 0`, `feeCents == 0` and `netCents == 0` (REQ-004).

### Stage 3: Base Pro-Rata Shares (REQ-002)
Allocate `shares := make([]int64, len(weights))` and initialize `var sumBase int64`.
For each `i, w := range weights`:
```go
base := (netCents * w) / totalWeight
shares[i] = base
sumBase += base
```
- Because `netCents >= 0`, `w > 0`, and `totalWeight >= w`, each `base >= 0` and `sumBase <= netCents`.
- Since `shares` is newly allocated, `weights` is never modified (REQ-009).

### Stage 4: Prefix Remainder Distribution (REQ-003)
```go
rem := netCents - sumBase
for i := int64(0); i < rem; i++ {
	shares[i]++
}
```
- **Mathematical Proof of Bounds:** For every recipient $i \in [0, n-1]$, integer truncation loses strictly less than $1$ cent:
  $$\frac{\text{netCents} \cdot w_i}{\text{totalWeight}} - \left\lfloor \frac{\text{netCents} \cdot w_i}{\text{totalWeight}} \right\rfloor < 1$$
  Summing over all $n = \text{len(weights)}$ recipients yields:
  $$0 \le \text{rem} = \text{netCents} - \sum_{i=0}^{n-1} \text{base}_i < n$$
  Therefore `0 <= rem < int64(len(shares))`, guaranteeing the prefix loop `0 .. rem - 1` is always strictly in bounds without out-of-range panics.
- **Conservation Invariants:**
  - `len(SharesCents) == len(weights)`
  - `sum(SharesCents) == sumBase + rem == NetCents`
  - `FeeCents + sum(SharesCents) == FeeCents + NetCents == grossCents`

### Complexity
- **Time Complexity:** $O(n)$ where $n = \text{len(weights)}$ (two linear passes over `weights` plus at most $n-1$ remainder increments).
- **Space Complexity:** $O(n)$ for the returned `SharesCents` slice; $O(1)$ auxiliary working memory.

---

## 5. Error Handling & Validation Contract

| Condition | Requirement | Returned `SplitAllocation` | Returned `error` |
|---|---|---|---|
| `grossCents < 0` | REQ-005 | Zero value (`SplitAllocation{}`) | Non-nil descriptive error with invalid `grossCents` |
| `tier` not in `tierBpsRates` | REQ-006 | Zero value (`SplitAllocation{}`) | Non-nil descriptive error with quoted unknown `tier` |
| `weights == nil` or `len(weights) == 0` | REQ-007 | Zero value (`SplitAllocation{}`) | Non-nil descriptive error |
| Any `weights[i] <= 0` | REQ-008 | Zero value (`SplitAllocation{}`) | Non-nil descriptive error with index `i` and invalid value |

- No errors are swallowed or discarded.
- On any error, `SharesCents` in the returned zero-value `SplitAllocation{}` is `nil`, `FeeCents` is `0`, and `NetCents` is `0`.

---

## 6. Verification & Testing Strategy

Unit tests live in `bpssplit/allocator_test.go` (using Go's standard `testing` package and `slices.Equal`) and verify all requirements (REQ-001 through REQ-010):

1. **All Fee Tiers (`TestAllocateBpsSplit_AllTiers`):** Table-driven test verifying `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps) with `grossCents = 100000` and `weights = []int64{1}`.
2. **Pro-Rata Splits & Remainder Distribution (`TestAllocateBpsSplit_SplitsAndRemainders`):**
   - `grossCents = 10000, TierRetail, []int64{1, 1, 1}` -> `FeeCents = 35, NetCents = 9965, SharesCents = []int64{3322, 3322, 3321}`.
   - `grossCents = 1000, TierInternal, []int64{1, 2, 3}` -> `FeeCents = 0, NetCents = 1000, SharesCents = []int64{167, 333, 500}`.
   - Exact division with zero remainder (e.g., `grossCents = 1000, TierInternal, []int64{1, 3}` -> `[]int64{250, 750}`).
   - Small `grossCents` where `FeeCents` truncates to `0` (e.g., `grossCents = 10, TierRetail, []int64{1, 1, 1}` -> `FeeCents = 0, NetCents = 10, SharesCents = []int64{4, 3, 3}`).
3. **Zero Gross Amount (`TestAllocateBpsSplit_ZeroGross`):** `grossCents = 0, TierPrime, []int64{2, 5}` -> `FeeCents = 0, NetCents = 0, SharesCents = []int64{0, 0}`.
4. **Input Immutability (`TestAllocateBpsSplit_DoesNotMutateWeights`):** Snapshot `weights` before calling `AllocateBpsSplit` and assert the caller's slice is unchanged afterward.
5. **Conservation Invariants (`TestAllocateBpsSplit_ConservationInvariant`):** Sweep across varied `grossCents`, all five tiers, and multi-recipient weight vectors asserting `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
6. **Validation Errors (`TestAllocateBpsSplit_ValidationErrors`):** Table-driven test asserting non-nil `error` and exact zero-value `SplitAllocation{}` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`) for:
   - Negative `grossCents` (`-1`, `-10000`).
   - Unknown `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`).
   - `nil` and empty `[]int64{}` weights.
   - Zero weight (`[]int64{3, 0, 2}`) and negative weight (`[]int64{3, -1}`).
