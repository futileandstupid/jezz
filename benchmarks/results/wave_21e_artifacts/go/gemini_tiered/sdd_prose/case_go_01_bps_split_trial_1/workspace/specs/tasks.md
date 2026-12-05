# Tasks: Basis-Points Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Package Setup & Public API Contract

- [ ] 1.1 Verify or initialize the Go module targeting Go 1.24+ and create the `bpssplit/` package directory.
- [ ] 1.2 Create `bpssplit/allocator.go` with package declaration `package bpssplit` and exact exported `FeeTier` type and constants: `TierRetail = "retail"` (35 bps), `TierPlus = "plus"` (20 bps), `TierPrime = "prime"` (10 bps), `TierSovereign = "sovereign"` (3 bps), and `TierInternal = "internal"` (0 bps).
- [ ] 1.3 Define the exported `SplitAllocation` struct in `bpssplit/allocator.go` with exact fields `FeeCents int64`, `NetCents int64`, and `SharesCents []int64`.
- [ ] 1.4 Define the unexported `bpsDenominator int64 = 10_000` constant and the cohesive `tierBpsTable` (`map[FeeTier]int64`) lookup table mapping each valid `FeeTier` to its basis-points rate (avoiding long `if`/`else if` chains).

## 2. Core Implementation (`AllocateBpsSplit`)

- [ ] 2.1 Implement Stage 1 fail-fast input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` returning zero-value `SplitAllocation{}` and descriptive `error` values for:
  - `grossCents < 0` (`REQ-VAL-01`)
  - unknown `tier` not found in `tierBpsTable` (`REQ-VAL-02`)
  - `nil` or empty `weights` (`len(weights) == 0`, `REQ-VAL-03`)
  - any `weights[i] <= 0` (`REQ-VAL-04`), while accumulating `totalWeight` in exact `int64` arithmetic (`REQ-SPLIT-01`).
- [ ] 2.2 Implement Stage 2 exact `int64` fee and net calculation (`REQ-FEE-02`, `REQ-FEE-03`, `REQ-INV-01`): compute `feeCents := (grossCents * bps) / bpsDenominator` and `netCents := grossCents - feeCents` without any floating-point types.
- [ ] 2.3 Implement Stage 3 pro-rata base share calculation (`REQ-SPLIT-02`, `REQ-INV-03`): allocate a new `shares := make([]int64, len(weights))` slice without mutating `weights`, compute `base := (netCents * w) / totalWeight` for each element, and accumulate `baseSum`.
- [ ] 2.4 Implement Stage 4 remainder distribution (`REQ-SPLIT-03`, `REQ-INV-02`): compute `rem := netCents - baseSum`, increment `shares[i]++` for `0 <= i < rem`, and return `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil`.

## 3. Unit Testing (`bpssplit/allocator_test.go`)

- [ ] 3.1 Create `bpssplit/allocator_test.go` with tests verifying the exact lowercase string literal values of `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal`.
- [ ] 3.2 Add table-driven tests covering all acceptance scenarios from `spec.md`:
  - `TierRetail` (35 bps): `grossCents = 10000`, `weights = [1, 1, 1]` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = [3322, 3322, 3321]`
  - `TierPlus` (20 bps): `grossCents = 5000`, `weights = [3, 1]` -> `FeeCents = 10`, `NetCents = 4990`, `SharesCents = [3743, 1247]`
  - `TierPrime` (10 bps): `grossCents = 12345`, `weights = [2, 3, 5]` -> `FeeCents = 12`, `NetCents = 12333`, `SharesCents = [2467, 3700, 6166]`
  - `TierSovereign` (3 bps): `grossCents = 100000`, `weights = [1]` -> `FeeCents = 30`, `NetCents = 99970`, `SharesCents = [99970]`
  - `TierInternal` (0 bps): `grossCents = 100`, `weights = [1, 1, 1]` -> `FeeCents = 0`, `NetCents = 100`, `SharesCents = [34, 33, 33]`
- [ ] 3.3 Add boundary and edge-case tests:
  - `grossCents = 0` with valid tier and weights (`FeeCents = 0`, `NetCents = 0`, all-zero `SharesCents`)
  - Sub-fee `grossCents` where `(grossCents * bps) < 10_000` (`FeeCents = 0`, `NetCents = grossCents`)
  - `NetCents < len(weights)` (e.g., `grossCents = 2`, `TierInternal`, `weights = [1, 1, 1, 1]` -> `[1, 1, 0, 0]`)
  - Exact divisibility (`rem == 0`) with no remainder cents added
- [ ] 3.4 Add invariant and immutability assertions across all valid test cases: verify `alloc.FeeCents + sum(alloc.SharesCents) == grossCents`, `sum(alloc.SharesCents) == alloc.NetCents`, `len(alloc.SharesCents) == len(weights)`, and that the caller's input `weights` slice is not mutated.
- [ ] 3.5 Add table-driven validation error tests covering negative `grossCents` (`-1`, `-1000`), unknown/empty/wrong-case `FeeTier` (`"enterprise"`, `""`, `"RETAIL"`), `nil` and empty `[]int64{}` `weights`, and zero/negative weight elements (`[2, 0, 3]`, `[2, -1, 3]`, `[0]`), asserting a non-nil `error` and zero-value `SplitAllocation` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`).

## 4. Verification & Compliance Check

- [ ] 4.1 Run `go test -v ./...` and `go vet ./...` and verify all tests pass with zero warnings or errors.
- [ ] 4.2 Review `bpssplit/allocator.go` and `bpssplit/allocator_test.go` to confirm exact API signature compliance, zero floating-point arithmetic (`float32`/`float64`), no discarded errors via `_`, and complete checklist completion.
