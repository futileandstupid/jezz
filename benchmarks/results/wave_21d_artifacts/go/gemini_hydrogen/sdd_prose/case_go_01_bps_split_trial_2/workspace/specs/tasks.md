# tasks.md
# Tasks: Basis-Point Fee & Pro-Rata Split Allocator (`bpssplit`)

## Phase 1: Package & Public API Setup

- [x] 1.1 Verify or initialize the Go 1.24+ module (`go.mod`) and create the `bpssplit/` package directory.
- [x] 1.2 Create `bpssplit/allocator.go` with `package bpssplit`, `FeeTier` string type, the five tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), and the `SplitAllocation` struct (`FeeCents`, `NetCents`, `SharesCents`).
- [x] 1.3 Define `bpsDenominator` (`int64 = 10_000`) and the unexported `tierBpsRates` lookup map (`map[FeeTier]int64`) mapping all five tiers to their exact basis-point rates (`35`, `20`, `10`, `3`, `0`).

## Phase 2: Validation & Exact Allocation Implementation

- [x] 2.1 Implement `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` input validation in `bpssplit/allocator.go`:
  - Reject `grossCents < 0` with a descriptive `error` and zero-value `SplitAllocation{}`.
  - Reject unknown `tier` values not present in `tierBpsRates` with a descriptive `error`.
  - Reject `len(weights) == 0` (covering both `nil` and empty slices) with a descriptive `error`.
  - Validate every `weights[i] > 0` while accumulating `totalWeight`, returning a descriptive `error` on any `weights[i] <= 0`.
- [x] 2.2 Implement exact `int64` fee and net calculation in `AllocateBpsSplit` (`feeCents := (grossCents * bps) / bpsDenominator`, `netCents := grossCents - feeCents`) without any floating-point arithmetic.
- [x] 2.3 Implement pro-rata base share calculation (`base := (netCents * w) / totalWeight`) and deterministic prefix remainder distribution (`rem := netCents - allocated`, adding `+1` cent to indices `0 .. rem-1`), returning `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil`.

## Phase 3: Unit Tests & Verification

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven tests covering all five `FeeTier` constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) on `grossCents = 10000` with `weights = []int64{1}`.
- [x] 3.2 Add table-driven test cases in `bpssplit/allocator_test.go` for pro-rata remainder distribution:
  - `grossCents = 10000`, `TierRetail`, `weights = []int64{1, 1}` -> `FeeCents = 35`, `NetCents = 9965`, `SharesCents = []int64{4983, 4982}`.
  - `grossCents = 1000`, `TierInternal`, `weights = []int64{1, 1, 1}` -> `FeeCents = 0`, `NetCents = 1000`, `SharesCents = []int64{334, 333, 333}`.
  - `grossCents = 100`, `TierInternal`, `weights = []int64{1, 2, 4}` -> `FeeCents = 0`, `NetCents = 100`, `SharesCents = []int64{15, 28, 57}`.
  - Multi-cent remainder cases (`rem > 1`) asserting prefix indices `0 .. rem-1` receive `+1` and `FeeCents + sum(SharesCents) == grossCents`.
- [x] 3.3 Add unit test cases in `bpssplit/allocator_test.go` for `grossCents = 0` with valid `TierPlus` and `weights = []int64{3, 5}`, verifying `FeeCents = 0`, `NetCents = 0`, `SharesCents = []int64{0, 0}`, and `err == nil`.
- [x] 3.4 Add table-driven error-path tests in `bpssplit/allocator_test.go` for `grossCents < 0`, unknown `FeeTier("vip")`, `nil` weights, empty `[]int64{}` weights, zero weight, and negative weight, asserting non-nil `error` and zero-value `SplitAllocation`.
- [x] 3.5 Run `go test -v ./...` and `go vet ./...` to confirm all tests pass and no diagnostics remain.