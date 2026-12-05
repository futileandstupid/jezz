# Tasks: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## Phase 1: Package Structure & Public API (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` targeting Go 1.24+ with `package bpssplit`, standard library imports (`errors`, `fmt`), `type FeeTier string`, constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), and `type SplitAllocation struct` (`FeeCents`, `NetCents`, `SharesCents`).
- [x] 1.2 Define internal `const bpsDenominator int64 = 10_000` and `tierBps` lookup map (`map[FeeTier]int64`) mapping `TierRetail` (35), `TierPlus` (20), `TierPrime` (10), `TierSovereign` (3), and `TierInternal` (0) (REQ-1).

## Phase 2: Allocator Implementation (`AllocateBpsSplit`)

- [x] 2.1 Implement `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` input validation returning zero-value `SplitAllocation{}` and descriptive errors for `grossCents < 0` (REQ-5), `tier` not in `tierBps` (REQ-6), `len(weights) == 0` (REQ-7), and any `weights[i] <= 0` (REQ-8), while accumulating `totalWeight`.
- [x] 2.2 Implement exact `int64` fee and net computation using `feeCents := (grossCents * bps) / bpsDenominator` and `netCents := grossCents - feeCents` without floating-point arithmetic (REQ-2).
- [x] 2.3 Implement pro-rata base share calculation (`base := (netCents * weights[i]) / totalWeight`), remainder computation (`rem := netCents - allocated`), prefix `+1` cent distribution for indices `0 <= i < rem`, and return `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil` (REQ-3, REQ-4).

## Phase 3: Unit Testing & Verification (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven tests covering all acceptance scenarios from `spec.md` (`TierRetail` split on `10000`, `TierInternal` remainder split on `100`, and `grossCents = 0` on `TierSovereign`) and all five `FeeTier` constants (REQ-1..REQ-4).
- [x] 3.2 Add edge-case and conservation invariant tests for unequal weights, single-element `weights`, and strict cent conservation (`len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, `FeeCents + sum(SharesCents) == grossCents`) across every valid test case (REQ-3, REQ-4).
- [x] 3.3 Add table-driven error-path tests asserting a non-nil `error` and zero-valued `SplitAllocation{}` for negative `grossCents` (`-1`), unknown/empty `FeeTier` (`"enterprise"`, `""`), empty and `nil` `weights`, and zero/negative weight elements (`[]int64{3, 0, 2}`, `[]int64{3, -1, 2}`) (REQ-5..REQ-8).
- [x] 3.4 Run `go test -v ./bpssplit/...` and `go vet ./bpssplit/...` to verify all unit tests pass and no issues are reported.
