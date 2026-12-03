# Tasks: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## Phase 1: Package Structure & Public API Types (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` declaring `package bpssplit` (targeting Go 1.24+) with the exported `FeeTier` string type and tier constants (`TierRetail = "retail"`, `TierPlus = "plus"`, `TierPrime = "prime"`, `TierSovereign = "sovereign"`, `TierInternal = "internal"`).
- [x] 1.2 Define the exported `SplitAllocation` struct in `bpssplit/allocator.go` with exact fields `FeeCents int64`, `NetCents int64`, and `SharesCents []int64`.
- [x] 1.3 Define the unexported basis-point denominator `bpsDenominator int64 = 10_000` and read-only lookup map `tierBpsRates` mapping `TierRetail` (35), `TierPlus` (20), `TierPrime` (10), `TierSovereign` (3), and `TierInternal` (0).

## Phase 2: Core `AllocateBpsSplit` Implementation (`bpssplit/allocator.go`)

- [x] 2.1 Implement fail-fast input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` returning zero-value `SplitAllocation{}` and a descriptive `error` for negative `grossCents` (REQ-005), unknown `tier` not in `tierBpsRates` (REQ-006), `nil` or empty `weights` (REQ-007), and any `weights[i] <= 0` while accumulating `totalWeight` (REQ-008).
- [x] 2.2 Implement exact `int64` basis-point fee calculation (`feeCents := (grossCents * bps) / bpsDenominator`, `netCents := grossCents - feeCents`) with no floating-point arithmetic, preserving exact zero behavior when `grossCents == 0` (REQ-001, REQ-004).
- [x] 2.3 Allocate a fresh `shares := make([]int64, len(weights))` slice and compute base pro-rata shares (`base := (netCents * w) / totalWeight`) and `sumBase` without mutating the caller-supplied `weights` slice (REQ-002, REQ-009).
- [x] 2.4 Compute `rem := netCents - sumBase`, distribute `+1` cent to prefix indices `0 .. rem - 1`, and return `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil` ensuring `FeeCents + sum(SharesCents) == grossCents` (REQ-003).

## Phase 3: Unit Test Suite (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with `TestAllocateBpsSplit_AllTiers` verifying `TierRetail` (35 bps), `TierPlus` (20 bps), `TierPrime` (10 bps), `TierSovereign` (3 bps), and `TierInternal` (0 bps) for `grossCents = 100000` and `weights = []int64{1}` (REQ-001, REQ-010).
- [x] 3.2 Add `TestAllocateBpsSplit_SplitsAndRemainders` testing `10000` / `TierRetail` / `{1, 1, 1}` (`FeeCents = 35`, `NetCents = 9965`, `SharesCents = {3322, 3322, 3321}`), `1000` / `TierInternal` / `{1, 2, 3}` (`SharesCents = {167, 333, 500}`), exact division with zero remainder, and small `grossCents` where `FeeCents` truncates to `0` (REQ-002, REQ-003, REQ-010).
- [x] 3.3 Add `TestAllocateBpsSplit_ZeroGross` verifying `grossCents = 0`, `TierPrime`, `[]int64{2, 5}` yields `FeeCents = 0`, `NetCents = 0`, `SharesCents = []int64{0, 0}`, and `nil` error (REQ-004, REQ-010).
- [x] 3.4 Add `TestAllocateBpsSplit_DoesNotMutateWeights` verifying the caller's `weights` slice remains unchanged after calling `AllocateBpsSplit` (REQ-009, REQ-010).
- [x] 3.5 Add `TestAllocateBpsSplit_ConservationInvariant` sweeping across varied `grossCents`, all five tiers, and multi-recipient weight slices to assert `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents` (REQ-003, REQ-010).
- [x] 3.6 Add `TestAllocateBpsSplit_ValidationErrors` table-driven test asserting non-nil `error` and zero-value `SplitAllocation{}` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`) for negative `grossCents`, unknown/empty `FeeTier`, `nil` and empty `weights`, and zero or negative weight entries (REQ-005, REQ-006, REQ-007, REQ-008, REQ-010).

## Phase 4: Verification & Quality Checks

- [x] 4.1 Run `go test -v -race ./...` and `go vet ./...` to verify all tests pass with no race conditions, no vet issues, and no floating-point usage.
