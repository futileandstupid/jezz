# Tasks: `bps_split`

## 1. Package Structure & Domain Contracts

- [x] 1.1 Create `src/bps_split/contracts.py` defining `FeeTier(StrEnum)` with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- [x] 1.2 Define the `TIER_BPS: Final[dict[FeeTier, int]]` lookup table in `src/bps_split/contracts.py` mapping `RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, and `INTERNAL -> 0`.
- [x] 1.3 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- [x] 1.4 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` in `__all__`.

## 2. Exact Integer-Cent Allocation Engine

- [x] 2.1 Create `src/bps_split/allocator.py` with `_BPS_DENOMINATOR: int = 10_000` and typed `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation`.
- [x] 2.2 Implement input validation in `allocate_payout` to raise descriptive `ValueError` when `gross_cents < 0`, `len(weights) == 0`, any `w <= 0` in `weights`, or `tier` is not found in `TIER_BPS`.
- [x] 2.3 Implement exact integer-cent fee and net calculation (`fee_cents = (gross_cents * tier_bps) // 10_000`, `net_cents = gross_cents - fee_cents`) without floating-point arithmetic.
- [x] 2.4 Implement pro-rata base share calculation (`(net_cents * w) // sum(weights)`) and deterministic `+1` cent remainder distribution across indices `0 .. rem - 1`, returning `SplitAllocation`.

## 3. Unit Tests & Verification

- [x] 3.1 Create `tests/test_bps_split.py` covering all acceptance scenarios: standard `FeeTier.RETAIL` even split (`10_000`, `(1, 1)`), zero gross amount (`0`, `FeeTier.PRIME`, `(2, 3)`), `FeeTier.INTERNAL` remainder distribution (`100`, `(1, 1, 1)`), `FeeTier.SOVEREIGN` (`100_000`, `(3, 1)`), and `FeeTier.PLUS` (20 bps).
- [x] 3.2 Add validation and contract tests in `tests/test_bps_split.py` verifying `ValueError` on negative `gross_cents`, empty `weights`, zero/negative weight entries, and invalid `tier`, plus `pydantic.ValidationError` on unexpected `SplitAllocation` fields and immutability.
- [x] 3.3 Add cent-conservation invariant tests in `tests/test_bps_split.py` asserting `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents` across varied inputs.
- [x] 3.4 Run `pytest` on `tests/test_bps_split.py` and verify all tests pass.
