# design.md
# Design: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Module Architecture & File Layout

The `bpssplit` package is a self-contained, zero-dependency Go 1.24+ library package designed for exact integer monetary fee deduction and deterministic pro-rata cent distribution.

### Package & Files
- `bpssplit/allocator.go`: Defines the public `FeeTier` type and constants, `SplitAllocation` struct, private fee-tier lookup table, validation helpers, and `AllocateBpsSplit`.
- `bpssplit/allocator_test.go`: Unit test suite (`package bpssplit` or `package bpssplit_test`) verifying all acceptance scenarios, error conditions, zero-gross behavior, and cent-conservation invariants.

### Design Principles
- **No Floating-Point Arithmetic:** All monetary computations use `int64` integer division and subtraction exclusively (`float32`/`float64` are never used).
- **Table-Driven Tier Lookup:** `FeeTier` to basis-points mapping uses a package-level lookup map rather than `if/else` or `switch` chains.
- **Fail-Fast Validation:** All input invariants are validated before allocation, returning a zero-value `SplitAllocation{}` and a descriptive `error` on the first violation.
- **Cohesive Helpers:** Input validation/weight summation and pro-rata distribution are factored into small, single-purpose unexported helpers with shallow nesting.

---

## 2. Public Types, Constants & Function Signatures

```go
package bpssplit

// FeeTier identifies a named platform fee schedule in basis points.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact fee, net amount, and per-recipient cent shares.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit computes the basis-points fee for grossCents under tier and
// distributes the remaining net cents across weights using deterministic +1 cent
// prefix remainder allocation.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

---

## 3. Internal Data Structures & Helpers

### 3.1 Basis-Points Lookup Table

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

- `lookupTierBps(tier FeeTier) (int64, error)`: Performs a map lookup in `tierBps`. Returns an error if `!ok`.

### 3.2 Weight Validation & Summation Helper

- `validateAndSumWeights(weights []int64) (int64, error)`:
  1. If `len(weights) == 0` (covers both `nil` and empty slice `[]int64{}`), returns `0` and an error.
  2. Iterates over `weights` with index `i`:
     - If `weights[i] <= 0`, returns `0` and a descriptive error identifying the invalid index/weight.
     - Accumulates `totalWeight += weights[i]`.
  3. Returns `totalWeight, nil`.

### 3.3 Pro-Rata Distribution Helper

- `distributeProRata(netCents int64, weights []int64, totalWeight int64) []int64`:
  1. Allocates `shares := make([]int64, len(weights))`.
  2. If `netCents == 0`, returns `shares` immediately (all elements `0`).
  3. Computes base shares and tracks `allocated` sum:
     - `base := (netCents * weights[i]) / totalWeight`
     - `shares[i] = base`
     - `allocated += base`
  4. Computes `rem := netCents - allocated`.
  5. Distributes `+1` cent to the prefix `0 .. rem-1`: for `i := int64(0); i < rem; i++ { shares[i]++ }`.
  6. Returns `shares`.

---

## 4. Algorithms & Conservation Invariants

### 4.1 Step-by-Step Execution of `AllocateBpsSplit`

1. **Validate `grossCents`:** If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf(...)`.
2. **Resolve `tier`:** Look up `bps` in `tierBps`; if not found, return `SplitAllocation{}, fmt.Errorf(...)`.
3. **Validate & sum `weights`:** Call `validateAndSumWeights(weights)`; if `err != nil`, return `SplitAllocation{}, err`.
4. **Compute fee and net cents:**
   - `feeCents := (grossCents * bps) / bpsDenominator`
   - `netCents := grossCents - feeCents`
   - Note: Since `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents` and `netCents >= 0`.
5. **Distribute `netCents`:**
   - `shares := distributeProRata(netCents, weights, totalWeight)`
6. **Return result:**
   - Return `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil`.

### 4.2 Mathematical Invariants

- **Remainder Bounds:** Because each `base_i = floor((netCents * weights[i]) / totalWeight)`, the sum of base shares satisfies:
  `netCents - len(weights) < sum(base_i) <= netCents`.
  Therefore `0 <= rem < len(weights)`, guaranteeing that indexing `shares[0 .. rem-1]` is always in bounds.
- **Strict Conservation:**
  `sum(SharesCents) = sum(base_i) + rem = netCents`.
  `FeeCents + sum(SharesCents) = feeCents + netCents = grossCents`.
- **Zero Gross Fast Path:** When `grossCents == 0` and inputs are valid, `feeCents == 0`, `netCents == 0`, and `SharesCents` has length `len(weights)` with all `0` values.

---

## 5. Error-Handling Behavior

All error paths return a zero-value `SplitAllocation{}` (`FeeCents: 0, NetCents: 0, SharesCents: nil`) and a descriptive non-nil `error`:

| Condition | Requirement | Error Behavior |
|---|---|---|
| `grossCents < 0` | REQ-4 | Returns `SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)` |
| `tier` not in `tierBps` | REQ-5 | Returns `SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)` |
| `len(weights) == 0` (`nil` or empty) | REQ-6 | Returns `SplitAllocation{}, errors.New("bpssplit: weights must not be empty")` |
| Any `weights[i] <= 0` | REQ-7 | Returns `SplitAllocation{}, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, weights[i])` |

No errors are ignored or swallowed.

---

## 6. Verification & Test Plan (`bpssplit/allocator_test.go`)

The test suite will use standard `testing` table-driven tests covering:

1. **All Five Fee Tiers:**
   - `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), `TierInternal` (0 bps).
2. **Pro-Rata & Prefix Remainder Scenarios:**
   - Retail fee with remainder (`grossCents = 10000`, `TierRetail`, `weights = [1, 1]` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = [4983, 4982]`).
   - Even split with zero remainder (`grossCents = 10000`, `TierPlus`, `weights = [1, 1]` -> `FeeCents = 20`, `NetCents = 9980`, `SharesCents = [4990, 4990]`).
   - Sovereign fee with 3-way split (`grossCents = 10000`, `TierSovereign`, `weights = [1, 1, 1]` -> `FeeCents = 3`, `NetCents = 9997`, `SharesCents = [3333, 3332, 3332]`).
   - Internal tier zero fee (`grossCents = 505`, `TierInternal`, `weights = [2, 3]` -> `FeeCents = 0`, `NetCents = 505`, `SharesCents = [202, 303]`).
3. **Zero Gross Amount:**
   - `grossCents = 0`, `TierRetail`, `weights = [10, 20, 30]` -> `FeeCents = 0`, `NetCents = 0`, `SharesCents = [0, 0, 0]`.
4. **Validation Error Cases:**
   - Negative `grossCents` (`-1`, `-100`).
   - Unknown `FeeTier` (`FeeTier("vip")`, `FeeTier("")`).
   - `nil` weights and empty `[]int64{}` weights.
   - Zero and negative weight elements (`[3, 0, 2]`, `[3, -1]`, `[0]`).
5. **Conservation Property Check:**
   - Across a matrix of gross amounts, tiers, and weight vectors, assert `alloc.FeeCents + sum(alloc.SharesCents) == grossCents` and `sum(alloc.SharesCents) == alloc.NetCents`.