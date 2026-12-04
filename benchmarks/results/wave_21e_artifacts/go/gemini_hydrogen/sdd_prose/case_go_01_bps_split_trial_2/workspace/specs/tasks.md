# tasks.md
# Implementation Tasks: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Core Package & Allocator Implementation (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` in `package bpssplit` defining `FeeTier`, the fee tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), `SplitAllocation` (`FeeCents`, `NetCents`, `SharesCents`), `bpsDenominator` (`10_000`), and the `tierBps` lookup map.
- [x] 1.2 Implement fail-fast input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` returning `(SplitAllocation{}, err)` when `grossCents < 0`, `tier` is not in `tierBps`, `len(weights) == 0`, or any `weights[i] <= 0`.
- [x] 1.3 Implement exact `int64` fee and net computation (`feeCents = (grossCents * bps) / bpsDenominator`, `netCents = grossCents - feeCents`) and pro-rata base share allocation with deterministic prefix `+1` cent remainder distribution (`0 .. rem-1`), handling `grossCents == 0` uniformly and preserving `FeeCents + sum(SharesCents) == grossCents`.

## 2. Unit Tests & Verification (`bpssplit/allocator_test.go`)

- [x] 2.1 Create `bpssplit/allocator_test.go` with table-driven `testing.T` tests covering all five fee tiers (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) and the acceptance scenarios from `spec.md`.
- [x] 2.2 Add unit tests in `bpssplit/allocator_test.go` for `grossCents == 0` with valid tier and weights, weighted splits with non-zero prefix remainders, and conservation invariants (`sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents`).
- [x] 2.3 Add unit tests in `bpssplit/allocator_test.go` covering all invalid-input error paths (negative `grossCents`, unknown or empty `FeeTier`, `nil` and empty `weights`, and zero or negative weight elements) and asserting zero `SplitAllocation{}` alongside non-nil `error`.
- [x] 2.4 Run `go test ./bpssplit/...` and `go vet ./bpssplit/...` to verify all unit tests pass cleanly.
