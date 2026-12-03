# tasks.md
# Tasks: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Package Structure & Domain Contracts
- [x] 1.1 Create `src/bps_split/contracts.py` defining `BPS_DENOMINATOR = 10_000`, `FeeTier(StrEnum)` (`RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, `INTERNAL = "internal"`), `TIER_BPS` lookup mapping (`35`, `20`, `10`, `3`, `0`), and immutable `SplitAllocation(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)` and fields `fee_cents: int`, `net_cents: int`, `shares_cents: tuple[int, ...]`.
- [x] 1.2 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` via `__all__`.

## 2. Core Allocator & Input Validation
- [x] 2.1 Implement `_validate_inputs(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> int` in `src/bps_split/allocator.py` to enforce integer checks (rejecting `bool` and non-`int`), `gross_cents >= 0`, non-empty `weights`, positive integer weights (`w > 0` and not `bool`), and valid `tier in TIER_BPS`, raising descriptive `ValueError` exceptions on failure.
- [x] 2.2 Implement `_distribute_net(net_cents: int, weights: tuple[int, ...]) -> tuple[int, ...]` in `src/bps_split/allocator.py` using exact integer floor division `(net_cents * w) // sum(weights)` and deterministic `+1` cent remainder distribution to indices `0 .. rem - 1`.
- [x] 2.3 Implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` in `src/bps_split/allocator.py` using exact integer arithmetic (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`) without any `float` operations.

## 3. Unit Tests & Verification
- [x] 3.1 Create `tests/test_bps_split.py` with tests verifying all five `FeeTier` `StrEnum` values and their corresponding `TIER_BPS` basis-point entries (`35`, `20`, `10`, `3`, `0`).
- [x] 3.2 Add `pytest` tests covering all acceptance scenarios from `spec.md`: `RETAIL` uneven split (`10_000`, `(1, 1, 1)`), `INTERNAL` zero-fee tier (`1_000`, `(3, 1)`), sub-10000 floor division (`999`, `(2, 3)`) for `PLUS`, `PRIME`, and `SOVEREIGN`, and zero gross amount (`0`, `(1, 2)`).
- [x] 3.3 Add `pytest` tests verifying conservation invariants (`fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`), single-recipient weights, maximum remainder (`rem == len(weights) - 1`), and large cent amounts (`10**12`).
- [x] 3.4 Add `pytest` tests verifying `ValueError` on invalid inputs (`gross_cents = -1`, `weights = ()`, `weights = (2, 0)`, `weights = (2, -1)`, boolean/non-integer values, unsupported tier) and `pydantic.ValidationError` when constructing `SplitAllocation` with unexpected extra fields.
- [x] 3.5 Run `pytest` on `tests/test_bps_split.py` to confirm all tests pass and update all checklist items in `tasks.md` from `- [ ]` to `- [x]`.