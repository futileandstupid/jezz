# Implementation Tasks: `bps_split` Payout Fee & Pro-Rata Allocation

## Phase 1: Domain Contracts (`src/bps_split/contracts.py`)

- [x] 1.1 Create `src/bps_split/contracts.py` and define `FeeTier(StrEnum)` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (REQ-01).
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-02).

## Phase 2: Allocation Engine & Package Exports (`src/bps_split/allocator.py`, `src/bps_split/__init__.py`)

- [x] 2.1 Create `src/bps_split/allocator.py` with `BPS_DENOMINATOR: Final[int] = 10_000` and the `TIER_BPS: dict[FeeTier, int]` constant lookup table mapping `RETAIL: 35`, `PLUS: 20`, `PRIME: 10`, `SOVEREIGN: 3`, and `INTERNAL: 0` without `if/elif` chains (REQ-03).
- [x] 2.2 Implement fail-fast input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation`, raising descriptive `ValueError` exceptions in order for `gross_cents < 0`, `tier` missing from `TIER_BPS`, empty `weights`, and any weight `w <= 0` (REQ-04, REQ-05, REQ-06, REQ-07).
- [x] 2.3 Implement exact integer arithmetic in `allocate_payout` (no `float`): compute `fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`, pro-rata `base_shares`, and deterministic `+1` cent remainder distribution to indices `0 .. remainder - 1`, returning `SplitAllocation` while guaranteeing cent conservation and zero-gross handling (REQ-08, REQ-09, REQ-10, REQ-11, REQ-12).
- [x] 2.4 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, `TIER_BPS`, and `allocate_payout` in `__all__`.

## Phase 3: Unit Testing & Verification (`tests/test_bps_split.py`)

- [x] 3.1 Create `tests/test_bps_split.py` with `pytest` tests covering all acceptance scenarios: `RETAIL` (`100_000`, `(1, 1, 1)`), `SOVEREIGN` (`10_001`, `(2, 3, 5)`), `INTERNAL` (`500`, `(1, 2)`), parametrized checks across all 5 `FeeTier` values at `gross_cents=10_000` with `weights=(1,)`, and zero-gross handling (`0`, `PLUS`, `(1, 4)`).
- [x] 3.2 Add parametrized conservation and remainder invariant tests in `tests/test_bps_split.py` across varied `gross_cents` (including `0`, `1`, `7`, `999`, `10_000_000_003`) and weight distributions verifying `fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, and `len(shares_cents) == len(weights)`.
- [x] 3.3 Add error-handling and contract-integrity tests in `tests/test_bps_split.py` asserting `ValueError` for `gross_cents=-1`, `weights=()`, `weights=(1, 0)`, `weights=(2, -3)`, and an unsupported `tier`, as well as `pydantic.ValidationError` for unexpected extra fields and frozen attribute mutation on `SplitAllocation`.
- [x] 3.4 Execute `pytest` to verify the full test suite passes and toggle all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.
