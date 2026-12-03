# Design Document: Basis-Point Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Architecture & Package Layout

The `bpssplit` package is a self-contained, zero-dependency (standard library only) Go 1.24+ package focused on a single cohesive responsibility: exact integer basis-point fee deduction and deterministic pro-rata cent allocation.

### Directory & File Structure
- `bpssplit/allocator.go` — Public types, tier constants, internal lookup table, and `AllocateBpsSplit` implementation.
- `bpssplit/allocator_test.go` — Table-driven unit tests verifying all functional requirements, conservation invariants, edge cases, immutability, and error contracts.

### Dependencies
- Standard library only: `errors` and `fmt` (in `allocator.go`), `slices` and `testing` (in `allocator_test.go`).
- Zero floating-point (`float32`, `float64`) usage anywhere in the package.

---

## 2. Exact Public API Definitions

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

To avoid conditional branching chains (`if`/`else` or `switch`) and keep tier configuration declarative (Article VI), basis-point rates are stored in an unexported package-level lookup table:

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

`tierBps` is treated as read-only after package initialization.

---

## 4. Algorithms & Control Flow

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` executes in four sequential, bounded phases:

### Phase 1: Input Validation & Weight Summation
1. **Gross amount check (`REQ-VAL-01`):** If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("grossCents must be non-negative, got %d", grossCents)`.
2. **Tier lookup (`REQ-VAL-02`, `REQ-FEE-01`):** Perform `bps, ok := tierBps[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("unknown fee tier %q", tier)`.
3. **Non-empty weights check (`REQ-VAL-03`):** If `len(weights) == 0` (handles both `nil` and empty slice), return `SplitAllocation{}, errors.New("weights must be non-empty")`.
4. **Positive weight check & total weight accumulation (`REQ-VAL-04`):**
   ```go
   var totalWeight int64
   for i, w := range weights {
       if w <= 0 {
           return SplitAllocation{}, fmt.Errorf("weights[%d] must be positive, got %d", i, w)
       }
       totalWeight += w
   }
   ```

### Phase 2: Exact Basis-Point Fee & Net Calculation
Using exact `int64` arithmetic (`REQ-FEE-02`, `REQ-FEE-03`, `REQ-GOV-01`):
```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```
- Because `grossCents >= 0` and `0 <= bps <= 35 < 10_000`, integer division truncates toward zero, guaranteeing `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.
- When `grossCents == 0`, `feeCents == 0` and `netCents == 0` (`REQ-SPLIT-04`).

### Phase 3: Pro-Rata Base Share Calculation
Allocate a new slice `shares := make([]int64, len(weights))` so the caller's `weights` slice is never mutated (`REQ-GOV-02`):
```go
shares := make([]int64, len(weights))
var baseSum int64
for i, w := range weights {
    base := (netCents * w) / totalWeight
    shares[i] = base
    baseSum += base
}
```
- Since `netCents >= 0`, `w > 0`, and `totalWeight = sum(weights) > 0`, each `base` is non-negative and satisfies:
  $$\frac{\text{netCents} \cdot w_i}{\text{totalWeight}} - 1 < \text{base}_i \le \frac{\text{netCents} \cdot w_i}{\text{totalWeight}}$$
- Summing across all `n = len(weights)` recipients yields:
  $$\text{netCents} - n < \text{baseSum} \le \text{netCents}$$

### Phase 4: Deterministic Prefix Remainder Distribution
Compute the unallocated remainder and distribute `+1` cent to prefix indices `0 .. rem-1` (`REQ-SPLIT-02`):
```go
rem := netCents - baseSum
for i := int64(0); i < rem; i++ {
    shares[i]++
}
```
- From the Phase 3 bound, `0 <= rem < int64(len(weights))`, so `shares[i]` is guaranteed to stay within bounds `[0, len(weights)-1]`.
- Return:
  ```go
  return SplitAllocation{
      FeeCents:    feeCents,
      NetCents:    netCents,
      SharesCents: shares,
  }, nil
  ```

---

## 5. Mathematical Invariants & Complexity

### Conservation Invariants (`REQ-SPLIT-03`)
For every valid input:
1. `len(SharesCents) == len(weights)`
2. `sum(SharesCents) == baseSum + rem == baseSum + (NetCents - baseSum) == NetCents`
3. `FeeCents + sum(SharesCents) == FeeCents + (grossCents - FeeCents) == grossCents`
4. `SharesCents[i] >= 0` for all `i`
5. Caller's `weights` slice is unmodified

### Complexity
- **Time Complexity:** `O(n)` where `n = len(weights)` (two linear passes over `weights`, plus a bounded remainder loop of at most `n - 1` iterations).
- **Space Complexity:** `O(n)` for the returned `SharesCents` slice.

---

## 6. Error Handling Contract

| Condition | Requirement | Returned `SplitAllocation` | Returned `error` |
| --- | --- | --- | --- |
| `grossCents < 0` | `REQ-VAL-01` | Zero value (`{0, 0, nil}`) | Non-nil descriptive error stating invalid `grossCents` |
| `tier` not in `tierBps` | `REQ-VAL-02` | Zero value (`{0, 0, nil}`) | Non-nil descriptive error naming unknown `tier` |
| `weights == nil` or `len(weights) == 0` | `REQ-VAL-03` | Zero value (`{0, 0, nil}`) | Non-nil descriptive error stating `weights` is empty |
| Any `weights[i] <= 0` | `REQ-VAL-04` | Zero value (`{0, 0, nil}`) | Non-nil descriptive error identifying index `i` and invalid value |

- Validation occurs before any allocation or arithmetic, ensuring fail-fast behavior.
- No errors are discarded via `_` (`REQ-GOV-03`).

---

## 7. Verification & Testing Plan (`bpssplit/allocator_test.go`)

Unit tests in `bpssplit/allocator_test.go` will use table-driven subtests (`t.Run`) covering:
1. **All five fee tiers:** `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps) on `grossCents = 100000` with `weights = []int64{1}`.
2. **Equal weights with remainder distribution:** `grossCents = 100000`, `TierRetail`, `weights = []int64{1, 1, 1}` -> `FeeCents = 350`, `NetCents = 99650`, `SharesCents = []int64{33217, 33217, 33216}`.
3. **Unequal weights with prefix remainder:** `grossCents = 100`, `TierInternal`, `weights = []int64{2, 3, 2}` -> `SharesCents = []int64{29, 43, 28}`.
4. **Small gross amount with fee truncation to zero:** `grossCents = 10`, `TierRetail`, `weights = []int64{1, 2}` -> `FeeCents = 0`, `NetCents = 10`, `SharesCents = []int64{4, 6}`.
5. **Zero gross amount:** `grossCents = 0`, `TierPlus`, `weights = []int64{5, 10}` -> `FeeCents = 0`, `NetCents = 0`, `SharesCents = []int64{0, 0}`.
6. **Conservation invariant assertions:** Helper verifying `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents` on every valid test case.
7. **Input immutability:** Snapshot `weights` before calling `AllocateBpsSplit` and assert it is unchanged afterward.
8. **Error cases:** Negative `grossCents` (`-1`), unknown `FeeTier("enterprise")`, empty string `FeeTier("")`, `nil` weights, empty `[]int64{}`, zero weight (`[]int64{2, 0, 3}`), and negative weight (`[]int64{2, -1, 3}`), asserting non-nil `error` and zero-value `SplitAllocation` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`).
