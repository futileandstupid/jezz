"""Extended Python AST extraction for types, enums, regexes, models, and directives."""

import ast
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import Field

from jezz.codes.ast_utils import CallableContext, CommentToken, dotted_expr_name
from jezz.codes.polyglot_ir import (
    SupportedLanguage,
    collect_mutable_module_globals,
    is_pure_total_uf_body,
)
from jezz.codes.smt.ir import (
    BUILTIN_PYTHON_TYPE_SPECS,
    ContractObligation,
    SmtAssume,
    SmtBinary,
    SmtBinaryOp,
    SmtConstBool,
    SmtConstInt,
    SmtConstReal,
    SmtConstStr,
    SmtExpr,
    SmtRegexMatch,
    SmtReturn,
    SmtSort,
    SmtStmt,
    SmtUnary,
    SmtUnaryOp,
    SmtVar,
    SymbolicVar,
    TypeBoundSpec,
    build_bound_exprs,
    infer_smt_expr_sort,
    subst_smt_vars,
    to_bool_smt_expr,
)
from jezz.guards import (
    BoundedText,
    IdentifierStr,
    InstanceGuard,
    LineNumber,
    jezz_callable,
)

type GuardedAstModule = Annotated[ast.Module, InstanceGuard(ast.Module)]
type GuardedAstExpr = Annotated[ast.expr, InstanceGuard(ast.expr)]
type GuardedAstCall = Annotated[ast.Call, InstanceGuard(ast.Call)]
type GuardedAstStmt = Annotated[ast.stmt, InstanceGuard(ast.stmt)]
type GuardedAstFn = Annotated[
    ast.FunctionDef | ast.AsyncFunctionDef,
    InstanceGuard((ast.FunctionDef, ast.AsyncFunctionDef)),
]
type GuardedCallableCtx = Annotated[CallableContext, InstanceGuard(CallableContext)]
type BoundedModelName = Annotated[str, Field(min_length=1, max_length=256)]
type ExprLowerFn = Callable[[ast.expr], SmtExpr | None]

_PRINTABLE_GE32_PATTERN: Final[str] = r"^[^\x00-\x1f\x7f]*\Z"
_PRINTABLE_GT32_PATTERN: Final[str] = r"^[^\x00-\x20\x7f]*\Z"
_DIRECTIVE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:#|//+|/\*+|\*+)\s*@(requires|ensures)(?::\s*|\s+)(.+?)(?:\*/)?$"
)
_LOGICAL_NOT_RE: Final[re.Pattern[str]] = re.compile(r"(?<![=!<>])!(?!=)")

BUILTIN_ENUM_CONSTANTS: Final[Mapping[str, SmtExpr]] = MappingProxyType(
    {
        "PermitProfile.STANDARD": SmtConstStr(value="standard"),
        "PermitProfile.STRICT_INTERNAL": SmtConstStr(value="strict_internal"),
        "PromptCacheMode.OFF": SmtConstStr(value="off"),
        "PromptCacheMode.AUTO": SmtConstStr(value="auto"),
        "PromptCacheMode.PREFIX_ONLY": SmtConstStr(value="prefix_only"),
        "PromptCacheMode.TTL_5M": SmtConstStr(value="5m"),
        "PromptCacheMode.TTL_30M": SmtConstStr(value="30m"),
        "PromptCacheMode.TTL_1H": SmtConstStr(value="1h"),
        "PromptCacheMode.TTL_12H": SmtConstStr(value="12h"),
        "DiffBaseMode.GIT_REF": SmtConstStr(value="git_ref"),
        "DiffBaseMode.STAGED_INDEX": SmtConstStr(value="staged_index"),
        "DiffBaseMode.EXPLICIT_PATHS": SmtConstStr(value="explicit_paths"),
        "SupportedLanguage.PYTHON": SmtConstStr(value="python"),
        "SupportedLanguage.TYPESCRIPT": SmtConstStr(value="typescript"),
        "SupportedLanguage.RUST": SmtConstStr(value="rust"),
        "SupportedLanguage.GO": SmtConstStr(value="go"),
    }
)


@dataclass(frozen=True)
class ModelFieldSpec:
    """Scalar or bounded-map field metadata extracted from a Pydantic ``BaseModel``."""

    name: str
    spec: TypeBoundSpec | None = None
    optional: bool = False
    default_expr: SmtExpr | None = None
    dict_val_spec: TypeBoundSpec | None = None


@dataclass(frozen=True)
class ModelClassSpec:
    """Field table for an intra-module or built-in Pydantic ``BaseModel``."""

    name: str
    fields: Mapping[str, ModelFieldSpec]


@dataclass
class ModelParamBindings:
    """Accumulated symbolic variables, bounds, and attribute maps for ``BaseModel`` parameters."""

    sym_vars: list[SymbolicVar] = field(default_factory=list)
    pres: list[SmtExpr] = field(default_factory=list)
    field_exprs: dict[str, SmtExpr] = field(default_factory=dict)
    opt_exprs: dict[str, SmtExpr] = field(default_factory=dict)
    dict_lookups: dict[str, tuple[SmtExpr, SmtExpr]] = field(default_factory=dict)


@dataclass
class CollectedPyParams:
    """Symbolic parameter, receiver, and return-projection bindings for a Python callable."""

    variables: list[SymbolicVar] = field(default_factory=list)
    var_sorts: dict[str, SmtSort] = field(default_factory=dict)
    type_pres: list[SmtExpr] = field(default_factory=list)
    field_exprs: dict[str, SmtExpr] = field(default_factory=dict)
    opt_exprs: dict[str, SmtExpr] = field(default_factory=dict)
    dict_lookups: dict[str, tuple[SmtExpr, SmtExpr]] = field(default_factory=dict)
    model_var_types: dict[str, str] = field(default_factory=dict)
    unmodeled: str = ""


@dataclass
class ModuleSmtContext:
    """Module-scoped type aliases, constants, regexes, models, and pure helper signatures."""

    type_aliases: dict[str, TypeBoundSpec] = field(default_factory=dict)
    constants: dict[str, SmtExpr] = field(default_factory=lambda: dict(BUILTIN_ENUM_CONSTANTS))
    regex_constants: dict[str, str] = field(default_factory=dict)
    str_tuples: dict[str, tuple[str, ...]] = field(default_factory=dict)
    models: dict[str, ModelClassSpec] = field(default_factory=dict)
    total_fn_sorts: dict[str, SmtSort] = field(default_factory=dict)
    total_fn_arities: dict[str, int] = field(default_factory=dict)


BUILTIN_MODEL_SPECS: Final[Mapping[str, ModelClassSpec]] = MappingProxyType(
    {
        "RequestUsage": ModelClassSpec(
            name="RequestUsage",
            fields=MappingProxyType(
                {
                    k: ModelFieldSpec(
                        name=k,
                        spec=BUILTIN_PYTHON_TYPE_SPECS["NonNegativeInt"],
                        default_expr=SmtConstInt(value=0),
                    )
                    for k in (
                        "input_tokens",
                        "output_tokens",
                        "cache_read_tokens",
                        "cache_write_tokens",
                    )
                }
            ),
        )
    }
)


@jezz_callable
def normalize_directive_syntax(raw: BoundedText) -> BoundedText:
    """Normalize polyglot ``&&``, ``||``, ``!``, ``===``, and boolean literals into Python."""
    flat = " ".join(raw.splitlines())
    step = flat.replace("&&", " and ").replace("||", " or ")
    step = step.replace("===", "==").replace("!==", "!=")
    step = re.sub(r"\btrue\b", "True", step)
    step = re.sub(r"\bfalse\b", "False", step)
    return _LOGICAL_NOT_RE.sub(" not ", step)[:65_536]


def _consume_directive_line(raw_line: str, reqs: list[str], ens: list[str]) -> None:
    match = _DIRECTIVE_RE.match(raw_line.strip())
    if match is not None:
        (reqs if match.group(1) == "requires" else ens).append(match.group(2).strip()[:2048])


@jezz_callable
def extract_comment_directives(
    comments: Annotated[Sequence[CommentToken], Field(max_length=100_000)],
    start_line: LineNumber,
    end_line: LineNumber,
) -> tuple[tuple[BoundedText, ...], tuple[BoundedText, ...]]:
    """Extract ``(@requires, @ensures)`` expressions attached above or inside a symbol."""
    reqs: list[str] = []
    ens: list[str] = []
    window_start = max(1, start_line - 6)
    for tok in comments:
        if tok.line + tok.text.count("\n") < window_start or tok.line > end_line:
            continue
        for raw_line in tok.text.splitlines():
            _consume_directive_line(raw_line, reqs, ens)
    return tuple(reqs), tuple(ens)


def _eval_pow_literal(node: ast.BinOp, max_depth: int) -> int | None:
    base = extract_numeric_literal(node.left, max_depth=max_depth - 1)
    exp = extract_numeric_literal(node.right, max_depth=max_depth - 1)
    if not (isinstance(base, int) and isinstance(exp, int) and 0 <= exp <= 18):
        return None
    val = int(base**exp)
    return val if -(10**18) <= val <= 10**18 else None


@jezz_callable
def extract_numeric_literal(
    node: GuardedAstExpr,
    *,
    max_depth: Annotated[int, Field(ge=0, le=32)] = 16,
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


@jezz_callable
def apply_field_call_kwargs(base: TypeBoundSpec, call: GuardedAstCall) -> TypeBoundSpec:
    """Refine ``base`` with numeric/length constraints from a Pydantic ``Field(...)`` call."""
    kw_vals: dict[str, int | float] = {}
    for kw in call.keywords:
        if kw.arg is not None:
            lit = extract_numeric_literal(kw.value)
            if lit is not None:
                kw_vals[kw.arg] = lit
    if not kw_vals:
        return base
    min_l, max_l = kw_vals.get("min_length"), kw_vals.get("max_length")
    return TypeBoundSpec(
        sort=base.sort,
        gt=kw_vals.get("gt", base.gt),
        ge=kw_vals.get("ge", base.ge),
        lt=kw_vals.get("lt", base.lt),
        le=kw_vals.get("le", base.le),
        min_len=int(min_l) if min_l is not None else base.min_len,
        max_len=int(max_l) if max_l is not None else base.max_len,
        enum_values=base.enum_values,
        has_explicit_bound=True,
    )


def _resolve_annotated_subscript(
    slice_node: ast.expr, aliases: Mapping[str, TypeBoundSpec], max_depth: int
) -> TypeBoundSpec | None:
    if max_depth <= 0 or not isinstance(slice_node, ast.Tuple) or not slice_node.elts:
        return None
    base = resolve_py_type_spec(slice_node.elts[0], aliases, max_depth=max_depth - 1)
    if base is None:
        return None
    cur = base
    for meta in slice_node.elts[1:]:
        if isinstance(meta, ast.Call) and dotted_expr_name(meta.func).endswith("Field"):
            cur = apply_field_call_kwargs(cur, meta)
    return cur


@jezz_callable
def resolve_py_type_spec(
    ann: GuardedAstExpr | None,
    aliases: Annotated[Mapping[IdentifierStr, TypeBoundSpec], Field(max_length=512)],
    *,
    max_depth: Annotated[int, Field(ge=0, le=32)] = 16,
) -> TypeBoundSpec | None:
    """Resolve a Python scalar or ``Annotated[T, Field(...)]`` AST node into ``TypeBoundSpec``."""
    if max_depth <= 0 or ann is None or isinstance(ann, ast.BinOp):
        return None
    if isinstance(ann, ast.Subscript):
        head = dotted_expr_name(ann.value).rsplit(".", maxsplit=1)[-1]
        return (
            _resolve_annotated_subscript(ann.slice, aliases, max_depth - 1)
            if head == "Annotated"
            else None
        )
    tail = dotted_expr_name(ann).rsplit(".", maxsplit=1)[-1]
    return aliases.get(tail) or BUILTIN_PYTHON_TYPE_SPECS.get(tail)


@jezz_callable
def unwrap_optional_type_node(ann: GuardedAstExpr) -> tuple[ast.expr, bool]:
    """Unwrap ``T | None`` into ``(T, True)``, else return ``(ann, False)``."""
    if not isinstance(ann, ast.BinOp) or not isinstance(ann.op, ast.BitOr):
        return ann, False
    if isinstance(ann.right, ast.Constant) and ann.right.value is None:
        return ann.left, True
    if isinstance(ann.left, ast.Constant) and ann.left.value is None:
        return ann.right, True
    return ann, False


@jezz_callable
def unwrap_instance_guarded_name(ann: GuardedAstExpr) -> BoundedModelName | None:
    """Extract ``Cls`` name from ``Cls`` or ``Annotated[Cls, InstanceGuard(...)]``."""
    target: ast.expr = ann
    if isinstance(ann, ast.Subscript):
        head = dotted_expr_name(ann.value).rsplit(".", maxsplit=1)[-1]
        if head == "Annotated" and isinstance(ann.slice, ast.Tuple) and ann.slice.elts:
            target = ann.slice.elts[0]
    tail = dotted_expr_name(target).rsplit(".", maxsplit=1)[-1]
    return tail if tail and tail.isidentifier() else None


@jezz_callable
def extract_assign_name_val(stmt: GuardedAstStmt) -> tuple[IdentifierStr, ast.expr] | None:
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


@jezz_callable
def is_docstring_stmt(stmt: GuardedAstStmt) -> bool:
    """Return True iff ``stmt`` is a standalone string-literal expression."""
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


@jezz_callable
def is_final_or_upper_const(stmt: GuardedAstStmt, target_name: IdentifierStr) -> bool:
    """Return True iff ``stmt`` declares an uppercase or ``Final[...]`` module constant."""
    if target_name.isupper():
        return True
    if not isinstance(stmt, ast.AnnAssign):
        return False
    ann = stmt.annotation.value if isinstance(stmt.annotation, ast.Subscript) else stmt.annotation
    return dotted_expr_name(ann).rsplit(".", maxsplit=1)[-1] == "Final"


def _collect_strenum_class(cls_node: ast.ClassDef, ctx: ModuleSmtContext) -> None:
    if "StrEnum" not in {dotted_expr_name(b).rsplit(".", maxsplit=1)[-1] for b in cls_node.bases}:
        return
    values: list[str] = []
    for st in cls_node.body:
        pair = extract_assign_name_val(st)
        if pair is None or pair[0].startswith("_"):
            continue
        if isinstance(pair[1], ast.Constant) and isinstance(pair[1].value, str):
            values.append(pair[1].value)
            ctx.constants[f"{cls_node.name}.{pair[0]}"] = SmtConstStr(value=pair[1].value)
    if values:
        ctx.type_aliases[cls_node.name] = TypeBoundSpec(
            sort=SmtSort.STRING, enum_values=tuple(values)
        )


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
    out: list[str] = []
    for item in elts:
        if not (isinstance(item, ast.Constant) and isinstance(item.value, str)):
            return None
        out.append(item.value)
    return tuple(out)


def _const_or_ref_expr(node: ast.expr | None, constants: Mapping[str, SmtExpr]) -> SmtExpr | None:
    if node is None:
        return None
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return SmtConstBool(value=node.value)
        if isinstance(node.value, int) and -(10**18) <= node.value <= 10**18:
            return SmtConstInt(value=node.value)
        if isinstance(node.value, float):
            return SmtConstReal(value=node.value)
        return SmtConstStr(value=node.value[:65_536]) if isinstance(node.value, str) else None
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


def _extract_model_field_spec(st: ast.stmt, ctx: ModuleSmtContext) -> ModelFieldSpec | None:
    if not isinstance(st, ast.AnnAssign) or not isinstance(st.target, ast.Name):
        return None
    fname = st.target.id
    if fname == "model_config" or fname.startswith("_"):
        return None
    inner_ann, is_opt = unwrap_optional_type_node(st.annotation)
    resolved = resolve_py_type_spec(inner_ann, ctx.type_aliases)
    if resolved is not None:
        if isinstance(st.value, ast.Call) and dotted_expr_name(st.value.func).endswith("Field"):
            resolved = apply_field_call_kwargs(resolved, st.value)
        def_expr = _const_or_ref_expr(st.value, ctx.constants)
        return ModelFieldSpec(name=fname, spec=resolved, optional=is_opt, default_expr=def_expr)
    val_ann = _extract_dict_value_ann(inner_ann)
    val_spec = resolve_py_type_spec(val_ann, ctx.type_aliases) if val_ann is not None else None
    return ModelFieldSpec(name=fname, dict_val_spec=val_spec) if val_spec is not None else None


@jezz_callable
def register_model_class_spec(
    cls_node: Annotated[ast.ClassDef, InstanceGuard(ast.ClassDef)],
    ctx: Annotated[ModuleSmtContext, InstanceGuard(ModuleSmtContext)],
) -> None:
    """Extract scalar and bounded-dict field specs from a ``BaseModel`` class definition."""
    if "BaseModel" not in {dotted_expr_name(b).rsplit(".", maxsplit=1)[-1] for b in cls_node.bases}:
        return
    fields = {
        fs.name: fs
        for st in cls_node.body
        if (fs := _extract_model_field_spec(st, ctx)) is not None
    }
    if fields:
        ctx.models[cls_node.name] = ModelClassSpec(name=cls_node.name, fields=fields)


def _extract_single_model_field(
    stmt: ast.stmt, aliases: Mapping[str, TypeBoundSpec]
) -> tuple[SymbolicVar, tuple[SmtExpr, ...], bool] | None:
    if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
        return None
    fname = stmt.target.id
    if fname == "model_config" or fname.startswith("_"):
        return None
    spec = resolve_py_type_spec(stmt.annotation, aliases)
    if spec is None:
        return None
    if isinstance(stmt.value, ast.Call) and dotted_expr_name(stmt.value.func).endswith("Field"):
        spec = apply_field_call_kwargs(spec, stmt.value)
    exprs = build_bound_exprs(fname, spec)
    return (
        (SymbolicVar(name=fname, sort=spec.sort), exprs, spec.has_explicit_bound) if exprs else None
    )


@jezz_callable
def extract_pydantic_schema_obligation(
    file_path: IdentifierStr,
    cls_node: Annotated[ast.ClassDef, InstanceGuard(ast.ClassDef)],
    aliases: Annotated[Mapping[IdentifierStr, TypeBoundSpec], Field(max_length=512)],
) -> ContractObligation | None:
    """Extract a ``SCHEMA_NON_VACUOUS`` domain obligation from a Pydantic ``BaseModel`` class."""
    if "BaseModel" not in {dotted_expr_name(b).rsplit(".", maxsplit=1)[-1] for b in cls_node.bases}:
        return None
    vars_out: list[SymbolicVar] = []
    bounds_out: list[SmtExpr] = []
    has_explicit = False
    for stmt in cls_node.body:
        extracted = _extract_single_model_field(stmt, aliases)
        if extracted is not None:
            vars_out.append(extracted[0])
            bounds_out.extend(extracted[1])
            has_explicit = has_explicit or extracted[2]
    if not (has_explicit and bounds_out):
        return None
    return ContractObligation(
        obligation_id=f"{file_path}::{cls_node.name}",
        file_path=file_path,
        line=max(1, cls_node.lineno),
        language=SupportedLanguage.PYTHON,
        symbol=cls_node.name,
        is_schema_obligation=True,
        variables=tuple(vars_out),
        preconditions=tuple(bounds_out),
        postconditions=(),
        body_stmts=None,
        opaque_reason="Schema domain bounds satisfiable (non-vacuous).",
    )


def _collect_total_fn_signature(
    fn_node: ast.FunctionDef,
    ctx: ModuleSmtContext,
    mutable_globals: frozenset[str],
) -> None:
    if fn_node.returns is None or not is_pure_total_uf_body(
        fn_node, mutable_globals, frozenset(ctx.total_fn_sorts)
    ):
        return
    ret_tail = dotted_expr_name(fn_node.returns).rsplit(".", maxsplit=1)[-1]
    spec = ctx.type_aliases.get(ret_tail) or BUILTIN_PYTHON_TYPE_SPECS.get(ret_tail)
    if spec is not None and spec.sort in {SmtSort.BOOL, SmtSort.STRING}:
        ctx.total_fn_sorts[fn_node.name] = spec.sort
        ctx.total_fn_arities[fn_node.name] = len(fn_node.args.posonlyargs) + len(fn_node.args.args)


def _collect_pattern_or_tuple_stmt(stmt: ast.stmt, ctx: ModuleSmtContext) -> None:
    pair = extract_assign_name_val(stmt)
    if pair is None:
        return
    pat = _extract_re_compile_pattern(pair[1])
    if pat is not None:
        ctx.regex_constants[pair[0]] = pat
        return
    tup = _extract_str_collection_const(pair[1])
    if tup is not None:
        ctx.str_tuples[pair[0]] = tup


@jezz_callable
def populate_module_patterns_and_enums(
    tree: GuardedAstModule,
    ctx: Annotated[ModuleSmtContext, InstanceGuard(ModuleSmtContext)],
) -> None:
    """Populate ``StrEnum`` domains, type aliases, ``re.compile`` patterns, and total signatures."""
    ctx.models.update(BUILTIN_MODEL_SPECS)
    mut_globals = collect_mutable_module_globals(tree)
    for stmt in tree.body:
        if isinstance(stmt, ast.ClassDef):
            _collect_strenum_class(stmt, ctx)
        elif isinstance(stmt, ast.TypeAlias):
            spec = resolve_py_type_spec(stmt.value, ctx.type_aliases)
            if spec is not None:
                ctx.type_aliases[stmt.name.id] = spec
        else:
            _collect_pattern_or_tuple_stmt(stmt, ctx)
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef):
            _collect_total_fn_signature(stmt, ctx, mut_globals)


def _match_ord_bound(comp: ast.Compare, ch_name: str) -> int | None:
    if len(comp.ops) != 1 or len(comp.comparators) != 1:
        return None
    if not (
        isinstance(comp.left, ast.Call)
        and dotted_expr_name(comp.left.func) == "ord"
        and len(comp.left.args) == 1
        and isinstance(comp.left.args[0], ast.Name)
        and comp.left.args[0].id == ch_name
    ):
        return None
    rhs = comp.comparators[0]
    if not (isinstance(rhs, ast.Constant) and isinstance(rhs.value, int)):
        return None
    if isinstance(comp.ops[0], ast.Lt) and rhs.value == 32:
        return 31
    if isinstance(comp.ops[0], ast.LtE) and rhs.value == 32:
        return 32
    return 127 if (isinstance(comp.ops[0], ast.Eq) and rhs.value == 127) else None


def _lower_ord_control_any(elt: ast.expr, ch_name: str, iter_expr: SmtExpr) -> SmtExpr | None:
    if not (isinstance(elt, ast.BoolOp) and isinstance(elt.op, ast.Or) and len(elt.values) == 2):
        return None
    b0 = (
        _match_ord_bound(elt.values[0], ch_name) if isinstance(elt.values[0], ast.Compare) else None
    )
    b1 = (
        _match_ord_bound(elt.values[1], ch_name) if isinstance(elt.values[1], ast.Compare) else None
    )
    if {b0, b1} == {31, 127}:
        pat = _PRINTABLE_GE32_PATTERN
    elif {b0, b1} == {32, 127}:
        pat = _PRINTABLE_GT32_PATTERN
    else:
        return None
    return SmtUnary(
        op=SmtUnaryOp.NOT,
        operand=SmtRegexMatch(operand=iter_expr, pattern=pat, fullmatch=True),
    )


def _lower_tuple_contains_any(
    elt: ast.expr,
    tok_name: str,
    tokens: Sequence[str],
    expr_lowerer: ExprLowerFn,
) -> SmtExpr | None:
    if not (
        isinstance(elt, ast.Compare)
        and len(elt.ops) == 1
        and len(elt.comparators) == 1
        and isinstance(elt.ops[0], ast.In)
        and isinstance(elt.left, ast.Name)
        and elt.left.id == tok_name
    ):
        return None
    haystack = expr_lowerer(elt.comparators[0])
    if haystack is None:
        return None
    clauses = [
        SmtBinary(op=SmtBinaryOp.STR_CONTAINS, left=haystack, right=SmtConstStr(value=t))
        for t in tokens
    ]
    acc: SmtExpr = clauses[0]
    for nxt in clauses[1:]:
        acc = SmtBinary(op=SmtBinaryOp.OR, left=acc, right=nxt)
    return acc


@jezz_callable
def lower_bounded_any_call(
    call: GuardedAstCall,
    str_tuples: Annotated[Mapping[IdentifierStr, tuple[str, ...]], Field(max_length=256)],
    expr_lowerer: ExprLowerFn,
) -> SmtExpr | None:
    """Lower ``any(tok in s for tok in CONST)`` and control-char ``any(...)`` into ``QF_SLIA``."""
    if len(call.args) != 1 or call.keywords:
        return None
    gen = call.args[0]
    if not isinstance(gen, ast.GeneratorExp) or len(gen.generators) != 1:
        return None
    comp = gen.generators[0]
    if comp.ifs or not isinstance(comp.target, ast.Name):
        return None
    var_name = comp.target.id
    if isinstance(comp.iter, ast.Name) and comp.iter.id in str_tuples:
        tup_res = _lower_tuple_contains_any(
            gen.elt, var_name, str_tuples[comp.iter.id], expr_lowerer
        )
        if tup_res is not None:
            return tup_res
    iter_low = expr_lowerer(comp.iter)
    return _lower_ord_control_any(gen.elt, var_name, iter_low) if iter_low is not None else None


def _is_maxsplit_one_call(call: ast.Call) -> str | None:
    if not (isinstance(call.func, ast.Attribute) and call.func.attr == "split" and call.args):
        return None
    sep_arg = call.args[0]
    if not (isinstance(sep_arg, ast.Constant) and isinstance(sep_arg.value, str) and sep_arg.value):
        return None
    pos_one = (
        len(call.args) == 2
        and not call.keywords
        and isinstance(call.args[1], ast.Constant)
        and call.args[1].value == 1
    )
    kw_one = (
        len(call.args) == 1
        and len(call.keywords) == 1
        and call.keywords[0].arg == "maxsplit"
        and isinstance(call.keywords[0].value, ast.Constant)
        and call.keywords[0].value.value == 1
    )
    return sep_arg.value if (pos_one or kw_one) else None


@jezz_callable
def match_maxsplit1_assign(
    stmt: GuardedAstStmt,
) -> tuple[IdentifierStr, IdentifierStr, ast.expr, BoundedModelName] | None:
    """Match ``a, b = expr.split(sep, maxsplit=1)`` and return ``(a, b, expr, sep)``."""
    if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
        return None
    tgt = stmt.targets[0]
    if not (isinstance(tgt, ast.Tuple) and len(tgt.elts) == 2 and isinstance(stmt.value, ast.Call)):
        return None
    e0, e1 = tgt.elts
    sep = _is_maxsplit_one_call(stmt.value)
    if sep is None or not (isinstance(e0, ast.Name) and isinstance(e1, ast.Name)):
        return None
    assert isinstance(stmt.value.func, ast.Attribute)
    return e0.id, e1.id, stmt.value.func.value, sep[:256]


@jezz_callable
def match_char_split_assign(
    stmt: GuardedAstStmt,
) -> tuple[IdentifierStr, ast.expr, Annotated[str, Field(min_length=1, max_length=1)]] | None:
    """Match ``segments = expr.split('/')`` and return ``(segments, expr, sep_char)``."""
    pair = extract_assign_name_val(stmt)
    if pair is None or not isinstance(pair[1], ast.Call):
        return None
    call = pair[1]
    if not (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "split"
        and len(call.args) == 1
        and not call.keywords
    ):
        return None
    sep_arg = call.args[0]
    if not (isinstance(sep_arg, ast.Constant) and isinstance(sep_arg.value, str)):
        return None
    return (pair[0], call.func.value, sep_arg.value) if len(sep_arg.value) == 1 else None


def _resolve_ctor_field_value(
    fspec: ModelFieldSpec, explicit: Mapping[str, SmtExpr]
) -> tuple[SmtExpr | None, bool]:
    if fspec.name in explicit:
        return explicit[fspec.name], True
    if fspec.default_expr is not None:
        return fspec.default_expr, True
    return (None, True) if fspec.optional else (None, False)


def _extract_ctor_kwargs(
    call: ast.Call, mspec: ModelClassSpec, expr_lowerer: ExprLowerFn
) -> dict[str, SmtExpr] | None:
    if call.args:
        return None
    explicit: dict[str, SmtExpr] = {}
    for kw in call.keywords:
        if kw.arg is None or kw.arg not in mspec.fields:
            return None
        low = expr_lowerer(kw.value)
        if low is None:
            return None
        explicit[kw.arg] = low
    return explicit


def _append_field_assumes(
    fname: str, spec: TypeBoundSpec, chosen: SmtExpr, assumes: list[SmtStmt]
) -> None:
    for b_expr in build_bound_exprs(fname, spec):
        sub_b = subst_smt_vars(b_expr, {fname: chosen})
        if sub_b is not None:
            assumes.append(SmtAssume(cond=sub_b))


@jezz_callable
def build_model_ctor_return_stmts(
    call: GuardedAstCall,
    models: Annotated[Mapping[IdentifierStr, ModelClassSpec], Field(max_length=256)],
    expr_lowerer: ExprLowerFn,
) -> tuple[SmtStmt, ...] | None:
    """Lower ``return ModelCls(k=v, ...)`` into field-bound ``SmtAssume``s plus ``SmtReturn``."""
    mspec = models.get(dotted_expr_name(call.func).rsplit(".", maxsplit=1)[-1])
    if mspec is None:
        return None
    explicit = _extract_ctor_kwargs(call, mspec, expr_lowerer)
    if explicit is None:
        return None
    fields_out: dict[str, SmtExpr] = {}
    assumes: list[SmtStmt] = []
    for fname, fspec in mspec.fields.items():
        if fspec.spec is None:
            continue
        chosen, ok = _resolve_ctor_field_value(fspec, explicit)
        if not ok:
            return None
        if chosen is not None:
            fields_out[fname] = chosen
            _append_field_assumes(fname, fspec.spec, chosen, assumes)
    return (*assumes, SmtReturn(value=SmtConstBool(value=True), fields=fields_out))


@jezz_callable
def is_pure_raise_guard_body(
    body: Annotated[Sequence[GuardedAstStmt], Field(min_length=1, max_length=16)],
) -> bool:
    """Return True iff ``body`` consists solely of local message bindings ending in ``raise``."""
    return isinstance(body[-1], ast.Raise) and all(
        extract_assign_name_val(st) is not None for st in body[:-1]
    )


@jezz_callable
def extract_leading_raise_preconditions(
    stmts: Annotated[Sequence[GuardedAstStmt], Field(max_length=512)],
    expr_lowerer: ExprLowerFn,
) -> tuple[SmtExpr, ...]:
    """Extract negated conditions from leading ``if cond: raise ...`` validation guards."""
    extracted: list[SmtExpr] = []
    for stmt in stmts:
        if is_docstring_stmt(stmt):
            continue
        if not (
            isinstance(stmt, ast.If)
            and not stmt.orelse
            and stmt.body
            and is_pure_raise_guard_body(stmt.body)
        ):
            break
        cond = expr_lowerer(stmt.test)
        if cond is None:
            break
        extracted.append(
            SmtUnary(op=SmtUnaryOp.NOT, operand=to_bool_smt_expr(cond, infer_smt_expr_sort(cond)))
        )
    return tuple(extracted)


@jezz_callable
def extract_fn_defaults(fn: GuardedAstFn, expr_lowerer: ExprLowerFn) -> dict[str, SmtExpr] | None:
    """Lower positional and keyword-only default argument AST nodes into ``SmtExpr``s."""
    defaults: dict[str, SmtExpr] = {}
    pos_args = [*fn.args.posonlyargs, *fn.args.args]
    offset = len(pos_args) - len(fn.args.defaults)
    for arg_node, def_node in zip(pos_args[offset:], fn.args.defaults, strict=True):
        low = expr_lowerer(def_node)
        if low is None:
            return None
        defaults[arg_node.arg] = low
    for kw_arg, kw_def in zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True):
        if kw_def is not None:
            low = expr_lowerer(kw_def)
            if low is None:
                return None
            defaults[kw_arg.arg] = low
    return defaults


def _bind_scalar_model_field(
    vname: str,
    dotted_key: str,
    fspec: ModelFieldSpec,
    parent_opt_expr: SmtExpr | None,
    out: ModelParamBindings,
) -> None:
    if fspec.spec is None:
        return
    out.sym_vars.append(SymbolicVar(name=vname, sort=fspec.spec.sort))
    out.pres.extend(build_bound_exprs(vname, fspec.spec))
    out.field_exprs[dotted_key] = SmtVar(name=vname, sort=fspec.spec.sort)
    if fspec.optional:
        set_name = f"__set_{vname}"
        out.sym_vars.append(SymbolicVar(name=set_name, sort=SmtSort.BOOL))
        f_set: SmtExpr = SmtVar(name=set_name, sort=SmtSort.BOOL)
        out.opt_exprs[dotted_key] = (
            f_set
            if parent_opt_expr is None
            else SmtBinary(op=SmtBinaryOp.AND, left=parent_opt_expr, right=f_set)
        )
        return
    if parent_opt_expr is not None:
        out.opt_exprs[dotted_key] = parent_opt_expr


@jezz_callable
def collect_model_param_bindings(
    prefix: IdentifierStr,
    model_spec: Annotated[ModelClassSpec, InstanceGuard(ModelClassSpec)],
    *,
    parent_opt_expr: SmtExpr | None = None,
) -> ModelParamBindings:
    """Create symbolic field, optionality, and bounded-map bindings for ``prefix: ModelCls``."""
    out = ModelParamBindings()
    for fname, fspec in model_spec.fields.items():
        vname, dotted_key = f"{prefix}__{fname}", f"{prefix}.{fname}"
        if fspec.spec is not None:
            _bind_scalar_model_field(vname, dotted_key, fspec, parent_opt_expr, out)
        elif fspec.dict_val_spec is not None:
            has_name, val_name = f"__has_{vname}", f"{vname}__val"
            out.sym_vars.append(SymbolicVar(name=has_name, sort=SmtSort.BOOL))
            out.sym_vars.append(SymbolicVar(name=val_name, sort=fspec.dict_val_spec.sort))
            out.pres.extend(build_bound_exprs(val_name, fspec.dict_val_spec))
            out.dict_lookups[dotted_key] = (
                SmtVar(name=has_name, sort=SmtSort.BOOL),
                SmtVar(name=val_name, sort=fspec.dict_val_spec.sort),
            )
    return out


def _merge_model_param_into_collected(
    prefix: str, mspec: ModelClassSpec, opt_var_expr: SmtExpr | None, out: CollectedPyParams
) -> None:
    if opt_var_expr is not None:
        out.variables.append(SymbolicVar(name=f"__set_{prefix}", sort=SmtSort.BOOL))
        out.opt_exprs[prefix] = opt_var_expr
    mb = collect_model_param_bindings(prefix, mspec, parent_opt_expr=opt_var_expr)
    out.variables.extend(mb.sym_vars)
    out.type_pres.extend(mb.pres)
    out.field_exprs.update(mb.field_exprs)
    out.opt_exprs.update(mb.opt_exprs)
    out.dict_lookups.update(mb.dict_lookups)
    out.model_var_types[prefix] = mspec.name


def _bind_single_py_param(arg: ast.arg, mod_ctx: ModuleSmtContext, out: CollectedPyParams) -> None:
    if arg.annotation is None:
        out.unmodeled = arg.arg
        return
    inner_ann, is_opt = unwrap_optional_type_node(arg.annotation)
    opt_var = SmtVar(name=f"__set_{arg.arg}", sort=SmtSort.BOOL) if is_opt else None
    spec = resolve_py_type_spec(inner_ann, mod_ctx.type_aliases)
    if spec is not None:
        if opt_var is not None:
            out.variables.append(SymbolicVar(name=f"__set_{arg.arg}", sort=SmtSort.BOOL))
            out.opt_exprs[arg.arg] = opt_var
        out.variables.append(SymbolicVar(name=arg.arg, sort=spec.sort))
        out.var_sorts[arg.arg] = spec.sort
        out.type_pres.extend(build_bound_exprs(arg.arg, spec))
        return
    mspec = mod_ctx.models.get(unwrap_instance_guarded_name(inner_ann) or "")
    if mspec is None:
        out.unmodeled = arg.arg
        return
    _merge_model_param_into_collected(arg.arg, mspec, opt_var, out)


@jezz_callable
def collect_py_callable_params(
    ctx: GuardedCallableCtx,
    mod_ctx: Annotated[ModuleSmtContext, InstanceGuard(ModuleSmtContext)],
) -> CollectedPyParams:
    """Collect scalar, optional, and ``BaseModel`` parameter/receiver bindings for ``ctx``."""
    fn = ctx.node
    all_args = [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]
    out = CollectedPyParams()
    if ctx.enclosing_class is not None and all_args and all_args[0].arg in {"self", "cls"}:
        recv_name = all_args[0].arg
        all_args = all_args[1:]
        mspec = mod_ctx.models.get(ctx.enclosing_class.name)
        if mspec is not None and recv_name == "self":
            _merge_model_param_into_collected("self", mspec, None, out)
    for arg in all_args:
        _bind_single_py_param(arg, mod_ctx, out)
    return out


@jezz_callable
def attach_py_return_signature(
    returns_ann: GuardedAstExpr | None,
    mod_ctx: Annotated[ModuleSmtContext, InstanceGuard(ModuleSmtContext)],
    params: Annotated[CollectedPyParams, InstanceGuard(CollectedPyParams)],
) -> TypeBoundSpec | None:
    """Bind ``result`` or ``result.<field>`` symbolic projections from ``returns_ann``."""
    ret_spec = resolve_py_type_spec(returns_ann, mod_ctx.type_aliases)
    if ret_spec is not None:
        params.variables.append(SymbolicVar(name="result", sort=ret_spec.sort))
        params.var_sorts["result"] = ret_spec.sort
        return ret_spec
    if returns_ann is None:
        return None
    mspec = mod_ctx.models.get(unwrap_instance_guarded_name(returns_ann) or "")
    if mspec is None:
        return None
    for fname, fspec in mspec.fields.items():
        if fspec.spec is not None:
            r_var = f"result__{fname}"
            params.variables.append(SymbolicVar(name=r_var, sort=fspec.spec.sort))
            params.field_exprs[f"result.{fname}"] = SmtVar(name=r_var, sort=fspec.spec.sort)
    return None
