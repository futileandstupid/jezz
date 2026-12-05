# Implementation Tasks: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Domain Contracts & Package Setup

- [x] 1.1 Create `src/bps_split/contracts.py` defining `FeeTier(StrEnum)` with canonical members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- [x] 1.3 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` via `__all__`.

## 2. Exact-Integer Allocator Implementation

- [x] 2.1 Create `src/bps_split/allocator.py` defining `BPS_DENOMINATOR: Final[int] = 10_000` and an immutable `TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(...)` lookup table mapping each `FeeTier` to its basis points (`35`, `20`, `10`, `3`, `0`) without `if/elif` chains.
- [x] 2.2 Implement fail-fast input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` raising descriptive `ValueError` for negative/non-integer/boolean `gross_cents`, unsupported `tier`, empty `weights`, or any non-positive/non-integer/boolean weight.
- [x] 2.3 Implement exact integer fee deduction (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`) and weighted pro-rata distribution (`base_i = (net_cents * w) // total_weight`) with deterministic `+1` cent remainder allocation to indices `0 .. rem - 1`, returning a `SplitAllocation` instance.

## 3. Unit Testing & Verification

- [x] 3.1 Create `tests/test_bps_split.py` with unit tests covering `FeeTier.RETAIL` remainder distribution (`10_000`, `(1, 1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3_322, 3_322, 3_321)`) and parametrized exact floor-division fee checks across all five `FeeTier` values.
- [x] 3.2 Add tests in `tests/test_bps_split.py` for unequal weights with leading remainder assignment (`100`, `FeeTier.INTERNAL`, `(1, 2, 4)` -> `(15, 28, 57)`), zero gross payout (`0`, `FeeTier.PLUS`, `(3, 7)` -> `(0, 0)`), single recipient, and large integer conservation (`10**18 + 7`, `FeeTier.SOVEREIGN`, `(1, 2, 3, 4, 5)`).
- [x] 3.3 Add validation failure tests in `tests/test_bps_split.py` asserting `ValueError` for negative `gross_cents`, empty `weights`, zero/negative weights, boolean inputs, and invalid `tier`, plus `pydantic.ValidationError` when unexpected extra fields are passed to `SplitAllocation`.
- [x] 3.4 Run `pytest` to verify all unit tests pass with strict cent conservation (`fee_cents + sum(shares_cents) == gross_cents`) and update all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.
