# Implementation & Verification Tasks: `bps_split`

## 1. Package Setup & Data Contracts (`src/bps_split/`)

- [x] 1.1 Create `src/bps_split/contracts.py` and define `FeeTier(StrEnum)` with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (REQ-1).
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid")` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-2, REQ-3).
- [x] 1.3 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, `TIER_BPS`, and `allocate_payout` via `__all__`.

## 2. Basis-Point Fee Lookup & Allocation Engine (`src/bps_split/allocator.py`)

- [x] 2.1 Create `src/bps_split/allocator.py` with `BASIS_POINTS_DENOMINATOR: int = 10_000` and the `TIER_BPS: dict[FeeTier, int]` lookup table mapping `RETAIL: 35`, `PLUS: 20`, `PRIME: 10`, `SOVEREIGN: 3`, and `INTERNAL: 0` (REQ-8).
- [x] 2.2 Implement input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` to raise descriptive `ValueError` when `gross_cents < 0`, `tier` is not a valid `FeeTier` in `TIER_BPS`, `weights` is empty, or any weight satisfies `w <= 0` (REQ-4, REQ-5, REQ-6, REQ-7).
- [x] 2.3 Implement exact integer arithmetic (no `float`) in `allocate_payout` to compute `fee_cents = (gross_cents * tier_bps) // 10_000`, `net_cents = gross_cents - fee_cents`, `base_i = (net_cents * weights[i]) // sum(weights)`, `rem = net_cents - sum(base)`, and `shares_cents` by adding `+1` cent to indices `0 .. rem - 1`, returning a `SplitAllocation` instance (REQ-9, REQ-10, REQ-11, REQ-12).

## 3. Unit Testing & Verification (`tests/test_bps_split.py`)

- [x] 3.1 Create `tests/test_bps_split.py` with parameterized `pytest` tests covering all five `FeeTier` rates (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) and asserting exact `fee_cents`, `net_cents`, `shares_cents`, and cent conservation invariants (`sum(shares_cents) == net_cents` and `fee_cents + sum(shares_cents) == gross_cents`) (REQ-12, REQ-13).
- [x] 3.2 Add `pytest` unit tests verifying deterministic remainder distribution across even splits (`rem == 0`), single-cent remainders (e.g., `100` split `(1, 1, 1)` -> `(34, 33, 33)`), multi-cent remainders (e.g., `10` split `(1, 1, 1, 1)` -> `(3, 3, 2, 2)`), and asymmetric weights with non-zero fee tiers (e.g., `50_000`, `SOVEREIGN`, `(2, 3, 5)` -> `(9_997, 14_996, 24_992)`) (REQ-10, REQ-11, REQ-13).
- [x] 3.3 Add `pytest` unit tests for boundary and scale cases: `gross_cents == 0`, single-recipient `weights = (1,)`, and large integer payouts (e.g., `10**18` cents) confirming exact integer precision and conservation invariants without float drift (REQ-9, REQ-12, REQ-13).
- [x] 3.4 Add `pytest` unit tests for all error paths: negative `gross_cents`, empty `weights`, zero or negative weights, invalid `tier` values (including raw strings) raising `ValueError`, and unexpected extra fields on `SplitAllocation.model_validate(...)` raising `pydantic.ValidationError` (REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-13).
- [x] 3.5 Run `pytest` against `tests/test_bps_split.py` and confirm all tests pass with strict adherence to `spec.md`, `design.md`, and the Project Engineering Constitution.
