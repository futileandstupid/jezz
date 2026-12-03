# Design: `bps_split` Basis-Point Fee & Pro-Rata Payout Allocator

## 1. Architectural Overview

`bps_split` is a lightweight, zero-floating-point Python 3.14 library structured into two cohesive runtime modules and one `pytest` verification suite:

```text
src/
└── bps_split/
    ├── __init__.py       # Re-exports public symbols (FeeTier, SplitAllocation, allocate_payout)
    ├── contracts.py      # Strongly typed enum & Pydantic v2 data contracts
    └── allocator.py      # Basis-point lookup table, input validation, exact integer allocator
tests/
└── test_bps_split.py     # Unit tests covering all tiers, remainders, invariants, and errors
```

### Design Principles & Constitutional Alignment
- **Specification Primacy (Article I)**: Preserves exact file paths, enum/model names, field names, and function signatures defined in `spec.md`.
- **Type Safety (Article II)**: Targets Python 3.14 with explicit type annotations on all functions, constants, and Pydantic fields (`enum.StrEnum`, `pydantic.BaseModel`, `typing.Final`, `collections.abc.Mapping`).
- **Exact Integer Arithmetic (Article III)**: Performs all fee and pro-rata share calculations exclusively with Python arbitrary-precision `int` operations (`*`, `//`, `+`, `-`). No `float` values or true-division (`/`) are used anywhere.
- **Input Containment (Article IV)**: Configures `SplitAllocation` with `ConfigDict(extra="forbid", frozen=True)` so unexpected or malformed fields fail fast with `pydantic.ValidationError`.
- **Fault Handling & Bounded Execution (Article V)**: Validates all inputs up front, raises descriptive `ValueError` exceptions without swallowing errors, and executes in strictly bounded $O(n)$ linear passes over `weights`.
- **Cohesion & Clean Control Flow (Article VI)**: Separates data contracts (`contracts.py`) from allocation logic (`allocator.py`) and replaces branching tier logic with an immutable `FeeTier -> int` lookup table.

---

## 2. Module Specifications & Exact Public Definitions

### 2.1 `src/bps_split/contracts.py`

Defines the domain vocabulary and validated allocation result record.

```python
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class FeeTier(StrEnum):
    RETAIL = "retail"
    PLUS = "plus"
    PRIME = "prime"
    SOVEREIGN = "sovereign"
    INTERNAL = "internal"


class SplitAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fee_cents: int
    net_cents: int
    shares_cents: tuple[int, ...]
```

**Contract Guarantees:**
- `FeeTier` inherits from `enum.StrEnum`, allowing seamless string serialization and strict member matching.
- `SplitAllocation` uses `extra="forbid"` (REQ-003) so any undeclared key during `SplitAllocation(**data)` or `SplitAllocation.model_validate(...)` raises `pydantic.ValidationError`.
- `frozen=True` makes allocation outputs immutable value objects so callers cannot accidentally mutate settled ledger amounts.

### 2.2 `src/bps_split/allocator.py`

Owns the basis-point rate table, defensive input validation, and the exact integer allocation algorithm.

```python
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from bps_split.contracts import FeeTier, SplitAllocation

BPS_DENOMINATOR: Final[int] = 10_000

TIER_BPS: Final[Mapping[FeeTier, int]] = MappingProxyType(
    {
        FeeTier.RETAIL: 35,
        FeeTier.PLUS: 20,
        FeeTier.PRIME: 10,
        FeeTier.SOVEREIGN: 3,
        FeeTier.INTERNAL: 0,
    }
)


def allocate_payout(
    gross_cents: int,
    tier: FeeTier,
    weights: tuple[int, ...],
) -> SplitAllocation:
    ...
```

**Design Notes:**
- `TIER_BPS` is wrapped in `MappingProxyType` to prevent accidental runtime mutation while providing $O(1)$ lookup without `if/elif` chains (REQ-004, Article VI).
- Helper validation logic may be factored into private module-level functions (`_resolve_tier_bps`, `_validate_inputs`) if helpful for readability, while keeping the public surface strictly to `allocate_payout`.

### 2.3 `src/bps_split/__init__.py`

Re-exports the public symbols for package-level ergonomics while keeping `bps_split.contracts` and `bps_split.allocator` as the canonical module paths:

```python
from bps_split.allocator import allocate_payout
from bps_split.contracts import FeeTier, SplitAllocation

__all__ = ["FeeTier", "SplitAllocation", "allocate_payout"]
```

---

## 3. Allocation Algorithm & Mathematical Properties

### 3.1 Step-by-Step Procedure

Given `(gross_cents: int, tier: FeeTier, weights: tuple[int, ...])`:

1. **Validate `gross_cents`**:
   - Reject `isinstance(gross_cents, bool)` or `gross_cents < 0` with `ValueError`.
2. **Resolve `tier_bps`**:
   - Look up `tier_bps = TIER_BPS.get(tier)`.
   - If `tier_bps is None` (e.g., invalid enum/string value passed at runtime), raise `ValueError`.
3. **Validate `weights`**:
   - If `len(weights) == 0`, raise `ValueError`.
   - For each element `w` in `weights`, if `isinstance(w, bool)` or `w <= 0`, raise `ValueError`.
4. **Deduct Basis-Point Fee (Exact Floor Integer Division)**:
   ```python
   fee_cents: int = (gross_cents * tier_bps) // BPS_DENOMINATOR
   net_cents: int = gross_cents - fee_cents
   ```
5. **Compute Pro-Rata Base Shares**:
   ```python
   total_weight: int = sum(weights)
   base_shares: tuple[int, ...] = tuple(
       (net_cents * weight) // total_weight for weight in weights
   )
   ```
6. **Distribute Remainder Deterministically (`+1` cent to earliest indices)**:
   ```python
   remainder: int = net_cents - sum(base_shares)
   shares_cents: tuple[int, ...] = tuple(
       base + (1 if index < remainder else 0)
       for index, base in enumerate(base_shares)
   )
   ```
7. **Construct & Return Validated Contract**:
   ```python
   return SplitAllocation(
       fee_cents=fee_cents,
       net_cents=net_cents,
       shares_cents=shares_cents,
   )
   ```

### 3.2 Correctness & Conservation Proof

Let $G = \text{gross\_cents} \ge 0$, $b = \text{tier\_bps} \in \{0, 3, 10, 20, 35\}$, and $w_0, \dots, w_{n-1} \in \mathbb{Z}_{>0}$ with $W = \sum_{i=0}^{n-1} w_i > 0$ and $n \ge 1$.

1. **Fee Bounds**: Because $0 \le b \le 35 < 10{,}000$, we have $0 \le \text{fee\_cents} = \lfloor G \cdot b / 10{,}000 \rfloor \le G$, hence $N = \text{net\_cents} = G - \text{fee\_cents} \ge 0$.
2. **Remainder Bounds**: For each $i \in \{0, \dots, n-1\}$:
   $$\frac{N \cdot w_i}{W} - 1 < \left\lfloor \frac{N \cdot w_i}{W} \right\rfloor \le \frac{N \cdot w_i}{W}$$
   Summing over all $i = 0, \dots, n-1$ yields:
   $$N - n < \sum_{i=0}^{n-1} \text{base}_i \le N$$
   Therefore, the remainder $r = N - \sum_{i=0}^{n-1} \text{base}_i$ strictly satisfies:
   $$0 \le r < n$$
3. **Strict Conservation**: Adding $+1$ to indices $0, \dots, r-1$ is always in bounds ($r < n$) and adds exactly $r$ cents total:
   $$\sum_{i=0}^{n-1} \text{shares\_cents}[i] = \left(\sum_{i=0}^{n-1} \text{base}_i\right) + r = N$$
   $$\text{fee\_cents} + \sum_{i=0}^{n-1} \text{shares\_cents}[i] = \text{fee\_cents} + N = G$$
4. **Complexity**: Single bounded linear pass over `weights` — $O(n)$ time and $O(n)$ space, with no recursion or unbounded loops.

---

## 4. Error-Handling Specification

All validation failures raise explicit exceptions immediately; no exception is caught or suppressed.

| Condition | Module | Exception | Descriptive Message Pattern |
| --- | --- | --- | --- |
| `gross_cents < 0` or `isinstance(gross_cents, bool)` | `allocator.py` | `ValueError` | `"gross_cents must be a non-negative integer"` |
| `tier` not found in `TIER_BPS` | `allocator.py` | `ValueError` | `f"Unsupported fee tier: {tier!r}"` |
| `len(weights) == 0` | `allocator.py` | `ValueError` | `"weights must contain at least one positive integer"` |
| Any `w <= 0` or `isinstance(w, bool)` in `weights` | `allocator.py` | `ValueError` | `"All weights must be positive integers"` |
| Unexpected or malformed field on `SplitAllocation` | `contracts.py` | `pydantic.ValidationError` | Pydantic standard `extra_forbidden` / type error |

---

## 5. Verification Strategy (`tests/test_bps_split.py`)

Unit tests are organized with `pytest` to verify every requirement and acceptance scenario:

1. **Contract Tests (`contracts.py`)**:
   - Verify `FeeTier` exact member names and string values.
   - Verify `SplitAllocation` field types, valid construction, and `model_validate` rejection (`ValidationError`) on unexpected extra fields.
2. **Tier Basis-Point Tests (`allocator.py`)**:
   - Parameterized test over all five `FeeTier` values with `gross_cents = 123_456` and `weights = (2, 3, 5)` verifying exact `fee_cents` (`432, 246, 123, 37, 0`), `net_cents`, and conservation.
3. **Pro-Rata & Remainder Distribution Tests**:
   - Even split: `(100_000, FeeTier.RETAIL, (1, 1)) -> fee=350, net=99_650, shares=(49_825, 49_825)`.
   - Single-cent remainder: `(100, FeeTier.INTERNAL, (1, 1, 1)) -> shares=(34, 33, 33)`.
   - Multi-cent remainder: `(101, FeeTier.INTERNAL, (1, 1, 1)) -> shares=(34, 34, 33)`.
   - Asymmetric weights with remainder.
4. **Boundary & Precision Tests**:
   - Zero gross payout: `(0, FeeTier.RETAIL, (3, 7)) -> fee=0, net=0, shares=(0, 0)`.
   - Single recipient: `(9_999, FeeTier.PRIME, (1,))`.
   - Large arbitrary-precision integer payout (e.g., `10**18 + 7` cents) verifying exact conservation beyond IEEE-754 float64 precision (`2**53`).
   - Parameterized invariant test checking `sum(shares_cents) == net_cents`, `fee_cents + net_cents == gross_cents`, `fee_cents + sum(shares_cents) == gross_cents`, and `len(shares_cents) == len(weights)`.
5. **Validation & Error-Handling Tests**:
   - Negative `gross_cents` (`-1`, `-100`) raises `ValueError`.
   - Empty `weights` (`()`) raises `ValueError`.
   - Zero or negative weights (`(2, 0, 3)`, `(2, -1)`, `(0,)`) raise `ValueError`.
   - Unsupported `tier` value (e.g., `"gold"`) raises `ValueError`.

---

## 6. Requirements Traceability Matrix

| Requirement | Implementation Location | Verification Test Category |
| --- | --- | --- |
| REQ-001 | `src/bps_split/contracts.py` (`FeeTier`) | Contract enum membership tests |
| REQ-002 | `src/bps_split/contracts.py` (`SplitAllocation`) | Contract field & type tests |
| REQ-003 | `src/bps_split/contracts.py` (`ConfigDict(extra="forbid")`) | Unexpected field `ValidationError` test |
| REQ-004 | `src/bps_split/allocator.py` (`TIER_BPS`) | All five tier rate tests |
| REQ-005 | `src/bps_split/allocator.py` (`allocate_payout`) | Invalid tier `ValueError` test |
| REQ-006 | `src/bps_split/allocator.py` (`allocate_payout`) | Negative `gross_cents` `ValueError` test |
| REQ-007 | `src/bps_split/allocator.py` (`allocate_payout`) | Empty `weights` `ValueError` test |
| REQ-008 | `src/bps_split/allocator.py` (`allocate_payout`) | Zero/negative weight `ValueError` tests |
| REQ-009 | `src/bps_split/allocator.py` (integer-only math) | Large integer precision & conservation tests |
| REQ-010 | `src/bps_split/allocator.py` (fee & net calc) | Tier floor division tests |
| REQ-011 | `src/bps_split/allocator.py` (base shares calc) | Even & weighted split tests |
| REQ-012 | `src/bps_split/allocator.py` (remainder `+1` pass) | Single & multi-cent remainder tests |
| REQ-013 | `src/bps_split/allocator.py` (conservation invariants) | Parameterized conservation invariant tests |
| REQ-014 | All `src/bps_split/*.py` (Python 3.14 annotations) | Static typing & runtime tests |
| REQ-015 | `tests/test_bps_split.py` | Full `pytest` suite execution |
