# design.md
# Design: `bpssplit` Basis-Point Fee & Pro-Rata Split Allocator

## 1. Architecture & Module Layout

The `bpssplit` package is a self-contained, zero-dependency Go 1.24+ package providing deterministic basis-point fee deduction and weighted pro-rata cent allocation using exact `int64` integer arithmetic.

### Package & File Structure

- `bpssplit/allocator.go`: Public types (`FeeTier`, `SplitAllocation`), tier schedule constants, private lookup table (`feeTierBps`), and `AllocateBpsSplit` implementation.
- `bpssplit/allocator_test.go`: Table-driven unit tests covering all fee tiers, remainder prefix distribution, zero gross amounts, cent conservation invariants, and all input validation error paths.

### Design Principles

1. **Exact Integer Arithmetic (No Floating Point):** All calculations use `int64` exclusively (`float32` and `float64` are strictly forbidden). Integer division truncates toward zero, and any truncated remainder is explicitly recovered and distributed deterministically.
2. **Table-Driven Tier Resolution:** Fee basis points are resolved via a package-level `map[FeeTier]int64` lookup table rather than conditional `if/else` or `switch` chains.
3. **Fail-Fast Validation:** All inputs (`grossCents`, `tier`, `weights`) are validated before any allocation arithmetic or slice allocation occurs. Invalid inputs return a zero `SplitAllocation{}` and a descriptive non-nil `error`.

---

## 2. Exact Public Type, Constant, and Function Definitions

```go
package bpssplit

// FeeTier identifies a fee schedule tier in basis points.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown of a gross amount.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier basis-point fee from grossCents and splits
// the remaining NetCents across weights using exact int64 arithmetic.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

---

## 3. Internal Data Structures & Constants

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

- `bpsDenominator` represents `10,000` basis points (100% = 10,000 bps).
- `feeTierBps` maps each valid `FeeTier` constant to its integer basis-point rate. Unknown `FeeTier` values are detected via the two-value map lookup `bps, ok := feeTierBps[tier]`.

---

## 4. Algorithms

### 4.1 Input Validation

Before performing arithmetic, `AllocateBpsSplit` validates inputs in order:

1. **Gross amount check:** If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)`.
2. **Tier lookup:** Look up `bps, ok := feeTierBps[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)`.
3. **Weights presence check:** If `len(weights) == 0` (covers both `nil` and empty slices), return `SplitAllocation{}, errors.New("bpssplit: weights must not be empty")`.
4. **Positive weights & total weight accumulation:** Iterate `i, w := range weights`. If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)`. Otherwise accumulate `totalWeight += w`.

### 4.2 Fee Deduction

Using exact `int64` arithmetic:

1. `feeCents := (grossCents * bps) / bpsDenominator`
2. `netCents := grossCents - feeCents`

Because `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents` and `netCents >= 0`, guaranteeing `feeCents + netCents == grossCents`.

### 4.3 Weighted Pro-Rata Base Share & Prefix Remainder Distribution

1. Allocate `shares := make([]int64, len(weights))` and initialize `var allocated int64`.
2. **Base share pass:** For each `i, w := range weights`:
   - `base := (netCents * w) / totalWeight`
   - `shares[i] = base`
   - `allocated += base`
3. **Remainder computation:**
   - `rem := netCents - allocated`
   - Since each `base_i = floor(netCents * w_i / totalWeight)`, `sum(base_i) <= netCents`, and the total truncation error across `n = len(weights)` terms is strictly less than `n`, i.e. `0 <= rem < int64(len(weights))`.
4. **Prefix remainder distribution:**
   - For `i := int64(0); i < rem; i++`:
     - `shares[i]++`
5. Return:
   ```go
   SplitAllocation{
       FeeCents:    feeCents,
       NetCents:    netCents,
       SharesCents: shares,
   }, nil
   ```

### 4.4 Cent Conservation Invariant

For every call returning `err == nil`:
- `len(SharesCents) == len(weights)`
- `sum(SharesCents) == allocated + rem == netCents`
- `FeeCents + sum(SharesCents) == feeCents + netCents == grossCents`

#### Walkthrough of Key Scenarios
- `grossCents = 10000`, `TierRetail` (`35` bps), `weights = [1, 1, 1]`:
  - `FeeCents = (10000 * 35) / 10000 = 35`, `NetCents = 9965`.
  - `totalWeight = 3`, `base_i = 9965 / 3 = 3321`, `allocated = 9963`, `rem = 2`.
  - Prefix `+1` applied to indices `0, 1` -> `SharesCents = [3322, 3322, 3321]`, sum = `9965`, `35 + 9965 = 10000`.
- `grossCents = 1000`, `TierInternal` (`0` bps), `weights = [1, 2, 3]`:
  - `FeeCents = 0`, `NetCents = 1000`, `totalWeight = 6`.
  - `base = [166, 333, 500]`, `allocated = 999`, `rem = 1`.
  - Prefix `+1` applied to index `0` -> `SharesCents = [167, 333, 500]`, sum = `1000`.
- `grossCents = 0`, `TierPlus` (`20` bps), `weights = [2, 3]`:
  - `FeeCents = 0`, `NetCents = 0`, `base = [0, 0]`, `rem = 0` -> `SharesCents = [0, 0]`.

---

## 5. Error Handling Behavior

All invalid inputs fail fast with a zero `SplitAllocation{}` (`FeeCents: 0, NetCents: 0, SharesCents: nil`) and a descriptive `error`:

| Condition | Requirement | Behavior |
|---|---|---|
| `grossCents < 0` | REQ-5 | Returns `SplitAllocation{}` and non-nil `error` indicating negative `grossCents` |
| `tier` not in `feeTierBps` | REQ-6 | Returns `SplitAllocation{}` and non-nil `error` identifying the unknown `FeeTier` |
| `weights == nil` or `len(weights) == 0` | REQ-7 | Returns `SplitAllocation{}` and non-nil `error` indicating empty weights |
| Any `weights[i] <= 0` | REQ-8 | Returns `SplitAllocation{}` and non-nil `error` identifying the index and non-positive weight |

---

## 6. Verification & Test Plan (`bpssplit/allocator_test.go`)

Unit tests in `bpssplit/allocator_test.go` will verify:
1. **All 5 `FeeTier` constants:** `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), `TierInternal` (0 bps) produce exact expected `FeeCents` and `NetCents`.
2. **Acceptance scenarios:** Exact match for retail equal-weight remainder distribution (`[3322, 3322, 3321]`), internal unequal-weight split (`[167, 333, 500]`), and zero gross cents (`[0, 0]`).
3. **Cent conservation invariant:** Property-style table tests across varied `grossCents` (including `0`, `1`, odd/prime amounts, and large amounts), all tiers, and varied weight slices asserting `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
4. **All error paths:** Negative `grossCents` (`-1`, `-100`), unknown `FeeTier` (`FeeTier("gold")`, `FeeTier("")`), `nil` and empty `[]int64{}` weights, and zero/negative weight elements (`[3, 0, 2]`, `[3, -1]`, `[-5]`), asserting non-nil `error` and zero `SplitAllocation`.
