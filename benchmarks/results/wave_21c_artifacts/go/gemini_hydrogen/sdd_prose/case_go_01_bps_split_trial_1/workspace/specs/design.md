# Design Document: `bpssplit` — Basis-Point Fee & Pro-Rata Cent Allocator

## 1. Overview

The `bpssplit` package (Go 1.24+) implements deterministic, exact `int64` arithmetic for deducting a tier-based basis-point (`bps`) fee from a gross cent amount and distributing the resulting net cents across weighted participants. Floating-point types (`float32`, `float64`) are strictly prohibited so that total cents are always conserved: `FeeCents + sum(SharesCents) == grossCents`.

---

## 2. Module & File Architecture

- **Package**: `bpssplit`
- **Target Toolchain**: Go 1.24+
- **Files**:
  - `bpssplit/allocator.go` — Public types, tier constants, lookup table, input validation, fee deduction, and pro-rata distribution.
  - `bpssplit/allocator_test.go` — Table-driven unit tests verifying all functional requirements, acceptance scenarios, error paths, and cent-conservation invariants.

No external dependencies are required; the implementation uses only the Go standard library (`fmt`).

---

## 3. Public API & Data Models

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

## 4. Internal Design & Lookup Tables

### 4.1 Basis-Point Lookup Table

Rather than branching with `if/else` or `switch` statements, tier resolution uses a package-level lookup map and constant denominator:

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

- Satisfies **REQ-1** and **REQ-5**.
- Lookup returns `(bps, ok)`; if `!ok`, `AllocateBpsSplit` fails fast with a descriptive error.

### 4.2 Helper Decomposition

To keep `AllocateBpsSplit` focused and readable with shallow nesting:

1. `validateAndSumWeights(weights []int64) (int64, error)`
   - Rejects `len(weights) == 0` (covering both `nil` and empty slices).
   - Iterates through `weights`, rejecting any element `w <= 0` with its index and value.
   - Returns `totalWeight` (`sum(weights)`).
2. `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)`
   - Validates `grossCents >= 0`.
   - Resolves `bps` via `tierBps[tier]`.
   - Calls `validateAndSumWeights(weights)`.
   - Computes exact fee, net cents, base shares, and prefix remainder distribution.

---

## 5. Algorithms (Exact Integer Arithmetic)

### 5.1 Input Validation (REQ-4, REQ-5, REQ-6, REQ-7)

Validation runs before any allocation:

1. If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)`.
2. Look up `bps, ok := tierBps[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)`.
3. If `len(weights) == 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: weights must be non-empty")`.
4. For each index `i` and weight `w` in `weights`: if `w <= 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)`. Otherwise add `w` to `totalWeight`.

All error paths return a zero-value `SplitAllocation{}` (`FeeCents: 0`, `NetCents: 0`, `SharesCents: nil`) and a non-nil `error`.

### 5.2 Fee & Net Calculation (REQ-2, REQ-8)

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

- Uses pure `int64` multiplication and truncating integer division.
- When `grossCents == 0`, `feeCents` is `0` and `netCents` is `0`.

### 5.3 Pro-Rata Base & Prefix Remainder Distribution (REQ-3, REQ-8)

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
```

- Because `base_i = floor(netCents * w_i / totalWeight)` for `netCents >= 0` and `w_i > 0`, the sum of `base_i` satisfies `netCents - len(weights) < allocated <= netCents`.
- Therefore `0 <= rem < int64(len(weights))`, guaranteeing `i < rem` is always within bounds of `shares`.
- Adding `+1` to each prefix index `0 <= i < rem` yields `sum(shares) == allocated + rem == netCents`, so `FeeCents + sum(SharesCents) == grossCents` holds unconditionally.
- When `grossCents == 0`, `netCents == 0`, `allocated == 0`, `rem == 0`, and `shares` is a slice of length `len(weights)` containing all `0`s (REQ-8).

---

## 6. Error-Handling Summary

| Condition | Return Value | Error Behavior |
|---|---|---|
| `grossCents < 0` | `SplitAllocation{}` | Non-nil `error` describing negative `grossCents` |
| `tier` not in `tierBps` | `SplitAllocation{}` | Non-nil `error` naming the unknown `FeeTier` |
| `weights == nil` or `len(weights) == 0` | `SplitAllocation{}` | Non-nil `error` indicating empty weights |
| Any `weights[i] <= 0` | `SplitAllocation{}` | Non-nil `error` identifying index `i` and invalid weight |
| Valid inputs (including `grossCents == 0`) | Populated `SplitAllocation` | `nil` |

---

## 7. Verification Strategy (`bpssplit/allocator_test.go`)

Unit tests in `bpssplit/allocator_test.go` will use table-driven subtests (`t.Run`) to verify:

1. **All Tier Rates**: `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), `TierInternal` (0 bps).
2. **Exact Splits & Prefix Remainders**:
   - Even split without remainder (`100_000`, `TierRetail`, `{1, 1}` -> `FeeCents: 350`, `NetCents: 99_650`, `SharesCents: {49_825, 49_825}`).
   - Equal weights with remainder (`10_000`, `TierInternal`, `{1, 1, 1}` -> `SharesCents: {3_334, 3_333, 3_333}`).
   - Weighted split with remainder (`1_000`, `TierPrime`, `{2, 3, 2}` -> `FeeCents: 1`, `NetCents: 999`, `SharesCents: {286, 428, 285}`).
   - Multi-cent remainder (`rem > 1`, e.g., `rem = 2` across 3+ participants) confirming prefix indices `[0..rem-1]` receive `+1`.
3. **Zero Gross Cents**: `grossCents = 0` returns zeroed `FeeCents`, `NetCents`, and `SharesCents` of length `len(weights)`.
4. **Conservation Invariant**: Every valid test case explicitly asserts `res.FeeCents + res.NetCents == grossCents` and `res.FeeCents + sum(res.SharesCents) == grossCents`.
5. **Error Cases**: Negative `grossCents`, unknown `FeeTier`, `nil` weights, empty `[]int64{}` weights, zero weight, and negative weight all return zero-value `SplitAllocation` and non-nil `error`.
