# tasks.md
# Implementation & Verification Tasks: bps_split

## 1. Package Structure & Data Contracts

- [x] 1.1 Create `src/bps_split/__init__.py` as the package marker and re-export `FeeTier`, `SplitAllocation`, and `allocate_payout`.
- [x] 1.2 Implement `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- [x] 1.3 Implement `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid")` and fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.

## 2. Exact-Integer Fee & Pro-Rata Allocator

- [x] 2.1 Define `TIER_BPS: dict[FeeTier, int]` in `src/bps_split/allocator.py` mapping `RETAIL: 35`, `PLUS: 20`, `PRIME: 10`, `SOVEREIGN: 3`, and `INTERNAL: 0`.
- [x] 2.2 Implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` in `src/bps_split/allocator.py` with eager validation raising descriptive `ValueError` for `gross_cents < 0`, empty `weights`, any weight `<= 0`, and unsupported `tier`.
- [x] 2.3 Implement exact integer fee deduction (`fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents`) using only integer arithmetic without `float`.
- [x] 2.4 Implement pro-rata base share calculation (`(net_cents * weight) // sum(weights)`) and deterministic `+1` cent remainder distribution to leading indices `0` through `remainder - 1`, returning a validated `SplitAllocation`.

## 3. Unit Tests & Verification

- [x] 3.1 Create `tests/test_bps_split.py` with `pytest` unit tests covering standard fee deduction and even split (`10_000`, `FeeTier.RETAIL`, `(1, 1)`), remainder distribution (`100`, `FeeTier.INTERNAL`, `(1, 1, 1)`), and zero gross amount (`0`, `FeeTier.PRIME`, `(2, 3)`).
- [x] 3.2 Add tests in `tests/test_bps_split.py` verifying all `FeeTier` values (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) resolve to `35`, `20`, `10`, `3`, and `0` bps respectively and uphold strict cent conservation (`sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`).
- [x] 3.3 Add tests in `tests/test_bps_split.py` verifying `ValueError` is raised for negative `gross_cents`, empty `weights`, zero or negative weights, and invalid `tier`, and verifying `SplitAllocation` rejects unexpected extra fields.
- [x] 3.4 Run `pytest` on `tests/test_bps_split.py` and confirm all unit tests pass.
