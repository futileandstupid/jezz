"""Extended Python AST extraction for types, enums, regexes, models, and directives."""

import ast
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import Field

import jezz.codes.polyglot_ir as _pir
import jezz.codes.smt.ir as _ir
import jezz.guards as _g
from jezz.codes.ast_utils import CallableContext, dotted_expr_name, resolve_aliased_dotted_name

type GuardedAstModule = Annotated[ast.Module, _g.InstanceGuard(ast.Module)]
type GuardedAstExpr = Annotated[ast.expr, _g.InstanceGuard(ast.expr)]
type GuardedAstCall = Annotated[ast.Call, _g.InstanceGuard(ast.Call)]
type GuardedAstStmt = Annotated[ast.stmt, _g.InstanceGuard(ast.stmt)]
type GuardedAstFn = Annotated[
    ast.FunctionDef | ast.AsyncFunctionDef,
    _g.InstanceGuard((ast.FunctionDef, ast.AsyncFunctionDef)),
]
type GuardedCallableCtx = Annotated[CallableContext, _g.InstanceGuard(CallableContext)]
type BoundedModelName = Annotated[str, Field(min_length=1, max_length=256)]
type ExprLowerFn = Callable[[ast.expr], _ir.SmtExpr | None]

_LOGICAL_NOT_RE: Final[re.Pattern[str]] = re.compile(r"(?<![=!<>])!(?!=)")
_QUOTED_OR_CODE_RE: Final[re.Pattern[str]] = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^"\']+|["\']'
)
_PRINTABLE_GE32_PATTERN: Final[str] = r"^[^\x00-\x1f\x7f]*\Z"
_PRINTABLE_GT32_PATTERN: Final[str] = r"^[^\x00-\x20\x7f]*\Z"
BUILTIN_ENUM_CONSTANTS: Final[Mapping[str, _ir.SmtExpr]] = MappingProxyType(
    {k: _ir.SmtConstStr(value=v) for k, v in _ir.BUILTIN_ENUM_MEMBER_VALUES.items()}
)


@dataclass(frozen=True)
class ModelFieldSpec:
    """Scalar, nested-record, or bounded-container field metadata from a frozen record."""

    name: str
    spec: _ir.TypeBoundSpec | None = None
    optional: bool = False
    default_expr: _ir.SmtExpr | None = None
    dict_val_spec: _ir.TypeBoundSpec | None = None
    nested_model: str | None = None
    seq_bounds: tuple[int, int] | None = None


@dataclass(frozen=True)
class ModelClassSpec:
    """Field table for a closed immutable Python record or built-in model."""

    name: str
    fields: Mapping[str, ModelFieldSpec]


@dataclass
class ModelParamBindings:
    """Accumulated symbolic variables, bounds, and attribute maps for record parameters."""

    sym_vars: list[_ir.SymbolicVar] = field(default_factory=list)
    pres: list[_ir.SmtExpr] = field(default_factory=list)
    field_exprs: dict[str, _ir.SmtExpr] = field(default_factory=dict)
    opt_exprs: dict[str, _ir.SmtExpr] = field(default_factory=dict)
    dict_lookups: dict[str, tuple[_ir.SmtExpr, _ir.SmtExpr]] = field(default_factory=dict)
    seq_lens: dict[str, _ir.SmtExpr] = field(default_factory=dict)


@dataclass
class CollectedPyParams:
    """Symbolic parameter, receiver, and return-projection bindings for a Python callable."""

    variables: list[_ir.SymbolicVar] = field(default_factory=list)
    var_sorts: dict[str, _ir.SmtSort] = field(default_factory=dict)
    type_pres: list[_ir.SmtExpr] = field(default_factory=list)
    field_exprs: dict[str, _ir.SmtExpr] = field(default_factory=dict)
    opt_exprs: dict[str, _ir.SmtExpr] = field(default_factory=dict)
    dict_lookups: dict[str, tuple[_ir.SmtExpr, _ir.SmtExpr]] = field(default_factory=dict)
    seq_lens: dict[str, _ir.SmtExpr] = field(default_factory=dict)
    model_var_types: dict[str, str] = field(default_factory=dict)
    unmodeled: str = ""


@dataclass
class ModuleSmtContext:
    """Module-scoped type aliases, constants, regexes, models, and pure helper signatures."""

    type_aliases: dict[str, _ir.TypeBoundSpec] = field(default_factory=dict)
    local_type_aliases: set[str] = field(default_factory=set)
    frozen_configs: set[str] = field(default_factory=lambda: {"STRICT_FROZEN_CONFIG"})
    constants: dict[str, _ir.SmtExpr] = field(default_factory=lambda: dict(BUILTIN_ENUM_CONSTANTS))
    regex_constants: dict[str, str] = field(default_factory=dict)
    str_tuples: dict[str, tuple[str, ...]] = field(default_factory=dict)
    models: dict[str, ModelClassSpec] = field(default_factory=dict)
    total_fn_sorts: dict[str, _ir.SmtSort] = field(default_factory=dict)
    total_fn_arities: dict[str, int] = field(default_factory=dict)


_REQ_U_RAW: Final[str] = "input_tokens output_tokens cache_read_tokens cache_write_tokens"
_NN_INT: Final[_ir.TypeBoundSpec] = _ir.BUILTIN_PYTHON_TYPE_SPECS["NonNegativeInt"]
_REQ_U_MAP = MappingProxyType(
    {k: ModelFieldSpec(k, _NN_INT, False, _ir.SmtConstInt(value=0)) for k in _REQ_U_RAW.split()}
)
BUILTIN_MODEL_SPECS: Final[Mapping[str, ModelClassSpec]] = MappingProxyType(
    {"RequestUsage": ModelClassSpec("RequestUsage", _REQ_U_MAP)}
)


def _is_maxsplit_one_call(call: ast.Call) -> str | None:
    if not (isinstance(call.func, ast.Attribute) and call.func.attr == "split" and call.args):
        return None
    sep, kws = call.args[0], call.keywords
    if not (isinstance(sep, ast.Constant) and isinstance(sep.value, str) and sep.value):
        return None
    c_args = [a.value if isinstance(a, ast.Constant) else None for a in call.args]
    pos1 = len(call.args) == 2 and not kws and c_args[1] == 1
    kw0 = kws[0] if (len(call.args) == 1 and len(kws) == 1 and kws[0].arg == "maxsplit") else None
    kw1 = kw0 is not None and isinstance(kw0.value, ast.Constant) and kw0.value.value == 1
    return sep.value if (pos1 or kw1) else None


@_g.jezz_callable
def match_maxsplit1_assign(
    stmt: GuardedAstStmt,
) -> tuple[_g.IdentifierStr, _g.IdentifierStr, ast.expr, BoundedModelName] | None:
    """Match ``a, b = expr.split(sep, maxsplit=1)`` and return ``(a, b, expr, sep)``."""
    if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
        return None
    tgt = stmt.targets[0]
    if not (isinstance(tgt, ast.Tuple) and len(tgt.elts) == 2 and isinstance(stmt.value, ast.Call)):
        return None
    e0, e1 = tgt.elts
    sep = _is_maxsplit_one_call(stmt.value)
    if sep is None or not (
        isinstance(e0, ast.Name)
        and isinstance(e1, ast.Name)
        and isinstance(stmt.value.func, ast.Attribute)
    ):
        return None
    return e0.id, e1.id, stmt.value.func.value, sep[:256]


@_g.jezz_callable
def match_char_split_assign(
    stmt: GuardedAstStmt,
) -> tuple[_g.IdentifierStr, ast.expr, Annotated[str, Field(min_length=1, max_length=1)]] | None:
    """Match ``segments = expr.split('/')`` and return ``(segments, expr, sep_char)``."""
    pair = extract_assign_name_val(stmt)
    if pair is None or not isinstance(pair[1], ast.Call):
        return None
    call = pair[1]
    is_sp1 = isinstance(call.func, ast.Attribute) and (
        call.func.attr,
        len(call.args),
        len(call.keywords),
    ) == ("split", 1, 0)
    if not is_sp1 or not isinstance(call.func, ast.Attribute):
        return None
    sep = call.args[0]
    if isinstance(sep, ast.Constant) and isinstance(sep.value, str) and len(sep.value) == 1:
        return pair[0], call.func.value, sep.value
    return None


def _is_quoted_span(chunk: str) -> bool:
    return len(chunk) >= 2 and chunk[0] in {'"', "'"} and chunk[-1] == chunk[0]


@_g.jezz_callable
def map_unquoted_directive_spans(
    raw: _g.BoundedText,
    transform: Annotated[Callable[[str], str], _g.InstanceGuard(object)],
) -> _g.BoundedText:
    """Apply ``transform`` strictly outside single- and double-quoted string literals."""
    parts = [
        m.group(0) if _is_quoted_span(m.group(0)) else transform(m.group(0))
        for m in _QUOTED_OR_CODE_RE.finditer(raw)
    ]
    return "".join(parts)[:65_536]


def _rewrite_unquoted_directive_chunk(chunk: str) -> str:
    step = " ".join(chunk.splitlines()).replace("&&", " and ").replace("||", " or ")
    step = step.replace("===", "==").replace("!==", "!=")
    step = re.sub(r"\bfalse\b", "False", re.sub(r"\btrue\b", "True", step))
    return _LOGICAL_NOT_RE.sub(" not ", step)


@_g.jezz_callable
def normalize_directive_syntax(raw: _g.BoundedText) -> _g.BoundedText:
    """Normalize polyglot ``&&``, ``||``, ``!``, ``===``, and boolean literals outside quotes."""
    return map_unquoted_directive_spans(raw, _rewrite_unquoted_directive_chunk)


def _eval_pow_literal(node: ast.BinOp, max_depth: int) -> int | None:
    base = extract_numeric_literal(node.left, max_depth=max_depth - 1)
    exp = extract_numeric_literal(node.right, max_depth=max_depth - 1)
    if not (isinstance(base, int) and isinstance(exp, int) and 0 <= exp <= 18):
        return None
    val = int(base**exp)
    return val if -(10**18) <= val <= 10**18 else None


@_g.jezz_callable
def extract_numeric_literal(
    node: GuardedAstExpr, *, max_depth: Annotated[int, Field(ge=0, le=32)] = 16
) -> int | float | None:
    """Evaluate bounded literal numeric AST expressions (including unary ``-`` and ``10**k``)."""
    if max_depth <= 0:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return None if isinstance(node.value, bool) else node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = extract_numeric_literal(node.operand, max_depth=max_depth - 1)
        return -inner if inner is not None else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        return _eval_pow_literal(node, max_depth - 1)
    return None


def _apply_field_kwargs(base: _ir.TypeBoundSpec, call: ast.Call) -> _ir.TypeBoundSpec:
    kw = {
        k.arg: lit
        for k in call.keywords
        if k.arg is not None and (lit := extract_numeric_literal(k.value)) is not None
    }
    if not kw:
        return base
    mn = int(kw["min_length"]) if "min_length" in kw else base.min_len
    mx = int(kw["max_length"]) if "max_length" in kw else base.max_len
    gt, ge = kw.get("gt", base.gt), kw.get("ge", base.ge)
    lt, le = kw.get("lt", base.lt), kw.get("le", base.le)
    return _ir.TypeBoundSpec(base.sort, gt, ge, lt, le, mn, mx, base.enum_values, True)


def _resolve_annotated_subscript(
    slice_node: ast.expr, aliases: Mapping[str, _ir.TypeBoundSpec], max_depth: int
) -> _ir.TypeBoundSpec | None:
    if max_depth <= 0 or not isinstance(slice_node, ast.Tuple) or not slice_node.elts:
        return None
    if (cur := resolve_py_type_spec(slice_node.elts[0], aliases, max_depth=max_depth - 1)) is None:
        return None
    for meta in slice_node.elts[1:]:
        if isinstance(meta, ast.Call) and dotted_expr_name(meta.func).endswith("Field"):
            cur = _apply_field_kwargs(cur, meta)
    return cur


@_g.jezz_callable
def resolve_py_type_spec(
    ann: GuardedAstExpr | None,
    aliases: Annotated[Mapping[_g.IdentifierStr, _ir.TypeBoundSpec], Field(max_length=512)],
    *,
    max_depth: Annotated[int, Field(ge=0, le=32)] = 16,
) -> _ir.TypeBoundSpec | None:
    """Resolve a Python scalar or ``Annotated[T, Field(...)]`` AST node into ``TypeBoundSpec``."""
    if max_depth <= 0 or ann is None or isinstance(ann, ast.BinOp):
        return None
    if isinstance(ann, ast.Subscript):
        if dotted_expr_name(ann.value).rsplit(".", maxsplit=1)[-1] == "Annotated":
            return _resolve_annotated_subscript(ann.slice, aliases, max_depth - 1)
        return None
    tail = dotted_expr_name(ann).rsplit(".", maxsplit=1)[-1]
    return aliases.get(tail) or _ir.BUILTIN_PYTHON_TYPE_SPECS.get(tail)


def _unwrap_opt_type(ann: ast.expr) -> tuple[ast.expr, bool]:
    if not (isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr)):
        return ann, False
    if isinstance(ann.right, ast.Constant) and ann.right.value is None:
        return ann.left, True
    if isinstance(ann.left, ast.Constant) and ann.left.value is None:
        return ann.right, True
    return ann, False


@_g.jezz_callable
def unwrap_instance_guarded_name(ann: GuardedAstExpr) -> BoundedModelName | None:
    """Extract ``Cls`` name from ``Cls`` or ``Annotated[Cls, InstanceGuard(...)]``."""
    target: ast.expr = ann
    if isinstance(ann, ast.Subscript):
        head = dotted_expr_name(ann.value).rsplit(".", maxsplit=1)[-1]
        if head == "Annotated" and isinstance(ann.slice, ast.Tuple) and ann.slice.elts:
            target = ann.slice.elts[0]
    tail = dotted_expr_name(target).rsplit(".", maxsplit=1)[-1]
    return tail if tail and tail.isidentifier() else None


@_g.jezz_callable
def extract_assign_name_val(stmt: GuardedAstStmt) -> tuple[_g.IdentifierStr, ast.expr] | None:
    """Extract ``(name, value_ast)`` from a simple ``x = v`` or ``x: T = v`` statement."""
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
    ):
        return stmt.targets[0].id, stmt.value
    if (
        isinstance(stmt, ast.AnnAssign)
        and isinstance(stmt.target, ast.Name)
        and stmt.value is not None
    ):
        return stmt.target.id, stmt.value
    return None


@_g.jezz_callable
def is_docstring_stmt(stmt: GuardedAstStmt) -> bool:
    """Return True iff ``stmt`` is a standalone string-literal expression."""
    val = stmt.value if isinstance(stmt, ast.Expr) else None
    return isinstance(val, ast.Constant) and isinstance(val.value, str)


@_g.jezz_callable
def is_final_or_upper_const(stmt: GuardedAstStmt, target_name: _g.IdentifierStr) -> bool:
    """Return True iff ``stmt`` declares an uppercase or ``Final[...]`` module constant."""
    if target_name.isupper():
        return True
    if not isinstance(stmt, ast.AnnAssign):
        return False
    ann = stmt.annotation.value if isinstance(stmt.annotation, ast.Subscript) else stmt.annotation
    return dotted_expr_name(ann).rsplit(".", maxsplit=1)[-1] == "Final"


@_g.jezz_callable
def is_after_model_validator_fn(
    fn_node: GuardedAstFn,
    sym_aliases: Annotated[Mapping[_g.IdentifierStr, _g.BoundedText], Field(max_length=50_000)],
) -> bool:
    """Return True iff ``fn_node`` carries ``@model_validator(mode='after')``."""
    for dec in fn_node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        tail = resolve_aliased_dotted_name(dec.func, sym_aliases).rsplit(".", maxsplit=1)[-1]
        is_after = any(
            kw.arg == "mode" and isinstance(kw.value, ast.Constant) and kw.value.value == "after"
            for kw in dec.keywords
        )
        if tail == "model_validator" and is_after:
            return True
    return False


def _match_ord_bound(comp: ast.Compare, ch_name: str) -> int | None:
    lhs = comp.left if (len(comp.ops), len(comp.comparators)) == (1, 1) else None
    rhs = comp.comparators[0] if lhs is not None else None
    is_ord = (
        isinstance(lhs, ast.Call)
        and dotted_expr_name(lhs.func) == "ord"
        and len(lhs.args) == 1
        and isinstance(lhs.args[0], ast.Name)
        and lhs.args[0].id == ch_name
    )
    if not (is_ord and isinstance(rhs, ast.Constant) and isinstance(rhs.value, int)):
        return None
    if isinstance(comp.ops[0], ast.Lt | ast.LtE) and rhs.value == 32:
        return 31 if isinstance(comp.ops[0], ast.Lt) else 32
    return 127 if (isinstance(comp.ops[0], ast.Eq) and rhs.value == 127) else None


def _lower_ord_control_any(
    elt: ast.expr, ch_name: str, iter_expr: _ir.SmtExpr
) -> _ir.SmtExpr | None:
    if not (isinstance(elt, ast.BoolOp) and isinstance(elt.op, ast.Or) and len(elt.values) == 2):
        return None
    v0, v1 = elt.values
    b0 = _match_ord_bound(v0, ch_name) if isinstance(v0, ast.Compare) else None
    b1 = _match_ord_bound(v1, ch_name) if isinstance(v1, ast.Compare) else None
    pats: dict[frozenset[int | None], str] = {
        frozenset({31, 127}): _PRINTABLE_GE32_PATTERN,
        frozenset({32, 127}): _PRINTABLE_GT32_PATTERN,
    }
    if (pat := pats.get(frozenset({b0, b1}))) is None:
        return None
    rm = _ir.SmtRegexMatch(operand=iter_expr, pattern=pat, fullmatch=True)
    return _ir.SmtUnary(op=_ir.SmtUnaryOp.NOT, operand=rm)


def _lower_tuple_contains_any(
    elt: ast.expr, tok_name: str, tokens: Sequence[str], expr_lowerer: ExprLowerFn
) -> _ir.SmtExpr | None:
    if not (
        isinstance(elt, ast.Compare)
        and len(elt.ops) == 1
        and isinstance(elt.ops[0], ast.In)
        and isinstance(elt.left, ast.Name)
        and elt.left.id == tok_name
    ):
        return None
    if (haystack := expr_lowerer(elt.comparators[0])) is None:
        return None
    op_c = _ir.SmtBinaryOp.STR_CONTAINS
    terms = [_ir.SmtBinary(op=op_c, left=haystack, right=_ir.SmtConstStr(value=t)) for t in tokens]
    return _ir.fold_binary_chain(_ir.SmtBinaryOp.OR, terms)


@_g.jezz_callable
def lower_bounded_any_call(
    call: GuardedAstCall,
    str_tuples: Annotated[Mapping[_g.IdentifierStr, tuple[str, ...]], Field(max_length=256)],
    expr_lowerer: ExprLowerFn,
) -> _ir.SmtExpr | None:
    """Lower ``any(tok in s for tok in CONST)`` and control-char ``any(...)`` into ``QF_SLIA``."""
    if len(call.args) != 1 or call.keywords or not isinstance(call.args[0], ast.GeneratorExp):
        return None
    gen = call.args[0]
    if (
        len(gen.generators) != 1
        or gen.generators[0].ifs
        or not isinstance(gen.generators[0].target, ast.Name)
    ):
        return None
    comp, var_name = gen.generators[0], gen.generators[0].target.id
    if (
        isinstance(comp.iter, ast.Name)
        and comp.iter.id in str_tuples
        and (
            res := _lower_tuple_contains_any(
                gen.elt, var_name, str_tuples[comp.iter.id], expr_lowerer
            )
        )
        is not None
    ):
        return res
    iter_low = expr_lowerer(comp.iter)
    return _lower_ord_control_any(gen.elt, var_name, iter_low) if iter_low is not None else None


def _collect_strenum_class(cls_node: ast.ClassDef, ctx: ModuleSmtContext) -> None:
    if "StrEnum" not in {dotted_expr_name(b).rsplit(".", maxsplit=1)[-1] for b in cls_node.bases}:
        return
    values: list[str] = []
    for st in cls_node.body:
        pair = extract_assign_name_val(st)
        if (
            pair
            and not pair[0].startswith("_")
            and isinstance(pair[1], ast.Constant)
            and isinstance(pair[1].value, str)
        ):
            values.append(pair[1].value)
            ctx.constants[f"{cls_node.name}.{pair[0]}"] = _ir.SmtConstStr(value=pair[1].value)
    if values:
        ctx.type_aliases[cls_node.name] = _ir.TypeBoundSpec(
            sort=_ir.SmtSort.STRING, enum_values=tuple(values)
        )
        ctx.local_type_aliases.add(cls_node.name)


def _extract_re_compile_pattern(rhs: ast.expr) -> str | None:
    if not isinstance(rhs, ast.Call) or len(rhs.args) != 1 or rhs.keywords:
        return None
    if dotted_expr_name(rhs.func) not in {"re.compile", "compile"}:
        return None
    arg = rhs.args[0]
    return arg.value if (isinstance(arg, ast.Constant) and isinstance(arg.value, str)) else None


def _extract_str_collection_const(rhs: ast.expr) -> tuple[str, ...] | None:
    elts: Sequence[ast.expr] | None = rhs.elts if isinstance(rhs, ast.Tuple | ast.Set) else None
    if (
        isinstance(rhs, ast.Call)
        and dotted_expr_name(rhs.func) == "frozenset"
        and len(rhs.args) == 1
        and isinstance(rhs.args[0], ast.Set | ast.Tuple)
    ):
        elts = rhs.args[0].elts
    if elts is None or not (1 <= len(elts) <= 32):
        return None
    out = [it.value for it in elts if isinstance(it, ast.Constant) and isinstance(it.value, str)]
    return tuple(out) if len(out) == len(elts) else None


def _const_or_ref_expr(
    node: ast.expr | None, constants: Mapping[str, _ir.SmtExpr]
) -> _ir.SmtExpr | None:
    if node is None:
        return None
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return _ir.SmtConstBool(value=node.value)
        if isinstance(node.value, int) and -(10**18) <= node.value <= 10**18:
            return _ir.SmtConstInt(value=node.value)
        if isinstance(node.value, float):
            return _ir.SmtConstReal(value=node.value)
        return _ir.SmtConstStr(value=node.value[:65_536]) if isinstance(node.value, str) else None
    dotted = dotted_expr_name(node)
    return constants.get(dotted) if dotted else None


def _extract_dict_value_ann(ann: ast.expr) -> ast.expr | None:
    target = ann
    if isinstance(ann, ast.Subscript):
        head = dotted_expr_name(ann.value).rsplit(".", maxsplit=1)[-1]
        if head == "Annotated" and isinstance(ann.slice, ast.Tuple) and ann.slice.elts:
            target = ann.slice.elts[0]
    if not isinstance(target, ast.Subscript):
        return None
    if dotted_expr_name(target.value).rsplit(".", maxsplit=1)[-1] not in {"dict", "Mapping"}:
        return None
    return (
        target.slice.elts[1]
        if (isinstance(target.slice, ast.Tuple) and len(target.slice.elts) == 2)
        else None
    )


def _is_frozen_config_expr(rhs: ast.expr, frozen_configs: set[str]) -> bool:
    if dotted_expr_name(rhs).rsplit(".", maxsplit=1)[-1] in frozen_configs:
        return True
    if (
        isinstance(rhs, ast.Call)
        and dotted_expr_name(rhs.func).rsplit(".", maxsplit=1)[-1] == "ConfigDict"
    ):
        return any(
            kw.arg == "frozen" and isinstance(kw.value, ast.Constant) and kw.value.value is True
            for kw in rhs.keywords
        )
    if isinstance(rhs, ast.Dict):
        return any(
            isinstance(k, ast.Constant)
            and k.value == "frozen"
            and isinstance(v, ast.Constant)
            and v.value is True
            for k, v in zip(rhs.keys, rhs.values, strict=False)
        )
    return False


def _dataclass_frozen_verdict(cls_node: ast.ClassDef) -> bool | None:
    for dec in cls_node.decorator_list:
        d_target = dec.func if isinstance(dec, ast.Call) else dec
        if dotted_expr_name(d_target).rsplit(".", maxsplit=1)[-1] == "dataclass":
            return isinstance(dec, ast.Call) and any(
                kw.arg == "frozen" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                for kw in dec.keywords
            )
    return None


@_g.jezz_callable
def classify_cls_frozen_mode(
    cls_node: Annotated[ast.ClassDef, _g.InstanceGuard(ast.ClassDef)],
    frozen_configs: Annotated[set[str], _g.InstanceGuard(set)],
) -> bool | None:
    """Return True if directly frozen, False if explicitly mutable, or None if base-dependent."""
    if "NamedTuple" in {dotted_expr_name(b).rsplit(".", maxsplit=1)[-1] for b in cls_node.bases}:
        return True
    if (dc_v := _dataclass_frozen_verdict(cls_node)) is not None:
        return dc_v
    for kw in cls_node.keywords:
        if (
            kw.arg == "frozen"
            and isinstance(kw.value, ast.Constant)
            and isinstance(kw.value.value, bool)
        ):
            return kw.value.value
    for st in cls_node.body:
        if (pair := extract_assign_name_val(st)) is not None and pair[0] == "model_config":
            return _is_frozen_config_expr(pair[1], frozen_configs)
    return None


def _apply_seq_len_meta(meta: ast.expr, lo: int, hi: int, saw: bool) -> tuple[int, int, bool]:
    if not (isinstance(meta, ast.Call) and dotted_expr_name(meta.func).endswith("Field")):
        return lo, hi, saw
    for kw in meta.keywords:
        lit = extract_numeric_literal(kw.value)
        if kw.arg == "min_length" and isinstance(lit, int) and lit >= 0:
            lo, saw = lit, True
        elif kw.arg == "max_length" and isinstance(lit, int) and lit >= 0:
            hi, saw = lit, True
    return lo, hi, saw


def _extract_seq_len_bounds(ann: ast.expr) -> tuple[int, int] | None:
    if not (isinstance(ann, ast.Subscript) and isinstance(ann.slice, ast.Tuple) and ann.slice.elts):
        return None
    if dotted_expr_name(ann.value).rsplit(".", maxsplit=1)[-1] != "Annotated":
        return None
    base = ann.slice.elts[0]
    b_raw = dotted_expr_name(base.value if isinstance(base, ast.Subscript) else base)
    if b_raw.rsplit(".", maxsplit=1)[-1] not in {"tuple", "frozenset", "Sequence"}:
        return None
    lo, hi, saw = 0, 100_000, False
    for meta in ann.slice.elts[1:]:
        lo, hi, saw = _apply_seq_len_meta(meta, lo, hi, saw)
    return (lo, hi) if (saw and lo <= hi) else None


@_g.jezz_callable
def extract_model_field_spec(
    st: GuardedAstStmt, ctx: Annotated[ModuleSmtContext, _g.InstanceGuard(ModuleSmtContext)]
) -> ModelFieldSpec | None:
    """Extract scalar, nested-record, map, or bounded-sequence metadata for one class field."""
    if not isinstance(st, ast.AnnAssign) or not isinstance(st.target, ast.Name):
        return None
    fname = st.target.id
    if fname == "model_config" or fname.startswith("_"):
        return None
    inner_ann, is_opt = _unwrap_opt_type(st.annotation)
    if (resolved := resolve_py_type_spec(inner_ann, ctx.type_aliases)) is not None:
        if isinstance(st.value, ast.Call) and dotted_expr_name(st.value.func).endswith("Field"):
            resolved = _apply_field_kwargs(resolved, st.value)
        return ModelFieldSpec(fname, resolved, is_opt, _const_or_ref_expr(st.value, ctx.constants))
    if (nested_nm := unwrap_instance_guarded_name(inner_ann)) and nested_nm in ctx.models:
        return ModelFieldSpec(fname, optional=is_opt, nested_model=nested_nm)
    if (seq_b := _extract_seq_len_bounds(inner_ann)) is not None and not is_opt:
        return ModelFieldSpec(fname, seq_bounds=seq_b)
    val_ann = _extract_dict_value_ann(inner_ann)
    val_spec = resolve_py_type_spec(val_ann, ctx.type_aliases) if val_ann is not None else None
    return ModelFieldSpec(fname, dict_val_spec=val_spec) if val_spec is not None else None


@_g.jezz_callable
def register_model_class_spec(
    cls_node: Annotated[ast.ClassDef, _g.InstanceGuard(ast.ClassDef)],
    ctx: Annotated[ModuleSmtContext, _g.InstanceGuard(ModuleSmtContext)],
) -> None:
    """Register direct intra-module frozen BaseModel, dataclass, or NamedTuple schema."""
    if classify_cls_frozen_mode(cls_node, ctx.frozen_configs) is True:
        fields = {
            fs.name: fs
            for st in cls_node.body
            if (fs := extract_model_field_spec(st, ctx)) is not None
        }
        if fields:
            ctx.models[cls_node.name] = ModelClassSpec(name=cls_node.name, fields=fields)


def _extract_single_model_field(
    stmt: ast.stmt, aliases: Mapping[str, _ir.TypeBoundSpec]
) -> tuple[_ir.SymbolicVar, tuple[_ir.SmtExpr, ...], bool] | None:
    if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
        return None
    fname = stmt.target.id
    if fname == "model_config" or fname.startswith("_"):
        return None
    if (spec := resolve_py_type_spec(stmt.annotation, aliases)) is None:
        return None
    if isinstance(stmt.value, ast.Call) and dotted_expr_name(stmt.value.func).endswith("Field"):
        spec = _apply_field_kwargs(spec, stmt.value)
    exprs = _ir.build_bound_exprs(fname, spec)
    return (
        (_ir.SymbolicVar(name=fname, sort=spec.sort), exprs, spec.has_explicit_bound)
        if exprs
        else None
    )


@_g.jezz_callable
def extract_pydantic_schema_obligation(
    file_path: _g.IdentifierStr,
    cls_node: Annotated[ast.ClassDef, _g.InstanceGuard(ast.ClassDef)],
    aliases: Annotated[Mapping[_g.IdentifierStr, _ir.TypeBoundSpec], Field(max_length=512)],
) -> _ir.ContractObligation | None:
    """Extract a ``SCHEMA_NON_VACUOUS`` domain obligation from a Pydantic ``BaseModel`` class."""
    if "BaseModel" not in {dotted_expr_name(b).rsplit(".", maxsplit=1)[-1] for b in cls_node.bases}:
        return None
    vars_out: list[_ir.SymbolicVar] = []
    bounds_out: list[_ir.SmtExpr] = []
    has_explicit = False
    for stmt in cls_node.body:
        if (extracted := _extract_single_model_field(stmt, aliases)) is not None:
            vars_out.append(extracted[0])
            bounds_out.extend(extracted[1])
            has_explicit = has_explicit or extracted[2]
    if not (has_explicit and bounds_out):
        return None
    return _ir.ContractObligation(
        obligation_id=f"{file_path}::{cls_node.name}",
        file_path=file_path,
        line=max(1, cls_node.lineno),
        language=_pir.SupportedLanguage.PYTHON,
        symbol=cls_node.name,
        is_schema_obligation=True,
        variables=tuple(vars_out),
        preconditions=tuple(bounds_out),
        opaque_reason="Schema domain bounds satisfiable (non-vacuous).",
    )


def _collect_total_fn_signature(
    fn_node: ast.FunctionDef, ctx: ModuleSmtContext, mutable_globals: frozenset[str]
) -> None:
    if fn_node.returns is None or not _pir.is_pure_total_uf_body(
        fn_node, mutable_globals, frozenset(ctx.total_fn_sorts)
    ):
        return
    ret_tail = dotted_expr_name(fn_node.returns).rsplit(".", maxsplit=1)[-1]
    spec = ctx.type_aliases.get(ret_tail) or _ir.BUILTIN_PYTHON_TYPE_SPECS.get(ret_tail)
    if spec is not None and spec.sort in {_ir.SmtSort.BOOL, _ir.SmtSort.STRING}:
        ctx.total_fn_sorts[fn_node.name] = spec.sort
        ctx.total_fn_arities[fn_node.name] = len(fn_node.args.posonlyargs) + len(fn_node.args.args)


def _collect_pattern_or_tuple_stmt(stmt: ast.stmt, ctx: ModuleSmtContext) -> None:
    if (pair := extract_assign_name_val(stmt)) is None:
        return
    if _is_frozen_config_expr(pair[1], ctx.frozen_configs):
        ctx.frozen_configs.add(pair[0])
        return
    if (pat := _extract_re_compile_pattern(pair[1])) is not None:
        ctx.regex_constants[pair[0]] = pat
        return
    if (tup := _extract_str_collection_const(pair[1])) is not None:
        ctx.str_tuples[pair[0]] = tup


@_g.jezz_callable
def populate_module_patterns_and_enums(
    tree: GuardedAstModule, ctx: Annotated[ModuleSmtContext, _g.InstanceGuard(ModuleSmtContext)]
) -> None:
    """Populate ``StrEnum`` domains, type aliases, ``re.compile`` patterns, and total signatures."""
    ctx.models.update(BUILTIN_MODEL_SPECS)
    mut_globals = _pir.collect_mutable_module_globals(tree)
    for stmt in tree.body:
        if isinstance(stmt, ast.ClassDef):
            _collect_strenum_class(stmt, ctx)
        elif isinstance(stmt, ast.TypeAlias):
            if (spec := resolve_py_type_spec(stmt.value, ctx.type_aliases)) is not None:
                ctx.type_aliases[stmt.name.id] = spec
                ctx.local_type_aliases.add(stmt.name.id)
        else:
            _collect_pattern_or_tuple_stmt(stmt, ctx)
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef):
            _collect_total_fn_signature(stmt, ctx, mut_globals)


def _extract_ctor_kwargs(
    call: ast.Call, mspec: ModelClassSpec, expr_lowerer: ExprLowerFn
) -> dict[str, _ir.SmtExpr] | None:
    if len(call.args) > len(mspec.fields):
        return None
    explicit: dict[str, _ir.SmtExpr] = {}
    pairs = [
        *zip(mspec.fields, call.args, strict=False),
        *((kw.arg or "", kw.value) for kw in call.keywords),
    ]
    for fname, arg_node in pairs:
        low = expr_lowerer(arg_node) if (fname in mspec.fields and fname not in explicit) else None
        if low is None:
            return None
        explicit[fname] = low
    return explicit


@_g.jezz_callable
def resolve_model_ctor_fields(
    call: GuardedAstCall,
    models: Annotated[Mapping[_g.IdentifierStr, ModelClassSpec], Field(max_length=512)],
    expr_lowerer: ExprLowerFn,
) -> tuple[ModelClassSpec, dict[_g.IdentifierStr, _ir.SmtExpr], tuple[_ir.SmtStmt, ...]] | None:
    """Resolve ``ModelCls(...)`` arguments into ``(mspec, fields_out, bound_assumes)``."""
    mspec = models.get(dotted_expr_name(call.func).rsplit(".", maxsplit=1)[-1])
    explicit = _extract_ctor_kwargs(call, mspec, expr_lowerer) if mspec is not None else None
    if mspec is None or explicit is None:
        return None
    fields_out: dict[str, _ir.SmtExpr] = {}
    assumes: list[_ir.SmtStmt] = []
    for fname, fspec in mspec.fields.items():
        if fspec.spec is None:
            continue
        chosen = explicit.get(fname, fspec.default_expr)
        if chosen is None and not fspec.optional:
            return None
        if chosen is not None:
            fields_out[fname] = chosen
            assumes.extend(
                _ir.SmtAssume(cond=sb)
                for b_e in _ir.build_bound_exprs(fname, fspec.spec)
                if (sb := _ir.subst_smt_vars(b_e, {fname: chosen})) is not None
            )
    return mspec, fields_out, tuple(assumes)


@_g.jezz_callable
def is_pure_raise_guard_body(
    body: Annotated[Sequence[GuardedAstStmt], Field(min_length=1, max_length=16)],
) -> bool:
    """Return True iff ``body`` consists solely of local message bindings ending in ``raise``."""
    return isinstance(body[-1], ast.Raise) and all(
        extract_assign_name_val(st) is not None for st in body[:-1]
    )


@_g.jezz_callable
def extract_leading_raise_preconditions(
    stmts: Annotated[Sequence[GuardedAstStmt], Field(max_length=512)], expr_lowerer: ExprLowerFn
) -> tuple[_ir.SmtExpr, ...]:
    """Extract negated conditions from leading ``if cond: raise ...`` validation guards."""
    extracted: list[_ir.SmtExpr] = []
    for stmt in stmts:
        if is_docstring_stmt(stmt):
            continue
        is_if = isinstance(stmt, ast.If) and not stmt.orelse and bool(stmt.body)
        if not (is_if and isinstance(stmt, ast.If) and is_pure_raise_guard_body(stmt.body)):
            break
        if (cond := expr_lowerer(stmt.test)) is None:
            break
        b_cond = _ir.to_bool_smt_expr(cond, _ir.infer_smt_expr_sort(cond))
        extracted.append(_ir.SmtUnary(op=_ir.SmtUnaryOp.NOT, operand=b_cond))
    return tuple(extracted)


@_g.jezz_callable
def extract_fn_defaults(
    fn: GuardedAstFn, expr_lowerer: ExprLowerFn
) -> dict[str, _ir.SmtExpr] | None:
    """Lower positional and keyword-only default argument AST nodes into ``SmtExpr``s."""
    defaults: dict[str, _ir.SmtExpr] = {}
    pos = [*fn.args.posonlyargs, *fn.args.args]
    p_tail = pos[len(pos) - len(fn.args.defaults) :]
    kw_pairs = [(k, d) for k, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True) if d]
    for arg_n, def_n in [*zip(p_tail, fn.args.defaults, strict=True), *kw_pairs]:
        if (low := expr_lowerer(def_n)) is None:
            return None
        defaults[arg_n.arg] = low
    return defaults


def _alloc_opt_flag(
    vname: str, parent_opt: _ir.SmtExpr | None, sym_vars: list[_ir.SymbolicVar]
) -> _ir.SmtExpr:
    set_nm = f"__set_{vname}"
    sym_vars.append(_ir.SymbolicVar(name=set_nm, sort=_ir.SmtSort.BOOL))
    f_set: _ir.SmtExpr = _ir.SmtVar(name=set_nm, sort=_ir.SmtSort.BOOL)
    if parent_opt is None:
        return f_set
    return _ir.SmtBinary(op=_ir.SmtBinaryOp.AND, left=parent_opt, right=f_set)


def _bind_scalar_model_field(
    keys: tuple[str, str],
    fspec: ModelFieldSpec,
    parent_opt: _ir.SmtExpr | None,
    out: ModelParamBindings,
) -> None:
    if fspec.spec is None:
        return
    vname, dotted_key = keys
    out.sym_vars.append(_ir.SymbolicVar(name=vname, sort=fspec.spec.sort))
    out.pres.extend(_ir.build_bound_exprs(vname, fspec.spec))
    out.field_exprs[dotted_key] = _ir.SmtVar(name=vname, sort=fspec.spec.sort)
    if fspec.optional:
        out.opt_exprs[dotted_key] = _alloc_opt_flag(vname, parent_opt, out.sym_vars)
    elif parent_opt is not None:
        out.opt_exprs[dotted_key] = parent_opt


def _bind_nested_or_seq_field(
    keys: tuple[str, str],
    fspec: ModelFieldSpec,
    models: Mapping[str, ModelClassSpec],
    parent_opt: _ir.SmtExpr | None,
    remaining_depth: int,
    out: ModelParamBindings,
) -> None:
    vname, dotted_key = keys
    if fspec.seq_bounds is not None:
        len_var, (lo, hi) = f"{vname}__len", fspec.seq_bounds
        out.sym_vars.append(_ir.SymbolicVar(name=len_var, sort=_ir.SmtSort.INT))
        sp = _ir.TypeBoundSpec(_ir.SmtSort.INT, ge=lo, le=hi, has_explicit_bound=True)
        out.pres.extend(_ir.build_bound_exprs(len_var, sp))
        out.seq_lens[dotted_key] = _ir.SmtVar(name=len_var, sort=_ir.SmtSort.INT)
        return
    sub_spec = models.get(fspec.nested_model or "") if remaining_depth > 1 else None
    if sub_spec is None:
        return
    sub_opt = _alloc_opt_flag(vname, parent_opt, out.sym_vars) if fspec.optional else parent_opt
    if fspec.optional and sub_opt is not None:
        out.opt_exprs[dotted_key] = sub_opt
    sub = _collect_model_bindings(vname, sub_spec, dotted_key, models, remaining_depth - 1, sub_opt)
    out.sym_vars.extend(sub.sym_vars)
    out.pres.extend(sub.pres)
    for k in ("field_exprs", "opt_exprs", "dict_lookups", "seq_lens"):
        getattr(out, k).update(getattr(sub, k))


def _collect_model_bindings(
    prefix: str,
    model_spec: ModelClassSpec,
    dotted_prefix: str = "",
    models: Mapping[str, ModelClassSpec] = MappingProxyType({}),
    remaining_depth: int = 3,
    p_opt: _ir.SmtExpr | None = None,
) -> ModelParamBindings:
    out, d_base = ModelParamBindings(), (dotted_prefix or prefix)
    for fname, fspec in model_spec.fields.items():
        vname, dotted_key = f"{prefix}__{fname}", f"{d_base}.{fname}"
        if fspec.spec is not None:
            _bind_scalar_model_field((vname, dotted_key), fspec, p_opt, out)
        elif fspec.dict_val_spec is not None:
            has_name, val_name = f"__has_{vname}", f"{vname}__val"
            out.sym_vars.append(_ir.SymbolicVar(name=has_name, sort=_ir.SmtSort.BOOL))
            out.sym_vars.append(_ir.SymbolicVar(name=val_name, sort=fspec.dict_val_spec.sort))
            out.pres.extend(_ir.build_bound_exprs(val_name, fspec.dict_val_spec))
            hv = _ir.SmtVar(name=has_name, sort=_ir.SmtSort.BOOL)
            vv = _ir.SmtVar(name=val_name, sort=fspec.dict_val_spec.sort)
            out.dict_lookups[dotted_key] = (hv, vv)
        else:
            _bind_nested_or_seq_field(
                (vname, dotted_key), fspec, models, p_opt, remaining_depth, out
            )
    return out


def _merge_model_param_into_collected(
    prefix: str,
    mspec: ModelClassSpec,
    models: Mapping[str, ModelClassSpec],
    opt_var_expr: _ir.SmtExpr | None,
    out: CollectedPyParams,
) -> None:
    if opt_var_expr is not None:
        out.variables.append(_ir.SymbolicVar(name=f"__set_{prefix}", sort=_ir.SmtSort.BOOL))
        out.opt_exprs[prefix] = opt_var_expr
    mb = _collect_model_bindings(prefix, mspec, "", models, 3, opt_var_expr)
    out.variables.extend(mb.sym_vars)
    out.type_pres.extend(mb.pres)
    for k in ("field_exprs", "opt_exprs", "dict_lookups", "seq_lens"):
        getattr(out, k).update(getattr(mb, k))
    out.model_var_types[prefix] = mspec.name


def _bind_single_py_param(arg: ast.arg, mod_ctx: ModuleSmtContext, out: CollectedPyParams) -> None:
    if arg.annotation is None:
        out.unmodeled = arg.arg
        return
    inner_ann, is_opt = _unwrap_opt_type(arg.annotation)
    opt_var = _ir.SmtVar(name=f"__set_{arg.arg}", sort=_ir.SmtSort.BOOL) if is_opt else None
    if (spec := resolve_py_type_spec(inner_ann, mod_ctx.type_aliases)) is not None:
        if opt_var is not None:
            out.variables.append(_ir.SymbolicVar(name=f"__set_{arg.arg}", sort=_ir.SmtSort.BOOL))
            out.opt_exprs[arg.arg] = opt_var
        out.variables.append(_ir.SymbolicVar(name=arg.arg, sort=spec.sort))
        out.var_sorts[arg.arg] = spec.sort
        out.type_pres.extend(_ir.build_bound_exprs(arg.arg, spec))
        return
    if (mspec := mod_ctx.models.get(unwrap_instance_guarded_name(inner_ann) or "")) is None:
        out.unmodeled = arg.arg
        return
    _merge_model_param_into_collected(arg.arg, mspec, mod_ctx.models, opt_var, out)


@_g.jezz_callable
def collect_py_callable_params(
    ctx: GuardedCallableCtx,
    mod_ctx: Annotated[ModuleSmtContext, _g.InstanceGuard(ModuleSmtContext)],
) -> CollectedPyParams:
    """Collect scalar, optional, and frozen record parameter/receiver bindings for ``ctx``."""
    fn = ctx.node
    all_args = [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]
    out = CollectedPyParams()
    if ctx.enclosing_class is not None and all_args and all_args[0].arg in {"self", "cls"}:
        recv_name, all_args = all_args[0].arg, all_args[1:]
        if recv_name == "self" and (ms := mod_ctx.models.get(ctx.enclosing_class.name)):
            _merge_model_param_into_collected("self", ms, mod_ctx.models, None, out)
    for arg in all_args:
        _bind_single_py_param(arg, mod_ctx, out)
    return out


@_g.jezz_callable
def attach_py_return_signature(
    returns_ann: GuardedAstExpr | None,
    mod_ctx: Annotated[ModuleSmtContext, _g.InstanceGuard(ModuleSmtContext)],
    params: Annotated[CollectedPyParams, _g.InstanceGuard(CollectedPyParams)],
    *,
    enclosing_cls_name: _g.BoundedText = "",
) -> _ir.TypeBoundSpec | None:
    """Bind ``result`` or ``result.<field>`` symbolic projections from ``returns_ann``."""
    if (ret_spec := resolve_py_type_spec(returns_ann, mod_ctx.type_aliases)) is not None:
        params.variables.append(_ir.SymbolicVar(name="result", sort=ret_spec.sort))
        params.var_sorts["result"] = ret_spec.sort
        return ret_spec
    if returns_ann is None:
        return None
    ret_name = unwrap_instance_guarded_name(returns_ann) or ""
    if ret_name == "Self" and enclosing_cls_name:
        ret_name = enclosing_cls_name
    if (mspec := mod_ctx.models.get(ret_name)) is None:
        return None
    for fname, fspec in mspec.fields.items():
        if fspec.spec is not None:
            r_var = f"result__{fname}"
            params.variables.append(_ir.SymbolicVar(name=r_var, sort=fspec.spec.sort))
            params.field_exprs[f"result.{fname}"] = _ir.SmtVar(name=r_var, sort=fspec.spec.sort)
    return None
