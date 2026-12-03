# Tasks: bps_split

## 1. Package Setup & Contracts (`src/bps_split/`)

- [x] 1.1 Create `src/bps_split/__init__.py` exporting `FeeTier`, `SplitAllocation`, and `allocate_payout`.
- [x] 1.2 Implement `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (REQ-1).
- [x] 1.3 Define `TIER_BPS: MappingProxyType[FeeTier, int]` in `src/bps_split/contracts.py` mapping each `FeeTier` to its basis-point rate (`35, 20, 10, 3, 0`) as an immutable lookup table (Article VI).
- [x] 1.4 Implement `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-2, Article IV).

## 2. Core Allocation Engine (`src/bps_split/allocator.py`)

- [x] 2.1 Implement `_validate_inputs(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> int` in `src/bps_split/allocator.py` to reject negative/bool/non-int `gross_cents` (REQ-3), unsupported `tier` values via `TIER_BPS`, empty `weights` tuples (REQ-4), and non-positive/bool/non-int weight elements (REQ-5) with descriptive `ValueError` exceptions.
- [x] 2.2 Implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` in `src/bps_split/allocator.py` computing exact integer `fee_cents = (gross_cents * tier_bps) // 10_000` and `net_cents = gross_cents - fee_cents` without `float` arithmetic (REQ-6, Article III).
- [x] 2.3 Implement pro-rata base share calculation (`(net_cents * w) // sum(weights)`) and deterministic `+1` cent remainder distribution to leading indices `0 .. remainder - 1` (REQ-7), returning `SplitAllocation` with strict cent conservation (`fee_cents + sum(shares_cents) == gross_cents`) (REQ-8).

## 3. Unit Testing & Verification (`tests/test_bps_split.py`)

- [x] 3.1 Write contract and enum tests in `tests/test_bps_split.py` verifying all five `FeeTier` values, `TIER_BPS` rates, `SplitAllocation` field types, immutability (`frozen=True`), and rejection of unexpected fields (`extra="forbid"`).
- [x] 3.2 Write acceptance scenario tests in `tests/test_bps_split.py` covering standard retail deduction and even split (`10_000`, `FeeTier.RETAIL`, `(1, 1)`), internal zero-fee uneven remainder (`100`, `FeeTier.INTERNAL`, `(1, 1, 1)`), and zero gross amount (`0`, `FeeTier.PRIME`, `(2, 3)`).
- [x] 3.3 Write validation tests in `tests/test_bps_split.py` verifying `ValueError` is raised for negative `gross_cents` (`-1`), bool/non-int `gross_cents`, empty `weights` (`()`), zero or negative weights (`(2, 0, 1)`, `(2, -1)`), bool/non-int weights, and unsupported `tier`.
- [x] 3.4 Write edge-case and conservation invariant tests in `tests/test_bps_split.py` covering single recipient (`(1,)`), asymmetric weights (`(1, 2, 7)`), maximum remainder (`remainder == len(weights) - 1`), all `FeeTier` rates, and large `gross_cents` (`10**12`) verifying `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents`.
- [x] 3.5 Run `pytest` on `tests/test_bps_split.py` and confirm all unit tests pass without failures or skipped assertions (Article VII).
