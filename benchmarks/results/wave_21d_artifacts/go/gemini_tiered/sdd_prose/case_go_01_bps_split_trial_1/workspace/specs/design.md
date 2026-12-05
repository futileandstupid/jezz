# Design Document: Basis-Point Fee and Pro-Rata Cent Split Allocator (`bpssplit`)

## 1. Architecture & Module Layout

The `bpssplit` package is a self-contained, zero-dependency Go 1.24+ library package using only the Go standard library (`fmt`, and `testing` in tests). It has a single cohesive responsibility: deterministic, exact integer calculation of basis-point fees and pro-rata cent splits.

### File Layout

| File | Responsibility |
| --- | --- |
| `bpssplit/allocator.go` | Public types (`FeeTier`, `SplitAllocation`), tier constants, private lookup table (`feeTierBps`), and `AllocateBpsSplit` implementation. |
| `bpssplit/allocator_test.go` | Table-driven unit tests verifying all requirements (`REQ-01`–`REQ-13`), conservation invariants, edge cases, and error paths. |

### Design Principles
- **No Floating-Point Arithmetic**: All calculations use `int64` exclusively to guarantee exact monetary precision and strict cent conservation.
- **Lookup-Table Dispatch**: Basis-point rates are stored in a package-level map (`map[FeeTier]int64`) rather than conditional chains.
- **Immutability**: The caller-supplied `weights` slice is read-only and never mutated; `SharesCents` is always freshly allocated.
- **Fail-Fast Validation**: All preconditions are validated before performing allocation arithmetic, returning a zero `SplitAllocation{}` and a descriptive `error` on failure.

---

## 2. Public API Definitions

All exported identifiers, types, constants, struct fields, and signatures match `spec.md` verbatim:

```go
package bpssplit

// FeeTier identifies a supported basis-point fee schedule.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown of a gross amount into
// the deducted fee, post-fee net amount, and per-recipient shares.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts the basis-point fee for tier from grossCents and
// distributes the resulting NetCents across recipients proportionally to weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)
```

### Internal Constants & Lookup Table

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

---

## 3. Algorithms & Data Flow

### 3.1 Execution Pipeline

1. **Validate `grossCents`** (`REQ-03`):
   - If `grossCents < 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)`.

2. **Resolve `tier` via Lookup Table** (`REQ-01`, `REQ-02`):
   - Perform `bps, ok := feeTierBps[tier]`.
   - If `!ok`, return `SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)`.

3. **Validate `weights` & Compute `totalWeight`** (`REQ-04`, `REQ-05`):
   - If `len(weights) == 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: weights must be non-empty")`.
   - Initialize `var totalWeight int64 = 0`.
   - For each index `i` and value `w` in `weights`:
     - If `w <= 0`, return `SplitAllocation{}, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)`.
     - `totalWeight += w`.

4. **Compute Basis-Point Fee and Net Cents** (`REQ-06`, `REQ-07`, `REQ-08`):
   - `feeCents := (grossCents * bps) / bpsDenominator`
   - `netCents := grossCents - feeCents`
   - Because `grossCents >= 0` and `0 <= bps <= 35 < 10_000`, integer division truncates toward zero, guaranteeing `0 <= feeCents <= grossCents` and `0 <= netCents <= grossCents`.

5. **Compute Base Pro-Rata Shares** (`REQ-09`):
   - Allocate `shares := make([]int64, len(weights))`.
   - Initialize `var baseSum int64 = 0`.
   - For each index `i, w := range weights`:
     - `base := (netCents * w) / totalWeight`
     - `shares[i] = base`
     - `baseSum += base`

6. **Distribute Remainder Deterministically** (`REQ-10`):
   - `rem := netCents - baseSum`
   - For `i := int64(0); i < rem; i++`:
     - `shares[i]++`

7. **Return Result** (`REQ-11`, `REQ-12`):
   - Return `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil`.

### 3.2 Mathematical Invariants

- **Remainder Bounds**: For each recipient $i \in [0, n-1]$, write $N \cdot w_i = q_i W + r_i$ where $W = \sum_i w_i$, $q_i = \lfloor (N \cdot w_i) / W \rfloor$, and $0 \le r_i < W$. Summing over all $i$ yields:
  $$N \cdot W = W \sum_{i=0}^{n-1} q_i + \sum_{i=0}^{n-1} r_i$$
  Dividing by $W$ gives $\text{rem} = N - \sum_{i=0}^{n-1} q_i = \frac{1}{W} \sum_{i=0}^{n-1} r_i$. Since $0 \le r_i < W$ for all $n$ terms, $0 \le \text{rem} < n = \text{len}(\text{weights})$ is strictly guaranteed. Thus indexing `shares[i]` for `0 <= i < rem` is always in bounds.
- **Conservation of Cents**:
  - $\sum_{i=0}^{n-1} \text{SharesCents}[i] = \sum_{i=0}^{n-1} q_i + \text{rem} = \text{NetCents}$.
  - $\text{FeeCents} + \sum_{i=0}^{n-1} \text{SharesCents}[i] = \text{FeeCents} + \text{NetCents} = \text{grossCents}$.
- **Zero Gross Behavior**: When `grossCents == 0`, `feeCents == 0`, `netCents == 0`, every `base == 0`, `rem == 0`, and `SharesCents` is a zero-filled slice of length `len(weights)`.
- **Complexity**: $O(n)$ time and $O(n)$ space, where $n = \text{len}(\text{weights})$.

---

## 4. Error Handling

All validation failures return `(SplitAllocation{}, err)` where `SplitAllocation{}` has `FeeCents: 0`, `NetCents: 0`, and `SharesCents: nil`, and `err` is a non-nil descriptive error created via `fmt.Errorf`.

| Condition | Requirement | Error Behavior |
| --- | --- | --- |
| `grossCents < 0` | `REQ-03` | Zero `SplitAllocation`, descriptive error including invalid `grossCents` value. |
| `tier` not in `feeTierBps` | `REQ-02` | Zero `SplitAllocation`, descriptive error including unrecognized `tier`. |
| `weights == nil` or `len(weights) == 0` | `REQ-04` | Zero `SplitAllocation`, descriptive error stating weights must be non-empty. |
| Any `weights[i] <= 0` | `REQ-05` | Zero `SplitAllocation`, descriptive error including offending index `i` and weight value. |

No panics are raised for any invalid input, and no errors are discarded.

---

## 5. Verification Strategy (`bpssplit/allocator_test.go`)

Unit tests in `bpssplit/allocator_test.go` will use standard Go table-driven tests (`t.Run`) covering:

1. **Acceptance Scenarios**:
   - `grossCents = 10000`, `TierRetail`, `weights = []int64{1, 1, 1}` -> `FeeCents: 35`, `NetCents: 9965`, `SharesCents: []int64{3322, 3322, 3321}`.
   - `grossCents = 100`, `TierInternal`, `weights = []int64{1, 2, 3}` -> `FeeCents: 0`, `NetCents: 100`, `SharesCents: []int64{17, 33, 50}`.
   - All five tiers (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) with `grossCents = 100000` and `weights = []int64{1}`.
   - Zero gross amount (`grossCents = 0`, `TierPlus`, `weights = []int64{2, 3}`) -> `FeeCents: 0`, `NetCents: 0`, `SharesCents: []int64{0, 0}`.
2. **Remainder & Truncation Edge Cases**:
   - Small `grossCents` where fee truncates to `0` (e.g., `grossCents = 10`, `TierRetail` -> `FeeCents = 0`).
   - Remainder equal to `0` (exact division) and remainder equal to `len(weights) - 1` (maximum remainder).
   - `NetCents < len(weights)` (e.g., `grossCents = 2`, `TierInternal`, `weights = []int64{1, 1, 1, 1, 1}` -> `SharesCents: []int64{1, 1, 0, 0, 0}`).
3. **Conservation Invariant Checks**:
   - Helper asserting `len(got.SharesCents) == len(weights)`, `sum(got.SharesCents) == got.NetCents`, and `got.FeeCents + sum(got.SharesCents) == grossCents` across all valid test cases.
4. **Error Paths**:
   - Negative `grossCents` (`-1`, `-10000`).
   - Unknown `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`, `FeeTier("RETAIL")`).
   - `nil` weights and empty `[]int64{}` weights.
   - Zero weight (`[]int64{5, 0}`, `[]int64{0}`) and negative weight (`[]int64{5, -2}`, `[]int64{-1}`).
   - Assert returned `SplitAllocation` equals zero value (`FeeCents == 0 && NetCents == 0 && SharesCents == nil`) on every error.
5. **Input Immutability**:
   - Verify the caller's `weights` slice is unchanged after `AllocateBpsSplit` returns.
