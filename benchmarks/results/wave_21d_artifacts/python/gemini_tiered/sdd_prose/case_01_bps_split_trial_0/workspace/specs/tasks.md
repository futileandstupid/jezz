# Tasks: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/bps_split/contracts.py` defining `FeeTier(StrEnum)` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` using Python 3.14 type annotations (REQ-001, REQ-014).
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-002, REQ-003, REQ-014).
- [x] 1.3 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` in `__all__` while preserving canonical module paths.

## Phase 2: Basis-Point Fee & Pro-Rata Allocator

- [x] 2.1 Create `src/bps_split/allocator.py` defining `BPS_DENOMINATOR: Final[int] = 10_000` and immutable lookup table `TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(...)` mapping `RETAIL -> 35`, `PLUS -> 20`, `PRIME -> 10`, `SOVEREIGN -> 3`, and `INTERNAL -> 0` (REQ-004, REQ-014).
- [x] 2.2 Implement upfront input validation in `src/bps_split/allocator.py` raising descriptive `ValueError` for `gross_cents < 0` (or `bool`), unsupported `tier`, empty `weights`, and any weight `w <= 0` (or `bool`) without swallowing exceptions (REQ-005, REQ-006, REQ-007, REQ-008).
- [x] 2.3 Implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` using exclusively exact integer arithmetic (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`, `base_i = (net_cents * w_i) // total_weight`, and deterministic `+1` cent remainder distribution to indices `0 .. rem - 1`) returning a validated `SplitAllocation` (REQ-009, REQ-010, REQ-011, REQ-012, REQ-013, REQ-014).

## Phase 3: Unit Test Suite

- [x] 3.1 Create `tests/test_bps_split.py` with contract tests verifying `FeeTier` exact members and string values, `SplitAllocation` field types and immutability, and `pydantic.ValidationError` when unexpected extra fields are passed to `SplitAllocation.model_validate` (REQ-001, REQ-002, REQ-003, REQ-015).
- [x] 3.2 Add parameterized tier basis-point tests in `tests/test_bps_split.py` covering all five `FeeTier` values (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) with `gross_cents = 123_456` and `weights = (2, 3, 5)` verifying exact `fee_cents` (`432`, `246`, `123`, `37`, `0`), `net_cents`, and cent conservation (REQ-004, REQ-010, REQ-013, REQ-015).
- [x] 3.3 Add pro-rata and remainder distribution tests in `tests/test_bps_split.py` covering even split (`(100_000, FeeTier.RETAIL, (1, 1))`), single-cent remainder (`(100, FeeTier.INTERNAL, (1, 1, 1)) -> (34, 33, 33)`), multi-cent remainder (`(101, FeeTier.INTERNAL, (1, 1, 1)) -> (34, 34, 33)`), and asymmetric weighted remainders (REQ-011, REQ-012, REQ-013, REQ-015).
- [x] 3.4 Add boundary, precision, and invariant tests in `tests/test_bps_split.py` covering zero gross payout (`(0, FeeTier.RETAIL, (3, 7))`), single recipient (`(9_999, FeeTier.PRIME, (1,))`), large arbitrary-precision integer payout (`10**18 + 7` cents), and parameterized conservation invariants (`sum(shares_cents) == net_cents`, `fee_cents + net_cents == gross_cents`, `fee_cents + sum(shares_cents) == gross_cents`, `len(shares_cents) == len(weights)`) (REQ-009, REQ-013, REQ-015).
- [x] 3.5 Add defensive validation tests in `tests/test_bps_split.py` verifying descriptive `ValueError` exceptions for negative `gross_cents`, boolean `gross_cents`/weights, empty `weights`, zero or negative weights, and unsupported `tier` values (REQ-005, REQ-006, REQ-007, REQ-008, REQ-015).

## Phase 4: Verification & Completion

- [x] 4.1 Execute `pytest` on `tests/test_bps_split.py` and verify all unit tests pass cleanly with zero failures and no floating-point arithmetic in `src/bps_split/` (REQ-009, REQ-015).
- [x] 4.2 Audit exact file paths, enum/model names, field names, and function signatures against `spec.md` and `design.md`, and toggle all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.