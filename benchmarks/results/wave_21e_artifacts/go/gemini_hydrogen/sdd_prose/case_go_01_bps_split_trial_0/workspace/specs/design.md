# design.md
# Design Document: `bpssplit` — Basis-Points Fee & Pro-Rata Cent Allocator

## 1. Architecture & Module Layout

The `bpssplit` package targets **Go 1.24+** and uses only the Go standard library (`errors`, `fmt`) with no external dependencies or floating-point arithmetic.

### File Structure
- `bpssplit/allocator.go` — Public types, tier lookup table, input validation, exact basis-points fee deduction, and pro-rata cent distribution.
- `bpssplit/allocator_test.go` — Table-driven unit tests covering all tiers, remainder distribution, edge cases, conservation invariants, and validation errors.

---

## 2. Public API Definitions

All public identifiers, types, constants, struct fields, and function signatures match `spec.md` verbatim:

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

## 3. Internal Design & Lookup Tables

### Basis-Points Constant & Tier Mapping
To satisfy clean control flow without `if`/`else` or `switch` chains, tier resolution uses an unexported package-level lookup map:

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

Lookup is performed via `bps, ok := tierBpsRates[tier]`. If `!ok`, `AllocateBpsSplit` immediately returns a zero-value `SplitAllocation{}` and a descriptive error.

### Helper Decomposition
To keep `AllocateBpsSplit` concise with shallow nesting:
1. `validateAndSumWeights(weights []int64) (int64, error)` — Ensures `len(weights) > 0` and every weight `w > 0`, returning the exact `int64` sum `totalWeight`.
2. `distributeProRata(netCents int64, weights []int64, totalWeight int64) []int64` — Computes base pro-rata shares and distributes the remainder cents.

---

## 4. Algorithms & Invariants

### 4.1 Input Validation
1. If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("grossCents must be non-negative, got %d", grossCents)`.
2. Look up `bps, ok := tierBpsRates[tier]`. If `!ok`, return `SplitAllocation{}, fmt.Errorf("unknown fee tier %q", tier)`.
3. Call `totalWeight, err := validateAndSumWeights(weights)`:
   - If `len(weights) == 0` (covers both `nil` and empty slices), return an error.
   - Iterate over `weights`: if any `w <= 0`, return an error identifying the invalid index and weight.

### 4.2 Exact Fee & Net Calculation
Using exact `int64` arithmetic:
```
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```
Because `grossCents >= 0` and `0 <= bps <= 35 < 10_000`:
- `0 <= feeCents <= grossCents`
- `0 <= netCents <= grossCents`
- `feeCents + netCents == grossCents`

### 4.3 Pro-Rata Share Calculation & Remainder Distribution
Given `netCents >= 0`, `weights` of length `n >= 1`, and `totalWeight > 0`:
1. Allocate `shares := make([]int64, len(weights))` and `var allocated int64`.
2. For each `i, w := range weights`:
   ```
   base := (netCents * w) / totalWeight
   shares[i] = base
   allocated += base
   ```
3. Compute `rem := netCents - allocated`.
   - Since integer division truncates toward zero and all operands are non-negative, `0 <= rem < len(weights)` always holds.
4. Distribute `rem` one cent at a time to leading indices:
   ```
   for i := int64(0); i < rem; i++ {
       shares[i]++
   }
   ```
5. Return `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil`.

### 4.4 Guaranteed Postconditions (on `err == nil`)
- `FeeCents >= 0` and `NetCents >= 0`
- `len(SharesCents) == len(weights)`
- Every `SharesCents[i] >= 0`
- `sum(SharesCents) == NetCents`
- `FeeCents + sum(SharesCents) == grossCents`

---

## 5. Error-Handling Behavior

All failure modes return `(SplitAllocation{}, err)` where `err != nil`:

| Condition | Behavior |
|---|---|
| `grossCents < 0` | Returns zero `SplitAllocation` and descriptive error |
| `tier` not in `tierBpsRates` | Returns zero `SplitAllocation` and descriptive error |
| `weights == nil` or `len(weights) == 0` | Returns zero `SplitAllocation` and descriptive error |
| Any `weights[i] <= 0` | Returns zero `SplitAllocation` and descriptive error |

No errors are ignored or swallowed, and no panics are possible on invalid inputs.

---

## 6. Verification Plan (`bpssplit/allocator_test.go`)

The test suite will use standard `testing.T` table-driven tests verifying:
1. **All Tier Rates**: `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), `TierInternal` (0 bps).
2. **Remainder Distribution**: Equal and unequal weights producing `rem > 0`, verifying `+1` cent is added strictly to indices `0 <= i < rem`.
3. **Boundary Cases**: `grossCents = 0`, single weight `[]int64{1}`, and small `grossCents` where `FeeCents` truncates to `0`.
4. **Invariant Checks**: Explicit helper asserting `FeeCents + sum(SharesCents) == grossCents`, `sum(SharesCents) == NetCents`, `len(SharesCents) == len(weights)`, and all shares `>= 0`.
5. **Validation Errors**: Negative `grossCents`, unknown `FeeTier`, `nil` weights, empty `[]int64{}` weights, and `0` or negative weight elements.
