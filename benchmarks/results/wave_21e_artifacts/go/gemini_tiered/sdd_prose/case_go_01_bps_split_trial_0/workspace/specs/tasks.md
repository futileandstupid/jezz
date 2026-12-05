# Tasks: `bpssplit` — Exact Basis-Points Fee & Pro-Rata Split Allocator

## 1. Package Setup & Public API Definitions

- [ ] 1.1 Create `bpssplit/allocator.go` declaring `package bpssplit`, `type FeeTier string`, constants `TierRetail = "retail"`, `TierPlus = "plus"`, `TierPrime = "prime"`, `TierSovereign = "sovereign"`, `TierInternal = "internal"`, and `type SplitAllocation struct` with `FeeCents int64`, `NetCents int64`, and `SharesCents []int64`.
- [ ] 1.2 Define internal constant `bpsDenominator int64 = 10_000` and read-only lookup table `tierBpsTable` mapping `TierRetail` (35), `TierPlus` (20), `TierPrime` (10), `TierSovereign` (3), and `TierInternal` (0) (REQ-001).

## 2. Core Allocator Implementation

- [ ] 2.1 Implement deterministic input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` rejecting `grossCents < 0`, unknown `FeeTier`, `nil` or empty `weights`, and any weight `<= 0` with descriptive non-nil `error` values and zero-value `SplitAllocation{}` (REQ-007, REQ-008, REQ-009, REQ-010).
- [ ] 2.2 Implement exact `int64` basis-points fee deduction (`feeCents := (grossCents * bps) / bpsDenominator` and `netCents := grossCents - feeCents`) without floating-point arithmetic, handling `grossCents == 0` and sub-basis-point truncation cleanly (REQ-002, REQ-006).
- [ ] 2.3 Implement exact `int64` weighted pro-rata base share allocation (`base := (netCents * w) / totalWeight`) and deterministic prefix remainder distribution (`+1` cent to indices `0 .. rem-1`) without mutating caller `weights`, guaranteeing `FeeCents + sum(SharesCents) == grossCents` (REQ-003, REQ-004, REQ-005).

## 3. Unit Testing (`bpssplit/allocator_test.go`)

- [ ] 3.1 Create `bpssplit/allocator_test.go` and implement `TestAllocateBpsSplit_AllTiers` verifying `FeeCents`, `NetCents`, and `SharesCents` for `TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, and `TierInternal` with `grossCents = 100000` and `weights = []int64{1}` (REQ-001, REQ-002, REQ-011).
- [ ] 3.2 Implement `TestAllocateBpsSplit_RemainderDistribution` covering retail remainder (`10000`, `TierRetail`, `[]int64{1, 1, 1}` -> `FeeCents=35`, `NetCents=9965`, `SharesCents=[]int64{3322, 3322, 3321}`), sub-basis-point fee truncation (`100`, `TierSovereign`, `[]int64{1, 2}` -> `FeeCents=0`, `NetCents=100`, `SharesCents=[]int64{34, 66}`), unequal weights with zero remainder (`10000`, `TierInternal`, `[]int64{1, 3, 6}` -> `[]int64{1000, 3000, 6000}`), and maximal remainder (`rem == len(weights) - 1`) (REQ-003, REQ-004, REQ-005).
- [ ] 3.3 Implement `TestAllocateBpsSplit_ZeroGross` verifying `grossCents = 0`, `TierPrime`, `weights = []int64{2, 5}` returns `FeeCents = 0`, `NetCents = 0`, `SharesCents = []int64{0, 0}`, and `err == nil` (REQ-006).
- [ ] 3.4 Implement `TestAllocateBpsSplit_ValidationErrors` table-driven tests covering negative `grossCents` (`-1`), unknown `FeeTier` (`"enterprise"`, `""`), `nil` weights, empty `[]int64{}` weights, zero weight (`[]int64{5, 0}`), and negative weight (`[]int64{5, -2}`), asserting `err != nil` and zero-value `SplitAllocation{}` (REQ-007, REQ-008, REQ-009, REQ-010).
- [ ] 3.5 Implement `TestAllocateBpsSplit_ConservationInvariant` sweeping across all tiers, multiple gross amounts (including `0` and odd primes), and varied weight slices to verify `FeeCents + sum(SharesCents) == grossCents`, `len(SharesCents) == len(weights)`, every `SharesCents[i] >= 0`, and input `weights` slice immutability (REQ-005, REQ-011).

## 4. Verification & Quality Checks

- [ ] 4.1 Run `go vet ./bpssplit/...` and `go test -v -race ./bpssplit/...` targeting Go 1.24+ to confirm all unit tests pass with zero warnings, zero race conditions, and no discarded errors (REQ-011).
