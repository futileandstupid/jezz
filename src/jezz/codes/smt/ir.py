"""Closed symbolic expression, statement, obligation, and proof schemas for SMT discharge."""

import ast
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final, Literal

from pydantic import BaseModel, Field, StrictInt

import jezz.guards as _g
from jezz.behaviors.taxonomy import BehaviorKind
from jezz.codes.ast_utils import CommentToken
from jezz.codes.complexity import PermitProfile
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.codes.taxonomy import CodeArticle

SMT_SCHEMA_VERSION: Final[str] = "1.0"
type SymbolicIntLiteral = Annotated[StrictInt, Field(ge=-(10**18), le=10**18)]
type BoundedSolverTimeoutMs = Annotated[StrictInt, Field(ge=10, le=30_000)]


def _ast_strenum_pairs(rel_from_pkg: str, cls_name: str) -> tuple[tuple[str, str], ...]:
    cp = _g.ContainedPath.from_parts(Path(__file__).resolve().parents[2], rel_from_pkg)
    tree = ast.parse(_g.read_bounded_text(cp), filename=rel_from_pkg)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            return tuple(
                (t.id, st.value.value)
                for st in node.body
                if isinstance(st, ast.Assign)
                and len(st.targets) == 1
                and isinstance(t := st.targets[0], ast.Name)
                and isinstance(st.value, ast.Constant)
                and isinstance(st.value.value, str)
            )
    return ()


_PROMPT_CACHE_PAIRS = _ast_strenum_pairs("agents/caching.py", "PromptCacheMode")
_DIFF_BASE_PAIRS = _ast_strenum_pairs("codes/ratchet.py", "DiffBaseMode")
BUILTIN_ENUM_MEMBER_VALUES: Final[Mapping[str, str]] = MappingProxyType(
    {
        **{f"PromptCacheMode.{k}": v for k, v in _PROMPT_CACHE_PAIRS},
        **{f"DiffBaseMode.{k}": v for k, v in _DIFF_BASE_PAIRS},
        **{
            f"{cls.__name__}.{m.name}": m.value
            for cls in (PermitProfile, SupportedLanguage, CodeArticle, BehaviorKind)
            for m in cls
        },
    }
)
_DIRECTIVE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:#|//+|/\*+|\*+)\s*@(requires|ensures)(?::\s*|\s+)(.+?)(?:\*/)?$"
)
_RS_WRAP_RE: Final[re.Pattern[str]] = re.compile(
    r"^Result<\s*([^,>]+)\s*,.*>$|^Option<\s*(.+)\s*>$"
)
_GO_TUPLE_RET_RE: Final[re.Pattern[str]] = re.compile(
    r"^\(\s*(?:[A-Za-z_][A-Za-z0-9_]*\s+)?([^,)]+),\s*error\s*\)$"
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


_BOOL_OP_RAW: Final[str] = "eq ne lt le gt ge and or implies str_prefix str_suffix str_contains"
_BOOL_RESULT_OPS: Final[frozenset[SmtBinaryOp]] = frozenset(
    SmtBinaryOp(v) for v in _BOOL_OP_RAW.split()
)


class SymbolicVar(BaseModel):
    """Typed symbolic input variable bound inside a ``ContractObligation``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    name: _g.IdentifierStr
    sort: SmtSort


class SmtConstInt(BaseModel):
    """Exact bounded integer constant term."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["const_int"] = "const_int"
    value: SymbolicIntLiteral


class SmtConstReal(BaseModel):
    """Finite rational/floating-point constant term."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["const_real"] = "const_real"
    value: _g.FiniteFloat


class SmtConstBool(BaseModel):
    """Boolean constant term."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["const_bool"] = "const_bool"
    value: bool


class SmtConstStr(BaseModel):
    """Bounded UTF-8 string constant term."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["const_str"] = "const_str"
    value: _g.BoundedText


class SmtVar(BaseModel):
    """Symbolic variable reference carrying its static ``SmtSort``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["var"] = "var"
    name: _g.IdentifierStr
    sort: SmtSort


class SmtLen(BaseModel):
    """String length operator ``len(s)`` / ``s.length`` / ``s.len()`` returning ``INT``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["str_len"] = "str_len"
    operand: SmtExpr


class SmtStrSlice(BaseModel):
    """String suffix slice ``operand[start:]`` returning ``STRING``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["str_slice"] = "str_slice"
    operand: SmtExpr
    start: SmtExpr


class SmtStrStrip(BaseModel):
    """Unicode whitespace trim ``operand.strip()`` returning ``STRING``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["str_strip"] = "str_strip"
    operand: SmtExpr


class SmtRegexMatch(BaseModel):
    """Regular-expression match (``.match`` or ``.fullmatch``) returning ``BOOL``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["regex_match"] = "regex_match"
    operand: SmtExpr
    pattern: _g.BoundedText
    fullmatch: bool = False


class SmtRound(BaseModel):
    """Decimal rounding operator ``round(operand, ndigits)`` returning ``REAL``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["round"] = "round"
    operand: SmtExpr
    ndigits: Annotated[StrictInt, Field(ge=0, le=12)] = 0


class SmtUnary(BaseModel):
    """Unary expression node over ``SmtExpr``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["unary"] = "unary"
    op: SmtUnaryOp
    operand: SmtExpr


class SmtBinary(BaseModel):
    """Binary expression node over ``SmtExpr``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["binary"] = "binary"
    op: SmtBinaryOp
    left: SmtExpr
    right: SmtExpr


class SmtIte(BaseModel):
    """Conditional ternary expression ``ite(cond, then_expr, else_expr)``."""

    model_config = _g.STRICT_FROZEN_CONFIG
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

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["assign"] = "assign"
    target: _g.IdentifierStr
    value: SmtExpr


class SmtAssume(BaseModel):
    """Path guard narrowing normal execution to inputs satisfying ``cond``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["assume"] = "assume"
    cond: SmtExpr


class SmtAssert(BaseModel):
    """Inline Floyd-Hoare assertion requiring ``cond`` to hold on every reaching path."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["assert"] = "assert"
    cond: SmtExpr


class SmtReturn(BaseModel):
    """Normal return carrying ``value`` and optional model/object field projections."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["return"] = "return"
    value: SmtExpr
    fields: Annotated[dict[_g.IdentifierStr, SmtExpr], Field(max_length=256)] = Field(
        default_factory=dict
    )


class SmtBranch(BaseModel):
    """Structured conditional statement ``if cond { then_body } else { else_body }``."""

    model_config = _g.STRICT_FROZEN_CONFIG
    kind: Literal["branch"] = "branch"
    cond: SmtExpr
    then_body: Annotated[tuple[SmtStmt, ...], _g.WIRE_TUPLE_VALIDATOR, Field(max_length=128)] = ()
    else_body: Annotated[tuple[SmtStmt, ...], _g.WIRE_TUPLE_VALIDATOR, Field(max_length=128)] = ()


type SmtStmt = Annotated[
    SmtAssign | SmtAssume | SmtAssert | SmtReturn | SmtBranch, Field(discriminator="kind")
]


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


_PC_VALS = tuple(v for _, v in _PROMPT_CACHE_PAIRS)


def _build_py_type_specs() -> Mapping[str, TypeBoundSpec]:
    si, sr, sb, ss = SmtSort.INT, SmtSort.REAL, SmtSort.BOOL, SmtSort.STRING
    out: dict[str, TypeBoundSpec] = {
        **{k: TypeBoundSpec(si) for k in ("int", "StrictInt")},
        **{k: TypeBoundSpec(sr) for k in ("float", "StrictFloat", "FiniteFloat")},
        **{k: TypeBoundSpec(sb) for k in ("bool", "StrictBool")},
        **{k: TypeBoundSpec(ss) for k in ("str", "StrictStr")},
        "PositiveInt": TypeBoundSpec(si, gt=0, has_explicit_bound=True),
        "NonNegativeInt": TypeBoundSpec(si, ge=0, has_explicit_bound=True),
        "BoundedInt": TypeBoundSpec(si, ge=-(10**15), le=10**15, has_explicit_bound=True),
        "LineNumber": TypeBoundSpec(si, ge=1, le=1_000_000, has_explicit_bound=True),
        "ColumnOffset": TypeBoundSpec(si, ge=0, le=100_000, has_explicit_bound=True),
        "SymbolicIntLiteral": TypeBoundSpec(si, ge=-(10**18), le=10**18, has_explicit_bound=True),
        "BoundedSolverTimeoutMs": TypeBoundSpec(si, ge=10, le=30_000, has_explicit_bound=True),
        "PercentageFloat": TypeBoundSpec(sr, ge=0.0, le=1.0, has_explicit_bound=True),
        "GateTimeoutSec": TypeBoundSpec(sr, gt=0.0, le=1800.0, has_explicit_bound=True),
        "IdentifierStr": TypeBoundSpec(ss, min_len=1, max_len=256, has_explicit_bound=True),
        "NonEmptyStr": TypeBoundSpec(ss, min_len=1, max_len=8192, has_explicit_bound=True),
        "ShortText": TypeBoundSpec(ss, min_len=1, max_len=1024, has_explicit_bound=True),
        "BoundedText": TypeBoundSpec(ss, min_len=0, max_len=65_536),
        "SourceCodeText": TypeBoundSpec(ss, min_len=0, max_len=2_000_000),
        "PermitProfile": TypeBoundSpec(ss, enum_values=tuple(m.value for m in PermitProfile)),
        "PromptCacheMode": TypeBoundSpec(ss, enum_values=_PC_VALS),
        "CoercedPromptCacheMode": TypeBoundSpec(ss, enum_values=_PC_VALS),
        "SupportedLanguage": TypeBoundSpec(
            ss, enum_values=tuple(m.value for m in SupportedLanguage)
        ),
        "DiffBaseMode": TypeBoundSpec(ss, enum_values=tuple(v for _, v in _DIFF_BASE_PAIRS)),
        "CodeArticle": TypeBoundSpec(ss, enum_values=tuple(m.value for m in CodeArticle)),
        "BehaviorKind": TypeBoundSpec(ss, enum_values=tuple(m.value for m in BehaviorKind)),
    }
    return MappingProxyType(out)


def _build_poly_type_specs() -> Mapping[str, TypeBoundSpec]:
    specs: dict[str, TypeBoundSpec] = {
        **{k: TypeBoundSpec(SmtSort.REAL) for k in ("number", "f32", "f64", "float32", "float64")},
        **{k: TypeBoundSpec(SmtSort.BOOL) for k in ("boolean", "bool")},
        **{k: TypeBoundSpec(SmtSort.STRING) for k in ("string", "String", "&str", "str")},
        **{
            k: TypeBoundSpec(SmtSort.INT)
            for k in ("bigint", "i64", "i128", "isize", "int", "int64")
        },
        **{
            k: TypeBoundSpec(SmtSort.INT, ge=0, has_explicit_bound=True)
            for k in ("u64", "u128", "usize", "uint", "uint64")
        },
    }
    for keys, lo, hi in (
        (("i8", "int8"), -128, 127),
        (("i16", "int16"), -32_768, 32_767),
        (("i32", "int32"), -2_147_483_648, 2_147_483_647),
        (("u8", "uint8", "byte"), 0, 255),
        (("u16", "uint16"), 0, 65_535),
        (("u32", "uint32"), 0, 4_294_967_295),
    ):
        for k in keys:
            specs[k] = TypeBoundSpec(SmtSort.INT, ge=lo, le=hi, has_explicit_bound=True)
    return MappingProxyType(specs)


BUILTIN_PYTHON_TYPE_SPECS: Final[Mapping[str, TypeBoundSpec]] = _build_py_type_specs()
POLY_TYPE_SPECS: Final[Mapping[str, TypeBoundSpec]] = _build_poly_type_specs()


@_g.jezz_callable
def resolve_poly_type_spec(
    raw_type: _g.BoundedText, *, is_return: bool = False
) -> TypeBoundSpec | None:
    """Resolve a TypeScript, Rust, or Go scalar or wrapped return type into ``TypeBoundSpec``."""
    cleaned = raw_type.strip().removeprefix(":").removeprefix("->").strip()
    if not cleaned:
        return None
    if is_return:
        if (rs_m := _RS_WRAP_RE.match(cleaned)) is not None:
            cleaned = (rs_m.group(1) or rs_m.group(2) or "").strip()
        if (go_m := _GO_TUPLE_RET_RE.match(cleaned)) is not None:
            cleaned = go_m.group(1).strip()
    return POLY_TYPE_SPECS.get(cleaned)


@_g.jezz_callable
def extract_comment_directives(
    comments: Annotated[Sequence[CommentToken], Field(max_length=100_000)],
    start_line: _g.LineNumber,
    end_line: _g.LineNumber,
) -> tuple[tuple[_g.BoundedText, ...], tuple[_g.BoundedText, ...]]:
    """Extract ``(@requires, @ensures)`` expressions attached above or inside a symbol."""
    reqs: list[str] = []
    ens: list[str] = []
    window_start = max(1, start_line - 6)
    for tok in comments:
        if tok.line + tok.text.count("\n") < window_start or tok.line > end_line:
            continue
        for raw_line in tok.text.splitlines():
            if (m := _DIRECTIVE_RE.match(raw_line.strip())) is not None:
                (reqs if m.group(1) == "requires" else ens).append(m.group(2).strip()[:2048])
    return tuple(reqs), tuple(ens)


@_g.jezz_callable
def fold_binary_chain(
    op: SmtBinaryOp, items: Annotated[Sequence[SmtExpr], Field(min_length=1, max_length=256)]
) -> SmtExpr:
    """Fold non-empty ``items`` left-to-right under ``op``."""
    acc = items[0]
    for nxt in items[1:]:
        acc = SmtBinary(op=op, left=acc, right=nxt)
    return acc


def _const_num(val: float | int, sort: SmtSort) -> SmtExpr:
    return (
        SmtConstReal(value=float(val))
        if (sort == SmtSort.REAL or isinstance(val, float))
        else SmtConstInt(value=int(val))
    )


@_g.jezz_callable
def build_bound_exprs(var_name: _g.IdentifierStr, spec: TypeBoundSpec) -> tuple[SmtExpr, ...]:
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
    for op, lbound in ((SmtBinaryOp.GE, spec.min_len), (SmtBinaryOp.LE, spec.max_len)):
        if lbound is not None:
            clauses.append(
                SmtBinary(op=op, left=SmtLen(operand=target), right=SmtConstInt(value=lbound))
            )
    if spec.enum_values:
        eqs = [
            SmtBinary(op=SmtBinaryOp.EQ, left=target, right=SmtConstStr(value=v))
            for v in spec.enum_values
        ]
        clauses.append(fold_binary_chain(SmtBinaryOp.OR, eqs))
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


@_g.jezz_callable
def infer_smt_expr_sort(
    expr: SmtExpr, *, max_depth: Annotated[StrictInt, Field(ge=0, le=64)] = 32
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


@_g.jezz_callable
def to_bool_smt_expr(expr: SmtExpr, expr_sort: SmtSort) -> SmtExpr:
    """Coerce Python truthiness of ``expr`` (``BOOL``, ``STRING``, ``INT``) to ``BOOL``."""
    if expr_sort == SmtSort.STRING:
        return SmtBinary(op=SmtBinaryOp.NE, left=expr, right=SmtConstStr(value=""))
    if expr_sort == SmtSort.INT:
        return SmtBinary(op=SmtBinaryOp.NE, left=expr, right=SmtConstInt(value=0))
    return expr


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


def _mk_slice(op_s: SmtExpr | None, st_s: SmtExpr | None) -> SmtExpr | None:
    return SmtStrSlice(operand=op_s, start=st_s) if (op_s and st_s) else None


def _mk_bin(op: SmtBinaryOp, lhs: SmtExpr | None, rhs: SmtExpr | None) -> SmtExpr | None:
    return SmtBinary(op=op, left=lhs, right=rhs) if (lhs and rhs) else None


def _mk_ite(c: SmtExpr | None, t: SmtExpr | None, e: SmtExpr | None) -> SmtExpr | None:
    return SmtIte(cond=c, then_expr=t, else_expr=e) if (c and t and e) else None


@_g.jezz_callable
def subst_smt_vars(
    expr: SmtExpr,
    bindings: Annotated[Mapping[_g.IdentifierStr, SmtExpr], Field(max_length=512)],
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
    d = remaining_depth - 1
    if isinstance(expr, SmtLen | SmtStrStrip | SmtRegexMatch | SmtRound | SmtUnary):
        return _rebuild_unary_smt(expr, subst_smt_vars(expr.operand, bindings, remaining_depth=d))
    if isinstance(expr, SmtStrSlice):
        return _mk_slice(
            subst_smt_vars(expr.operand, bindings, remaining_depth=d),
            subst_smt_vars(expr.start, bindings, remaining_depth=d),
        )
    if isinstance(expr, SmtBinary):
        return _mk_bin(
            expr.op,
            subst_smt_vars(expr.left, bindings, remaining_depth=d),
            subst_smt_vars(expr.right, bindings, remaining_depth=d),
        )
    return _mk_ite(
        subst_smt_vars(expr.cond, bindings, remaining_depth=d),
        subst_smt_vars(expr.then_expr, bindings, remaining_depth=d),
        subst_smt_vars(expr.else_expr, bindings, remaining_depth=d),
    )


_WT = _g.WIRE_TUPLE_VALIDATOR


class SummaryCallSpec(BaseModel):
    """Recorded modular summary Skolem binding for weak-postcondition witness validation."""

    model_config = _g.STRICT_FROZEN_CONFIG
    call_id: _g.NonNegativeInt
    reach_var: _g.IdentifierStr
    skolem_var: _g.IdentifierStr
    skolem_fields: Annotated[dict[_g.IdentifierStr, _g.IdentifierStr], Field(max_length=256)] = (
        Field(default_factory=dict)
    )
    arg_bindings: Annotated[dict[_g.IdentifierStr, SmtExpr], Field(max_length=256)] = Field(
        default_factory=dict
    )
    callee_vars: Annotated[tuple[SymbolicVar, ...], _WT, Field(max_length=512)] = ()
    callee_body_stmts: Annotated[tuple[SmtStmt, ...], _WT, Field(min_length=1, max_length=256)]
    callee_nested_calls: Annotated[tuple[SummaryCallSpec, ...], _WT, Field(max_length=16)] = ()


class ContractObligation(BaseModel):
    """Single polyglot schema or callable verification condition lowered from AST/CST."""

    model_config = _g.STRICT_FROZEN_CONFIG
    obligation_id: _g.IdentifierStr
    file_path: _g.IdentifierStr
    line: _g.LineNumber = 1
    language: SupportedLanguage
    symbol: _g.IdentifierStr
    is_schema_obligation: bool = False
    variables: Annotated[tuple[SymbolicVar, ...], _WT, Field(max_length=512)] = ()
    preconditions: Annotated[tuple[SmtExpr, ...], _WT, Field(max_length=512)] = ()
    postconditions: Annotated[tuple[SmtExpr, ...], _WT, Field(max_length=512)] = ()
    assertion_count: _g.NonNegativeInt = 0
    body_stmts: Annotated[tuple[SmtStmt, ...], _WT, Field(max_length=256)] | None = None
    summary_calls: Annotated[tuple[SummaryCallSpec, ...], _WT, Field(max_length=32)] = ()
    has_opaque_postcondition: bool = False
    opaque_reason: _g.BoundedText = ""


class ContractProofStatus(StrEnum):
    """Sound 5-state verdict produced by Z3 contract consistency and WP verification."""

    PROVED_DEDUCTIVE = "proved_deductive"
    SCHEMA_NON_VACUOUS = "schema_non_vacuous"
    UNPROVED_OPAQUE = "unproved_opaque"
    COUNTEREXAMPLE_FOUND = "counterexample_found"
    VACUOUS_CONTRACT = "vacuous_contract"


class ObligationProofResult(BaseModel):
    """Z3 verification outcome and optional concrete counterexample for one obligation."""

    model_config = _g.STRICT_FROZEN_CONFIG
    obligation_id: _g.IdentifierStr
    file_path: _g.IdentifierStr
    line: _g.LineNumber = 1
    language: SupportedLanguage
    symbol: _g.IdentifierStr
    status: ContractProofStatus
    precondition_count: _g.NonNegativeInt = 0
    postcondition_count: _g.NonNegativeInt = 0
    counterexample: Annotated[dict[_g.IdentifierStr, _g.BoundedText], Field(max_length=256)] = (
        Field(default_factory=dict)
    )
    solver_duration_ms: Annotated[_g.FiniteFloat, Field(ge=0.0, le=60_000.0)] = 0.0
    detail: _g.ShortText


def _is_const_bool_smt(expr: SmtExpr, expected: bool) -> bool:
    return isinstance(expr, SmtConstBool) and expr.value is expected


@_g.jezz_callable
def smt_and(left: SmtExpr, right: SmtExpr) -> SmtExpr:
    """Conjoin ``left`` and ``right`` with boolean constant short-circuiting."""
    if _is_const_bool_smt(left, True):
        return right
    if _is_const_bool_smt(right, True):
        return left
    if _is_const_bool_smt(left, False) or _is_const_bool_smt(right, False):
        return SmtConstBool(value=False)
    return SmtBinary(op=SmtBinaryOp.AND, left=left, right=right)


@_g.jezz_callable
def smt_not(expr: SmtExpr) -> SmtExpr:
    """Negate ``expr`` folding ``SmtConstBool`` constants."""
    return (
        SmtConstBool(value=not expr.value)
        if isinstance(expr, SmtConstBool)
        else SmtUnary(op=SmtUnaryOp.NOT, operand=expr)
    )


@_g.jezz_callable
def smt_implies(premise: SmtExpr, conclusion: SmtExpr) -> SmtExpr:
    """Construct ``premise => conclusion`` folding boolean constants."""
    if _is_const_bool_smt(conclusion, True):
        return SmtConstBool(value=True)
    if isinstance(premise, SmtConstBool):
        return conclusion if premise.value else SmtConstBool(value=True)
    return SmtBinary(op=SmtBinaryOp.IMPLIES, left=premise, right=conclusion)


def _nonzero_divisor_guard(divisor: SmtExpr) -> SmtExpr:
    is_real = isinstance(divisor, SmtConstReal | SmtRound) or (
        isinstance(divisor, SmtVar) and divisor.sort == SmtSort.REAL
    )
    return SmtBinary(
        op=SmtBinaryOp.NE,
        left=divisor,
        right=SmtConstReal(value=0.0) if is_real else SmtConstInt(value=0),
    )


def _subst_binary_with_safety(
    expr: SmtBinary, env: Mapping[str, SmtExpr], remaining_depth: int
) -> tuple[SmtExpr, SmtExpr]:
    lhs, l_safe = subst_smt_expr_with_safety(expr.left, env, remaining_depth=remaining_depth - 1)
    rhs, r_safe = subst_smt_expr_with_safety(expr.right, env, remaining_depth=remaining_depth - 1)
    rebuilt = SmtBinary(op=expr.op, left=lhs, right=rhs)
    if expr.op == SmtBinaryOp.AND:
        return rebuilt, smt_and(l_safe, smt_implies(lhs, r_safe))
    if expr.op == SmtBinaryOp.OR:
        return rebuilt, smt_and(l_safe, smt_implies(smt_not(lhs), r_safe))
    if expr.op in {SmtBinaryOp.FLOORDIV, SmtBinaryOp.TRUEDIV, SmtBinaryOp.MOD}:
        return rebuilt, smt_and(smt_and(l_safe, r_safe), _nonzero_divisor_guard(rhs))
    return rebuilt, smt_and(l_safe, r_safe)


@_g.jezz_callable
def subst_smt_expr_with_safety(
    expr: SmtExpr,
    env: Annotated[Mapping[_g.IdentifierStr, SmtExpr], Field(max_length=512)],
    *,
    remaining_depth: Annotated[StrictInt, Field(ge=0, le=96)] = 96,
) -> tuple[SmtExpr, SmtExpr]:
    """Substitute ``env`` into ``expr`` and accumulate division-by-zero safety guards."""
    if remaining_depth <= 0:
        raise ValueError("Symbolic expression substitution exceeded depth budget.")
    t_true = SmtConstBool(value=True)
    if isinstance(expr, SmtConstInt | SmtConstReal | SmtConstBool | SmtConstStr):
        return expr, t_true
    if isinstance(expr, SmtVar):
        return env.get(expr.name, expr), t_true
    d = remaining_depth - 1
    if isinstance(expr, SmtLen | SmtStrStrip | SmtRegexMatch | SmtRound | SmtUnary):
        sub_op, safe = subst_smt_expr_with_safety(expr.operand, env, remaining_depth=d)
        rebuilt = _rebuild_unary_smt(expr, sub_op)
        if rebuilt is None:
            raise ValueError("Unexpected None rebuilding unary SMT expression.")
        return rebuilt, safe
    if isinstance(expr, SmtStrSlice):
        op_sub, op_safe = subst_smt_expr_with_safety(expr.operand, env, remaining_depth=d)
        st_sub, st_safe = subst_smt_expr_with_safety(expr.start, env, remaining_depth=d)
        return SmtStrSlice(operand=op_sub, start=st_sub), smt_and(op_safe, st_safe)
    if isinstance(expr, SmtBinary):
        return _subst_binary_with_safety(expr, env, remaining_depth)
    cond_e, c_safe = subst_smt_expr_with_safety(expr.cond, env, remaining_depth=d)
    then_e, t_safe = subst_smt_expr_with_safety(expr.then_expr, env, remaining_depth=d)
    else_e, e_safe = subst_smt_expr_with_safety(expr.else_expr, env, remaining_depth=d)
    ite_safe = smt_and(
        c_safe, smt_and(smt_implies(cond_e, t_safe), smt_implies(smt_not(cond_e), e_safe))
    )
    return SmtIte(cond=cond_e, then_expr=then_e, else_expr=else_e), ite_safe


@dataclass(frozen=True)
class ReturnBranch:
    """Lowered normal-return path carrying active guard, value, safety, and fields."""

    guard: SmtExpr
    value: SmtExpr
    well_defined: SmtExpr
    fields: Mapping[str, SmtExpr] = MappingProxyType({})


@dataclass(frozen=True)
class BlockExecState:
    """Symbolic path-execution state across ``SmtStmt`` sequences."""

    env: Mapping[str, SmtExpr]
    active_guard: SmtExpr
    safety_cond: SmtExpr
    returns: tuple[ReturnBranch, ...]


def _subst_exec_expr(
    expr: SmtExpr, env: Mapping[str, SmtExpr], budget: _g.RecursionBudget
) -> tuple[SmtExpr, SmtExpr]:
    with budget:
        return subst_smt_expr_with_safety(expr, env, remaining_depth=96)


def _merge_branch_exec_envs(
    cond: SmtExpr, then_state: BlockExecState, else_state: BlockExecState
) -> dict[str, SmtExpr]:
    merged: dict[str, SmtExpr] = {}
    for key in sorted(set(then_state.env) | set(else_state.env)):
        tv, ev = then_state.env.get(key), else_state.env.get(key)
        chosen = (
            ev
            if tv is None
            else (tv if (ev is None or tv == ev) else SmtIte(cond=cond, then_expr=tv, else_expr=ev))
        )
        if chosen is not None:
            merged[key] = chosen
    return merged


def _step_exec_return(
    stmt: SmtReturn, cur: BlockExecState, rec: _g.RecursionBudget
) -> BlockExecState:
    ret_v, all_safe = _subst_exec_expr(stmt.value, cur.env, rec)
    sub_fields: dict[str, SmtExpr] = {}
    for fname, fexpr in stmt.fields.items():
        fv, fs = _subst_exec_expr(fexpr, cur.env, rec)
        sub_fields[fname], all_safe = fv, smt_and(all_safe, fs)
    br = ReturnBranch(cur.active_guard, ret_v, smt_and(cur.safety_cond, all_safe), sub_fields)
    return BlockExecState(cur.env, SmtConstBool(value=False), cur.safety_cond, (*cur.returns, br))


def _exec_branch_ir(
    stmt: SmtBranch,
    cur: BlockExecState,
    rec: _g.RecursionBudget,
    loop: _g.LoopBudget,
    *,
    remaining_depth: int,
) -> BlockExecState:
    if remaining_depth <= 0:
        raise _g.BudgetExceededError("Symbolic branch nesting exceeded depth budget.")
    cond_val, cond_safe = _subst_exec_expr(stmt.cond, cur.env, rec)
    base_safe = smt_and(cur.safety_cond, smt_implies(cur.active_guard, cond_safe))
    t_init = BlockExecState(cur.env, smt_and(cur.active_guard, cond_val), base_safe, ())
    e_init = BlockExecState(cur.env, smt_and(cur.active_guard, smt_not(cond_val)), base_safe, ())
    t_st = exec_smt_stmts(stmt.then_body, t_init, rec, loop, remaining_depth=remaining_depth - 1)
    e_st = exec_smt_stmts(stmt.else_body, e_init, rec, loop, remaining_depth=remaining_depth - 1)
    closed = _is_const_bool_smt(t_st.active_guard, False) and _is_const_bool_smt(
        e_st.active_guard, False
    )
    next_g: SmtExpr = (
        SmtConstBool(value=False)
        if closed
        else SmtBinary(op=SmtBinaryOp.OR, left=t_st.active_guard, right=e_st.active_guard)
    )
    return BlockExecState(
        _merge_branch_exec_envs(cond_val, t_st, e_st),
        next_g,
        smt_and(t_st.safety_cond, e_st.safety_cond),
        (*cur.returns, *t_st.returns, *e_st.returns),
    )


def _step_exec_stmt(
    stmt: SmtStmt,
    cur: BlockExecState,
    rec: _g.RecursionBudget,
    loop: _g.LoopBudget,
    *,
    remaining_depth: int,
) -> BlockExecState:
    if isinstance(stmt, SmtAssign):
        val, v_safe = _subst_exec_expr(stmt.value, cur.env, rec)
        prior = cur.env.get(stmt.target)
        bnd = (
            val if prior is None else SmtIte(cond=cur.active_guard, then_expr=val, else_expr=prior)
        )
        safe = smt_and(cur.safety_cond, smt_implies(cur.active_guard, v_safe))
        return BlockExecState({**cur.env, stmt.target: bnd}, cur.active_guard, safe, cur.returns)
    if isinstance(stmt, SmtAssume):
        cond_v, c_safe = _subst_exec_expr(stmt.cond, cur.env, rec)
        safe = smt_and(cur.safety_cond, smt_implies(cur.active_guard, c_safe))
        return BlockExecState(cur.env, smt_and(cur.active_guard, cond_v), safe, cur.returns)
    if isinstance(stmt, SmtAssert):
        cond_v, c_safe = _subst_exec_expr(stmt.cond, cur.env, rec)
        safe = smt_and(cur.safety_cond, smt_implies(cur.active_guard, smt_and(c_safe, cond_v)))
        return BlockExecState(cur.env, cur.active_guard, safe, cur.returns)
    if isinstance(stmt, SmtReturn):
        return _step_exec_return(stmt, cur, rec)
    return _exec_branch_ir(stmt, cur, rec, loop, remaining_depth=remaining_depth - 1)


_MAX_SPLIT_SEGMENTS: Final[int] = 4


@dataclass(frozen=True)
class SplitListBinding:
    """Symbolic length and bounded-index variables representing ``s.split(sep)``."""

    len_var: str
    item_vars: tuple[str, ...]


@_g.jezz_callable
def concat_smt_strings(
    parts: Annotated[Sequence[SmtExpr], Field(min_length=1, max_length=64)],
) -> SmtExpr:
    """Fold non-empty ``parts`` left-to-right with ``SmtBinaryOp.STR_CONCAT``."""
    return fold_binary_chain(SmtBinaryOp.STR_CONCAT, parts)


def _split_partition_assume(
    len_var: SmtVar, op: SmtBinaryOp, count: int, src_expr: SmtExpr, pieces: Sequence[SmtExpr]
) -> SmtAssume:
    cond = SmtBinary(op=op, left=len_var, right=SmtConstInt(value=count))
    eq_s = SmtBinary(op=SmtBinaryOp.EQ, left=src_expr, right=concat_smt_strings(pieces))
    return SmtAssume(cond=SmtBinary(op=SmtBinaryOp.IMPLIES, left=cond, right=eq_s))


@_g.jezz_callable
def build_char_split_stmts(
    src_expr: SmtExpr,
    sep_char: Annotated[str, Field(min_length=1, max_length=1)],
    step_id: Annotated[StrictInt, Field(ge=0, le=10_000)],
) -> tuple[SplitListBinding, tuple[SymbolicVar, ...], tuple[SmtStmt, ...]]:
    """Build exact free-monoid partition axioms for ``segments = src_expr.split(sep_char)``."""
    len_name, rest_name = f"__splen_{step_id}", f"__sprest_{step_id}"
    seg_names = tuple(f"__spseg_{step_id}_{i}" for i in range(_MAX_SPLIT_SEGMENTS))
    sym_vars = (
        SymbolicVar(name=len_name, sort=SmtSort.INT),
        *(SymbolicVar(name=nm, sort=SmtSort.STRING) for nm in (*seg_names, rest_name)),
    )
    len_var, sep_lit = SmtVar(name=len_name, sort=SmtSort.INT), SmtConstStr(value=sep_char)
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
        stmts.append(_split_partition_assume(len_var, SmtBinaryOp.EQ, count, src_expr, pieces))
    ov: list[SmtExpr] = [seg_vars[0]]
    for idx in range(1, _MAX_SPLIT_SEGMENTS):
        ov.extend((sep_lit, seg_vars[idx]))
    ov.extend((sep_lit, SmtVar(name=rest_name, sort=SmtSort.STRING)))
    stmts.append(
        _split_partition_assume(len_var, SmtBinaryOp.GE, _MAX_SPLIT_SEGMENTS + 1, src_expr, ov)
    )
    return SplitListBinding(len_var=len_name, item_vars=seg_names), sym_vars, tuple(stmts)


@_g.jezz_callable
def build_maxsplit1_stmts(
    src_expr: SmtExpr,
    sep_str: Annotated[str, Field(min_length=1, max_length=64)],
    lhs_a: _g.IdentifierStr,
    lhs_b: _g.IdentifierStr,
    step_id: Annotated[StrictInt, Field(ge=0, le=10_000)],
) -> tuple[tuple[SymbolicVar, ...], tuple[SmtStmt, ...]]:
    """Build exact ``a, b = src_expr.split(sep_str, maxsplit=1)`` decomposition statements."""
    v0_nm, v1_nm = f"__sppair0_{step_id}", f"__sppair1_{step_id}"
    v0, v1 = SmtVar(name=v0_nm, sort=SmtSort.STRING), SmtVar(name=v1_nm, sort=SmtSort.STRING)
    sep_lit = SmtConstStr(value=sep_str)
    probe = (
        v0
        if len(sep_str) == 1
        else SmtBinary(op=SmtBinaryOp.STR_CONCAT, left=v0, right=SmtConstStr(value=sep_str[:-1]))
    )
    svars = (
        SymbolicVar(name=v0_nm, sort=SmtSort.STRING),
        SymbolicVar(name=v1_nm, sort=SmtSort.STRING),
    )
    eq_cat = SmtBinary(
        op=SmtBinaryOp.EQ, left=src_expr, right=concat_smt_strings((v0, sep_lit, v1))
    )
    no_dup = SmtUnary(
        op=SmtUnaryOp.NOT, operand=SmtBinary(op=SmtBinaryOp.STR_CONTAINS, left=probe, right=sep_lit)
    )
    stmts: tuple[SmtStmt, ...] = (
        SmtAssert(cond=SmtBinary(op=SmtBinaryOp.STR_CONTAINS, left=src_expr, right=sep_lit)),
        SmtAssume(cond=eq_cat),
        SmtAssume(cond=no_dup),
        SmtAssign(target=lhs_a, value=v0),
        SmtAssign(target=lhs_b, value=v1),
    )
    return svars, stmts


@_g.jezz_callable
def exec_smt_stmts(
    stmts: Annotated[Sequence[SmtStmt], Field(max_length=4_096)],
    state: Annotated[BlockExecState, _g.InstanceGuard(BlockExecState)],
    rec_budget: Annotated[_g.RecursionBudget, _g.InstanceGuard(_g.RecursionBudget)],
    loop_budget: Annotated[_g.LoopBudget, _g.InstanceGuard(_g.LoopBudget)],
    *,
    remaining_depth: Annotated[StrictInt, Field(ge=0, le=128)] = 96,
) -> Annotated[BlockExecState, _g.InstanceGuard(BlockExecState)]:
    """Execute ``stmts`` symbolically into ``BlockExecState`` return branches and safety guards."""
    if remaining_depth <= 0:
        raise _g.BudgetExceededError("Symbolic statement execution exceeded depth budget.")
    cur = state
    for stmt in stmts:
        loop_budget.tick()
        if _is_const_bool_smt(cur.active_guard, False):
            break
        cur = _step_exec_stmt(
            stmt, cur, rec_budget, loop_budget, remaining_depth=remaining_depth - 1
        )
    return cur


_EXPR_M1 = (SmtLen, SmtStrSlice, SmtStrStrip, SmtRegexMatch, SmtRound, SmtUnary, SmtBinary, SmtIte)
_STMT_M1 = (SmtAssign, SmtAssume, SmtAssert, SmtReturn, SmtBranch, SummaryCallSpec)
for _ir_cls in (*_EXPR_M1, *_STMT_M1, ContractObligation):
    _ir_cls.model_rebuild()
