"""Closed symbolic expression, statement, obligation, and proof schemas for SMT discharge."""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Literal, Self

import icontract
from pydantic import BaseModel, Field, StrictInt, model_validator

from jezz.codes.permits import SealDigestStr
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    FiniteFloat,
    IdentifierStr,
    LineNumber,
    NonNegativeInt,
    ShortText,
    SourceCodeText,
    jezz_callable,
)

SMT_SCHEMA_VERSION: Final[str] = "1.0"
_MAX_SPLIT_SEGMENTS: Final[int] = 4

type SymbolicIntLiteral = Annotated[StrictInt, Field(ge=-(10**18), le=10**18)]
type BoundedSolverTimeoutMs = Annotated[StrictInt, Field(ge=10, le=30_000)]

_BEHAVIOR_KIND_VALUES: Final[tuple[str, ...]] = (
    "frame",
    "elicit",
    "bind_codes",
    "inspect_code",
    "inspect_env",
    "consult",
    "curate_memory",
    "hypothesize",
    "decompose",
    "delegate",
    "reconcile",
    "checkpoint",
    "provision",
    "specify",
    "instrument",
    "synthesize",
    "refactor",
    "verify_static",
    "verify_dynamic",
    "revert",
    "certify",
)
_PROMPT_CACHE_VALUES: Final[tuple[str, ...]] = (
    "off",
    "auto",
    "prefix_only",
    "5m",
    "30m",
    "1h",
    "12h",
)


class SmtSort(StrEnum):
    """Supported quantifier-free SMT-LIB background theory sorts."""

    INT = "int"
    REAL = "real"
    BOOL = "bool"
    STRING = "string"


class SmtUnaryOp(StrEnum):
    """Unary operators lowered deterministically into Z3 terms."""

    NEG = "neg"
    NOT = "not"
    ABS = "abs"


class SmtBinaryOp(StrEnum):
    """Binary arithmetic, comparison, boolean, and string operators lowered into Z3."""

    ADD = "add"
    SUB = "sub"
    MUL = "mul"
    FLOORDIV = "floordiv"
    TRUEDIV = "truediv"
    MOD = "mod"
    EQ = "eq"
    NE = "ne"
    LT = "lt"
    LE = "le"
    GT = "gt"
    GE = "ge"
    AND = "and"
    OR = "or"
    IMPLIES = "implies"
    STR_CONCAT = "str_concat"
    STR_PREFIX = "str_prefix"
    STR_SUFFIX = "str_suffix"
    STR_CONTAINS = "str_contains"


_BOOL_RESULT_OPS: Final[frozenset[SmtBinaryOp]] = frozenset(
    {
        SmtBinaryOp.EQ,
        SmtBinaryOp.NE,
        SmtBinaryOp.LT,
        SmtBinaryOp.LE,
        SmtBinaryOp.GT,
        SmtBinaryOp.GE,
        SmtBinaryOp.AND,
        SmtBinaryOp.OR,
        SmtBinaryOp.IMPLIES,
        SmtBinaryOp.STR_PREFIX,
        SmtBinaryOp.STR_SUFFIX,
        SmtBinaryOp.STR_CONTAINS,
    }
)


class SymbolicVar(BaseModel):
    """Typed symbolic input variable bound inside a ``ContractObligation``."""

    model_config = STRICT_FROZEN_CONFIG

    name: IdentifierStr
    sort: SmtSort


class SmtConstInt(BaseModel):
    """Exact bounded integer constant term."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["const_int"] = "const_int"
    value: SymbolicIntLiteral


class SmtConstReal(BaseModel):
    """Finite rational/floating-point constant term."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["const_real"] = "const_real"
    value: FiniteFloat


class SmtConstBool(BaseModel):
    """Boolean constant term."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["const_bool"] = "const_bool"
    value: bool


class SmtConstStr(BaseModel):
    """Bounded UTF-8 string constant term."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["const_str"] = "const_str"
    value: BoundedText


class SmtVar(BaseModel):
    """Symbolic variable reference carrying its static ``SmtSort``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["var"] = "var"
    name: IdentifierStr
    sort: SmtSort


class SmtLen(BaseModel):
    """String length operator ``len(s)`` / ``s.length`` / ``s.len()`` returning ``INT``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["str_len"] = "str_len"
    operand: SmtExpr


class SmtStrSlice(BaseModel):
    """String suffix slice ``operand[start:]`` returning ``STRING``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["str_slice"] = "str_slice"
    operand: SmtExpr
    start: SmtExpr


class SmtStrStrip(BaseModel):
    """Unicode whitespace trim ``operand.strip()`` returning ``STRING``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["str_strip"] = "str_strip"
    operand: SmtExpr


class SmtRegexMatch(BaseModel):
    """Regular-expression match (``.match`` or ``.fullmatch``) returning ``BOOL``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["regex_match"] = "regex_match"
    operand: SmtExpr
    pattern: BoundedText
    fullmatch: bool = False


class SmtRound(BaseModel):
    """Decimal rounding operator ``round(operand, ndigits)`` returning ``REAL``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["round"] = "round"
    operand: SmtExpr
    ndigits: Annotated[StrictInt, Field(ge=0, le=12)] = 0


class SmtUnary(BaseModel):
    """Unary expression node over ``SmtExpr``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["unary"] = "unary"
    op: SmtUnaryOp
    operand: SmtExpr


class SmtBinary(BaseModel):
    """Binary expression node over ``SmtExpr``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["binary"] = "binary"
    op: SmtBinaryOp
    left: SmtExpr
    right: SmtExpr


class SmtIte(BaseModel):
    """Conditional ternary expression ``ite(cond, then_expr, else_expr)``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["ite"] = "ite"
    cond: SmtExpr
    then_expr: SmtExpr
    else_expr: SmtExpr


type SmtExpr = Annotated[
    SmtConstInt
    | SmtConstReal
    | SmtConstBool
    | SmtConstStr
    | SmtVar
    | SmtLen
    | SmtStrSlice
    | SmtStrStrip
    | SmtRegexMatch
    | SmtRound
    | SmtUnary
    | SmtBinary
    | SmtIte,
    Field(discriminator="kind"),
]


class SmtAssign(BaseModel):
    """Pure local symbolic variable binding ``target := value``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["assign"] = "assign"
    target: IdentifierStr
    value: SmtExpr


class SmtAssume(BaseModel):
    """Path guard narrowing normal execution to inputs satisfying ``cond``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["assume"] = "assume"
    cond: SmtExpr


class SmtAssert(BaseModel):
    """Inline Floyd-Hoare assertion requiring ``cond`` to hold on every reaching path."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["assert_hold"] = "assert_hold"
    cond: SmtExpr


class SmtReturn(BaseModel):
    """Function return binding ``result := value`` and optional ``result.<field>`` projections."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["return"] = "return"
    value: SmtExpr
    fields: Annotated[dict[IdentifierStr, SmtExpr], Field(max_length=64)] = Field(
        default_factory=dict
    )


class SmtBranch(BaseModel):
    """Structured conditional statement ``if cond { then_body } else { else_body }``."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["branch"] = "branch"
    cond: SmtExpr
    then_body: Annotated[
        tuple[SmtStmt, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    else_body: Annotated[
        tuple[SmtStmt, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()


type SmtStmt = Annotated[
    SmtAssign | SmtAssume | SmtAssert | SmtReturn | SmtBranch,
    Field(discriminator="kind"),
]


@dataclass(frozen=True)
class SplitListBinding:
    """Symbolic length and bounded-index variables representing ``s.split(sep)``."""

    len_var: str
    item_vars: tuple[str, ...]


@dataclass(frozen=True)
class TypeBoundSpec:
    """Resolved SMT sort and static value/length/enum bounds for a scalar type annotation."""

    sort: SmtSort
    gt: float | int | None = None
    ge: float | int | None = None
    lt: float | int | None = None
    le: float | int | None = None
    min_len: int | None = None
    max_len: int | None = None
    enum_values: tuple[str, ...] = ()
    has_explicit_bound: bool = False


BUILTIN_PYTHON_TYPE_SPECS: Final[Mapping[str, TypeBoundSpec]] = MappingProxyType(
    {
        "int": TypeBoundSpec(sort=SmtSort.INT),
        "StrictInt": TypeBoundSpec(sort=SmtSort.INT),
        "float": TypeBoundSpec(sort=SmtSort.REAL),
        "StrictFloat": TypeBoundSpec(sort=SmtSort.REAL),
        "FiniteFloat": TypeBoundSpec(sort=SmtSort.REAL),
        "bool": TypeBoundSpec(sort=SmtSort.BOOL),
        "StrictBool": TypeBoundSpec(sort=SmtSort.BOOL),
        "str": TypeBoundSpec(sort=SmtSort.STRING),
        "StrictStr": TypeBoundSpec(sort=SmtSort.STRING),
        "PositiveInt": TypeBoundSpec(sort=SmtSort.INT, gt=0, has_explicit_bound=True),
        "NonNegativeInt": TypeBoundSpec(sort=SmtSort.INT, ge=0, has_explicit_bound=True),
        "BoundedInt": TypeBoundSpec(
            sort=SmtSort.INT,
            ge=-1_000_000_000_000_000,
            le=1_000_000_000_000_000,
            has_explicit_bound=True,
        ),
        "LineNumber": TypeBoundSpec(sort=SmtSort.INT, ge=1, le=1_000_000, has_explicit_bound=True),
        "ColumnOffset": TypeBoundSpec(sort=SmtSort.INT, ge=0, le=100_000, has_explicit_bound=True),
        "SymbolicIntLiteral": TypeBoundSpec(
            sort=SmtSort.INT, ge=-(10**18), le=10**18, has_explicit_bound=True
        ),
        "BoundedSolverTimeoutMs": TypeBoundSpec(
            sort=SmtSort.INT, ge=10, le=30_000, has_explicit_bound=True
        ),
        "PercentageFloat": TypeBoundSpec(
            sort=SmtSort.REAL, ge=0.0, le=1.0, has_explicit_bound=True
        ),
        "GateTimeoutSec": TypeBoundSpec(
            sort=SmtSort.REAL, gt=0.0, le=600.0, has_explicit_bound=True
        ),
        "IdentifierStr": TypeBoundSpec(
            sort=SmtSort.STRING, min_len=1, max_len=256, has_explicit_bound=True
        ),
        "NonEmptyStr": TypeBoundSpec(
            sort=SmtSort.STRING, min_len=1, max_len=8192, has_explicit_bound=True
        ),
        "ShortText": TypeBoundSpec(
            sort=SmtSort.STRING, min_len=1, max_len=1024, has_explicit_bound=True
        ),
        "BoundedText": TypeBoundSpec(sort=SmtSort.STRING, min_len=0, max_len=65_536),
        "SourceCodeText": TypeBoundSpec(sort=SmtSort.STRING, min_len=0, max_len=2_000_000),
        "PermitProfile": TypeBoundSpec(
            sort=SmtSort.STRING, enum_values=("standard", "strict_internal")
        ),
        "PromptCacheMode": TypeBoundSpec(sort=SmtSort.STRING, enum_values=_PROMPT_CACHE_VALUES),
        "CoercedPromptCacheMode": TypeBoundSpec(
            sort=SmtSort.STRING, enum_values=_PROMPT_CACHE_VALUES
        ),
        "SupportedLanguage": TypeBoundSpec(
            sort=SmtSort.STRING, enum_values=("python", "typescript", "rust", "go")
        ),
        "DiffBaseMode": TypeBoundSpec(
            sort=SmtSort.STRING, enum_values=("git_ref", "staged_index", "explicit_paths")
        ),
        "CodeArticle": TypeBoundSpec(
            sort=SmtSort.STRING, enum_values=("dbc", "flt", "sec", "cog", "obs", "vrf")
        ),
        "BehaviorKind": TypeBoundSpec(sort=SmtSort.STRING, enum_values=_BEHAVIOR_KIND_VALUES),
    }
)


def _const_num(val: float | int, sort: SmtSort) -> SmtExpr:
    if sort == SmtSort.REAL or isinstance(val, float):
        return SmtConstReal(value=float(val))
    return SmtConstInt(value=int(val))


def _enum_membership_expr(target: SmtExpr, values: Sequence[str]) -> SmtExpr:
    acc: SmtExpr = SmtBinary(op=SmtBinaryOp.EQ, left=target, right=SmtConstStr(value=values[0]))
    for val in values[1:]:
        nxt = SmtBinary(op=SmtBinaryOp.EQ, left=target, right=SmtConstStr(value=val))
        acc = SmtBinary(op=SmtBinaryOp.OR, left=acc, right=nxt)
    return acc


@jezz_callable
def build_bound_exprs(var_name: IdentifierStr, spec: TypeBoundSpec) -> tuple[SmtExpr, ...]:
    """Materialize ``SmtExpr`` predicates encoding ``spec`` bounds on ``var_name``."""
    target: SmtExpr = SmtVar(name=var_name, sort=spec.sort)
    clauses: list[SmtExpr] = []
    for op, bound in (
        (SmtBinaryOp.GT, spec.gt),
        (SmtBinaryOp.GE, spec.ge),
        (SmtBinaryOp.LT, spec.lt),
        (SmtBinaryOp.LE, spec.le),
    ):
        if bound is not None:
            clauses.append(SmtBinary(op=op, left=target, right=_const_num(bound, spec.sort)))
    if spec.min_len is not None:
        clauses.append(
            SmtBinary(
                op=SmtBinaryOp.GE,
                left=SmtLen(operand=target),
                right=SmtConstInt(value=spec.min_len),
            )
        )
    if spec.max_len is not None:
        clauses.append(
            SmtBinary(
                op=SmtBinaryOp.LE,
                left=SmtLen(operand=target),
                right=SmtConstInt(value=spec.max_len),
            )
        )
    if spec.enum_values:
        clauses.append(_enum_membership_expr(target, spec.enum_values))
    return tuple(clauses)


def _infer_binary_sort(expr: SmtBinary, max_depth: int) -> SmtSort:
    if expr.op in _BOOL_RESULT_OPS:
        return SmtSort.BOOL
    if expr.op == SmtBinaryOp.TRUEDIV:
        return SmtSort.REAL
    if expr.op == SmtBinaryOp.STR_CONCAT:
        return SmtSort.STRING
    ls = infer_smt_expr_sort(expr.left, max_depth=max_depth - 1)
    rs = infer_smt_expr_sort(expr.right, max_depth=max_depth - 1)
    return SmtSort.REAL if SmtSort.REAL in {ls, rs} else SmtSort.INT


@jezz_callable
def infer_smt_expr_sort(
    expr: SmtExpr,
    *,
    max_depth: Annotated[StrictInt, Field(ge=0, le=64)] = 32,
) -> SmtSort:
    """Infer the static ``SmtSort`` produced by ``expr``."""
    if max_depth <= 0 or isinstance(expr, SmtConstInt | SmtLen):
        return SmtSort.INT
    if isinstance(expr, SmtConstBool | SmtRegexMatch) or (
        isinstance(expr, SmtUnary) and expr.op == SmtUnaryOp.NOT
    ):
        return SmtSort.BOOL
    if isinstance(expr, SmtConstReal | SmtRound):
        return SmtSort.REAL
    if isinstance(expr, SmtConstStr | SmtStrSlice | SmtStrStrip):
        return SmtSort.STRING
    if isinstance(expr, SmtVar):
        return expr.sort
    if isinstance(expr, SmtUnary):
        return infer_smt_expr_sort(expr.operand, max_depth=max_depth - 1)
    if isinstance(expr, SmtBinary):
        return _infer_binary_sort(expr, max_depth - 1)
    ts = infer_smt_expr_sort(expr.then_expr, max_depth=max_depth - 1)
    es = infer_smt_expr_sort(expr.else_expr, max_depth=max_depth - 1)
    return SmtSort.REAL if SmtSort.REAL in {ts, es} else ts


@jezz_callable
def to_bool_smt_expr(expr: SmtExpr, expr_sort: SmtSort) -> SmtExpr:
    """Coerce Python truthiness of ``expr`` (``BOOL``, ``STRING``, ``INT``) to ``BOOL``."""
    if expr_sort == SmtSort.STRING:
        return SmtBinary(op=SmtBinaryOp.NE, left=expr, right=SmtConstStr(value=""))
    if expr_sort == SmtSort.INT:
        return SmtBinary(op=SmtBinaryOp.NE, left=expr, right=SmtConstInt(value=0))
    return expr


def _concat_smt_strings(parts: Sequence[SmtExpr]) -> SmtExpr:
    acc = parts[0]
    for nxt in parts[1:]:
        acc = SmtBinary(op=SmtBinaryOp.STR_CONCAT, left=acc, right=nxt)
    return acc


@jezz_callable
def build_char_split_stmts(
    src_expr: SmtExpr,
    sep_char: Annotated[str, Field(min_length=1, max_length=1)],
    step_id: Annotated[StrictInt, Field(ge=0, le=10_000)],
) -> tuple[SplitListBinding, tuple[SymbolicVar, ...], tuple[SmtStmt, ...]]:
    """Build exact free-monoid partition axioms for ``segments = src_expr.split(sep_char)``."""
    len_name, rest_name = f"__splen_{step_id}", f"__sprest_{step_id}"
    seg_names = tuple(f"__spseg_{step_id}_{i}" for i in range(_MAX_SPLIT_SEGMENTS))
    sym_vars = [
        SymbolicVar(name=len_name, sort=SmtSort.INT),
        *(SymbolicVar(name=nm, sort=SmtSort.STRING) for nm in (*seg_names, rest_name)),
    ]
    len_var = SmtVar(name=len_name, sort=SmtSort.INT)
    sep_lit = SmtConstStr(value=sep_char)
    seg_vars = tuple(SmtVar(name=nm, sort=SmtSort.STRING) for nm in seg_names)
    stmts: list[SmtStmt] = [
        SmtAssume(cond=SmtBinary(op=SmtBinaryOp.GE, left=len_var, right=SmtConstInt(value=1))),
        *(
            SmtAssume(
                cond=SmtUnary(
                    op=SmtUnaryOp.NOT,
                    operand=SmtBinary(op=SmtBinaryOp.STR_CONTAINS, left=sv, right=sep_lit),
                )
            )
            for sv in seg_vars
        ),
    ]
    for count in range(1, _MAX_SPLIT_SEGMENTS + 1):
        pieces: list[SmtExpr] = [seg_vars[0]]
        for idx in range(1, count):
            pieces.extend((sep_lit, seg_vars[idx]))
        cond = SmtBinary(op=SmtBinaryOp.EQ, left=len_var, right=SmtConstInt(value=count))
        eq_s = SmtBinary(op=SmtBinaryOp.EQ, left=src_expr, right=_concat_smt_strings(pieces))
        stmts.append(SmtAssume(cond=SmtBinary(op=SmtBinaryOp.IMPLIES, left=cond, right=eq_s)))
    ov_pieces: list[SmtExpr] = [seg_vars[0]]
    for idx in range(1, _MAX_SPLIT_SEGMENTS):
        ov_pieces.extend((sep_lit, seg_vars[idx]))
    ov_pieces.extend((sep_lit, SmtVar(name=rest_name, sort=SmtSort.STRING)))
    ge_cond = SmtBinary(
        op=SmtBinaryOp.GE, left=len_var, right=SmtConstInt(value=_MAX_SPLIT_SEGMENTS + 1)
    )
    ge_eq = SmtBinary(op=SmtBinaryOp.EQ, left=src_expr, right=_concat_smt_strings(ov_pieces))
    stmts.append(SmtAssume(cond=SmtBinary(op=SmtBinaryOp.IMPLIES, left=ge_cond, right=ge_eq)))
    return SplitListBinding(len_var=len_name, item_vars=seg_names), tuple(sym_vars), tuple(stmts)


@jezz_callable
def build_maxsplit1_stmts(
    src_expr: SmtExpr,
    sep_str: Annotated[str, Field(min_length=1, max_length=64)],
    lhs_a: IdentifierStr,
    lhs_b: IdentifierStr,
    step_id: Annotated[StrictInt, Field(ge=0, le=10_000)],
) -> tuple[tuple[SymbolicVar, ...], tuple[SmtStmt, ...]]:
    """Build exact ``a, b = src_expr.split(sep_str, maxsplit=1)`` decomposition statements."""
    v0_name, v1_name = f"__sppair0_{step_id}", f"__sppair1_{step_id}"
    v0, v1 = SmtVar(name=v0_name, sort=SmtSort.STRING), SmtVar(name=v1_name, sort=SmtSort.STRING)
    sep_lit = SmtConstStr(value=sep_str)
    joined = _concat_smt_strings((v0, sep_lit, v1))
    probe = (
        v0
        if len(sep_str) == 1
        else SmtBinary(op=SmtBinaryOp.STR_CONCAT, left=v0, right=SmtConstStr(value=sep_str[:-1]))
    )
    first_occ = SmtUnary(
        op=SmtUnaryOp.NOT,
        operand=SmtBinary(op=SmtBinaryOp.STR_CONTAINS, left=probe, right=sep_lit),
    )
    sym_vars = (
        SymbolicVar(name=v0_name, sort=SmtSort.STRING),
        SymbolicVar(name=v1_name, sort=SmtSort.STRING),
    )
    assigns: tuple[SmtStmt, ...] = (
        SmtAssert(cond=SmtBinary(op=SmtBinaryOp.STR_CONTAINS, left=src_expr, right=sep_lit)),
        SmtAssume(cond=SmtBinary(op=SmtBinaryOp.EQ, left=src_expr, right=joined)),
        SmtAssume(cond=first_occ),
        SmtAssign(target=lhs_a, value=v0),
        SmtAssign(target=lhs_b, value=v1),
    )
    return sym_vars, assigns


def _rebuild_unary_smt(
    expr: SmtLen | SmtStrStrip | SmtRegexMatch | SmtRound | SmtUnary, sub: SmtExpr | None
) -> SmtExpr | None:
    if sub is None:
        return None
    if isinstance(expr, SmtLen):
        return SmtLen(operand=sub)
    if isinstance(expr, SmtStrStrip):
        return SmtStrStrip(operand=sub)
    if isinstance(expr, SmtRegexMatch):
        return SmtRegexMatch(operand=sub, pattern=expr.pattern, fullmatch=expr.fullmatch)
    if isinstance(expr, SmtRound):
        return SmtRound(operand=sub, ndigits=expr.ndigits)
    return SmtUnary(op=expr.op, operand=sub)


def _rebuild_str_slice_smt(sub_op: SmtExpr | None, sub_start: SmtExpr | None) -> SmtExpr | None:
    return (
        SmtStrSlice(operand=sub_op, start=sub_start)
        if (sub_op is not None and sub_start is not None)
        else None
    )


def _rebuild_binary_smt(
    op: SmtBinaryOp, lhs: SmtExpr | None, rhs: SmtExpr | None
) -> SmtExpr | None:
    return SmtBinary(op=op, left=lhs, right=rhs) if (lhs is not None and rhs is not None) else None


def _rebuild_ite_smt(
    cond: SmtExpr | None, then_e: SmtExpr | None, else_e: SmtExpr | None
) -> SmtExpr | None:
    return (
        SmtIte(cond=cond, then_expr=then_e, else_expr=else_e)
        if (cond is not None and then_e is not None and else_e is not None)
        else None
    )


@jezz_callable
def subst_smt_vars(
    expr: SmtExpr,
    bindings: Annotated[Mapping[IdentifierStr, SmtExpr], Field(max_length=256)],
    *,
    remaining_depth: Annotated[StrictInt, Field(ge=0, le=96)] = 32,
) -> SmtExpr | None:
    """Substitute ``bindings`` into ``expr`` within ``remaining_depth`` steps."""
    if remaining_depth <= 0:
        return None
    if isinstance(expr, SmtConstInt | SmtConstReal | SmtConstBool | SmtConstStr):
        return expr
    if isinstance(expr, SmtVar):
        return bindings.get(expr.name, expr)
    if isinstance(expr, SmtLen | SmtStrStrip | SmtRegexMatch | SmtRound | SmtUnary):
        sub = subst_smt_vars(expr.operand, bindings, remaining_depth=remaining_depth - 1)
        return _rebuild_unary_smt(expr, sub)
    if isinstance(expr, SmtStrSlice):
        op_sub = subst_smt_vars(expr.operand, bindings, remaining_depth=remaining_depth - 1)
        st_sub = subst_smt_vars(expr.start, bindings, remaining_depth=remaining_depth - 1)
        return _rebuild_str_slice_smt(op_sub, st_sub)
    if isinstance(expr, SmtBinary):
        lhs = subst_smt_vars(expr.left, bindings, remaining_depth=remaining_depth - 1)
        rhs = subst_smt_vars(expr.right, bindings, remaining_depth=remaining_depth - 1)
        return _rebuild_binary_smt(expr.op, lhs, rhs)
    c = subst_smt_vars(expr.cond, bindings, remaining_depth=remaining_depth - 1)
    t = subst_smt_vars(expr.then_expr, bindings, remaining_depth=remaining_depth - 1)
    e = subst_smt_vars(expr.else_expr, bindings, remaining_depth=remaining_depth - 1)
    return _rebuild_ite_smt(c, t, e)


def _fold_branch_clause(
    branch: SmtBranch,
    rest: Sequence[SmtStmt],
    env: Mapping[str, SmtExpr],
    *,
    remaining_depth: int,
) -> SmtExpr | None:
    cond_e = subst_smt_vars(branch.cond, env)
    then_e = _fold_total_stmts(branch.then_body, env, remaining_depth=remaining_depth - 1)
    if branch.else_body and not rest:
        else_e = _fold_total_stmts(branch.else_body, env, remaining_depth=remaining_depth - 1)
        return _rebuild_ite_smt(cond_e, then_e, else_e)
    if not branch.else_body and rest:
        else_e = _fold_total_stmts(rest, env, remaining_depth=remaining_depth - 1)
        return _rebuild_ite_smt(cond_e, then_e, else_e)
    return None


def _fold_total_stmts(
    stmts: Sequence[SmtStmt],
    env: Mapping[str, SmtExpr],
    *,
    remaining_depth: int,
) -> SmtExpr | None:
    if remaining_depth <= 0 or not stmts:
        return None
    head, rest = stmts[0], stmts[1:]
    if isinstance(head, SmtReturn):
        return None if head.fields else subst_smt_vars(head.value, env)
    if isinstance(head, SmtAssign):
        sub = subst_smt_vars(head.value, env)
        if sub is None:
            return None
        return _fold_total_stmts(
            rest, {**env, head.target: sub}, remaining_depth=remaining_depth - 1
        )
    if isinstance(head, SmtBranch):
        return _fold_branch_clause(head, rest, env, remaining_depth=remaining_depth - 1)
    return None


@jezz_callable
def fold_straight_line_stmts(
    stmts: Annotated[Sequence[SmtStmt], Field(max_length=256)],
) -> SmtExpr | None:
    """Fold total pure ``(SmtAssign | guard SmtBranch)*, SmtReturn`` bodies into one ``SmtExpr``."""
    return _fold_total_stmts(stmts, {}, remaining_depth=32)


def _step_guarded_helper_stmt(st: SmtStmt, env: dict[str, SmtExpr], guards: list[SmtExpr]) -> bool:
    if isinstance(st, SmtAssign):
        sub = subst_smt_vars(st.value, env)
        if sub is not None:
            env[st.target] = sub
        return sub is not None
    if isinstance(st, SmtAssume):
        g_sub = subst_smt_vars(st.cond, env)
        if g_sub is not None:
            guards.append(g_sub)
        return g_sub is not None
    return False


def _conjoin_smt_guards(guards: Sequence[SmtExpr]) -> SmtExpr:
    if not guards:
        return SmtConstBool(value=True)
    acc = guards[0]
    for nxt in guards[1:]:
        acc = SmtBinary(op=SmtBinaryOp.AND, left=acc, right=nxt)
    return acc


@jezz_callable
def fold_guarded_helper_stmts(
    stmts: Annotated[Sequence[SmtStmt], Field(max_length=256)],
) -> tuple[SmtExpr, SmtExpr] | None:
    """Fold ``(SmtAssign | SmtAssume)*, SmtReturn`` bodies into ``(guard_expr, value_expr)``."""
    if not stmts or not isinstance(stmts[-1], SmtReturn) or stmts[-1].fields:
        return None
    env: dict[str, SmtExpr] = {}
    guards: list[SmtExpr] = []
    for st in stmts[:-1]:
        if not _step_guarded_helper_stmt(st, env, guards):
            return None
    ret_sub = subst_smt_vars(stmts[-1].value, env)
    return (_conjoin_smt_guards(guards), ret_sub) if ret_sub is not None else None


class ContractObligation(BaseModel):
    """Single polyglot schema or callable verification condition lowered from AST/CST."""

    model_config = STRICT_FROZEN_CONFIG

    obligation_id: IdentifierStr
    file_path: IdentifierStr
    line: LineNumber = 1
    language: SupportedLanguage
    symbol: IdentifierStr
    is_schema_obligation: bool = False
    variables: Annotated[
        tuple[SymbolicVar, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    preconditions: Annotated[
        tuple[SmtExpr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    postconditions: Annotated[
        tuple[SmtExpr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    assertion_count: NonNegativeInt = 0
    body_stmts: (
        Annotated[
            tuple[SmtStmt, ...],
            WIRE_TUPLE_VALIDATOR,
            Field(max_length=256),
        ]
        | None
    ) = None
    has_opaque_postcondition: bool = False
    opaque_reason: BoundedText = ""


class ContractProofStatus(StrEnum):
    """Sound 5-state verdict produced by Z3 contract consistency and WP verification."""

    PROVED_DEDUCTIVE = "proved_deductive"
    SCHEMA_NON_VACUOUS = "schema_non_vacuous"
    UNPROVED_OPAQUE = "unproved_opaque"
    COUNTEREXAMPLE_FOUND = "counterexample_found"
    VACUOUS_CONTRACT = "vacuous_contract"


class ObligationProofResult(BaseModel):
    """Z3 verification outcome and optional concrete counterexample for one obligation."""

    model_config = STRICT_FROZEN_CONFIG

    obligation_id: IdentifierStr
    file_path: IdentifierStr
    line: LineNumber = 1
    language: SupportedLanguage
    symbol: IdentifierStr
    status: ContractProofStatus
    precondition_count: NonNegativeInt = 0
    postcondition_count: NonNegativeInt = 0
    counterexample: Annotated[dict[IdentifierStr, BoundedText], Field(max_length=64)] = Field(
        default_factory=dict
    )
    solver_duration_ms: Annotated[FiniteFloat, Field(ge=0.0, le=60_000.0)] = 0.0
    detail: ShortText


@icontract.ensure(lambda result: result.startswith("sha256:") and len(result) == 71)
@jezz_callable
def compute_smt_proof_digest(
    results: Annotated[Sequence[ObligationProofResult], Field(max_length=50_000)],
) -> SealDigestStr:
    """Compute canonical SHA-256 commitment over sorted ``(obligation_id, status)`` pairs."""
    ordered = sorted(results, key=lambda item: item.obligation_id)
    payload = "\x00".join(f"{item.obligation_id}:{item.status.value}" for item in ordered)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SmtProofReport(BaseModel):
    """Whole-workspace or scoped polyglot Z3 contract verification ledger."""

    model_config = STRICT_FROZEN_CONFIG

    schema_version: IdentifierStr = SMT_SCHEMA_VERSION
    total_obligations: NonNegativeInt
    proved_deductive_count: NonNegativeInt
    schema_non_vacuous_count: NonNegativeInt = 0
    unproved_opaque_count: NonNegativeInt = 0
    vacuous_count: NonNegativeInt
    counterexample_count: NonNegativeInt
    has_failures: bool
    proof_digest: SealDigestStr
    results: Annotated[
        tuple[ObligationProofResult, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=50_000),
    ] = ()

    @model_validator(mode="after")
    def _validate_counts_and_digest(self) -> Self:
        expected_total = (
            self.proved_deductive_count
            + self.schema_non_vacuous_count
            + self.unproved_opaque_count
            + self.vacuous_count
            + self.counterexample_count
        )
        if self.total_obligations != len(self.results) or self.total_obligations != expected_total:
            msg = "SmtProofReport summary counts do not match results tuple cardinality."
            raise ValueError(msg)
        expected_fail = (self.vacuous_count + self.counterexample_count) > 0
        if self.has_failures != expected_fail:
            msg = "SmtProofReport.has_failures contradicts vacuous/counterexample counts."
            raise ValueError(msg)
        if self.proof_digest != compute_smt_proof_digest(self.results):
            msg = "SmtProofReport.proof_digest mismatches canonical SHA-256 obligation digest."
            raise ValueError(msg)
        return self

    @property
    def all_callables_proved_deductively(self) -> bool:
        """Return True iff >= 1 callable proved deductively, 0 failures, and 0 opaque callables."""
        return (
            not self.has_failures
            and self.unproved_opaque_count == 0
            and self.proved_deductive_count >= 1
        )

    @jezz_callable
    def to_markdown(self) -> SourceCodeText:
        """Render a structured Markdown summary of polyglot SMT contract obligations."""
        if self.has_failures:
            verdict = "FAILED"
        elif self.all_callables_proved_deductively:
            verdict = "VERIFIED_DEDUCTIVE"
        else:
            verdict = "NON_VACUOUS_PARTIAL"
        lines = [
            f"# Polyglot SMT Contract Proof Report (`{verdict}`)",
            f"- **Total Obligations:** `{self.total_obligations}`",
            f"- **Proved Deductive (`UNSAT`):** `{self.proved_deductive_count}`",
            f"- **Schema Domains Non-Vacuous (`SAT`):** `{self.schema_non_vacuous_count}`",
            (
                f"- **Unproved Opaque Callables (`SAT` contract, body unproved):** "
                f"`{self.unproved_opaque_count}`"
            ),
            f"- **Vacuous Contracts (`UNSAT(P)` / `UNSAT(P ∧ Q)`):** `{self.vacuous_count}`",
            f"- **Counterexamples Found (`SAT` witness):** `{self.counterexample_count}`",
            f"- **Proof Digest:** `{self.proof_digest}`",
        ]
        if self.results:
            lines.extend(
                [
                    "",
                    "## Obligation Ledger",
                    "| Symbol | Language | Status | Pre / Post | Detail |",
                    "| :--- | :---: | :---: | :---: | :--- |",
                ]
            )
            for item in self.results[:300]:
                witness = f" Counterexample: `{item.counterexample}`" if item.counterexample else ""
                lines.append(
                    f"| `{item.symbol}` (`{item.file_path}:{item.line}`) | `{item.language}` | "
                    f"**`{item.status.upper()}`** | {item.precondition_count}/"
                    f"{item.postcondition_count} | {item.detail}{witness} |"
                )
        return "\n".join(lines)


@dataclass(frozen=True)
class PureHelperSpec:
    """Inlinable pure or raise-guarded helper signature and folded body expression."""

    params: tuple[str, ...]
    defaults: Mapping[str, SmtExpr]
    body_expr: SmtExpr
    guard_expr: SmtExpr = field(default_factory=lambda: SmtConstBool(value=True))
    is_total: bool = True


@jezz_callable
def build_pure_helper_spec(
    params: Annotated[Sequence[IdentifierStr], Field(max_length=128)],
    defaults: Annotated[Mapping[IdentifierStr, SmtExpr], Field(max_length=128)],
    body_stmts: Annotated[Sequence[SmtStmt], Field(max_length=4_096)],
) -> PureHelperSpec | None:
    """Fold ``body_stmts`` into a ``PureHelperSpec`` when straight-line or raise-guarded."""
    folded = fold_straight_line_stmts(body_stmts)
    if folded is not None:
        return PureHelperSpec(params=tuple(params), defaults=defaults, body_expr=folded)
    guarded = fold_guarded_helper_stmts(body_stmts)
    if guarded is None:
        return None
    return PureHelperSpec(
        params=tuple(params),
        defaults=defaults,
        body_expr=guarded[1],
        guard_expr=guarded[0],
        is_total=False,
    )


SmtLen.model_rebuild()
SmtStrSlice.model_rebuild()
SmtStrStrip.model_rebuild()
SmtRegexMatch.model_rebuild()
SmtRound.model_rebuild()
SmtUnary.model_rebuild()
SmtBinary.model_rebuild()
SmtIte.model_rebuild()
SmtAssign.model_rebuild()
SmtAssume.model_rebuild()
SmtAssert.model_rebuild()
SmtReturn.model_rebuild()
SmtBranch.model_rebuild()
ContractObligation.model_rebuild()
