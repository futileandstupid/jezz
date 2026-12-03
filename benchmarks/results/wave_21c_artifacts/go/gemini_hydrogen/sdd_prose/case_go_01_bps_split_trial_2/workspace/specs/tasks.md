# Tasks: `bpssplit` — Basis-Points Fee & Pro-Rata Split Allocator

## 1. Package Types, Constants & Error Definitions (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` with `package bpssplit`, `FeeTier` string type, tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), and `SplitAllocation` struct (`FeeCents int64`, `NetCents int64`, `SharesCents []int64`).
- [x] 1.2 Define `bpsDenominator` (`int64 = 10_000`), the `tierBps` lookup map (`map[FeeTier]int64`), and sentinel errors (`ErrNegativeGrossCents`, `ErrUnknownFeeTier`, `ErrEmptyWeights`, `ErrNonPositiveWeight`).

## 2. Core Allocation & Validation Logic (`bpssplit/allocator.go`)

- [x] 2.1 Implement input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` to reject `grossCents < 0`, unknown `tier` values, `nil` or empty `weights`, and any `weights[i] <= 0`, returning a zero-value `SplitAllocation{}` and explicit `error`.
- [x] 2.2 Implement exact `int64` fee and net calculation (`feeCents := (grossCents * bps) / bpsDenominator`, `netCents := grossCents - feeCents`) without floating-point types or arithmetic.
- [x] 2.3 Implement pro-rata share computation (`base := (netCents * w) / sumWeights`) and prefix remainder distribution (`+1` cent to `shares[0 .. rem-1]`) ensuring `FeeCents + sum(SharesCents) == grossCents`.

## 3. Unit Tests & Verification (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven subtests (`t.Run`) verifying exact basis-points fee calculation for `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps).
- [x] 3.2 Add tests for remainder distribution (`[1, 1, 1]` on `10000` with `TierRetail`, `[1, 2, 3]` on `1000` with `TierInternal`), zero `grossCents`, and cent-conservation invariants (`len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, `FeeCents + sum(SharesCents) == grossCents`).
- [x] 3.3 Add tests for all validation error conditions (`ErrNegativeGrossCents`, `ErrUnknownFeeTier`, `ErrEmptyWeights` for `nil` and `[]int64{}`, `ErrNonPositiveWeight` for `0` and negative weights) verifying non-nil `error` via `errors.Is` and zero-value `SplitAllocation`.
- [x] 3.4 Run `go test -v ./bpssplit/...` on Go 1.24+ and confirm all tests pass with no discarded errors or floating-point operations.