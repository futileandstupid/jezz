# Tasks: `bpssplit` Basis-Points Fee & Pro-Rata Cent Allocator

## 1. Core Implementation (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` in package `bpssplit` (Go 1.24+) defining exported `FeeTier` type, tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), and `SplitAllocation` struct (`FeeCents`, `NetCents`, `SharesCents`).
- [x] 1.2 Define unexported `bpsDenominator int64 = 10_000` and read-only lookup table `feeTierBps` (`map[FeeTier]int64`) mapping `TierRetail` (`35`), `TierPlus` (`20`), `TierPrime` (`10`), `TierSovereign` (`3`), and `TierInternal` (`0`) (`REQ-005`).
- [x] 1.3 Implement deterministic Stage 1 input validation and weight summation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)`, returning a zero-value `SplitAllocation{}` and descriptive `fmt.Errorf` error for `grossCents < 0`, unknown `tier`, `nil`/empty `weights`, or any `weights[i] <= 0` (`REQ-001`–`REQ-004`).
- [x] 1.4 Implement exact `int64` fee and net calculation (`FeeCents = (grossCents * bps) / bpsDenominator`, `NetCents = grossCents - FeeCents`), pro-rata base share allocation into a newly allocated `SharesCents` slice, and deterministic `+1` cent prefix remainder distribution across indices `0 .. rem-1` without using floating-point types or mutating `weights` (`REQ-005`–`REQ-010`).

## 2. Unit Testing (`bpssplit/allocator_test.go`)

- [x] 2.1 Create `bpssplit/allocator_test.go` with table-driven `t.Run` tests verifying all five `FeeTier` constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) on `grossCents = 100000` and `weights = []int64{1}` (`REQ-005`, `REQ-012`).
- [x] 2.2 Add table-driven tests for exact pro-rata splits, prefix remainder distribution (`10000`/`TierRetail`/`{1,1,1}`, `100`/`TierInternal`/`{1,3}`, `50`/`TierSovereign`/`{1,2,3}`), `grossCents = 0`, single-recipient splits, small `grossCents` fee truncation, and input `weights` immutability, along with a helper asserting conservation invariants (`len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, `FeeCents + sum(SharesCents) == grossCents`) (`REQ-007`–`REQ-009`, `REQ-012`).
- [x] 2.3 Add table-driven error-path tests covering negative `grossCents` (`-1`, `-100`), unknown `FeeTier` (`FeeTier("enterprise")`, `FeeTier("")`), `nil` and empty `[]int64{}` weights, and zero/negative weights (`[]int64{2, 0, 3}`, `[]int64{2, -1}`), verifying a non-nil `error` and zero-value `SplitAllocation` on every failure (`REQ-001`–`REQ-004`, `REQ-012`).

## 3. Verification & Compliance

- [x] 3.1 Run `go test -v ./...` and `go vet ./...` to confirm all unit tests pass cleanly with zero warnings, no floating-point usage, and no discarded errors (`REQ-010`, `REQ-011`).
