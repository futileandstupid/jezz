# Tasks: Basis-Point Fee and Pro-Rata Split Allocator (`bpssplit`)

## 1. Package Scaffolding, Types & Lookup Table

- [x] 1.1 Create `bpssplit/allocator.go` in package `bpssplit` declaring the exported `FeeTier` string type, constants (`TierRetail = "retail"`, `TierPlus = "plus"`, `TierPrime = "prime"`, `TierSovereign = "sovereign"`, `TierInternal = "internal"`), and `SplitAllocation` struct (`FeeCents int64`, `NetCents int64`, `SharesCents []int64`).
- [x] 1.2 Define unexported `const bpsDenominator int64 = 10_000` and `var tierBpsRates = map[FeeTier]int64{...}` mapping `TierRetail: 35`, `TierPlus: 20`, `TierPrime: 10`, `TierSovereign: 3`, and `TierInternal: 0` (REQ-002).

## 2. Core Validation & Allocation Implementation

- [x] 2.1 Implement deterministic fail-fast input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` rejecting `grossCents < 0` (REQ-007), unknown `tier` values not in `tierBpsRates` (REQ-008), `nil` or empty `weights` (REQ-009), and any `weights[i] <= 0` (REQ-010), returning zero `SplitAllocation{}` with a descriptive error while accumulating `totalWeight`.
- [x] 2.2 Implement exact `int64` fee and net computation (`feeCents := (grossCents * bps) / bpsDenominator`, `netCents := grossCents - feeCents`) without floating-point arithmetic, handling `grossCents == 0` and fee truncation cleanly (REQ-001, REQ-003, REQ-006).
- [x] 2.3 Implement pro-rata base share calculation (`base := (netCents * w) / totalWeight`) and deterministic prefix remainder distribution (`+1` cent to `shares[0 .. rem-1]`) without mutating caller `weights`, guaranteeing `FeeCents + sum(SharesCents) == grossCents` (REQ-004, REQ-005).

## 3. Unit Testing (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with table-driven tests verifying exact `FeeCents`, `NetCents`, and `SharesCents` across all five `FeeTier` constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`), including `spec.md` scenarios (`grossCents = 10000` with `{1, 1, 1}` and `grossCents = 100000` with `{3, 7}`).
- [x] 3.2 Add unit tests covering prefix remainder distribution (`rem` of `0`, `1`, `2`, and `n - 1`), zero gross amount (`grossCents = 0`, REQ-006), small gross fee truncation (`grossCents = 100`, `TierRetail`, `{1, 2}`), single-recipient splits (`{42}`), and immutability of the caller-provided `weights` slice.
- [x] 3.3 Add invariant assertions across all valid test cases verifying `len(got.SharesCents) == len(weights)`, `sum(got.SharesCents) == got.NetCents`, and `got.FeeCents + sum(got.SharesCents) == grossCents` (REQ-005).
- [x] 3.4 Add table-driven error-path tests for negative `grossCents`, unknown/empty `FeeTier`, `nil` and empty `weights`, and zero/negative weight elements, asserting `err != nil` and zero-value `SplitAllocation{}` (REQ-007..REQ-010, REQ-011).

## 4. Verification

- [x] 4.1 Run `go vet ./...` and `go test -v -race ./...` to confirm all unit tests and invariants pass on Go 1.24+ with no errors or warnings.