# design.md
# Design: Basis-Point Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Architecture & Module Layout

The `bpssplit` package is a self-contained, zero-external-dependency Go 1.24+ package implementing exact integer basis-point fee deduction and pro-rata net cent allocation.

### Deliverables
- `bpssplit/allocator.go`: Public types, fee-tier lookup table, input validation, and `AllocateBpsSplit` implementation.
- `bpssplit/allocator_test.go`: Table-driven unit test suite verifying all fee tiers, exact cent conservation, remainder allocation, zero-gross handling, and error paths.

### Design Principles
- **Exact Integer Arithmetic:** All calculations use `int64` exclusively; `float32` and `float64` are never used.
- **Table-Driven Tier Resolution:** `FeeTier` values map to basis-point rates via an unexported package-level map (`tierBpsRates`), avoiding branching chains.
- **Fail-Fast Validation:** All input invariants are validated before allocation, returning a zero-value `SplitAllocation` and a descriptive `error` on any violation.

---

## 2. Public API & Exact Definitions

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

// SplitAllocation holds the exact cent breakdown of a gross amount after
// deducting a basis-point fee and distributing the net cents across weights.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the basis-point fee for tier from grossCents and
// distributes the resulting net cents pro-rata across weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

---

## 3. Internal Data Structures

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

Using `tierBpsRates` guarantees O(1) lookup and single-point maintenance of supported tiers.

---

## 4. Algorithms

### 4.1 Input Validation & Tier Lookup
1. Check `grossCents < 0`. If true, return `SplitAllocation{}, fmt.Errorf(...)`.
2. Look up `bps, ok := tierBpsRates[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf(...)`.
3. Check `len(weights) == 0` (covers both `nil` and empty slices). If true, return `SplitAllocation{}, fmt.Errorf(...)`.
4. Iterate over `weights` to validate each element `w > 0` and accumulate `totalWeight += w`. If any `w <= 0`, return `SplitAllocation{}, fmt.Errorf(...)`.

### 4.2 Fee & Net Calculation
Using pure `int64` integer division (truncating toward zero, which for non-negative `grossCents` and `bps` is floor truncation):
```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```
When `grossCents == 0`, `feeCents == 0` and `netCents == 0`.

### 4.3 Pro-Rata Share & Prefix Remainder Distribution
1. Allocate `shares := make([]int64, len(weights))`.
2. Initialize `var allocated int64`.
3. For each index `i, w := range weights`:
   - `base := (netCents * w) / totalWeight`
   - `shares[i] = base`
   - `allocated += base`
4. Compute remainder: `rem := netCents - allocated`.
   - By integer division properties, `0 <= rem < int64(len(weights))`.
5. Distribute `rem` by incrementing the first `rem` shares by `1` cent each:
   ```go
   for i := int64(0); i < rem; i++ {
       shares[i]++
   }
   ```
6. Return:
   ```go
   SplitAllocation{
       FeeCents:    feeCents,
       NetCents:    netCents,
       SharesCents: shares,
   }, nil
   ```

### 4.4 Conservation Invariant
By construction:
- `sum(shares) == allocated + rem == netCents`
- `feeCents + netCents == grossCents`
- Therefore `feeCents + sum(shares) == grossCents` holds for all valid inputs.

---

## 5. Error Handling Behavior

All validation failures return a zero-value `SplitAllocation{}` (`FeeCents: 0`, `NetCents: 0`, `SharesCents: nil`) and a non-nil `error` created with `fmt.Errorf`:

| Condition | Requirement | Error Description |
|---|---|---|
| `grossCents < 0` | REQ-2 | `grossCents must be non-negative, got %d` |
| `tier` not in `tierBpsRates` | REQ-3 | `unknown fee tier %q` |
| `len(weights) == 0` | REQ-4 | `weights must not be empty` |
| `weights[i] <= 0` | REQ-5 | `weights[%d] must be positive, got %d` |

No errors are ignored or swallowed, and no panics are possible on valid or invalid inputs.

---

## 6. Verification Plan (`bpssplit/allocator_test.go`)

Run `go test ./...` to execute table-driven tests covering:
1. **All Five Fee Tiers:** `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps) on `grossCents = 10000` with `weights = []int64{1}`.
2. **Remainder Distribution:**
   - `grossCents = 10000`, `TierRetail`, `weights = []int64{1, 1}` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = [4983, 4982]`.
   - `grossCents = 1000`, `TierInternal`, `weights = []int64{1, 1, 1}` -> `SharesCents = [334, 333, 333]`.
   - `grossCents = 100`, `TierInternal`, `weights = []int64{1, 2, 4}` -> `SharesCents = [15, 28, 57]`.
   - Multi-cent remainder cases (e.g., `rem > 1`) verifying prefix `0 .. rem-1` receives `+1` and `FeeCents + sum(SharesCents) == grossCents`.
3. **Zero Gross Amount:** `grossCents = 0`, `TierPlus`, `weights = []int64{3, 5}` -> `FeeCents = 0`, `NetCents = 0`, `SharesCents = [0, 0]`, `err == nil`.
4. **Error Paths:** Negative `grossCents`, unknown `FeeTier("vip")`, `nil` weights, empty `[]int64{}` weights, zero weight, and negative weight, asserting non-nil `error` and zero-value `SplitAllocation`.
