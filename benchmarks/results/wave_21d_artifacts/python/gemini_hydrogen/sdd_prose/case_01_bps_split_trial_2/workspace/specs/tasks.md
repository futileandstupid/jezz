# Tasks: `bps_split` Payout Allocation Package

## Phase 1: Package Structure & Domain Contracts

- [x] 1.1 Create `src/bps_split/contracts.py` defining `FeeTier(StrEnum)` with members `RETAIL = "retail"`, `PLUS = "plus"`, `PRIME = "prime"`, `SOVEREIGN = "sovereign"`, and `INTERNAL = "internal"` (REQ-01).
- [x] 1.2 Define `SplitAllocation(BaseModel)` in `src/bps_split/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)` and fields `fee_cents: int`, `net_cents: int`, and `shares_cents: tuple[int, ...]` (REQ-02, Art. IV).
- [x] 1.3 Create `src/bps_split/__init__.py` re-exporting `FeeTier`, `SplitAllocation`, and `allocate_payout` in `__all__`.

## Phase 2: Fee Lookup & Pro-Rata Allocator

- [x] 2.1 Create `src/bps_split/allocator.py` with `BPS_DENOMINATOR: int = 10_000` and immutable `TIER_BPS: Mapping[FeeTier, int]` via `MappingProxyType` mapping all five `FeeTier` members to `35`, `20`, `10`, `3`, and `0` bps (REQ-05, Art. VI).
- [x] 2.2 Implement upfront validation in `allocate_payout(gross_cents: int, tier: FeeTier, weights: tuple[int, ...]) -> SplitAllocation` raising descriptive `ValueError` for `gross_cents < 0`, empty `weights`, any `w <= 0` in `weights`, or unsupported `tier` (REQ-03, REQ-04, Art. V).
- [x] 2.3 Implement exact integer fee deduction (`fee_cents = (gross_cents * tier_bps) // BPS_DENOMINATOR`, `net_cents = gross_cents - fee_cents`) without floating-point arithmetic (REQ-05, Art. III).
- [x] 2.4 Implement weighted pro-rata share calculation (`base_i = (net_cents * w) // total_weight`) and deterministic `+1` cent remainder distribution to indices `0 .. remainder - 1`, returning `SplitAllocation` (REQ-06, REQ-07).

## Phase 3: Unit Testing & Verification

- [x] 3.1 Create `tests/test_bps_split.py` testing `FeeTier` enum values, `TIER_BPS` mappings, `SplitAllocation` immutability, and `extra="forbid"` rejection of unexpected fields (REQ-01, REQ-02, Art. IV).
- [x] 3.2 Add acceptance tests in `tests/test_bps_split.py` covering `FeeTier.RETAIL` remainder distribution (`10_000`, `(1, 1, 1)` -> `(3322, 3322, 3321)`), `FeeTier.INTERNAL` zero-fee split (`1_000`, `(3, 7)` -> `(300, 700)`), `FeeTier.SOVEREIGN` sub-bps floor (`100`, `(1,)` -> `fee_cents=0`), and zero-gross boundary (`0`, `(2, 3)` -> `(0, 0)`) (REQ-05, REQ-06, REQ-07).
- [x] 3.3 Add error-handling tests in `tests/test_bps_split.py` verifying `ValueError` is raised for negative `gross_cents` (`-1`), empty `weights` (`()`), and non-positive weights (`(2, 0)`, `(2, -1)`) (REQ-03, REQ-04).
- [x] 3.4 Add parameterized conservation invariant tests in `tests/test_bps_split.py` across all `FeeTier` values, prime/large `gross_cents`, and varied `weights` asserting `fee_cents + sum(shares_cents) == gross_cents` and integer share types.
- [x] 3.5 Run `pytest` on `tests/test_bps_split.py` and verify all tests pass with zero failures (Art. VII).
