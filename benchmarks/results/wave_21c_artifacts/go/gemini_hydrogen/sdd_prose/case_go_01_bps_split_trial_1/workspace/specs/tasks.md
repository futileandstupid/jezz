# Tasks: `bpssplit` — Basis-Point Fee & Pro-Rata Cent Allocator

## Phase 1: Package & Public API Setup

- [x] 1.1 Create `bpssplit/allocator.go` targeting Go 1.24+ with `package bpssplit`, `FeeTier` string type, tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), and `SplitAllocation` struct (`FeeCents`, `NetCents`, `SharesCents`).
- [x] 1.2 Define `bpsDenominator` (`10_000`) and the `tierBps` lookup map (`map[FeeTier]int64`) in `bpssplit/allocator.go` mapping `TierRetail -> 35`, `TierPlus -> 20`, `TierPrime -> 10`, `TierSovereign -> 3`, and `TierInternal -> 0` (REQ-1).

## Phase 2: Input Validation & Exact Integer Allocation

- [x] 2.1 Implement `validateAndSumWeights(weights []int64) (int64, error)` in `bpssplit/allocator.go` to reject `nil` or empty `weights` (REQ-6) and any element `weights[i] <= 0` with a descriptive error (REQ-7), returning `totalWeight`.
- [x] 2.2 Implement input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` to reject `grossCents < 0` (REQ-4) and unrecognized `FeeTier` values via `tierBps` lookup (REQ-5), returning a zero-value `SplitAllocation{}` and non-nil `error`.
- [x] 2.3 Implement exact `int64` fee calculation (`FeeCents = (grossCents * bps) / bpsDenominator`, `NetCents = grossCents - FeeCents`), pro-rata base share calculation (`(NetCents * w) / totalWeight`), and prefix remainder distribution (`+1` cent for indices `0 <= i < rem`) in `bpssplit/allocator.go` without floating-point arithmetic, ensuring `FeeCents + sum(SharesCents) == grossCents` and proper `grossCents == 0` handling (REQ-2, REQ-3, REQ-8).

## Phase 3: Unit Tests & Verification

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven `t.Run` subtests covering all five `FeeTier` rates, even pro-rata splits, single- and multi-cent prefix remainder distribution, zero `grossCents`, and conservation assertions (`FeeCents + NetCents == grossCents` and `FeeCents + sum(SharesCents) == grossCents`).
- [x] 3.2 Add table-driven error-path subtests in `bpssplit/allocator_test.go` verifying zero-value `SplitAllocation` and non-nil `error` for negative `grossCents`, unknown `FeeTier`, `nil` weights, empty `[]int64{}` weights, zero weight, and negative weight.
- [x] 3.3 Run `go test ./...` and `go vet ./...` to confirm all tests pass cleanly on Go 1.24+.