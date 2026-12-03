# Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`bpssplit`)

## 1. Package Setup & Public API Definitions

- [x] 1.1 Create `bpssplit/allocator.go` in package `bpssplit` (Go 1.24+) using only standard-library imports (`errors`, `fmt`) and zero floating-point types.
- [x] 1.2 Define the exported `FeeTier` type, tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), and `SplitAllocation` struct (`FeeCents`, `NetCents`, `SharesCents`) matching `spec.md` verbatim.
- [x] 1.3 Define the unexported `bpsDenominator int64 = 10_000` constant and read-only `tierBps` lookup table (`map[FeeTier]int64`) mapping `TierRetail: 35`, `TierPlus: 20`, `TierPrime: 10`, `TierSovereign: 3`, and `TierInternal: 0`.

## 2. Core Allocator Implementation (`bpssplit/allocator.go`)

- [x] 2.1 Implement Phase 1 validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)`: reject `grossCents < 0`, unknown `tier` via `tierBps`, `nil`/empty `weights`, and any `weights[i] <= 0`, accumulating `totalWeight` and returning zero-value `SplitAllocation` with a descriptive `error` on failure.
- [x] 2.2 Implement Phase 2 exact `int64` fee and net computation: `feeCents := (grossCents * bps) / bpsDenominator` and `netCents := grossCents - feeCents`.
- [x] 2.3 Implement Phase 3 pro-rata base share calculation into a newly allocated `shares := make([]int64, len(weights))` slice (without mutating `weights`) using `base := (netCents * w) / totalWeight` and tracking `baseSum`.
- [x] 2.4 Implement Phase 4 deterministic prefix remainder distribution (`rem := netCents - baseSum`, incrementing `shares[i]++` for `0 <= i < rem`) and return `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil`.

## 3. Unit Test Suite (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven subtests (`t.Run`) and a conservation helper asserting `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- [x] 3.2 Add tests verifying all five fee tiers (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) on `grossCents = 100000` with `weights = []int64{1}`.
- [x] 3.3 Add tests covering equal weights with remainder (`100000`, `TierRetail`, `[]int64{1, 1, 1}`), unequal weights with prefix remainder (`100`, `TierInternal`, `[]int64{2, 3, 2}`), small gross amount truncating fee to zero (`10`, `TierRetail`, `[]int64{1, 2}`), and zero gross amount (`0`, `TierPlus`, `[]int64{5, 10}`).
- [x] 3.4 Add tests verifying input `weights` slice immutability and all validation error cases (negative `grossCents`, unknown `FeeTier("enterprise")`, empty `FeeTier("")`, `nil` weights, empty `[]int64{}`, zero weight, and negative weight), asserting non-nil `error` and zero-value `SplitAllocation`.

## 4. Verification & Static Checks

- [x] 4.1 Run `go test -v ./...` and `go vet ./...` to confirm all tests pass, conservation invariants hold, no errors are discarded, and no floating-point arithmetic is used.