# tasks.md
# Implementation Tasks: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Package Structure & Domain Contracts

- [x] 1.1 Create package layout (`src/bps_split/__init__.py`, `src/bps_split/contracts.py`, `src/bps_split/allocator.py`, `tests/test_bps_split.py`).
- [x] 1.2 Implement `FeeTier` (`enum.StrEnum`) with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` in `src/bps_split/contracts.py`.
- [x] 1.3 Implement `SplitAllocation` (`pydantic.BaseModel`) with `model_config = ConfigDict(frozen=True, extra="forbid")` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` in `src/bps_split/contracts.py`.

## 2. Fee Lookup, Validation & Pro-Rata Allocator

- [x] 2.1 Define `BPS_DENOMINATOR: int = 10_000` and the `TIER_BPS: dict[FeeTier, int]` lookup table mapping `FeeTier.RETAIL -> 35`, `FeeTier.PLUS -> 20`, `FeeTier.PRIME -> 10`, `FeeTier.SOVEREIGN -> 3`, and `FeeTier.INTERNAL -> 0` in `src/bps_split/allocator.py` (REQ-1).
- [x] 2.2 Implement `_validate_inputs(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> int` in `src/bps_split/allocator.py` to raise descriptive `ValueError` for `gross_cents < 0` (REQ-2), empty `weights` (REQ-3), non-positive weights `w <= 0` (REQ-4), and unsupported `tier` not in `TIER_BPS` (REQ-1).
- [x] 2.3 Implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` in `src/bps_split/allocator.py` using exact integer arithmetic (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`, `base_shares`, and `+1` cent remainder distribution to indices `0 .. remainder - 1`) without `float` operations (REQ-5, REQ-6, REQ-7, REQ-8).
- [x] 2.4 Re-export `FeeTier`, `SplitAllocation`, and `allocate_payout` in `src/bps_split/__init__.py`.

## 3. Unit Tests & Verification

- [x] 3.1 Add `pytest` test for standard retail payout with remainder distribution (`gross_cents=10_000`, `FeeTier.RETAIL`, `weights=(1, 1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3322, 3322, 3321)`) in `tests/test_bps_split.py`.
- [x] 3.2 Add `pytest` tests for zero gross payout (`gross_cents=0`, `FeeTier.PRIME`, `weights=(2, 3)`) and internal zero-fee tier (`gross_cents=1_005`, `FeeTier.INTERNAL`, `weights=(1, 2, 3)`) in `tests/test_bps_split.py`.
- [x] 3.3 Add parametrized `pytest` test verifying all 5 `FeeTier` members map to `35`, `20`, `10`, `3`, and `0` bps for `gross_cents=10_000` and `weights=(1,)` in `tests/test_bps_split.py`.
- [x] 3.4 Add `pytest` tests verifying strict cent conservation (`fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`) across uneven weights in `tests/test_bps_split.py`.
- [x] 3.5 Add `pytest` tests verifying `ValueError` is raised for `gross_cents = -1`, `weights = ()`, `weights = (2, 0, 1)`, `weights = (2, -1, 1)`, and unsupported fee tiers in `tests/test_bps_split.py`.
- [x] 3.6 Add `pytest` test verifying `SplitAllocation` immutability (`frozen=True`) and rejection of unexpected extra fields (`extra="forbid"`) via Pydantic `ValidationError` in `tests/test_bps_split.py`.
- [x] 3.7 Run `pytest` on `tests/test_bps_split.py` and verify all tests pass with zero failures.
