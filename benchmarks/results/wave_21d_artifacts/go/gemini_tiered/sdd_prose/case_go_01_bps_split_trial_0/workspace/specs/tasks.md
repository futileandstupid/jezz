# Tasks: Basis-Point Fee Deduction and Pro-Rata Cent Split (`bpssplit`)

## 1. Package Setup & Public API Contract

- [x] 1.1 Create `bpssplit/allocator.go` in package `bpssplit` (targeting Go 1.24+) defining `bpsDenominator = int64(10_000)`, type `FeeTier string`, tier constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), and struct `SplitAllocation` (`FeeCents`, `NetCents`, `SharesCents`).
- [x] 1.2 Define the package-private `tierBpsRates` lookup table (`map[FeeTier]int64`) mapping `TierRetail: 35`, `TierPlus: 20`, `TierPrime: 10`, `TierSovereign: 3`, and `TierInternal: 0` (REQ-001), along with sentinel errors `ErrNegativeGrossCents`, `ErrUnknownFeeTier`, `ErrEmptyWeights`, and `ErrNonPositiveWeight`.

## 2. Core Allocator Implementation

- [x] 2.1 Implement fail-fast input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` in `bpssplit/allocator.go` to reject `grossCents < 0` (REQ-005), unknown `tier` values via `tierBpsRates` lookup (REQ-006), `nil` or empty `weights` (REQ-007), and any `weights[i] <= 0` (REQ-008) while accumulating `totalWeight`, returning `SplitAllocation{}` and a descriptive wrapped error on failure.
- [x] 2.2 Implement exact `int64` fee and net computation (`feeCents := (grossCents * bps) / bpsDenominator`, `netCents := grossCents - feeCents`) without floating-point operations (REQ-002, REQ-009).
- [x] 2.3 Implement exact `int64` pro-rata base share calculation (`base := (netCents * w) / totalWeight`) into a fresh `SharesCents` slice (without mutating `weights`) and distribute `rem := netCents - allocated` by incrementing `SharesCents[i]++` for `0 <= i < rem`, returning `SplitAllocation{FeeCents: feeCents, NetCents: netCents, SharesCents: shares}, nil` (REQ-003, REQ-004).

## 3. Unit Testing & Verification

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven tests verifying all five fee tiers (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) and every acceptance scenario from `spec.md` (REQ-001, REQ-002, REQ-003, REQ-010).
- [x] 3.2 Add boundary and edge-case tests in `bpssplit/allocator_test.go` covering `grossCents == 0` (REQ-009), small gross integer floor truncation (`grossCents = 250`), single-cent gross (`grossCents = 1`), maximum remainder (`rem = len(weights) - 1`), large `int64` amounts, and caller `weights` slice immutability.
- [x] 3.3 Add a conservation invariant sweep test in `bpssplit/allocator_test.go` across all five tiers, varied gross amounts, and varied weight vectors asserting `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents` (REQ-004).
- [x] 3.4 Add error-path tests in `bpssplit/allocator_test.go` for negative `grossCents`, unknown/empty/case-mismatched `FeeTier`, `nil` and empty `weights`, and zero/negative weight elements, verifying every error returns a zero `SplitAllocation{}` and a non-nil error matching its sentinel via `errors.Is` (REQ-005, REQ-006, REQ-007, REQ-008).
- [x] 3.5 Execute `go test -v ./...` and `go vet ./...` to confirm all unit tests pass and the package builds cleanly (REQ-010).
