# Tasks: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Package Setup & Core Types (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` in `package bpssplit` with standard library imports (`errors`, `fmt`), the `FeeTier` string type, and exported constants `TierRetail` (`"retail"`), `TierPlus` (`"plus"`), `TierPrime` (`"prime"`), `TierSovereign` (`"sovereign"`), and `TierInternal` (`"internal"`).
- [x] 1.2 Define the exported `SplitAllocation` struct (`FeeCents int64`, `NetCents int64`, `SharesCents []int64`), the `bpsDenominator int64 = 10_000` constant, and the unexported `tierBpsRates` lookup map (`map[FeeTier]int64`) mapping each `FeeTier` to `35`, `20`, `10`, `3`, and `0` basis points.

## 2. Fee Calculation & Pro-Rata Split Implementation (`bpssplit/allocator.go`)

- [x] 2.1 Implement `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` with fail-fast input validation returning `(SplitAllocation{}, err)` when `grossCents < 0`, `tier` is not present in `tierBpsRates`, `len(weights) == 0`, or any `weights[i] <= 0` while accumulating `totalWeight`.
- [x] 2.2 Implement exact `int64` basis-points fee and net calculation (`feeCents := (grossCents * bps) / bpsDenominator`, `netCents := grossCents - feeCents`) without any floating-point arithmetic.
- [x] 2.3 Implement weighted pro-rata share calculation (`base := (netCents * weights[i]) / totalWeight`) and deterministic prefix remainder distribution (`rem := netCents - allocatedSum`, incrementing `shares[i]` for `0 <= i < rem`) to guarantee `FeeCents + sum(SharesCents) == grossCents`.

## 3. Unit Tests & Verification (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` in `package bpssplit` with table-driven `t.Run` subtests covering all five fee tiers (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`).
- [x] 3.2 Add test cases for non-zero remainder distribution (`grossCents = 10000`, `TierRetail`, `weights = []int64{1, 1, 1}` yielding `{3322, 3322, 3321}`), exact zero-remainder splits (`grossCents = 10000`, `TierPlus`, `weights = []int64{1, 3}` yielding `{2495, 7485}`), and `grossCents = 0`.
- [x] 3.3 Assert conservation invariants across all valid test cases: `len(res.SharesCents) == len(weights)`, `sum(res.SharesCents) == res.NetCents`, and `res.FeeCents + sum(res.SharesCents) == grossCents`.
- [x] 3.4 Add validation error test cases confirming a non-nil `error` and zero-value `SplitAllocation{}` for negative `grossCents`, unknown `FeeTier("enterprise")`, `nil` weights, empty `[]int64{}` weights, zero weight, and negative weight.
- [x] 3.5 Run `go test ./...` and `go vet ./...` on Go 1.24+ to confirm all unit tests and static checks pass.
