# Implementation Tasks: Multi-Currency FX Cross-Rate Settlement Engine (`src/fx_settle/engine.py`)

## Phase 1: Package Scaffolding, Constants, Enums & Data Models

- [x] 1.1 Create `src/fx_settle/engine.py` with module constants (`RATE_SCALE = 1_000_000`, `BPS_DENOMINATOR = 10_000`, `DEFAULT_MAX_HOPS = 4`) and `StrEnum` definitions (`LiquidityRole`, `RoundingMode`).
- [x] 1.2 Implement `_validate_currency_code(value: str) -> str` enforcing strict 3-letter uppercase ASCII currency codes and raising descriptive `ValueError` on invalid inputs.
- [x] 1.3 Implement immutable `pydantic.BaseModel` classes (`FxQuote`, `RebateSchedule`, `SettlementRequest`, `SettlementResult`) with `ConfigDict(extra="forbid", frozen=True)` and all field/cross-field validators covering `REQ-001` through `REQ-004`.

## Phase 2: Exact Integer Rounding & Fee/Rebate Dispatch

- [x] 2.1 Implement pure-integer rounding helpers (`_round_half_even`, `_round_half_up`, `_round_floor`, `_round_ceiling`) using exact `divmod` arithmetic with zero `float` operations (`REQ-006`, `REQ-009` through `REQ-012`).
- [x] 2.2 Implement the `_ROUNDING_STRATEGIES` lookup table and public `round_integer_ratio(numerator: int, denominator: int, mode: RoundingMode = RoundingMode.HALF_EVEN) -> int` validating `denominator > 0` and rejecting unsupported modes with `ValueError` (`REQ-007`, `REQ-008`).
- [x] 2.3 Implement `_calculate_maker_rebate`, `_calculate_taker_fee`, and the `_ROLE_FEE_CALCULATORS` dispatch table keyed by `LiquidityRole` (`REQ-023`, `REQ-024`, `REQ-025`).

## Phase 3: Quote Freshness, Graph Construction & Bounded Cross-Rate Engine

- [x] 3.1 Implement internal frozen slotted dataclasses (`_DirectedEdge`, `_ResolvedPath`), quote freshness predicate `_is_quote_fresh` (`quoted_at_ms <= settlement_timestamp_ms < expires_at_ms`), and deterministic freshest-edge comparator `_is_fresher_edge` (`REQ-013` through `REQ-015`, `REQ-019`).
- [x] 3.2 Implement directed adjacency graph construction expanding quotes into forward and inverse rational edges, deduplicating parallel directed edges by freshness tie-breaking (`quoted_at_ms`, `expires_at_ms`, lexicographical `quote_id`), and sorting outgoing neighbors lexicographically (`REQ-018`, `REQ-019`, `REQ-020`).
- [x] 3.3 Implement `FxSettlementEngine.__init__` (storing immutable quote tuple, default `RebateSchedule`, validating `max_hops >= 1`) and bounded BFS cross-rate path resolution with visited-node cycle protection, `max_hops` pruning, and per-hop `math.gcd` rational reduction (`REQ-005`, `REQ-018`, `REQ-020`).
- [x] 3.4 Implement `FxSettlementEngine.settle` with same-currency identity fast path, single final rounding for `gross_target_amount_minor` and `effective_rate_scaled`, role-based rebate/fee calculation conserving minor units, and secondary diagnostic BFS distinguishing stale/expired/not-yet-effective quotes from unreachable currency pairs (`REQ-016`, `REQ-017`, `REQ-021` through `REQ-025`).
- [x] 3.5 Create `src/fx_settle/__init__.py` re-exporting all public constants, enums, models, `round_integer_ratio`, and `FxSettlementEngine`.

## Phase 4: Unit Testing & Verification

- [x] 4.1 Create `tests/test_engine.py` with tests validating `extra="forbid"`, model immutability, invalid currency codes, identical base/quote pairs, non-positive rates/amounts, invalid quote validity windows, negative settlement timestamps, out-of-range basis points, `max_hops < 1`, and `denominator <= 0` (`REQ-001` through `REQ-005`, `REQ-008`).
- [x] 4.2 Add unit tests for `round_integer_ratio` covering `HALF_EVEN`, `HALF_UP`, `FLOOR`, and `CEILING` across positive, negative, zero, exact-halfway tie (`5/2`, `7/2`, `-5/2`, `-7/2`), and non-tie ratios (`REQ-006`, `REQ-007`, `REQ-009` through `REQ-012`).
- [x] 4.3 Add unit tests for direct settlement, inverse quote derivation without floating-point drift, 2-hop and 3-hop synthetic cross-rates verifying single final rounding without intermediate drift, and deterministic lexicographical route tie-breaking (`REQ-018`, `REQ-020`, `REQ-021`, `REQ-022`).
- [x] 4.4 Add unit tests for quote freshness and expiration boundaries (`ts == quoted_at_ms`, `ts == expires_at_ms`, `ts > expires_at_ms`, `ts < quoted_at_ms`), bypassing stale direct quotes via fresh cross-rate bridges, freshest-quote deduplication tie-breaking, and diagnostic `ValueError` messages (`REQ-013` through `REQ-016`, `REQ-019`).
- [x] 4.5 Add unit tests for maker rebates, taker fees, zero-bps default schedules, rounding-mode sensitivity on fees/rebates, same-currency identity settlement, and the exact conservation invariant `net_target_amount_minor == gross_target_amount_minor + fee_or_rebate_minor` (`REQ-017`, `REQ-023` through `REQ-025`).
- [x] 4.6 Add unit tests for cyclic quote graphs (`A -> B -> C -> A`, `C -> D`) verifying cycle protection and `max_hops` enforcement (`max_hops=2` raises `ValueError`, `max_hops=3` succeeds), and run `pytest` to verify all unit tests pass.
