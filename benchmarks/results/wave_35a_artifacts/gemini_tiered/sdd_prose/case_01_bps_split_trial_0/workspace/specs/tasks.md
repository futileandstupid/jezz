# Tasks: `bps_split` Payout Fee & Pro-Rata Allocation

## Phase 1: Package Scaffolding & Data Contracts

- [x] 1.1 Create the package directory structure (`src/bps_split/` and `tests/`) matching the layout in `spec.md` and `design.md`.
- [x] 1.2 Implement `FeeTier(StrEnum)` in `src/bps_split/contracts.py` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (REQ-1).
- [x] 1.3 Implement `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and exact annotated fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-2).

## Phase 2: Allocation Engine & Public API

- [x] 2.1 Define `BPS_DENOMINATOR: Final[int] = 10_000` and immutable `TIER_BPS: Final[MappingProxyType[FeeTier, int]]` lookup table in `src/bps_split/allocator.py` mapping `RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, and `INTERNAL -> 0` (REQ-3).
- [x] 2.2 Implement fail-fast input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` raising descriptive `ValueError` exceptions in order for `gross_cents < 0`, empty `weights`, any `w <= 0` (including value and index), and unsupported `tier` (REQ-3, REQ-4, REQ-5, REQ-6).
- [x] 2.3 Implement exact-integer fee calculation (`fee_cents = (gross_cents * tier_bps) // 10_000`, `net_cents = gross_cents - fee_cents`), weighted base share computation (`base_i = (net_cents * w) // total_weight`), and deterministic `+1` cent remainder distribution to indices `0 .. rem - 1`, returning a `SplitAllocation` without any `float` arithmetic (REQ-7, REQ-8, REQ-9, REQ-10, REQ-11).
- [x] 2.4 Re-export `FeeTier`, `SplitAllocation`, and `allocate_payout` via `__all__` in `src/bps_split/__init__.py`.

## Phase 3: Unit Testing & Verification (`tests/test_bps_split.py`)

- [x] 3.1 Add contract unit tests in `tests/test_bps_split.py` verifying `FeeTier` members/values, `SplitAllocation` field types, immutability (`frozen=True`), JSON serialization, and `pydantic.ValidationError` on unexpected extra fields (REQ-1, REQ-2).
- [x] 3.2 Add parametrized fee-tier tests verifying exact `fee_cents` and `net_cents` across all five `FeeTier` members (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) as well as small gross amounts where floor fee division yields `0` (REQ-3, REQ-7).
- [x] 3.3 Add pro-rata allocation and remainder-distribution tests covering equal weights (`10_000`, `FeeTier.RETAIL`, `(1, 1, 1)` -> `fee=35`, `net=9_965`, `shares=(3322, 3322, 3321)`), uneven weights (`100`, `FeeTier.INTERNAL`, `(1, 2, 3)` -> `fee=0`, `net=100`, `shares=(17, 33, 50)`), single-recipient weights `(1,)`, and strict cent conservation invariants (`fee_cents + net_cents == gross_cents`, `sum(shares_cents) == net_cents`, `fee_cents + sum(shares_cents) == gross_cents`) (REQ-8, REQ-9, REQ-10).
- [x] 3.4 Add boundary and precision tests covering `gross_cents == 0` with valid weights (returning zero fees, zero net, and zero shares matching `len(weights)`) and arbitrarily large integer amounts (e.g., `10**18 + 7`) to verify exact integer arithmetic with no floating-point precision loss (REQ-7, REQ-11).
- [x] 3.5 Add validation error-path tests asserting `ValueError` for negative `gross_cents` (e.g., `-1`), empty `weights` (`()`), zero or negative weights (`(2, 0, 3)`, `(2, -1, 3)`), and unsupported runtime `tier` values (REQ-3, REQ-4, REQ-5, REQ-6).

## Phase 4: Quality Gate & Final Verification

- [x] 4.1 Run `pytest` on `tests/test_bps_split.py` and verify all unit, boundary, invariant, and error-path tests pass cleanly (REQ-12).
- [x] 4.2 Review all modules against `spec.md`, `design.md`, and the Project Engineering Constitution (exact public signatures, Python 3.14 type annotations, lookup table without `if/elif` chains, zero `float` usage, strict cent conservation) and mark all completed checklist items `[x]`.