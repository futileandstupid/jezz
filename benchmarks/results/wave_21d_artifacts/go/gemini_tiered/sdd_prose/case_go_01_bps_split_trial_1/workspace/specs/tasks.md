# Tasks: Basis-Point Fee and Pro-Rata Cent Split Allocator (`bpssplit`)

## Phase 1: Package Setup & Public API Contract

- [x] 1.1 Create `bpssplit/allocator.go` targeting Go 1.24+ with `package bpssplit` and standard library import `fmt` only.
- [x] 1.2 Define the exported `FeeTier` string type and all five authoritative constants (`TierRetail = "retail"`, `TierPlus = "plus"`, `TierPrime = "prime"`, `TierSovereign = "sovereign"`, `TierInternal = "internal"`) in `bpssplit/allocator.go`.
- [x] 1.3 Define the exported `SplitAllocation` struct with exact fields `FeeCents int64`, `NetCents int64`, and `SharesCents []int64` in `bpssplit/allocator.go`.
- [x] 1.4 Define the internal constant `bpsDenominator int64 = 10_000` and the lookup table `feeTierBps = map[FeeTier]int64` mapping each `FeeTier` to its basis-point rate (`35`, `20`, `10`, `3`, `0`) (`REQ-01`).

## Phase 2: `AllocateBpsSplit` Validation & Exact Integer Allocation

- [x] 2.1 Implement `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` input validation returning `(SplitAllocation{}, err)` with descriptive `fmt.Errorf` messages for `grossCents < 0` (`REQ-03`), unknown `tier` via `feeTierBps` lookup (`REQ-02`), `nil` or empty `weights` (`REQ-04`), and any `weights[i] <= 0` (`REQ-05`), while accumulating `totalWeight` in `int64` without mutating `weights`.
- [x] 2.2 Implement exact `int64` fee and net computation (`FeeCents = (grossCents * bps) / bpsDenominator`, `NetCents = grossCents - FeeCents`) with zero floating-point usage (`REQ-06`, `REQ-07`, `REQ-08`).
- [x] 2.3 Implement pro-rata base share calculation (`base[i] = (NetCents * weights[i]) / totalWeight`) into a freshly allocated `shares := make([]int64, len(weights))` slice (`REQ-09`, `REQ-12`).
- [x] 2.4 Implement deterministic prefix remainder distribution (`rem = NetCents - sum(base)`, incrementing `shares[i]` by `1` for `0 <= i < rem`) and return `SplitAllocation{FeeCents, NetCents, SharesCents}` preserving `FeeCents + sum(SharesCents) == grossCents` (`REQ-10`, `REQ-11`).

## Phase 3: Unit Test Suite (`bpssplit/allocator_test.go`)

- [x] 3.1 Create `bpssplit/allocator_test.go` with a conservation invariant assertion helper verifying `len(got.SharesCents) == len(weights)`, `sum(got.SharesCents) == got.NetCents`, and `got.FeeCents + sum(got.SharesCents) == grossCents` (`REQ-11`, `REQ-13`).
- [x] 3.2 Add table-driven tests covering all acceptance scenarios from `spec.md`: `TierRetail` with `10000` cents and `{1, 1, 1}`, `TierInternal` with `100` cents and `{1, 2, 3}`, all five fee tiers with `100000` cents and `{1}`, and `grossCents == 0` with `TierPlus` and `{2, 3}` (`REQ-01`, `REQ-07`–`REQ-12`).
- [x] 3.3 Add table-driven edge-case tests covering small `grossCents` where fee truncates to `0`, zero remainder (`rem == 0`), maximum remainder (`rem == len(weights) - 1`), and `NetCents < len(weights)` (`REQ-06`–`REQ-11`).
- [x] 3.4 Add table-driven error-path tests covering negative `grossCents` (`-1`, `-10000`), unrecognized `FeeTier` values (`"enterprise"`, `""`, `"RETAIL"`), `nil` and empty `[]int64{}` weights, and zero/negative weight elements (`{5, 0}`, `{0}`, `{5, -2}`, `{-1}`), asserting a non-nil `error` and exact zero `SplitAllocation{}` (`FeeCents == 0`, `NetCents == 0`, `SharesCents == nil`) for every case (`REQ-02`–`REQ-05`).
- [x] 3.5 Add a unit test verifying that the caller-provided `weights` slice is never mutated by `AllocateBpsSplit`.

## Phase 4: Verification & Quality Checks

- [x] 4.1 Run `go test -v -race ./...` and `go vet ./...` to confirm all tests pass cleanly with no data races, warnings, or discarded errors (`REQ-13`).
- [x] 4.2 Review `bpssplit/allocator.go` and `bpssplit/allocator_test.go` against `spec.md` and `design.md` to confirm verbatim API compliance, absence of floating-point types, and completion of all checklist items.
