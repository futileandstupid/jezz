# Tasks: `bps_split` — Exact Basis-Point Fee & Pro-Rata Payout Allocator

## Phase 1: Package Structure & Domain Contracts

- [x] 1.1 Create `src/bps_split/__init__.py` as the package marker re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout`.
- [x] 1.2 Implement `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- [x] 1.3 Implement `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid")` and fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.

## Phase 2: Fee Calculation & Pro-Rata Allocator

- [x] 2.1 Define `_BPS_DENOMINATOR: int = 10_000` and `_TIER_BPS: dict[FeeTier, int]` lookup table in `src/bps_split/allocator.py` mapping `RETAIL` (35), `PLUS` (20), `PRIME` (10), `SOVEREIGN` (3), and `INTERNAL` (0).
- [x] 2.2 Implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` in `src/bps_split/allocator.py` with fail-fast `ValueError` validation for `gross_cents < 0`, `len(weights) == 0`, any `w <= 0` in `weights`, and unsupported `tier` values.
- [x] 2.3 Implement exact integer fee and net computation in `allocate_payout` (`fee_cents = (gross_cents * tier_bps) // _BPS_DENOMINATOR` and `net_cents = gross_cents - fee_cents`) without any `float` arithmetic.
- [x] 2.4 Implement pro-rata base share calculation (`(net_cents * w) // total_weight`) and deterministic remainder distribution (`+1` cent to indices `0 <= i < rem`), returning `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

## Phase 3: Unit Tests & Verification

- [x] 3.1 Create `tests/test_bps_split.py` with tests for standard retail fee and even pro-rata split (`gross_cents=10_000`, `FeeTier.RETAIL`, `weights=(1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(4_983, 4_982)`).
- [x] 3.2 Add tests in `tests/test_bps_split.py` for remainder distribution (`gross_cents=100`, `FeeTier.INTERNAL`, `weights=(1, 1, 1)` -> `shares_cents=(34, 33, 33)`) and zero-gross boundary (`gross_cents=0`, `FeeTier.PLUS`, `weights=(2, 3)` -> `shares_cents=(0, 0)`).
- [x] 3.3 Add tests in `tests/test_bps_split.py` verifying all `FeeTier` basis-point rates (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) at `gross_cents=100_000`.
- [x] 3.4 Add tests in `tests/test_bps_split.py` verifying `ValueError` is raised for negative `gross_cents`, empty `weights`, zero/negative weights, and verifying `SplitAllocation` rejects unexpected extra fields.
- [x] 3.5 Add parameterized tests in `tests/test_bps_split.py` verifying strict cent conservation (`sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`) across varied amounts, tiers, and unequal weights.
- [x] 3.6 Run `pytest tests/test_bps_split.py` and confirm all unit tests pass.