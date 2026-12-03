# Tasks: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Domain Contracts (`src/bps_split/contracts.py`)

- [x] 1.1 Create `src/bps_split/contracts.py` targeting Python 3.14 and define `FeeTier(StrEnum)` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (REQ-001).
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-002, REQ-003).

## 2. Allocator Implementation & Package Exports (`src/bps_split/allocator.py`, `src/bps_split/__init__.py`)

- [x] 2.1 Create `src/bps_split/allocator.py` with integer constant `BPS_DENOMINATOR: Final[int] = 10_000` and read-only lookup table `TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(...)` mapping `RETAIL: 35`, `PLUS: 20`, `PRIME: 10`, `SOVEREIGN: 3`, and `INTERNAL: 0` (REQ-008).
- [x] 2.2 Implement input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` to raise descriptive `ValueError` for `gross_cents < 0`, unrecognized `tier` not in `TIER_BPS`, empty `weights`, or any weight `w <= 0` (REQ-004, REQ-005, REQ-006, REQ-007).
- [x] 2.3 Implement exact-integer fee deduction (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`), pro-rata base share calculation (`base_i = (net_cents * w) // total_weight`), and deterministic `+1` cent remainder distribution to indices `0 .. rem - 1`, returning a `SplitAllocation` instance (REQ-009, REQ-010, REQ-011, REQ-012).
- [x] 2.4 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, `TIER_BPS`, and `allocate_payout` via `__all__`.

## 3. Unit Testing & Verification (`tests/test_bps_split.py`)

- [x] 3.1 Create `tests/test_bps_split.py` with contract tests verifying `FeeTier` enum values, `SplitAllocation` field types, `ValidationError` on unexpected extra fields (`extra="forbid"`), and immutability (`frozen=True`) (REQ-001, REQ-002, REQ-003, REQ-013).
- [x] 3.2 Add parametrized fee-tier tests covering all five tiers (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) and exact integer floor truncation without floating-point arithmetic (REQ-008, REQ-009, REQ-013).
- [x] 3.3 Add pro-rata allocation and remainder distribution tests covering all `spec.md` acceptance scenarios, single-recipient splits, zero gross payout (`gross_cents = 0`), large arbitrary-precision integer amounts, and strict conservation invariants (`fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, `len(shares_cents) == len(weights)`) (REQ-010, REQ-011, REQ-012, REQ-013).
- [x] 3.4 Add error-handling tests verifying `ValueError` is raised for negative `gross_cents`, empty `weights`, zero or negative weights, and unrecognized `tier` values (REQ-004, REQ-005, REQ-006, REQ-007, REQ-013).
- [x] 3.5 Run `pytest` on `tests/test_bps_split.py`, verify all tests pass, and mark all checklist items in `tasks.md` as completed (`- [x]`).
