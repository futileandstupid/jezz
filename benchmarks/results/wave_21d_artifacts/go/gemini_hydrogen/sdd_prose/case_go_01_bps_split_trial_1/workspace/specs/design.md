# Design: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Module Architecture

- **Target Runtime:** Go 1.24+
- **Package:** `bpssplit`
- **File Layout:**
  - `bpssplit/allocator.go` — Public types, `FeeTier` constants, internal basis-points lookup table, input validation, and `AllocateBpsSplit` implementation.
  - `bpssplit/allocator_test.go` — Table-driven unit tests covering all tiers, remainder distribution, edge cases, error paths, and strict cent conservation invariants.
- **Dependencies:** Standard library only (`errors`, `fmt`). No floating-point types (`float32`, `float64`) are used anywhere in the package.

## 2. Public Types, Constants, and Function Signatures

All public identifiers in `bpssplit/allocator.go` MUST match `spec.md` verbatim:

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

var tierBps = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}
```

Using a package-level lookup map (`tierBps`) provides O(1) tier resolution and avoids branching `if/else` or `switch` chains.

## 3. Algorithms & Data Flow

`AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` executes in four deterministic stages:

### Stage 1: Input Validation
1. **Non-negative gross amount (REQ-5):** If `grossCents < 0`, return `SplitAllocation{}, err`.
2. **Valid fee tier (REQ-6):** Look up `bps, ok := tierBps[tier]`. If `!ok`, return `SplitAllocation{}, err`.
3. **Non-empty weights (REQ-7):** If `len(weights) == 0`, return `SplitAllocation{}, err`.
4. **Positive weights & total weight accumulation (REQ-8):** Iterate `i, w := range weights`. If `w <= 0`, return `SplitAllocation{}, err`. Accumulate `totalWeight += w`.

### Stage 2: Exact Fee & Net Computation (REQ-2)
Using exact `int64` integer division (truncating toward zero, equivalent to floor for non-negative operands):

```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```

Because `0 <= bps <= 35 < 10_000` and `grossCents >= 0`, `0 <= feeCents <= grossCents` and `netCents >= 0`.

### Stage 3: Pro-Rata Base Shares & Remainder Distribution (REQ-3)
1. Allocate `shares := make([]int64, len(weights))` and initialize `var allocated int64`.
2. For each index `i` in `0 .. len(weights)-1`:
   ```go
   base := (netCents * weights[i]) / totalWeight
   shares[i] = base
   allocated += base
   ```
3. Compute the remainder:
   ```go
   rem := netCents - allocated
   ```
   Because each `base_i` is the integer floor of `netCents * weights[i] / totalWeight` and `sum(weights[i]) == totalWeight`, the remainder satisfies `0 <= rem < int64(len(weights))`.
4. Distribute `+1` cent to each prefix index `i` from `0` to `rem - 1`:
   ```go
   for i := int64(0); i < rem; i++ {
       shares[i]++
   }
   ```

### Stage 4: Result Construction & Conservation Guarantee (REQ-4)
Return:
```go
SplitAllocation{
	FeeCents:    feeCents,
	NetCents:    netCents,
	SharesCents: shares,
}, nil
```

By construction:
- `len(SharesCents) == len(weights)`
- `sum(SharesCents) == allocated + rem == NetCents`
- `FeeCents + sum(SharesCents) == feeCents + netCents == grossCents`

## 4. Error-Handling Behavior

All validation failures return a zero-value `SplitAllocation{}` (`FeeCents: 0`, `NetCents: 0`, `SharesCents: nil`) and a non-nil, descriptive `error`:

| Condition | Requirement | Error Behavior |
| --- | --- | --- |
| `grossCents < 0` | REQ-5 | Return `SplitAllocation{}` and `fmt.Errorf("grossCents must be non-negative, got %d", grossCents)` |
| `tier` not in `tierBps` | REQ-6 | Return `SplitAllocation{}` and `fmt.Errorf("unknown fee tier %q", tier)` |
| `len(weights) == 0` | REQ-7 | Return `SplitAllocation{}` and `errors.New("weights must not be empty")` |
| Any `weights[i] <= 0` | REQ-8 | Return `SplitAllocation{}` and `fmt.Errorf("weights[%d] must be positive, got %d", i, w)` |

## 5. Verification Strategy (`bpssplit/allocator_test.go`)

Table-driven unit tests using Go's standard `testing` package:
1. **Acceptance Scenarios (REQ-1..REQ-4):**
   - `grossCents = 10000`, `TierRetail`, `weights = [1, 1]` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = [4983, 4982]`.
   - `grossCents = 100`, `TierInternal`, `weights = [1, 1, 1]` -> `FeeCents = 0`, `NetCents = 100`, `SharesCents = [34, 33, 33]`.
   - `grossCents = 0`, `TierSovereign`, `weights = [2, 3]` -> `FeeCents = 0`, `NetCents = 0`, `SharesCents = [0, 0]`.
2. **Tier Coverage (REQ-1):**
   - Verify exact basis-points deduction across all five tiers (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`).
3. **Weighted & Remainder Edge Cases (REQ-3, REQ-4):**
   - Unequal weights with non-zero remainder distributed strictly to prefix `0 .. rem - 1`.
   - Single-element `weights` slice receiving 100% of `NetCents`.
   - Strict conservation invariant check on every valid test case: `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
4. **Error Cases (REQ-5..REQ-8):**
   - Negative `grossCents` (`-1`).
   - Unknown `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`).
   - Empty `weights` (`[]int64{}`) and `nil` `weights`.
   - Zero weight (`[]int64{3, 0, 2}`) and negative weight (`[]int64{3, -1, 2}`).
   - Assert returned `SplitAllocation` is zero-valued on error.