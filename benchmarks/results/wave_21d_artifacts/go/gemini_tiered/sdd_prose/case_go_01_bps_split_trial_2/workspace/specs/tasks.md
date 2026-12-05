# Tasks: `bpssplit` Basis-Points Fee & Pro-Rata Split Allocator

## 1. Package Types, Constants & Fee Schedule (`bpssplit/allocator.go`)

- [x] 1.1 Create `bpssplit/allocator.go` in package `bpssplit` (Go 1.24+) defining exported type `FeeTier`, constants `TierRetail` (`"retail"`), `TierPlus` (`"plus"`), `TierPrime` (`"prime"`), `TierSovereign` (`"sovereign"`), `TierInternal` (`"internal"`), and struct `SplitAllocation` (`FeeCents int64`, `NetCents int64`, `SharesCents []int64`).
- [x] 1.2 Define internal `const bpsDenominator int64 = 10_000` and package-level lookup map `tierBps` (`map[FeeTier]int64`) mapping each `FeeTier` constant to its exact basis-points rate (`35`, `20`, `10`, `3`, `0`) (`REQ-FEE-001`).

## 2. Validation & Exact Integer Allocation (`bpssplit/allocator.go`)

- [x] 2.1 Implement `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` Stage 1 fail-fast validation: reject `grossCents < 0` (`REQ-VAL-001`), unknown `tier` not in `tierBps` (`REQ-VAL-002`), `nil` or empty `weights` (`REQ-VAL-003`), and any `weights[i] <= 0` (`REQ-VAL-004`), returning zero `SplitAllocation{}` and a descriptive `error` while summing `totalWeight` in `int64`.
- [x] 2.2 Implement Stage 2 exact `int64` fee and net computation (`feeCents := (grossCents * bps) / bpsDenominator` and `netCents := grossCents - feeCents`) without any floating-point types or operations (`REQ-FEE-002`, `REQ-FEE-003`, `REQ-QUAL-001`).
- [x] 2.3 Implement Stage 3 and Stage 4 pro-rata base share allocation into a freshly allocated `shares := make([]int64, len(weights))` (`base := (netCents * w) / totalWeight`) without mutating `weights`, followed by deterministic prefix remainder distribution (`+1` cent to indices `0 <= i < rem` where `rem := netCents - allocated`) so `sum(SharesCents) == NetCents` and `FeeCents + sum(SharesCents) == grossCents` (`REQ-SPLIT-001`, `REQ-SPLIT-002`, `REQ-SPLIT-003`, `REQ-SPLIT-004`).

## 3. Unit Test Suite (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven tests verifying all five fee tiers (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) and exact integer bps truncation (including `grossCents = 50000` across `TierPlus`, `TierPrime`, `TierSovereign` and `grossCents = 1000` on `TierInternal`) (`REQ-FEE-001`, `REQ-FEE-002`, `REQ-QUAL-002`).
- [x] 3.2 Add unit tests verifying pro-rata splits and deterministic prefix remainder distribution, including `AllocateBpsSplit(10000, TierRetail, []int64{1, 1, 1})` yielding `FeeCents == 35`, `NetCents == 9965`, `SharesCents == []int64{3322, 3322, 3321}`, plus unequal-weight cases producing `rem == 0`, `rem == 1`, and `rem == len(weights)-1` (`REQ-SPLIT-001`, `REQ-SPLIT-002`).
- [x] 3.3 Add boundary and immutability tests covering `grossCents = 0`, single-recipient splits, small `grossCents` where fee truncates to `0` and `netCents < len(weights)`, and verifying the caller's `weights` slice is not mutated (`REQ-SPLIT-004`, `REQ-QUAL-002`).
- [x] 3.4 Add conservation invariant sweep tests across multiple gross amounts, all tiers, and diverse weight vectors asserting `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents` (`REQ-SPLIT-003`).
- [x] 3.5 Add error-path table-driven tests covering negative `grossCents`, unknown/empty/wrong-case `FeeTier` values, `nil` and empty `weights` slices, and zero/negative weight elements, asserting non-nil `error` and exact zero `SplitAllocation{}` (`REQ-VAL-001`, `REQ-VAL-002`, `REQ-VAL-003`, `REQ-VAL-004`).

## 4. Verification & Code Quality

- [x] 4.1 Run `go vet ./...` and `go test -v -race ./...` to verify all unit tests pass on Go 1.24+, confirm no floating-point usage or discarded errors exist in `bpssplit/`, and mark all completed checklist items in `tasks.md` (`REQ-QUAL-001`, `REQ-QUAL-002`).
