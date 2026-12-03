# Implementation Tasks: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## Phase 1 — Package Contracts (`src/bps_split/contracts.py`)

- [x] 1.1 Create `src/bps_split/contracts.py` and define `FeeTier(StrEnum)` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"`.
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-09).

## Phase 2 — Basis-Point Lookup & Allocator (`src/bps_split/allocator.py`, `src/bps_split/__init__.py`)

- [x] 2.1 Create `src/bps_split/allocator.py` defining `BPS_DENOMINATOR: Final[int] = 10_000` and immutable lookup table `TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(...)` mapping `RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, and `INTERNAL -> 0` (REQ-01).
- [x] 2.2 Implement input validation at the start of `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` to raise descriptive `ValueError` exceptions when `gross_cents < 0`, `len(weights) == 0`, any weight `w <= 0`, or `tier` is not in `TIER_BPS` (REQ-02, REQ-03, REQ-04).
- [x] 2.3 Implement exact-integer fee deduction (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`), pro-rata base share calculation (`base_i = (net_cents * weights[i]) // total_weight`), and deterministic remainder distribution (`+1` cent to indices `0 .. remainder - 1`) returning an immutable `SplitAllocation` with zero floating-point arithmetic (REQ-05, REQ-06, REQ-07, REQ-08, REQ-10).
- [x] 2.4 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` via `__all__`.

## Phase 3 — Unit Testing (`tests/test_bps_split.py`)

- [x] 3.1 Create `tests/test_bps_split.py` with parametrized tests verifying all five `FeeTier` rates (`35`, `20`, `10`, `3`, `0` bps) on `gross_cents = 10_000` and floor integer truncation on `gross_cents = 999`, `FeeTier.SOVEREIGN`, `weights = (2, 3)` (REQ-01, REQ-05).
- [x] 3.2 Add unit tests covering standard retail even split (`100_000`, `RETAIL`, `(1, 1)`), single remainder cent (`10_000`, `INTERNAL`, `(1, 1, 1)`), multiple remainder cents (`10`, `INTERNAL`, `(1, 1, 1, 1)`), zero gross handling (`0`, `PLUS`, `(5, 10, 15)`), and large integer amounts (`10**18` cents) to confirm exact integer precision (REQ-06, REQ-07, REQ-08).
- [x] 3.3 Add unit tests asserting `ValueError` is raised for negative `gross_cents` (`-1`, `-10_000`), empty `weights` (`()`), zero weight (`(2, 0, 3)`), negative weight (`(2, -1)`), and unsupported fee tier values (REQ-02, REQ-03, REQ-04).
- [x] 3.4 Add unit tests verifying `SplitAllocation` rejects unexpected fields via `SplitAllocation.model_validate(...)` (`pydantic.ValidationError`), enforces immutability on attribute mutation (`pydantic.ValidationError`), and satisfies all conservation invariants (`fee_cents >= 0`, `net_cents >= 0`, `all(s >= 0 for s in shares_cents)`, `len(shares_cents) == len(weights)`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents`) across a matrix of valid inputs (REQ-09, REQ-10).

## Phase 4 — Verification & Completion

- [x] 4.1 Run `pytest` on `tests/test_bps_split.py` and verify all tests pass with Python 3.14 type annotations and zero floating-point operations.
- [x] 4.2 Verify all module paths, symbol names, field names, and signatures match `spec.md` and `design.md`, and mark all completed tasks `[x]` in `tasks.md`.