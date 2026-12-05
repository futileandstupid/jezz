# design.md
# Architecture & Design: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Overview & Module Architecture

The `bpssplit` package provides deterministic, exact integer-arithmetic basis-points (bps) fee deduction and weighted pro-rata cent allocation targeting **Go 1.24+**.

### Package Layout

- `bpssplit/allocator.go` — Public types (`FeeTier`, `SplitAllocation`), tier-to-bps lookup table, input validation, and `AllocateBpsSplit` implementation.
- `bpssplit/allocator_test.go` — Unit tests covering all fee tiers, remainder distribution, conservation invariants, zero-amount edge cases, and validation error paths.

### Design Principles

1. **Exact Integer Arithmetic (No Floats):** All monetary and weight computations use `int64` exclusively (`float32` and `float64` are forbidden). Every cent is conserved: `FeeCents + sum(SharesCents) == grossCents`.
2. **Table-Driven Tier Resolution:** `FeeTier` values map to basis-points rates via an unexported lookup map (`tierBpsRates`), avoiding conditional chains.
3. **Fail-Fast Validation:** All inputs are validated before any allocation or computation occurs, returning a zero-value `SplitAllocation{}` and a descriptive `error` on invalid input.
4. **Zero External Dependencies:** Uses only the Go standard library (`errors`, `fmt`).

---

## 2. Public Types, Constants & Function Signatures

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

## 3. Internal Data Structures

### Basis-Points Divisor Constant

```go
const bpsDenominator int64 = 10_000
```

### Fee Tier Lookup Table

An unexported package-level map resolves `FeeTier` to its integer basis-points rate:

```go
var tierBpsRates = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}
```

Lookup is `O(1)` via `bps, ok := tierBpsRates[tier]`.

---

## 4. Algorithms & Data Flow

### Step 1: Input Validation
`AllocateBpsSplit` validates inputs in the following order, returning `(SplitAllocation{}, err)` on the first failure:

1. **Gross amount check:** If `grossCents < 0`, return `errors.New("bpssplit: grossCents must be non-negative")`.
2. **Fee tier lookup:** Look up `tier` in `tierBpsRates`. If `!ok`, return `fmt.Errorf("bpssplit: unknown fee tier %q", tier)`.
3. **Weights non-empty check:** If `len(weights) == 0`, return `errors.New("bpssplit: weights must not be empty")`.
4. **Positive weights & total weight accumulation:** Iterate over `weights` (`i, w := range weights`). If `w <= 0`, return `fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)`. Otherwise accumulate `totalWeight += w`.

### Step 2: Basis-Points Fee & Net Computation
Using exact `int64` arithmetic (truncating toward zero, which equals floor division for non-negative operands):

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

Since `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.

### Step 3: Weighted Pro-Rata Split & Remainder Distribution
Allocate `shares := make([]int64, len(weights))` and track `var allocatedSum int64`:

1. **Base shares:** For each index `i` in `0 .. len(weights)-1`:
   ```go
   base := (netCents * weights[i]) / totalWeight
   shares[i] = base
   allocatedSum += base
   ```
2. **Remainder computation:**
   ```go
   rem := netCents - allocatedSum
   ```
   **Invariant:** Because each `base_i` truncates `(netCents * weights[i]) / totalWeight` by strictly less than `1`, the sum of truncated fractions satisfies `0 <= rem < len(weights)`.
3. **Deterministic prefix remainder distribution:** For `i := int64(0); i < rem; i++`:
   ```go
   shares[i]++
   ```
4. **Return result:**
   ```go
   return SplitAllocation{
       FeeCents:    feeCents,
       NetCents:    netCents,
       SharesCents: shares,
   }, nil
   ```

### Conservation Invariants
For every valid call:
- `len(SharesCents) == len(weights)`
- `sum(SharesCents) == allocatedSum + rem == NetCents`
- `FeeCents + sum(SharesCents) == FeeCents + NetCents == grossCents`

---

## 5. Error-Handling Behavior

| Condition | Returned `SplitAllocation` | Returned `error` |
|---|---|---|
| `grossCents < 0` | Zero value (`FeeCents: 0, NetCents: 0, SharesCents: nil`) | Non-nil descriptive error |
| `tier` not in `tierBpsRates` | Zero value | Non-nil descriptive error naming the tier |
| `weights` is `nil` or `len(weights) == 0` | Zero value | Non-nil descriptive error |
| Any `weights[i] <= 0` | Zero value | Non-nil descriptive error with index and value |
| All inputs valid (`grossCents >= 0`, valid `tier`, non-empty positive `weights`) | Populated `SplitAllocation` | `nil` |

---

## 6. Verification & Test Plan (`bpssplit/allocator_test.go`)

Unit tests in package `bpssplit` will use table-driven subtests (`t.Run`) to verify:

1. **All Fee Tiers:** `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps) against expected `FeeCents` and `NetCents`.
2. **Remainder Distribution:** Equal and asymmetric weights producing non-zero remainders (e.g., `grossCents = 10000`, `TierRetail`, `weights = []int64{1, 1, 1}` -> `{3322, 3322, 3321}`), verifying leading-index `+1` allocation.
3. **Zero Remainder:** Exact divisibility cases (e.g., `grossCents = 10000`, `TierPlus`, `weights = []int64{1, 3}` -> `{2495, 7485}`).
4. **Zero Gross Amount:** `grossCents = 0` yielding `FeeCents == 0`, `NetCents == 0`, and zeroed `SharesCents` matching `len(weights)`.
5. **Conservation Invariant:** Every valid test case asserts `len(res.SharesCents) == len(weights)`, `sum(res.SharesCents) == res.NetCents`, and `res.FeeCents + sum(res.SharesCents) == grossCents`.
6. **Validation Errors:** Negative `grossCents`, unknown `FeeTier("enterprise")`, `nil` weights, empty `[]int64{}` weights, zero weight, and negative weight all return a non-nil `error` and zero-value `SplitAllocation`.
