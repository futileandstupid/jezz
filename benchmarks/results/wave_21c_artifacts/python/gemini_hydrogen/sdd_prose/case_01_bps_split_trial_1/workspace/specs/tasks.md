# Tasks: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Package & Domain Contracts

- [x] 1.1 Create `src/bps_split/contracts.py` defining `FeeTier(StrEnum)` (`RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, `INTERNAL = "internal"`) and `SplitAllocation(BaseModel)` with `model_config = ConfigDict(extra="forbid")` and fields `fee_cents: int`, `net_cents: int`, `shares_cents: tuple[int, ...]`.
- [x] 1.2 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` in `__all__`.

## 2. Allocation Engine

- [x] 2.1 Create `src/bps_split/allocator.py` with `BPS_DENOMINATOR: int = 10_000` and the `FEE_TIER_BPS: dict[FeeTier, int]` lookup table mapping `RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, and `INTERNAL -> 0`.
- [x] 2.2 Implement input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` to raise descriptive `ValueError` exceptions when `gross_cents < 0`, `len(weights) == 0`, any weight `<= 0`, or `tier` is not found in `FEE_TIER_BPS`.
- [x] 2.3 Implement exact integer arithmetic in `allocate_payout`: compute `fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`, `base_shares = [(net_cents * w) // total_weight for w in weights]`, `remainder = net_cents - sum(base_shares)`, distribute `+1` cent to indices `0 .. remainder - 1`, and return `SplitAllocation`.

## 3. Unit Testing & Verification

- [x] 3.1 Create `tests/test_bps_split.py` covering all five `FeeTier` basis-point mappings and verifying `SplitAllocation` rejects unexpected extra fields via `pydantic.ValidationError`.
- [x] 3.2 Add acceptance scenario tests in `tests/test_bps_split.py` for `FeeTier.RETAIL` equal-weight split (`gross_cents=10000`, `weights=(1, 1, 1)` -> `fee_cents=35`, `net_cents=9965`, `shares_cents=(3322, 3322, 3321)`), `FeeTier.INTERNAL` weighted split (`gross_cents=1000`, `weights=(2, 3)` -> `shares_cents=(400, 600)`), and `gross_cents=0` boundary (`FeeTier.PRIME`, `weights=(1, 2)` -> `shares_cents=(0, 0)`).
- [x] 3.3 Add parametrized conservation invariant tests in `tests/test_bps_split.py` across varied `gross_cents`, `FeeTier` values, and `weights` tuples verifying `len(shares_cents) == len(weights)`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents`.
- [x] 3.4 Add error-path tests in `tests/test_bps_split.py` confirming `ValueError` is raised for negative `gross_cents` (`-1`), empty `weights` (`()`), zero or negative weights (`(2, 0)`, `(2, -1)`, `(0,)`), and unsupported `tier` values.
- [x] 3.5 Run `pytest` on `tests/test_bps_split.py` and verify all tests pass with zero failures.
