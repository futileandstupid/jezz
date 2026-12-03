# Tasks: `bps_split` Payout Fee & Pro-Rata Allocation

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create package layout with `src/bps_split/__init__.py`, `src/bps_split/contracts.py`, `src/bps_split/allocator.py`, and `tests/test_bps_split.py` targeting Python 3.14.
- [x] 1.2 Implement `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- [x] 1.3 Implement `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`, and re-export public symbols in `src/bps_split/__init__.py`.

## Phase 2: Fee Lookup & Exact-Integer Allocator

- [x] 2.1 Define `BASIS_POINTS_DENOMINATOR: int = 10_000` and `FEE_TIER_BPS: MappingProxyType[FeeTier, int]` in `src/bps_split/allocator.py` mapping `RETAIL` (35), `PLUS` (20), `PRIME` (10), `SOVEREIGN` (3), and `INTERNAL` (0) (REQ-1).
- [x] 2.2 Implement input validation at the entry of `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` in `src/bps_split/allocator.py` to raise descriptive `ValueError` exceptions when `tier` is unsupported, `gross_cents < 0` (REQ-2), `weights` is empty, or any weight is `<= 0` (REQ-3).
- [x] 2.3 Implement exact integer fee and net computation in `allocate_payout` (`fee_cents = (gross_cents * tier_bps) // BASIS_POINTS_DENOMINATOR` and `net_cents = gross_cents - fee_cents`) without floating-point arithmetic (REQ-4).
- [x] 2.4 Implement pro-rata floor-division base share calculation (`(net_cents * w) // total_weight`), remainder calculation (`net_cents - sum(base_shares)`), and deterministic `+1` cent distribution to leading indices `0 .. remainder - 1`, returning `SplitAllocation` conserving `fee_cents + sum(shares_cents) == gross_cents` and `sum(shares_cents) == net_cents` (REQ-5, REQ-6).

## Phase 3: Unit Tests & Verification

- [x] 3.1 Add `pytest` tests in `tests/test_bps_split.py` covering standard fee deduction and even split (`gross_cents=100_000`, `FeeTier.RETAIL`, `weights=(1, 1)`), remainder distribution to leading indices (`gross_cents=10_000`, `FeeTier.INTERNAL`, `weights=(1, 1, 1)`), and zero gross amount (`gross_cents=0`, `FeeTier.PLUS`, `weights=(3, 7)`).
- [x] 3.2 Add parametrized `pytest` tests in `tests/test_bps_split.py` verifying exact basis-point fee deductions across all `FeeTier` members (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`).
- [x] 3.3 Add `pytest` tests in `tests/test_bps_split.py` verifying strict cent conservation (`fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)`) across varied gross amounts and non-uniform weights.
- [x] 3.4 Add `pytest` error-path tests verifying `ValueError` is raised for `gross_cents = -1`, `weights = ()`, `weights = (2, 0, 1)`, `weights = (2, -1)`, unsupported tier values, and `SplitAllocation` `extra="forbid"` rejection of unexpected fields.
- [x] 3.5 Run `pytest` on `tests/test_bps_split.py` and confirm all test cases pass.
