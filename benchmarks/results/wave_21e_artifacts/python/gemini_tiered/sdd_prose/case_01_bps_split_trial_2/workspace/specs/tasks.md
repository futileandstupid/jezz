# Tasks: `bps_split` Payout Fee & Pro-Rata Allocation

## 1. Domain Contracts (`src/bps_split/contracts.py`)

- [x] 1.1 Create `src/bps_split/contracts.py` and define `FeeTier(StrEnum)` with exact members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (REQ-1.1).
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and typed fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-2.1, REQ-2.2).

## 2. Fee Lookup & Payout Allocation Engine (`src/bps_split/allocator.py`)

- [x] 2.1 Create `src/bps_split/allocator.py` defining `BPS_DENOMINATOR: Final[int] = 10_000` and the `TIER_BPS: dict[FeeTier, int]` lookup table mapping `RETAIL: 35`, `PLUS: 20`, `PRIME: 10`, `SOVEREIGN: 3`, and `INTERNAL: 0` without `if/elif` chains (REQ-1.2).
- [x] 2.2 Implement `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` fail-fast validation raising descriptive `ValueError` for negative or boolean `gross_cents`, non-`FeeTier` or unsupported `tier`, empty `weights`, and non-positive or boolean elements in `weights` (REQ-3.1, REQ-3.2, REQ-3.3, REQ-3.4).
- [x] 2.3 Implement exact integer fee and net calculation in `allocate_payout` (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`) using strictly integer arithmetic with no `float` (REQ-4.1, REQ-4.2).
- [x] 2.4 Implement exact integer pro-rata split (`total_weight = sum(weights)`, floored `base_shares`, `rem = net_cents - sum(base_shares)`) and deterministic `+1` cent distribution to indices `0 .. rem - 1`, returning `SplitAllocation(fee_cents=fee_cents, net_cents=net_cents, shares_cents=shares_cents)` (REQ-5.1, REQ-5.2, REQ-5.3).

## 3. Package Public API (`src/bps_split/__init__.py`)

- [x] 3.1 Create `src/bps_split/__init__.py` exporting `FeeTier`, `SplitAllocation`, `TIER_BPS`, and `allocate_payout` via `__all__`.

## 4. Unit Tests & Verification (`tests/test_bps_split.py`)

- [x] 4.1 Create `tests/test_bps_split.py` with parameterized `pytest` tests verifying all five `FeeTier` basis-point rates (`RETAIL`, `PLUS`, `PRIME`, `SOVEREIGN`, `INTERNAL`) against `gross_cents = 100_000` and `weights = (1,)` (REQ-1.1, REQ-1.2, REQ-6.1).
- [x] 4.2 Add unit tests verifying deterministic remainder distribution for equal weights (`10_000`, `FeeTier.RETAIL`, `(1, 1, 1)` -> `fee_cents=35`, `net_cents=9_965`, `shares_cents=(3_322, 3_322, 3_321)`) and asymmetric weights (`100`, `FeeTier.INTERNAL`, `(1, 2, 4)` -> `fee_cents=0`, `net_cents=100`, `shares_cents=(15, 28, 57)`) (REQ-5.1, REQ-5.2, REQ-6.1).
- [x] 4.3 Add unit tests for boundary and scale cases: zero `gross_cents`, sub-threshold small `gross_cents` yielding zero fee (`250`, `FeeTier.RETAIL`, `(1, 1)`), single recipient, large arbitrary-precision amounts (`10**18 + 7`), and parameterized conservation invariant assertions (`fee_cents + sum(shares_cents) == gross_cents`, `sum(shares_cents) == net_cents`, `len(shares_cents) == len(weights)`) (REQ-5.3, REQ-6.1).
- [x] 4.4 Add unit tests asserting `ValueError` for negative or boolean `gross_cents`, empty `weights`, zero/negative/boolean weight entries, and invalid/unsupported `tier`, plus `pydantic.ValidationError` for unexpected extra fields (e.g., `currency="USD"`) and immutability on `SplitAllocation` (REQ-2.2, REQ-3.1, REQ-3.2, REQ-3.3, REQ-3.4, REQ-6.1).
- [x] 4.5 Run `pytest` on `tests/test_bps_split.py`, verify all tests pass, and mark every checklist item in `tasks.md` complete (`- [x]`).
