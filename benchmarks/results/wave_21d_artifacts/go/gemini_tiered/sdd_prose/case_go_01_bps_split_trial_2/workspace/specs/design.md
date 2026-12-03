# Design Document: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Architecture & Module Layout

The `bpssplit` package is a self-contained, zero-dependency Go 1.24+ library implementing deterministic, exact-integer basis-points fee deduction and weighted pro-rata cent allocation.

### Package Structure

```
bpssplit/
├── allocator.go       # Public types, fee tier lookup table, validation, and allocation logic
└── allocator_test.go  # Table-driven unit tests, invariant checks, and error-path tests
```

### Design Principles

- **Exact Integer Arithmetic (Article III)**: All calculations use `int64` exclusively. No `float32` or `float64` values appear anywhere in the implementation.
- **Lookup-Table Dispatch (Article VI)**: Fee rates are resolved via a package-level `map[FeeTier]int64` lookup table rather than conditional `if/else` chains.
- **Input Immutability**: The caller-supplied `weights` slice is read-only; `AllocateBpsSplit` allocates a fresh `[]int64` slice for `SharesCents`.
- **Fail-Fast Error Handling (Articles II & V)**: Invalid inputs return a zero-valued `SplitAllocation{}` alongside a descriptive `error` before any arithmetic is executed. No errors are discarded.

---

## 2. Public API & Data Definitions

Exact exported symbols in `bpssplit/allocator.go` (preserving all names, types, and signatures from `spec.md`):

```go
package bpssplit

// FeeTier identifies a named basis-points fee schedule tier.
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

// AllocateBpsSplit deducts the tier's basis-points fee from grossCents and
// allocates the remaining net cents across recipients proportionally by weights,
// distributing any integer-division remainder (+1 cent) to prefix indices 0..rem-1.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

### Internal Constants & Lookup Table

```go
const bpsDenominator int64 = 10_000

var tierBps = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}
```

---

## 3. Algorithm & Mathematical Invariants

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64)` executes in four sequential stages:

### Stage 1: Input Validation & Weight Summation

1. **Gross Amount Check (`REQ-VAL-001`)**:
   - If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("grossCents must be non-negative, got %d", grossCents)`.
2. **Fee Tier Lookup (`REQ-VAL-002`, `REQ-FEE-001`)**:
   - Look up `bps, ok := tierBps[tier]`.
   - If `!ok`, return `SplitAllocation{}, fmt.Errorf("unknown fee tier %q", tier)`.
3. **Non-Empty Weights Check (`REQ-VAL-003`)**:
   - If `len(weights) == 0` (covers both `nil` and empty slices), return `SplitAllocation{}, errors.New("weights must not be empty")`.
4. **Positive Weight Validation & Summation (`REQ-VAL-004`, `REQ-SPLIT-001`)**:
   - Iterate `i, w := range weights`:
     - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("weights[%d] must be positive, got %d", i, w)`.
     - Accumulate `totalWeight += w` in `int64`.

### Stage 2: Exact Basis-Points Fee & Net Computation

Using integer truncation toward zero (identical to floor division for non-negative operands):

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

- Because `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents`, ensuring `netCents >= 0` (`REQ-FEE-002`, `REQ-FEE-003`).

### Stage 3: Base Pro-Rata Shares

Allocate `shares := make([]int64, len(weights))` and track `var allocated int64`:

```go
for i, w := range weights {
	base := (netCents * w) / totalWeight
	shares[i] = base
	allocated += base
}
```

- Each `base` is computed via exact `int64` integer division (`REQ-SPLIT-001`).
- The caller's `weights` slice is never modified (`REQ-SPLIT-004`).

### Stage 4: Deterministic Prefix Remainder Distribution

```go
rem := netCents - allocated
for i := int64(0); i < rem; i++ {
	shares[i]++
}
```

#### Bounds & Conservation Proof

Let $n = \text{len}(\text{weights})$, $N = \text{netCents} \ge 0$, and $W = \sum_{i=0}^{n-1} w_i > 0$.

For each recipient $i$, exact division yields:

$$N \cdot w_i = \text{base}_i \cdot W + r_i, \quad 0 \le r_i < W$$

Summing over all $n$ recipients:

$$N \cdot W = \left(\sum_{i=0}^{n-1} \text{base}_i\right) W + \sum_{i=0}^{n-1} r_i$$

Therefore:

$$\text{rem} = N - \sum_{i=0}^{n-1} \text{base}_i = \frac{\sum_{i=0}^{n-1} r_i}{W}$$

Since $0 \le r_i < W$ for all $i$, we have $0 \le \sum_{i=0}^{n-1} r_i < n \cdot W$, which strictly guarantees:

$$0 \le \text{rem} < n = \text{len}(\text{weights})$$

Consequently:
1. The loop `for i := int64(0); i < rem; i++` is always strictly in bounds and terminates in at most `len(weights) - 1` iterations.
2. After Stage 4, $\sum_{i=0}^{n-1} \text{shares}[i] = \text{allocated} + \text{rem} = \text{netCents}$ (`REQ-SPLIT-003`).
3. Adding back the fee gives $\text{feeCents} + \sum_{i=0}^{n-1} \text{shares}[i] = \text{feeCents} + (\text{grossCents} - \text{feeCents}) = \text{grossCents}$ (`REQ-SPLIT-003`).

### Return Value

```go
return SplitAllocation{
	FeeCents:    feeCents,
	NetCents:    netCents,
	SharesCents: shares,
}, nil
```

### Complexity

- **Time**: $O(n)$ where $n = \text{len}(\text{weights})$ (bounded by two linear passes plus a prefix pass of length $\text{rem} < n$).
- **Space**: $O(n)$ for the newly allocated `SharesCents` slice.

---

## 4. Error-Handling Behavior

All invalid inputs fail fast with a zero `SplitAllocation{}` (`FeeCents: 0, NetCents: 0, SharesCents: nil`) and a non-nil descriptive `error`:

| Condition | Requirement | Returned `SplitAllocation` | Error Message Pattern |
| --- | --- | --- | --- |
| `grossCents < 0` | `REQ-VAL-001` | Zero value | `grossCents must be non-negative, got <v>` |
| `tier` not in `tierBps` | `REQ-VAL-002` | Zero value | `unknown fee tier "<tier>"` |
| `weights == nil` or `len(weights) == 0` | `REQ-VAL-003` | Zero value | `weights must not be empty` |
| `weights[i] <= 0` | `REQ-VAL-004` | Zero value | `weights[<i>] must be positive, got <v>` |

Validation order is deterministic: `grossCents` $\rightarrow$ `tier` $\rightarrow$ `len(weights)` $\rightarrow$ individual `weights[i]` elements.

---

## 5. Verification & Test Plan (`bpssplit/allocator_test.go`)

The unit test suite in `bpssplit/allocator_test.go` will use standard `testing` with table-driven subtests covering:

1. **All Fee Tiers**:
   - `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps), verifying exact integer truncation of `(grossCents * bps) / 10_000`.
2. **Remainder Prefix Distribution**:
   - `grossCents = 10000`, `TierRetail`, `weights = [1, 1, 1]` $\rightarrow$ `FeeCents = 35`, `NetCents = 9965`, `SharesCents = [3322, 3322, 3321]` (`rem = 2`).
   - Unequal weights producing various remainders ($\text{rem} = 0$, $\text{rem} = 1$, $\text{rem} = n-1$).
3. **Boundary Cases**:
   - `grossCents = 0` with multiple weights $\rightarrow$ `FeeCents = 0`, `NetCents = 0`, all shares `0`.
   - Single-recipient weight (`weights = [1]`, `weights = [42]`).
   - Small `grossCents` where `(grossCents * bps) < 10_000` (fee truncates to `0`) and where `netCents < len(weights)` (prefix gets `1`, suffix gets `0`).
4. **Input Immutability**:
   - Verify caller's `weights` slice is identical before and after `AllocateBpsSplit`.
5. **Conservation Invariants**:
   - Across all valid test cases (and a sweep over multiple gross amounts, tiers, and weight vectors), assert `len(res.SharesCents) == len(weights)`, `sum(res.SharesCents) == res.NetCents`, and `res.FeeCents + sum(res.SharesCents) == grossCents`.
6. **Error Paths**:
   - Negative `grossCents` (`-1`, `-10000`).
   - Unknown tier (`FeeTier("enterprise")`, `FeeTier("")`, `FeeTier("RETAIL")`).
   - `nil` weights and empty `[]int64{}` weights.
   - Zero weight (`[]int64{5, 0}`) and negative weight (`[]int64{5, -2}`, `[]int64{-1}`).
   - Assert every error case returns a non-nil `error` and the exact zero `SplitAllocation{}`.
