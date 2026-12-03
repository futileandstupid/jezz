# design.md
# Design: `bpssplit` — Basis-Points Fee & Pro-Rata Split Allocator

## 1. Architecture & Module Layout

The `bpssplit` package is a self-contained, zero-dependency Go 1.24+ library module designed for deterministic, exact-integer financial allocation.

### File Structure
- `bpssplit/allocator.go` — Public types, tier constants, lookup table, validation, and `AllocateBpsSplit` implementation.
- `bpssplit/allocator_test.go` — Table-driven unit tests covering all fee tiers, edge cases, cent-conservation invariants, and error paths.

### Design Principles
- **Exact Integer Arithmetic (Article III):** All monetary and weight calculations use `int64` exclusively. No `float32` or `float64` types or operations are permitted.
- **Table-Driven Tier Resolution (Article VI):** Basis-points rates are stored in a package-level lookup map (`tierBps`) rather than a multi-branch `if/else` or `switch` chain.
- **Fail-Fast Validation (Article II & V):** All invalid inputs return a zero-value `SplitAllocation{}` and an explicit, descriptive `error` before any allocation occurs. No errors are discarded via `_`.

---

## 2. Public API & Exact Definitions

```go
package bpssplit

// FeeTier identifies a platform fee schedule tier.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact-cent breakdown of a gross amount.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier basis-points fee from grossCents and
// distributes the resulting net cents pro-rata across weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

---

## 3. Internal Data Structures & Constants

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

### Sentinel Errors
Defining explicit sentinel errors enables callers and tests to inspect failure causes via `errors.Is` while providing clear diagnostic messages:
- `ErrNegativeGrossCents`: `grossCents < 0`
- `ErrUnknownFeeTier`: `tier` is not present in `tierBps`
- `ErrEmptyWeights`: `weights` is `nil` or `len(weights) == 0`
- `ErrNonPositiveWeight`: any element `weights[i] <= 0`

---

## 4. Algorithms

### 4.1 Input Validation & Weight Summation
1. Check `grossCents < 0`. If true, return `SplitAllocation{}, ErrNegativeGrossCents`.
2. Look up `bps, ok := tierBps[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("%w: %q", ErrUnknownFeeTier, tier)`.
3. Check `len(weights) == 0` (covers both `nil` and empty slices). If true, return `SplitAllocation{}, ErrEmptyWeights`.
4. Iterate `i, w := range weights`:
   - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("%w at index %d: %d", ErrNonPositiveWeight, i, w)`.
   - Accumulate `sumWeights += w`.

### 4.2 Fee & Net Calculation
Using exact `int64` integer division (truncating toward zero, equivalent to floor for non-negative values):
```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```
Because `0 <= bps <= 35` and `bpsDenominator == 10_000`, `0 <= feeCents <= grossCents`, guaranteeing `netCents >= 0` and `feeCents + netCents == grossCents`.

### 4.3 Pro-Rata Share & Prefix Remainder Distribution
1. Allocate `shares := make([]int64, len(weights))` and initialize `var allocated int64`.
2. For each `i, w := range weights`:
   ```go
   base := (netCents * w) / sumWeights
   shares[i] = base
   allocated += base
   ```
3. Compute the undistributed remainder:
   ```go
   rem := netCents - allocated
   ```
   **Mathematical Invariant:** Since each `base_i = floor((netCents * w_i) / sumWeights)` and `sum(w_i) == sumWeights`, the per-share truncation loss `r_i = (netCents * w_i) % sumWeights` satisfies `0 <= r_i < sumWeights`. Summing over `n = len(weights)` recipients gives:
   `0 <= rem = sum(r_i) / sumWeights < n`.
   Therefore, `0 <= rem < int64(len(weights))` is always guaranteed.
4. Distribute `+1` cent to the prefix indices `0 .. rem - 1`:
   ```go
   for i := int64(0); i < rem; i++ {
       shares[i]++
   }
   ```
5. Return:
   ```go
   return SplitAllocation{
       FeeCents:    feeCents,
       NetCents:    netCents,
       SharesCents: shares,
   }, nil
   ```

### 4.4 Complexity
- **Time Complexity:** `O(n)` where `n = len(weights)` (two linear passes over `weights`, plus at most `n - 1` remainder increments).
- **Space Complexity:** `O(n)` for the returned `SharesCents` slice.

---

## 5. Error-Handling Behavior

| Condition | Return Value (`SplitAllocation`) | Error Returned |
|---|---|---|
| `grossCents < 0` | Zero value (`FeeCents: 0, NetCents: 0, SharesCents: nil`) | `ErrNegativeGrossCents` |
| Unknown `tier` | Zero value | Wrapped `ErrUnknownFeeTier` |
| `weights == nil` or `len(weights) == 0` | Zero value | `ErrEmptyWeights` |
| Any `weights[i] <= 0` | Zero value | Wrapped `ErrNonPositiveWeight` |

---

## 6. Verification Plan (`bpssplit/allocator_test.go`)

Unit tests will use Go's standard `testing` package with table-driven subtests (`t.Run`):
1. **All Fee Tiers (`REQ-1.1`–`REQ-1.5`):** Verify `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps) against `grossCents = 100000`.
2. **Remainder Distribution (`REQ-3.1`–`REQ-3.3`):** Verify `[1, 1, 1]` on `10000` (`TierRetail` -> `FeeCents=35, NetCents=9965, SharesCents=[3322, 3322, 3321]`) and `[1, 2, 3]` on `1000` (`TierInternal` -> `FeeCents=0, NetCents=1000, SharesCents=[167, 333, 500]`).
3. **Zero Gross Amount:** Verify `grossCents = 0` yields `FeeCents = 0`, `NetCents = 0`, and all-zero `SharesCents`.
4. **Cent Conservation Invariant:** Assert `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents` across all valid test cases.
5. **Error Paths (`REQ-4.1`–`REQ-4.4`):** Verify non-nil error and zero-value `SplitAllocation` (with `SharesCents == nil`) for negative gross, unknown tier, `nil` weights, empty weights, zero weight, and negative weight.
