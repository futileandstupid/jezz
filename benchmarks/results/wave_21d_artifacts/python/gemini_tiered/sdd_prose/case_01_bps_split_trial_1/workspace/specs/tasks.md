# Tasks: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## Phase 1: Package Structure & Domain Contracts

- [x] 1.1 Scaffold the package and test layout (`src/bps_split/__init__.py`, `src/bps_split/contracts.py`, `src/bps_split/allocator.py`, `tests/test_bps_split.py`) matching `spec.md` and `design.md`.
- [x] 1.2 Implement `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (`REQ-001`).
- [x] 1.3 Implement `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid")` and exact typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (`REQ-002`, Articles II & IV).

## Phase 2: Fee Lookup Table & Exact-Integer Allocation Engine

- [x] 2.1 Define `BPS_DENOMINATOR: Final[int] = 10_000` and immutable `TIER_BPS: Final[Mapping[FeeTier, int]]` (`MappingProxyType`) in `src/bps_split/allocator.py` mapping `RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, and `INTERNAL -> 0` (`REQ-003`, Article VI).
- [x] 2.2 Implement fail-fast input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` raising descriptive `ValueError` for `gross_cents < 0`, unsupported `tier`, empty `weights`, or any `w <= 0` (`REQ-004`, `REQ-005`, `REQ-006`, Article V).
- [x] 2.3 Implement exact-integer fee deduction (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`), weighted pro-rata base share computation (`base_i = (net_cents * weights[i]) // total_weight`), and deterministic leading-index remainder distribution (`shares_cents[i] = base_i + (1 if i < remainder else 0)`) returning `SplitAllocation` with zero `float` arithmetic (`REQ-007`, `REQ-008`, `REQ-009`, `REQ-010`, Article III).
- [x] 2.4 Re-export `FeeTier`, `SplitAllocation`, `TIER_BPS`, and `allocate_payout` via `__all__` in `src/bps_split/__init__.py`.

## Phase 3: Unit Testing & Verification

- [x] 3.1 Write contract and lookup-table unit tests in `tests/test_bps_split.py` verifying `FeeTier` members/values, `TIER_BPS` rates and immutability, `SplitAllocation` serialization/deserialization, and `pydantic.ValidationError` on unexpected extra fields (`REQ-001`, `REQ-002`, `REQ-003`).
- [x] 3.2 Write acceptance scenario unit tests in `tests/test_bps_split.py` covering `FeeTier.RETAIL` even split, `FeeTier.INTERNAL` remainder `1` and `2` leading-index distribution, `FeeTier.PLUS` unequal weights, `FeeTier.SOVEREIGN` fractional-bps floor division, and `FeeTier.PRIME` multi-recipient split (`REQ-007`–`REQ-010`).
- [x] 3.3 Write edge-case and invariant unit tests in `tests/test_bps_split.py` covering zero gross payout, single-recipient allocations across all tiers, large integer amounts (e.g., `10**18 + 7`), and parameterized cent-conservation assertions (`fee_cents + net_cents == gross_cents`, `sum(shares_cents) == net_cents`, `fee_cents + sum(shares_cents) == gross_cents`, `len(shares_cents) == len(weights)`) (`REQ-010`, `REQ-011`).
- [x] 3.4 Write validation rejection unit tests in `tests/test_bps_split.py` verifying `ValueError` for `gross_cents = -1`, `weights = ()`, `weights = (2, 0, 1)`, `weights = (2, -5, 1)`, and unsupported `tier` values (`REQ-004`, `REQ-005`, `REQ-006`, `REQ-011`).
- [x] 3.5 Execute `pytest` on `tests/test_bps_split.py`, confirm all tests pass, and verify every checklist item is checked off (`Article VII`).
