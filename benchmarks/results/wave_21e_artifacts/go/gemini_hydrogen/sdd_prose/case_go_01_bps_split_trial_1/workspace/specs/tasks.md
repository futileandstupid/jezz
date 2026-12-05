# tasks.md
# Tasks: `bpssplit` Basis-Point Fee & Pro-Rata Split Allocator

## Phase 1: Package & Public API (`bpssplit/allocator.go`)

- [ ] 1.1 Create `bpssplit/allocator.go` with `package bpssplit` and define `FeeTier` (`string`), constants `TierRetail` (`"retail"`), `TierPlus` (`"plus"`), `TierPrime` (`"prime"`), `TierSovereign` (`"sovereign"`), and `TierInternal` (`"internal"`), and the `SplitAllocation` struct (`FeeCents`, `NetCents`, `SharesCents`).
- [ ] 1.2 Define internal `bpsDenominator int64 = 10_000` and package-level lookup map `feeTierBps` mapping all five `FeeTier` constants to their basis-point values (`35`, `20`, `10`, `3`, `0`).

## Phase 2: Validation & Exact Integer Allocation (`bpssplit/allocator.go`)

- [ ] 2.1 Implement fail-fast input validation in `AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error)` to reject `grossCents < 0`, unknown `FeeTier` values via `feeTierBps` lookup, `nil`/empty `weights`, and any `weights[i] <= 0` with descriptive errors and zero `SplitAllocation{}`.
- [ ] 2.2 Implement exact `int64` fee deduction (`FeeCents = (grossCents * bps) / bpsDenominator`, `NetCents = grossCents - FeeCents`) with zero floating-point arithmetic.
- [ ] 2.3 Implement weighted pro-rata base share calculation (`base_i = (NetCents * weights[i]) / totalWeight`) and deterministic `+1` cent prefix remainder distribution for `i` in `0 .. rem - 1`, returning `SplitAllocation` with `err == nil`.

## Phase 3: Unit Testing & Verification (`bpssplit/allocator_test.go`)

- [ ] 3.1 Create `bpssplit/allocator_test.go` with table-driven tests verifying all five `FeeTier` constants (`TierRetail`, `TierPlus`, `TierPrime`, `TierSovereign`, `TierInternal`) produce exact expected `FeeCents` and `NetCents`.
- [ ] 3.2 Add tests for all acceptance scenarios: retail equal-weight remainder distribution (`10000`, `TierRetail`, `[1, 1, 1]` -> `[3322, 3322, 3321]`), internal unequal-weight split (`1000`, `TierInternal`, `[1, 2, 3]` -> `[167, 333, 500]`), and zero gross cents (`0`, `TierPlus`, `[2, 3]` -> `[0, 0]`).
- [ ] 3.3 Add cent conservation invariant tests across varied `grossCents` (`0`, `1`, odd/prime, and large values), all tiers, and varied weight slices asserting `len(SharesCents) == len(weights)`, `sum(SharesCents) == NetCents`, and `FeeCents + sum(SharesCents) == grossCents`.
- [ ] 3.4 Add error-path tests verifying non-nil `error` and zero `SplitAllocation{}` for negative `grossCents`, unknown `FeeTier` (`FeeTier("gold")`, `FeeTier("")`), `nil` and empty `[]int64{}` weights, and zero/negative weights (`[3, 0, 2]`, `[3, -1]`, `[-5]`).
- [ ] 3.5 Run `go test ./...` for `bpssplit` and confirm all unit tests pass without errors or skipped assertions.
