# Design Document: `bpssplit` — Exact Basis-Points Fee & Pro-Rata Split Allocator

## 1. Architectural Overview

The `bpssplit` package is a cohesive, dependency-free Go 1.24+ library responsible for deterministic monetary fee deduction (in basis points) and exact weighted pro-rata distribution of net cents. All monetary math is performed exclusively in `int64` integer arithmetic—zero floating-point operations are used—guaranteeing strict cent conservation (`FeeCents + sum(SharesCents) == grossCents`).

### Module & File Layout

```
bpssplit/
├── allocator.go       # Public types, fee-tier lookup table, validation, and AllocateBpsSplit
└── allocator_test.go  # Table-driven unit tests covering tiers, remainders, invariants, and errors
```

### Design Principles
- **Single Responsibility**: `allocator.go` encapsulates fee-tier resolution, input validation, basis-points fee calculation, and pro-rata share allocation with no unrelated utilities or external dependencies.
- **Lookup-Table Dispatch**: Supported `FeeTier` rates are stored in a package-level map (`tierBpsTable`) rather than `if`/`else` chains.
- **Exact Integer Conservation**: Every cent of `grossCents` is accounted for across `FeeCents` and `SharesCents`.
- **Immutability & Zero-Value Error Returns**: Caller-supplied `weights` slices are never mutated, and any validation error returns `SplitAllocation{}` paired with a descriptive non-nil `error`.

---

## 2. Public API & Data Definitions

```go
package bpssplit

type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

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

- `tierBpsTable` is read-only after package initialization, making `AllocateBpsSplit` safe for concurrent use by multiple goroutines.

---

## 3. Algorithms & Control Flow

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` executes in four sequential stages:

### Stage 1: Input Validation & Weight Summation
1. **Gross Amount Check (REQ-007)**: If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)`.
2. **Fee Tier Lookup (REQ-001, REQ-008)**: Look up `bps, ok := tierBpsTable[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)`.
3. **Non-Empty Weights Check (REQ-009)**: If `len(weights) == 0` (covers both `nil` and empty `[]int64{}`), return `SplitAllocation{}, errors.New("bpssplit: weights must not be empty")`.
4. **Positive Weights Check & Accumulation (REQ-010)**: Iterate `i, w := range weights`:
   - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)`.
   - Accumulate `totalWeight += w`.

### Stage 2: Exact Basis-Points Fee Deduction (REQ-002)
Using exact `int64` integer division (truncating toward zero, which is equivalent to floor for non-negative operands):

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

- Because `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.
- For `grossCents == 0`, `feeCents == 0` and `netCents == 0` (REQ-006).
- For small `grossCents` where `grossCents * bps < 10_000`, `feeCents` truncates cleanly to `0`.

### Stage 3: Base Pro-Rata Shares (REQ-003)
Allocate `shares := make([]int64, len(weights))` and track `var allocated int64`:

```go
for i, w := range weights {
	base := (netCents * w) / totalWeight
	shares[i] = base
	allocated += base
}
```

- When `grossCents == 0` (and thus `netCents == 0`), every `shares[i]` is `0` and `allocated == 0`.

### Stage 4: Deterministic Remainder Distribution (REQ-004, REQ-005)
Compute the undivided remainder:

```go
rem := netCents - allocated
for i := int64(0); i < rem; i++ {
	shares[i]++
}
```

#### Mathematical Correctness & Conservation Proof
- For each index `i`, `base[i] = floor((netCents * w_i) / totalWeight)`, which satisfies:
  `((netCents * w_i) / totalWeight) - 1 < base[i] <= (netCents * w_i) / totalWeight`.
- Summing over all `n = len(weights)` recipients with `sum(w_i) == totalWeight`:
  `netCents - n < sum(base) <= netCents`, therefore `0 <= rem < n`.
- Thus, iterating `i` from `0` to `rem - 1` is strictly within bounds of `shares` (`[0, len(weights))`), adds exactly `rem` cents in total, and guarantees:
  1. `sum(shares) == allocated + rem == netCents`
  2. `feeCents + sum(shares) == feeCents + netCents == grossCents`
  3. `len(shares) == len(weights)`
  4. Every `shares[i] >= 0`

Return:
```go
return SplitAllocation{
	FeeCents:    feeCents,
	NetCents:    netCents,
	SharesCents: shares,
}, nil
```

### Complexity
- **Time Complexity**: `O(n)` where `n = len(weights)` (one pass to validate/sum weights, one pass for base shares, at most `n - 1` increments for remainder).
- **Space Complexity**: `O(n)` for the returned `SharesCents` slice; no other heap allocations on the success path.

---

## 4. Error Handling Behavior

All invalid inputs fail fast before allocation and return `(SplitAllocation{}, err)` with a non-nil, descriptive `error`:

| Condition | Requirement | Returned `SplitAllocation` | Error Behavior |
| :--- | :--- | :--- | :--- |
| `grossCents < 0` | REQ-007 | Zero value (`{0, 0, nil}`) | Non-nil error stating `grossCents` must be non-negative and including the value |
| Unknown `tier` (including `""`) | REQ-008 | Zero value (`{0, 0, nil}`) | Non-nil error stating unknown fee tier and quoting `tier` |
| `weights == nil` or `len(weights) == 0` | REQ-009 | Zero value (`{0, 0, nil}`) | Non-nil error stating `weights` must not be empty |
| Any `weights[i] <= 0` | REQ-010 | Zero value (`{0, 0, nil}`) | Non-nil error stating weight must be positive, including index `i` and value |

Validation order is deterministic: `grossCents` -> `tier` -> `len(weights)` -> each `weights[i]`. No errors are ignored or swallowed.

---

## 5. Verification & Test Strategy (`bpssplit/allocator_test.go`)

Unit tests in `bpssplit/allocator_test.go` (using standard `testing` package on Go 1.24+) will verify:

1. **All Five Fee Tiers (`TestAllocateBpsSplit_AllTiers`)**: Table-driven test with `grossCents = 100000`, `weights = []int64{1}` verifying exact `FeeCents` (`350`, `200`, `100`, `30`, `0`), `NetCents`, and `SharesCents`.
2. **Remainder Distribution (`TestAllocateBpsSplit_RemainderDistribution`)**:
   - Retail tier with `10000` cents and `[1, 1, 1]` -> `FeeCents=35`, `NetCents=9965`, `SharesCents=[3322, 3322, 3321]`.
   - Sub-basis-point fee truncation: `100` cents, `TierSovereign`, `[1, 2]` -> `FeeCents=0`, `NetCents=100`, `SharesCents=[34, 66]`.
   - Exact zero remainder with unequal weights: `10000` cents, `TierInternal`, `[1, 3, 6]` -> `SharesCents=[1000, 3000, 6000]`.
   - Maximal remainder (`rem == len(weights) - 1`).
3. **Zero Gross Amount (`TestAllocateBpsSplit_ZeroGross`)**: `grossCents = 0`, `TierPrime`, `[2, 5]` -> `FeeCents=0`, `NetCents=0`, `SharesCents=[0, 0]`, `err == nil`.
4. **Input Validation Errors (`TestAllocateBpsSplit_ValidationErrors`)**: Table-driven tests covering negative `grossCents` (`-1`), unknown `FeeTier` (`"enterprise"`, `""`), `nil` weights, empty `[]int64{}` weights, zero weight (`[5, 0]`), and negative weight (`[5, -2]`). Each case asserts `err != nil` and `reflect.DeepEqual(got, SplitAllocation{})`.
5. **Conservation & Non-Negativity Invariants (`TestAllocateBpsSplit_ConservationInvariant`)**: Sweeps across multiple tiers, gross amounts (including odd primes and `0`), and weight vectors to assert `FeeCents + sum(SharesCents) == grossCents`, `len(SharesCents) == len(weights)`, `SharesCents[i] >= 0`, and caller `weights` slice is unchanged.