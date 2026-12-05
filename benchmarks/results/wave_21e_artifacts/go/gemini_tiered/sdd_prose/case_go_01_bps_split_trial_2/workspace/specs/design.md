# Design Document: `bpssplit` Basis-Points Fee & Pro-Rata Cent Allocator

## 1. Overview & Architectural Goals

The `bpssplit` package provides deterministic, exact integer-arithmetic computation of basis-points (bps) platform fees and pro-rata net cent allocation across weighted recipients. It targets **Go 1.24+**, depends solely on the Go standard library (`fmt`), and strictly avoids floating-point types (`float32`, `float64`) to guarantee exact cent conservation (`FeeCents + sum(SharesCents) == grossCents`).

### Package & File Layout

```
bpssplit/
├── allocator.go       # Public types, FeeTier lookup table, and AllocateBpsSplit implementation
└── allocator_test.go  # Table-driven unit tests covering tiers, math, invariants, and errors
```

- **Cohesion**: `bpssplit/allocator.go` encapsulates the fee schedule lookup table and allocation algorithm in a single focused unit with no external state or side effects.
- **Immutability**: `AllocateBpsSplit` does not mutate the caller-supplied `weights` slice and allocates a fresh `SharesCents` slice on every successful call.

---

## 2. Public API Definitions

All exported identifiers in `bpssplit/allocator.go` match `spec.md` verbatim:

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

---

## 3. Internal Data Structures & Constants

To avoid long `if`/`else if` chains (Article VI), basis-point rates are stored in an unexported package-level lookup table:

```go
const bpsDenominator int64 = 10_000

var feeTierBps = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}
```

- `feeTierBps` is treated as read-only after package initialization, making `AllocateBpsSplit` safe for concurrent use across goroutines without synchronization overhead.

---

## 4. Algorithm Design

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` executes in four bounded, deterministic stages:

### Stage 1: Input Validation & Weight Summation
1. Verify `grossCents >= 0`. If `grossCents < 0`, return `SplitAllocation{}, err` (`REQ-001`).
2. Look up `bps, ok := feeTierBps[tier]`. If `!ok`, return `SplitAllocation{}, err` (`REQ-002`).
3. Verify `len(weights) > 0` (rejects both `nil` and empty slices). If `len(weights) == 0`, return `SplitAllocation{}, err` (`REQ-003`).
4. Iterate over `weights` once (`i := 0; i < len(weights); i++`): verify `weights[i] > 0` (`REQ-004`) and accumulate `totalWeight += weights[i]`.

### Stage 2: Exact Basis-Points Fee & Net Calculation
Using exact `int64` arithmetic (`REQ-005`, `REQ-006`, `REQ-010`):
```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```
Because `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, integer division truncates toward zero, ensuring `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.

### Stage 3: Base Pro-Rata Allocation
Allocate `shares := make([]int64, len(weights))` and accumulate `allocated := int64(0)` (`REQ-007`):
```go
for i, w := range weights {
	base := (netCents * w) / totalWeight
	shares[i] = base
	allocated += base
}
```

### Stage 4: Deterministic Remainder Prefix Distribution
Compute the unallocated remainder `rem := netCents - allocated` (`REQ-008`):
```go
for i := int64(0); i < rem; i++ {
	shares[i]++
}
```

#### Mathematical Invariants
- For each index `i`, `netCents * weights[i] = base_i * totalWeight + r_i` where `0 <= r_i < totalWeight`.
- Summing across all `n = len(weights)` recipients:
  `netCents * totalWeight = (sum(base_i)) * totalWeight + sum(r_i)`
  Therefore `rem = netCents - sum(base_i) = sum(r_i) / totalWeight`.
- Since each `r_i < totalWeight`, `0 <= sum(r_i) < n * totalWeight`, which strictly bounds `0 <= rem < n`.
- Thus, the prefix loop `0 .. rem - 1` is always in-bounds for `shares` and restores exact conservation:
  - `sum(SharesCents) == NetCents`
  - `FeeCents + sum(SharesCents) == grossCents`
  - `len(SharesCents) == len(weights)` (`REQ-009`)

### Complexity & Bounded Execution
- **Time Complexity**: `O(n)` where `n = len(weights)` (two linear passes plus a prefix pass of at most `n - 1` steps).
- **Space Complexity**: `O(n)` for the returned `SharesCents` slice.
- **Termination**: All loops have strictly bounded iteration counts derived from `len(weights)`.

---

## 5. Error-Handling Behavior

All invalid inputs fail fast before allocation, returning a zero-value `SplitAllocation{}` and a descriptive non-nil `error` created via `fmt.Errorf`. No errors are ignored or discarded.

| Requirement | Condition | Return Value | Descriptive Error Message Pattern |
| --- | --- | --- | --- |
| `REQ-001` | `grossCents < 0` | `SplitAllocation{}, err` | `grossCents must be non-negative: got %d` |
| `REQ-002` | `tier` not in `feeTierBps` | `SplitAllocation{}, err` | `unknown fee tier %q` |
| `REQ-003` | `len(weights) == 0` (`nil` or empty) | `SplitAllocation{}, err` | `weights must contain at least one element` |
| `REQ-004` | `weights[i] <= 0` | `SplitAllocation{}, err` | `weights[%d] must be positive: got %d` |

Validation order is deterministic: `grossCents` -> `tier` -> `len(weights)` -> each `weights[i]`.

---

## 6. Verification & Test Strategy (`bpssplit/allocator_test.go`)

Unit tests in `bpssplit/allocator_test.go` will use standard `testing` table-driven subtests (`t.Run`) and verify:

1. **All Fee Tiers (`REQ-005`, `REQ-012`)**: Verify `TierRetail` (`35` bps), `TierPlus` (`20` bps), `TierPrime` (`10` bps), `TierSovereign` (`3` bps), and `TierInternal` (`0` bps) on `grossCents = 100000` with `weights = []int64{1}`.
2. **Exact Pro-Rata Splits & Prefix Remainder Distribution (`REQ-007`, `REQ-008`)**:
   - `10000`, `TierRetail`, `[]int64{1, 1, 1}` -> `FeeCents: 35`, `NetCents: 9965`, `SharesCents: []int64{3322, 3322, 3321}`.
   - `100`, `TierInternal`, `[]int64{1, 3}` -> `FeeCents: 0`, `NetCents: 100`, `SharesCents: []int64{25, 75}`.
   - `50`, `TierSovereign`, `[]int64{1, 2, 3}` -> `FeeCents: 0`, `NetCents: 50`, `SharesCents: []int64{9, 16, 25}`.
3. **Boundary & Edge Cases**:
   - `grossCents = 0` with multiple weights -> zero fee, zero net, zero shares.
   - Single-recipient allocation (`len(weights) == 1`) -> full `NetCents` assigned to index `0`.
   - Small `grossCents` where `(grossCents * bps) / 10_000 == 0`.
4. **Conservation Invariants (`REQ-009`)**: Helper assertion verifying `len(got.SharesCents) == len(weights)`, `sum(got.SharesCents) == got.NetCents`, and `got.FeeCents + sum(got.SharesCents) == grossCents` across all valid test cases.
5. **Error Paths (`REQ-001`–`REQ-004`)**:
   - Negative `grossCents` (`-1`, `-100`).
   - Unknown `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`).
   - `nil` weights and empty `[]int64{}` weights.
   - Zero weight (`[]int64{2, 0, 3}`) and negative weight (`[]int64{2, -1}`).
   - Verify zero-value `SplitAllocation` is returned alongside every non-nil error.

Execution command: `go test -v ./...`
