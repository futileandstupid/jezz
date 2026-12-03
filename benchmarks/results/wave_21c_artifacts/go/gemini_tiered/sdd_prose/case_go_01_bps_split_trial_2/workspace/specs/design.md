# Design: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Architecture & Package Layout

The `bpssplit` package is a self-contained Go 1.24+ library with zero third-party dependencies (using only the Go standard library `errors` and `fmt` packages). All domain logic resides in a single cohesive file, keeping public surface area minimal and aligned with `spec.md`.

```text
bpssplit/
├── allocator.go       # Public types, tier lookup table, validation, and AllocateBpsSplit
└── allocator_test.go  # Table-driven unit tests, edge cases, and conservation invariants
```

### Design Principles
- **Exact Integer Arithmetic (REQ-001)**: All monetary values and intermediate calculations use `int64`. Floating-point types (`float32`, `float64`) are strictly forbidden.
- **Lookup Table Dispatch (REQ-002)**: Tier-to-bps resolution uses a package-level `map[FeeTier]int64` rather than conditional chains.
- **Fail-Fast Validation (REQ-007..REQ-010)**: All inputs are validated upfront before allocating the output slice or performing division, returning a zero-value `SplitAllocation{}` and a descriptive `error` on failure.
- **Immutability**: The caller-supplied `weights` slice is read-only and never mutated.

---

## 2. Public API & Data Model

All exported identifiers in `bpssplit/allocator.go` match `spec.md` verbatim:

```go
package bpssplit

// FeeTier identifies a named basis-point fee schedule.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact integer-cent breakdown of a gross amount.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier's basis-point fee from grossCents and
// distributes the resulting net cents pro-rata across weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

### Internal Constants & Lookup Table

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

Keeping `bpsDenominator` and `tierBpsRates` unexported preserves the exact public API contract while preventing external callers from mutating the fee schedule.

---

## 3. Algorithms & Control Flow

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` executes in three deterministic stages:

### Stage 1: Input Validation & Weight Summation

1. **Gross Amount Check**:
   - If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("grossCents must be non-negative: got %d", grossCents)`.
2. **Tier Lookup**:
   - Resolve `bps, ok := tierBpsRates[tier]`.
   - If `!ok`, return `SplitAllocation{}, fmt.Errorf("unknown fee tier: %q", tier)`.
3. **Weights Presence Check**:
   - If `len(weights) == 0` (covers both `nil` and empty `[]int64{}`), return `SplitAllocation{}, errors.New("weights must be non-empty")`.
4. **Positive Weight Validation & Summation**:
   - Initialize `var totalWeight int64`.
   - Loop `for i, w := range weights`:
     - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("weight at index %d must be positive: got %d", i, w)`.
     - `totalWeight += w`.

### Stage 2: Basis-Point Fee & Net Computation

Using exact `int64` integer division (truncating toward zero, which for non-negative operands is floor division):

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

- Because `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.
- When `grossCents == 0`, `feeCents == 0` and `netCents == 0`.
- When `grossCents * bps < 10_000` (e.g., `grossCents = 100`, `TierRetail`), `feeCents` truncates cleanly to `0` and `netCents == grossCents`.

### Stage 3: Pro-Rata Base Allocation & Prefix Remainder Distribution

```go
shares := make([]int64, len(weights))
var allocated int64
for i, w := range weights {
	base := (netCents * w) / totalWeight
	shares[i] = base
	allocated += base
}

rem := netCents - allocated
for i := int64(0); i < rem; i++ {
	shares[i]++
}

return SplitAllocation{
	FeeCents:    feeCents,
	NetCents:    netCents,
	SharesCents: shares,
}, nil
```

#### Correctness & Invariant Proof
- Let $n = \text{len}(\text{weights}) \ge 1$, $W = \sum_{i=0}^{n-1} w_i > 0$, and $N = \text{netCents} \ge 0$.
- For each recipient $i$, $\text{base}_i = \lfloor (N \cdot w_i) / W \rfloor$, so:
  $$\frac{N \cdot w_i}{W} - 1 < \text{base}_i \le \frac{N \cdot w_i}{W}$$
- Summing over all $n$ recipients gives:
  $$N - n < \sum_{i=0}^{n-1} \text{base}_i \le N$$
- Therefore, the remainder $r = N - \sum_{i=0}^{n-1} \text{base}_i$ strictly satisfies $0 \le r < n$.
- Consequently, indexing `shares[i]` for $0 \le i < r$ is guaranteed in-bounds without panicking, and after adding `+1` to the first $r$ entries:
  - `len(SharesCents) == len(weights)`
  - `sum(SharesCents) == allocated + rem == NetCents`
  - `FeeCents + sum(SharesCents) == FeeCents + NetCents == grossCents`

### Complexity Analysis
- **Time Complexity**: $O(n)$ where $n = \text{len}(\text{weights})$ (one pass for validation/summation, one pass for base shares, one bounded pass of at most $n - 1$ iterations for remainder distribution).
- **Space Complexity**: $O(n)$ solely for the returned `SharesCents` slice.

---

## 4. Error Handling Contract

Every invalid input path returns `(SplitAllocation{}, non-nil error)` with a clear diagnostic message and performs no partial side effects:

| Condition | Requirement | Returned Value | Error Behavior |
| --- | --- | --- | --- |
| `grossCents < 0` | REQ-007 | Zero `SplitAllocation{}` | Descriptive error including the invalid `grossCents` value |
| `tier` not in `tierBpsRates` | REQ-008 | Zero `SplitAllocation{}` | Descriptive error quoting the unknown `tier` |
| `weights == nil` or `len(weights) == 0` | REQ-009 | Zero `SplitAllocation{}` | Descriptive error stating weights must be non-empty |
| Any `weights[i] <= 0` | REQ-010 | Zero `SplitAllocation{}` | Descriptive error including index `i` and invalid weight value |

Validation order is deterministic: `grossCents` -> `tier` -> `len(weights)` -> each `weights[i]`. No errors are ignored or swallowed.

---

## 5. Verification & Test Strategy (`bpssplit/allocator_test.go`)

The unit test suite will use standard Go `testing` with table-driven tests and helper assertions to verify REQ-001 through REQ-011:

1. **All Five Fee Tiers**: Verify exact `FeeCents`, `NetCents`, and `SharesCents` for `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps), including the `spec.md` acceptance scenarios (`grossCents = 10000` with `{1, 1, 1}`, and `grossCents = 100000` with `{3, 7}`).
2. **Prefix Remainder Distribution**: Verify remainder `0`, `1`, `2`, and `n - 1` cases confirm `+1` cent is applied strictly to indices `0 .. rem - 1`.
3. **Zero Gross Amount (REQ-006)**: Verify `grossCents = 0` with valid tier and weights returns `FeeCents = 0`, `NetCents = 0`, `SharesCents` of matching length filled with `0`s, and `err == nil`.
4. **Small Gross Fee Truncation**: Verify `grossCents = 100`, `TierRetail`, `weights = []int64{1, 2}` yields `FeeCents = 0`, `NetCents = 100`, `SharesCents = []int64{34, 66}`.
5. **Single-Recipient Split**: Verify `weights = []int64{42}` assigns `100%` of `NetCents` to `SharesCents[0]` with `rem == 0`.
6. **Strict Cent Conservation Invariant (REQ-005)**: Assert `len(got.SharesCents) == len(weights)`, `sum(got.SharesCents) == got.NetCents`, and `got.FeeCents + sum(got.SharesCents) == grossCents` across every valid test case.
7. **Invalid Input Error Paths (REQ-007..REQ-010)**:
   - Negative `grossCents` (e.g., `-1`, `-10000`)
   - Unknown `FeeTier` (e.g., `FeeTier("enterprise")`, `FeeTier("")`)
   - `nil` weights and empty `[]int64{}` weights
   - Zero weight (`[]int64{5, 0}`) and negative weight (`[]int64{5, -2}`, `[]int64{-1}`)
   - Verify both `err != nil` and zero-value `SplitAllocation` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`).
8. **Input Immutability**: Verify `weights` slice contents are unchanged after calling `AllocateBpsSplit`.
