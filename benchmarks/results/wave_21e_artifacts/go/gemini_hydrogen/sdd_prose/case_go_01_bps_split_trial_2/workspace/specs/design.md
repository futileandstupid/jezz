# Design Document: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Architecture & Package Layout

The `bpssplit` package is a self-contained, zero-dependency Go 1.24+ library implementing deterministic, exact integer (`int64`) basis-point fee deduction and pro-rata net cent distribution.

### File Structure
- `bpssplit/allocator.go`: Public API types, fee-tier constants, lookup table, input validation, and `AllocateBpsSplit` implementation.
- `bpssplit/allocator_test.go`: Standard `testing` unit test suite covering all fee tiers, exact splits, prefix remainder distribution, zero-gross handling, conservation invariants, and invalid-input error paths.

### Design Principles
- **Exact Integer Arithmetic:** All calculations use `int64` division and subtraction. No `float32` or `float64` operations are used anywhere in the package.
- **Table-Driven Tier Resolution:** `FeeTier` values are resolved to basis points via a package-level lookup map (`tierBps`) rather than `if/else` or `switch` chains.
- **Fail-Fast Validation:** All inputs (`grossCents`, `tier`, `weights`) are validated before allocation, returning a zero-value `SplitAllocation{}` and a descriptive `error` on any invalid input.
- **Uniform Zero-Gross Handling:** `grossCents == 0` flows through the same arithmetic path as positive gross amounts without special-case branching, naturally producing `FeeCents = 0`, `NetCents = 0`, and a zero-initialized `SharesCents` slice of length `len(weights)`.

---

## 2. Public Types, Constants, and Function Signatures

All exported identifiers in `bpssplit/allocator.go` match `spec.md` verbatim:

```go
package bpssplit

// FeeTier identifies the fee schedule applied to a gross cent amount.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact fee, net amount, and per-recipient shares in cents.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the tier basis-point fee from grossCents and distributes
// the remaining NetCents across weights using exact integer arithmetic with
// deterministic prefix remainder distribution.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

---

## 3. Internal Constants & Lookup Table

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

---

## 4. Algorithms & Control Flow

### 4.1 Input Validation
`AllocateBpsSplit` validates inputs in order and returns `(SplitAllocation{}, err)` immediately on failure:
1. **Gross amount check (`REQ-2`):** If `grossCents < 0`, return `fmt.Errorf("grossCents must be non-negative, got %d", grossCents)`.
2. **Fee tier lookup (`REQ-1`, `REQ-3`):** Look up `bps, ok := tierBps[tier]`. If `!ok`, return `fmt.Errorf("unknown fee tier %q", tier)`.
3. **Weights slice check (`REQ-4`):**
   - If `len(weights) == 0` (covers both `nil` and empty `[]int64{}`), return `errors.New("weights must not be empty")`.
   - Iterate `i, w := range weights`: if `w <= 0`, return `fmt.Errorf("weights[%d] must be positive, got %d", i, w)`; otherwise accumulate `totalWeight += w`.

### 4.2 Fee & Net Calculation (`REQ-5`, `REQ-7`)
Using exact `int64` arithmetic:
```go
feeCents := (grossCents * bps) / bpsDenominator
netCents := grossCents - feeCents
```
- Because `0 <= bps <= 35` and `bpsDenominator == 10_000`, `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.
- When `grossCents == 0`, `feeCents == 0` and `netCents == 0`.

### 4.3 Pro-Rata Base & Prefix Remainder Distribution (`REQ-6`)
1. Allocate `shares := make([]int64, len(weights))` and initialize `var allocated int64`.
2. **Base share pass:** For each `i, w := range weights`:
   ```go
   base := (netCents * w) / totalWeight
   shares[i] = base
   allocated += base
   ```
3. **Remainder calculation:**
   ```go
   rem := netCents - allocated
   ```
   Since each truncated division `(netCents * w) / totalWeight` leaves a non-negative remainder strictly less than `totalWeight`, the sum of remainders `rem` satisfies `0 <= rem < len(weights)`.
4. **Prefix remainder distribution:**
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

### 4.4 Conservation Invariant
For all valid inputs:
- `sum(SharesCents) == allocated + rem == NetCents`
- `FeeCents + sum(SharesCents) == FeeCents + NetCents == grossCents`

---

## 5. Error Handling Behavior

| Condition | Return Value | Error Behavior |
|---|---|---|
| `grossCents < 0` | `SplitAllocation{}` | Non-nil descriptive error naming `grossCents` |
| `tier` not in `tierBps` | `SplitAllocation{}` | Non-nil descriptive error naming the unknown `tier` |
| `len(weights) == 0` | `SplitAllocation{}` | Non-nil descriptive error indicating empty weights |
| Any `weights[i] <= 0` | `SplitAllocation{}` | Non-nil descriptive error naming index `i` and value |
| Valid inputs (`grossCents >= 0`) | Populated `SplitAllocation` | `nil` |

---

## 6. Verification & Test Plan (`bpssplit/allocator_test.go`)

Unit tests in `package bpssplit` (or `bpssplit_test`) will use table-driven `testing.T` subtests to verify:
1. **All Fee Tiers (`REQ-1`, `REQ-5`):** `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), `TierInternal` (0 bps).
2. **Acceptance Scenarios:**
   - `grossCents = 10000`, `TierRetail`, `weights = []int64{1, 1, 1}` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = []int64{3322, 3322, 3321}`.
   - `grossCents = 100`, `TierInternal`, `weights = []int64{2, 3}` -> `FeeCents = 0`, `NetCents = 100`, `SharesCents = []int64{40, 60}`.
3. **Zero Gross (`REQ-7`):** `grossCents = 0`, `TierPrime`, `weights = []int64{1, 2}` -> `FeeCents = 0`, `NetCents = 0`, `SharesCents = []int64{0, 0}`.
4. **Prefix Remainder & Conservation Invariants (`REQ-6`):** Multi-recipient weighted splits with non-zero remainders verifying exact prefix `+1` distribution and `FeeCents + sum(SharesCents) == grossCents`.
5. **Error Paths (`REQ-2`, `REQ-3`, `REQ-4`):**
   - Negative `grossCents` (`-1`, `-1000`)
   - Unknown `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`)
   - Empty and `nil` `weights` slices
   - Non-positive weights (`[]int64{2, 0, 1}`, `[]int64{2, -1}`, `[]int64{0}`)
   - Verify zero `SplitAllocation` is returned alongside non-nil `error`.
