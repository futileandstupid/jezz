# Tasks: `bpssplit` — Basis-Points Fee & Pro-Rata Cent Allocator

## 1. Public API & Package Setup (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` with `package bpssplit`, standard library imports (`fmt`), `FeeTier` string type, and the five tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`).
- [x] 1.2 Define `SplitAllocation` struct with `FeeCents int64`, `NetCents int64`, and `SharesCents []int64`.
- [x] 1.3 Define `bpsDenominator` (`10_000`) and the package-level `tierBpsRates` lookup map (`map[FeeTier]int64`) mapping all five tiers to `35`, `20`, `10`, `3`, and `0` bps.

## 2. Validation & Pro-Rata Distribution Helpers (`bpssplit/allocator.go`)

- [x] 2.1 Implement `validateAndSumWeights(weights []int64) (int64, error)` to reject `nil` or empty `weights` slices and any element `w <= 0` with descriptive errors, returning the exact `int64` sum `totalWeight`.
- [x] 2.2 Implement `distributeProRata(netCents int64, weights []int64, totalWeight int64) []int64` using exact `int64` integer division (`(netCents * w) / totalWeight`) and distributing `rem = netCents - allocated` one cent at a time to leading indices `0 <= i < rem`.
- [x] 2.3 Implement `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` validating `grossCents >= 0`, resolving `tier` via `tierBpsRates`, calling `validateAndSumWeights`, computing exact `feeCents = (grossCents * bps) / bpsDenominator` and `netCents = grossCents - feeCents`, and returning `SplitAllocation` via `distributeProRata`.

## 3. Unit Tests & Verification (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with an invariant assertion helper verifying `FeeCents + sum(SharesCents) == grossCents`, `sum(SharesCents) == NetCents`, `len(SharesCents) == len(weights)`, and `SharesCents[i] >= 0`.
- [x] 3.2 Add table-driven tests covering all five `FeeTier` constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) and exact scenarios from `spec.md`.
- [x] 3.3 Add table-driven tests for remainder distribution (equal and unequal weights), boundary cases (`grossCents = 0`, single weight `[]int64{1}`, and small `grossCents` where `FeeCents` truncates to `0`).
- [x] 3.4 Add table-driven validation error tests for `grossCents < 0`, unknown `FeeTier`, `nil` weights, empty `[]int64{}` weights, and zero or negative weight elements.
- [x] 3.5 Run `go test -v ./bpssplit/...` and verify all tests pass.
