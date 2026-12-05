# Tasks: `bps_split` Payout Allocation Package

## 1. Domain Contracts & Package Exports

- [ ] 1.1 Create `src/bps_split/contracts.py` defining `FeeTier(StrEnum)` with exact members (`RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, `INTERNAL = "internal"`) and `SplitAllocation(BaseModel)` with `model_config = ConfigDict(extra="forbid")` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]`.
- [ ] 1.2 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` in `__all__`.

## 2. Exact Integer Allocator Implementation

- [ ] 2.1 Create `src/bps_split/allocator.py` with `BPS_DENOMINATOR: Final[int] = 10_000` and the lookup mapping `TIER_BPS: Final[Mapping[FeeTier, int]]` mapping `RETAIL` (35), `PLUS` (20), `PRIME` (10), `SOVEREIGN` (3), and `INTERNAL` (0) without `if/elif` chains.
- [ ] 2.2 Implement fail-fast input validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation`, raising descriptive `ValueError` exceptions when `gross_cents < 0` (or invalid non-integer/bool), `tier` is not a valid `FeeTier` in `TIER_BPS`, `weights` is empty, or any weight `w <= 0`.
- [ ] 2.3 Implement exact integer arithmetic in `allocate_payout` without `float`: compute `fee_cents = (gross_cents * tier_bps) // 10_000`, `net_cents = gross_cents - fee_cents`, floor base shares `(net_cents * w) // total_weight`, remainder `rem = net_cents - sum(base_shares)`, add `+1` cent to indices `0 .. rem - 1`, and return `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)`.

## 3. Unit Testing & Verification

- [ ] 3.1 Create `tests/test_bps_split.py` with parametrized tests verifying exact fee deduction and net payouts across all five `FeeTier` values (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`).
- [ ] 3.2 Add unit tests in `tests/test_bps_split.py` covering standard retail remainder distribution (`10_000`, `FeeTier.RETAIL`, `(1, 1, 1)`), asymmetric weights with remainder (`1_000`, `FeeTier.INTERNAL`, `(1, 2, 4)`), exact divisible splits (`rem == 0`), zero gross payouts (`gross_cents == 0`), single-recipient splits, and small-amount edge cases (`net_cents < len(weights)`).
- [ ] 3.3 Add unit tests in `tests/test_bps_split.py` verifying strict cent conservation invariants (`len(shares_cents) == len(weights)`, `sum(shares_cents) == net_cents`, and `fee_cents + sum(shares_cents) == gross_cents`) across varied and large integer amounts.
- [ ] 3.4 Add unit tests in `tests/test_bps_split.py` verifying descriptive `ValueError` rejections for negative `gross_cents`, empty `weights`, zero or negative weights, and invalid `tier`, as well as `pydantic.ValidationError` when unexpected extra fields are supplied to `SplitAllocation`.
- [ ] 3.5 Run `pytest` on `tests/test_bps_split.py` to confirm all tests pass and verify exact compliance with `spec.md`, `design.md`, and the Project Engineering Constitution.
