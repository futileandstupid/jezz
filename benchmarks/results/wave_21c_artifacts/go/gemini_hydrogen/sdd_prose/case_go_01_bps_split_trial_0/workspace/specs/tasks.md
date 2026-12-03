# Tasks: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Package Setup & Public API Types

- [x] 1.1 Initialize the `bpssplit` package in `bpssplit/allocator.go` targeting Go 1.24+ with zero external dependencies.
- [x] 1.2 Define the `FeeTier` string type and the five named constants (`TierRetail = "retail"`, `TierPlus = "plus"`, `TierPrime = "prime"`, `TierSovereign = "sovereign"`, `TierInternal = "internal"`).
- [x] 1.3 Define the `SplitAllocation` struct with fields `FeeCents int64`, `NetCents int64`, and `SharesCents []int64`.

## 2. Internal Lookup, Validation & Distribution Helpers

- [x] 2.1 Define `bpsDenominator int64 = 10_000`, the `tierBps` lookup map (`35`, `20`, `10`, `3`, `0` bps), and `lookupTierBps(tier FeeTier) (int64, error)` returning a descriptive error for unknown tiers.
- [x] 2.2 Implement `validateAndSumWeights(weights []int64) (int64, error)` to reject `nil`/empty slices and any weight `<= 0` with descriptive errors, returning the total positive weight.
- [x] 2.3 Implement `distributeProRata(netCents int64, weights []int64, totalWeight int64) []int64` using exact `int64` arithmetic, fast-pathing `netCents == 0`, computing `base_i = (netCents * weights[i]) / totalWeight`, and adding `+1` cent to indices `0 .. rem-1`.

## 3. Core Allocator Implementation

- [x] 3.1 Implement `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` in `bpssplit/allocator.go` validating `grossCents >= 0`, resolving `tier` via `lookupTierBps`, validating/summing `weights` via `validateAndSumWeights`, computing `FeeCents = (grossCents * bps) / bpsDenominator` and `NetCents = grossCents - FeeCents`, and calling `distributeProRata`.
- [x] 3.2 Verify all error paths return zero-value `SplitAllocation{}` and non-nil descriptive errors without ignoring or swallowing errors.

## 4. Unit Tests & Verification (`bpssplit/allocator_test.go`)

- [x] 4.1 Create `bpssplit/allocator_test.go` with table-driven tests covering all five `FeeTier` constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`).
- [x] 4.2 Add test cases for pro-rata splits with zero remainder and `+1` cent prefix remainders (including `grossCents = 10000` with `TierRetail`/`[1, 1]`, `TierPlus`/`[1, 1]`, `TierSovereign`/`[1, 1, 1]`, and `grossCents = 505` with `TierInternal`/`[2, 3]`).
- [x] 4.3 Add test cases for `grossCents == 0` verifying `FeeCents == 0`, `NetCents == 0`, and zero-filled `SharesCents` matching `len(weights)`.
- [x] 4.4 Add negative validation test cases for negative `grossCents`, unknown/empty `FeeTier`, `nil` and empty `[]int64{}` weights, and zero/negative weight elements.
- [x] 4.5 Add a conservation invariant test asserting `alloc.FeeCents + sum(alloc.SharesCents) == grossCents` and `sum(alloc.SharesCents) == alloc.NetCents` across a matrix of inputs.
- [x] 4.6 Run `go test -v ./bpssplit/...` and `go vet ./bpssplit/...` to confirm all tests and static checks pass.
