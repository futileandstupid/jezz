# Tasks: bps_split

## 1. Package Setup & Data Contracts

- [ ] 1.1 Create package initializer `src/bps_split/__init__.py` exporting `FeeTier`, `SplitAllocation`, and `allocate_payout`.
- [ ] 1.2 Implement `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`, plus the immutable `TIER_BPS: MappingProxyType[FeeTier, int]` lookup mapping (`35`, `20`, `10`, `3`, `0`).
- [ ] 1.3 Implement `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `ConfigDict(frozen=True, extra="forbid")` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.

## 2. Exact-Integer Allocator Implementation

- [ ] 2.1 Define `BPS_DENOMINATOR = 10_000` and `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` in `src/bps_split/allocator.py`.
- [ ] 2.2 Add fail-fast input validation in `allocate_payout` raising descriptive `ValueError` for `gross_cents < 0`, empty `weights`, any `weight <= 0`, or unsupported `tier`.
- [ ] 2.3 Implement exact-integer fee and net computation (`fee_cents = (gross_cents * tier_bps) // 10_000`, `net_cents = gross_cents - fee_cents`) without floating-point arithmetic.
- [ ] 2.4 Implement weighted pro-rata base split and deterministic leading-index `+1` cent remainder distribution so `fee_cents + sum(shares_cents) == gross_cents`, returning a `SplitAllocation` instance.

## 3. Unit Testing & Verification

- [ ] 3.1 Create `tests/test_bps_split.py` with `pytest` tests for standard weighted split with remainder (`gross_cents=10_000`, `FeeTier.RETAIL`, `weights=(1, 1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3322, 3322, 3321)`), internal tier zero fee (`gross_cents=1_000`, `FeeTier.INTERNAL`, `weights=(3, 7)` -> `shares_cents=(300, 700)`), and zero gross cents (`gross_cents=0`, `FeeTier.PRIME`, `weights=(2, 3)` -> `shares_cents=(0, 0)`).
- [ ] 3.2 Add `pytest` tests verifying all five `FeeTier` basis-point mappings (`RETAIL`: 35, `PLUS`: 20, `PRIME`: 10, `SOVEREIGN`: 3, `INTERNAL`: 0) and strict cent conservation (`fee_cents + sum(shares_cents) == gross_cents`) across varied inputs.
- [ ] 3.3 Add `pytest.raises(ValueError)` tests for negative `gross_cents` (`-1`), empty `weights` (`()`), and non-positive weights (`(2, 0)`, `(2, -1)`).
- [ ] 3.4 Run `pytest` on `tests/test_bps_split.py` and confirm all tests pass.
