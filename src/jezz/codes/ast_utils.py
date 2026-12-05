"""Shared Python AST and lexical tokenization utilities for Building Code inspectors."""

import ast
import io
import tokenize
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, BeforeValidator, Field

from jezz.codes.complexity import (
    DANGEROUS_DYNAMIC_ATTR_MODULES,
    TRACKED_BARE_BUILTINS,
    TRACKED_MODULE_ROOTS,
    ContainerBindingSnapshot,
    collect_local_shadowed_names,
    collect_python_container_bindings,
    eval_python_const_str,
    extract_dict_expr_entries,
    iter_python_scope_nodes,
    merge_scoped_container_bindings,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    BoundedText,
    ColumnOffset,
    IdentifierStr,
    InstanceGuard,
    LineNumber,
    LoopBudget,
    RecursionBudget,
    SourceCodeText,
    jezz_callable,
    jezz_generator,
)

_MAX_SCOPE_WALK: Final[int] = 100_000
_MAX_COLLECTOR_DEPTH: Final[int] = 200
_MEMBER_CONTAINERS: Final[frozenset[str]] = frozenset(
    {"packages", "apps", "crates", "libs", "services"}
)


def _is_utf8_scalar_str(val: str) -> bool:
    return val.isascii() or not any(0xD800 <= ord(ch) <= 0xDFFF for ch in val)


def _scrub_lone_surrogates(val: object) -> object:
    return (
        val.encode("utf-8", errors="backslashreplace").decode("utf-8")
        if isinstance(val, str) and not _is_utf8_scalar_str(val)
        else val
    )


_SURROGATE_SAFE: Final[BeforeValidator] = BeforeValidator(_scrub_lone_surrogates)


class SourceSpan(BaseModel):
    """Exact file, line, column, and symbol citation for an inspection finding."""

    model_config = STRICT_FROZEN_CONFIG

    file_path: IdentifierStr
    line: LineNumber = 1
    column: ColumnOffset = 0
    symbol: Annotated[str, _SURROGATE_SAFE, Field(max_length=256)] = ""


class CommentToken(BaseModel):
    """A single lexical Python comment token with 1-based line and 0-based column."""

    model_config = STRICT_FROZEN_CONFIG

    line: LineNumber
    column: ColumnOffset
    text: Annotated[str, _SURROGATE_SAFE, Field(max_length=65_536)]


class RawDiscrepancy(BaseModel):
    """Pre-variance discrepancy emitted by a rule evaluator."""

    model_config = STRICT_FROZEN_CONFIG

    code_id: IdentifierStr
    location: SourceSpan
    message: Annotated[str, _SURROGATE_SAFE, Field(min_length=1, max_length=1024)]
    remediation: Annotated[str, _SURROGATE_SAFE, Field(min_length=1, max_length=1024)]


@dataclass(frozen=True)
class CallableContext:
    """AST function/method node paired with lexical scope metadata."""

    node: ast.FunctionDef | ast.AsyncFunctionDef
    qualname: str
    enclosing_class: ast.ClassDef | None
    in_type_checking: bool
    local_nodes: tuple[ast.AST, ...] = ()


@dataclass(frozen=True)
class PartialSpec:
    """Pre-applied positional and keyword AST arguments from ``functools.partial``."""

    target_callee: str
    args: tuple[ast.expr, ...] = ()
    keywords: tuple[ast.keyword, ...] = ()


type _ScopedCtx = tuple[tuple[ast.AST, ...], ContainerBindingSnapshot, Mapping[str, str]]


@dataclass(frozen=True)
class PythonUnitBindings:
    """Pre-indexed module symbol aliases, constant bindings, and resolved call targets."""

    sym_aliases: Mapping[str, str] = MappingProxyType({})
    str_vars: Mapping[str, str] = MappingProxyType({})
    dict_vars: Mapping[str, Mapping[str, ast.expr]] = MappingProxyType({})
    seq_vars: Mapping[str, tuple[ast.expr, ...]] = MappingProxyType({})
    call_callees: Mapping[int, str] = MappingProxyType({})
    partial_vars: Mapping[str, PartialSpec] = MappingProxyType({})
    partial_calls: Mapping[int, PartialSpec] = MappingProxyType({})
    top_scope: tuple[tuple[ast.AST, ...], ContainerBindingSnapshot] | None = None
    scoped_contexts: Mapping[int, _ScopedCtx] = MappingProxyType({})


@dataclass(frozen=True)
class SourceUnit:
    """Parsed Python source module ready for deterministic multi-rule inspection."""

    file_path: str
    module_name: str
    source: str
    tree: ast.Module
    comments: tuple[CommentToken, ...]
    is_test_file: bool
    callables: tuple[CallableContext, ...]
    classes: tuple[ast.ClassDef, ...]
    all_nodes: tuple[ast.AST, ...] = ()
    calls: tuple[ast.Call, ...] = ()
    bindings: PythonUnitBindings = PythonUnitBindings()


type GuardedSourceUnit = Annotated[SourceUnit, InstanceGuard(SourceUnit)]
type _GExpr = Annotated[ast.expr, InstanceGuard(ast.expr)]
type _GCls = Annotated[ast.ClassDef, InstanceGuard(ast.ClassDef)]
type _GCtx = Annotated[CallableContext, InstanceGuard(CallableContext)]


@dataclass
class _ScopeCursor:
    """Mutable scope stack state held as a single cohesive field on _UnitCollector."""

    scope_names: list[str]
    class_stack: list[ast.ClassDef]
    type_checking_depth: int = 0


def _iter_preorder_ast(root: ast.AST) -> tuple[ast.AST, ...]:
    nodes: list[ast.AST] = []
    stack: list[ast.AST] = [root]
    budget = LoopBudget(max_steps=500_000)
    while stack:
        budget.tick()
        curr = stack.pop()
        nodes.append(curr)
        stack.extend(reversed(list(ast.iter_child_nodes(curr))))
    return tuple(nodes)


@jezz_callable
def dotted_expr_name(expr: _GExpr) -> BoundedText:
    """Extract a normalized dotted identifier from Name, Attribute, Call, or Subscript."""
    return _dotted_expr_bounded(expr, remaining_depth=32)


def _dotted_expr_bounded(expr: ast.expr, *, remaining_depth: int) -> str:
    if remaining_depth <= 0:
        return ""
    target = expr.value if isinstance(expr, ast.Subscript) else expr
    if isinstance(target, ast.Call):
        target = target.func
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        prefix = _dotted_expr_bounded(target.value, remaining_depth=remaining_depth - 1)
        return f"{prefix}.{target.attr}" if prefix else target.attr
    return ""


def _resolve_alias_str(raw: str, aliases: Mapping[str, str]) -> str:
    if not raw:
        return ""
    head, dot, tail = raw.partition(".")
    mapped = aliases.get(head)
    return raw if mapped is None else (f"{mapped}.{tail}" if dot else mapped)


def _extract_const_str_arg(
    call: ast.Call,
    pos_index: int,
    kw_name: str | None = None,
    str_vars: Mapping[str, str] = MappingProxyType({}),
) -> str | None:
    if len(call.args) > pos_index:
        return eval_python_const_str(call.args[pos_index], str_vars)
    kw_hits = [
        eval_python_const_str(kw.value, str_vars)
        for kw in call.keywords
        if kw_name and kw.arg == kw_name
    ]
    return kw_hits[0] if kw_hits else None


def _has_relative_import_pkg(call: ast.Call) -> bool:
    if len(call.args) >= 2:
        return not (isinstance(call.args[1], ast.Constant) and call.args[1].value in (None, ""))
    return any(
        kw.arg == "package"
        and not (isinstance(kw.value, ast.Constant) and kw.value.value in (None, ""))
        for kw in call.keywords
    )


def _strip_builtins_prefix(resolved: str) -> str:
    return resolved.removeprefix("builtins.") if resolved != "builtins" else resolved


def _resolve_dict_lookup_target(
    base_mod: str, attr_name: str | None, aliases: Mapping[str, str]
) -> str:
    if attr_name:
        clean = attr_name.strip()
        if base_mod in {"builtins", "__builtins__", "globals"}:
            return _strip_builtins_prefix(_resolve_alias_str(clean, aliases))
        return f"{base_mod}.{clean}" if base_mod else clean
    return f"__dynamic_getattr__.{base_mod}" if base_mod in DANGEROUS_DYNAMIC_ATTR_MODULES else ""


def _resolve_getattr_call(
    c: ast.Call, al: Mapping[str, str], sv: Mapping[str, str], remaining_depth: int
) -> str:
    if c.keywords or len(c.args) not in {2, 3}:
        return "getattr"
    base = _resolve_expr_canonical(c.args[0], al, sv, remaining_depth=remaining_depth - 1)
    hit = _resolve_dict_lookup_target(base, _extract_const_str_arg(c, 1, None, sv), al)
    return hit or "getattr"


def _resolve_attrgetter_call(
    call: ast.Call,
    fn_canon: str,
    aliases: Mapping[str, str],
    str_vars: Mapping[str, str],
    remaining_depth: int,
) -> str | None:
    if fn_canon in {"operator.methodcaller", "methodcaller"} and call.args:
        mc = _extract_const_str_arg(call, 0, None, str_vars)
        return f"__attrgetter__.{mc}" if mc else fn_canon
    if len(call.args) != 1:
        return None
    if fn_canon in {"operator.attrgetter", "attrgetter"}:
        attr = _extract_const_str_arg(call, 0, None, str_vars)
        return f"__attrgetter__.{attr}" if attr else fn_canon
    if fn_canon.startswith("__attrgetter__."):
        base = _resolve_expr_canonical(
            call.args[0], aliases, str_vars, remaining_depth=remaining_depth - 1
        )
        return _resolve_dict_lookup_target(base, fn_canon.removeprefix("__attrgetter__."), aliases)
    return None


def _resolve_ns_dict_call(
    c: ast.Call, fn: str, al: Mapping[str, str], sv: Mapping[str, str], remaining_depth: int
) -> str | None:
    if (
        fn in {"globals", "builtins.globals", "vars", "builtins.vars"}
        and not c.args
        and not c.keywords
    ):
        return "globals"
    if fn in {"vars", "builtins.vars"} and len(c.args) == 1 and not c.keywords:
        vb = _resolve_expr_canonical(c.args[0], al, sv, remaining_depth=remaining_depth - 1)
        return f"{vb}.__dict__" if vb else "vars"
    if fn in {"globals.get", "__builtins__.get"} or fn.endswith(".__dict__.get"):
        if not c.args:
            return None
        bm = fn.removesuffix(".__dict__.get").removesuffix(".get")
        return _resolve_dict_lookup_target(bm, _extract_const_str_arg(c, 0, None, sv), al)
    return _resolve_attrgetter_call(c, fn, al, sv, remaining_depth)


def _resolve_dynamic_call_expr(
    c: ast.Call, al: Mapping[str, str], sv: Mapping[str, str], *, remaining_depth: int
) -> str:
    d_next = remaining_depth - 1
    fn = _resolve_expr_canonical(c.func, al, sv, remaining_depth=d_next)
    if (ns_hit := _resolve_ns_dict_call(c, fn, al, sv, remaining_depth)) is not None:
        return ns_hit
    if fn in {"importlib.import_module", "import_module", "__import__", "builtins.__import__"}:
        if _has_relative_import_pkg(c):
            return fn
        mod_name = _extract_const_str_arg(c, 0, "name", sv)
        return mod_name.strip() if mod_name else fn
    if fn in {"getattr", "builtins.getattr"}:
        return _resolve_getattr_call(c, al, sv, remaining_depth)
    if fn == "sys.modules.get" and c.args:
        mod_name = _extract_const_str_arg(c, 0, None, sv)
        return mod_name.strip() if mod_name else "__dynamic_sys_module__"
    if fn in {"functools.partial", "partial"} and c.args:
        return _resolve_expr_canonical(c.args[0], al, sv, remaining_depth=d_next)
    return fn


def _resolve_dict_lit_sub(
    d_n: ast.Dict,
    sl: ast.expr,
    al: Mapping[str, str],
    sv: Mapping[str, str],
    *,
    remaining_depth: int,
) -> str:
    if remaining_depth <= 0 or (key := eval_python_const_str(sl, sv)) is None:
        return ""
    for k_n, v_n in zip(d_n.keys, d_n.values, strict=True):
        if k_n is not None and eval_python_const_str(k_n, sv) == key:
            return _resolve_expr_canonical(v_n, al, sv, remaining_depth=remaining_depth - 1)
    return ""


def _resolve_subscript_canonical(
    expr: ast.Subscript, al: Mapping[str, str], sv: Mapping[str, str], remaining_depth: int
) -> str:
    if isinstance(expr.value, ast.Dict):
        return _resolve_dict_lit_sub(
            expr.value, expr.slice, al, sv, remaining_depth=remaining_depth
        )
    pfx = _resolve_expr_canonical(expr.value, al, sv, remaining_depth=remaining_depth - 1)
    if pfx not in {"sys.modules", "__builtins__", "globals"} and not pfx.endswith(".__dict__"):
        return pfx
    key = eval_python_const_str(expr.slice, sv)
    if pfx == "sys.modules":
        return key.strip() if key else "__dynamic_sys_module__"
    base = pfx.removesuffix(".__dict__") if pfx.endswith(".__dict__") else pfx
    return _resolve_dict_lookup_target(base, key, al)


def _resolve_expr_canonical(
    expr: ast.expr,
    aliases: Mapping[str, str],
    str_vars: Mapping[str, str] = MappingProxyType({}),
    *,
    remaining_depth: int,
) -> str:
    if remaining_depth <= 0:
        return ""
    if isinstance(expr, ast.NamedExpr):
        return _resolve_expr_canonical(
            expr.value, aliases, str_vars, remaining_depth=remaining_depth - 1
        )
    if isinstance(expr, ast.Name):
        return _strip_builtins_prefix(_resolve_alias_str(expr.id, aliases))
    if isinstance(expr, ast.Attribute):
        prefix = _resolve_expr_canonical(
            expr.value, aliases, str_vars, remaining_depth=remaining_depth - 1
        )
        joined = f"{prefix}.{attr}" if (attr := expr.attr) and prefix else expr.attr
        return _strip_builtins_prefix(_resolve_alias_str(joined, aliases))
    if isinstance(expr, ast.Call):
        return _resolve_dynamic_call_expr(expr, aliases, str_vars, remaining_depth=remaining_depth)
    if isinstance(expr, ast.Subscript):
        return _resolve_subscript_canonical(expr, aliases, str_vars, remaining_depth)
    return ""


def _resolve_import_from_module(node: ast.ImportFrom, pkg_parts: Sequence[str]) -> str:
    if node.level == 0:
        return node.module or ""
    up = node.level - 1
    if up > len(pkg_parts):
        return ""
    anchor = pkg_parts[: len(pkg_parts) - up]
    rel = node.module.split(".") if node.module else []
    return ".".join([*anchor, *rel])


def _record_import_from_aliases(
    node: ast.ImportFrom,
    aliases: dict[str, str],
    pkg_parts: Sequence[str] = (),
) -> None:
    base_mod = _resolve_import_from_module(node, pkg_parts)
    if not base_mod:
        return
    for item in node.names:
        target = item.asname or item.name
        if item.name != "*" and target.isidentifier():
            aliases[target] = f"{base_mod}.{item.name}"


def _record_import_aliases(
    node: ast.AST,
    aliases: dict[str, str],
    pkg_parts: Sequence[str] = (),
) -> None:
    if isinstance(node, ast.Import):
        for item in node.names:
            if item.asname and item.asname.isidentifier():
                aliases[item.asname] = item.name
        return
    if isinstance(node, ast.ImportFrom):
        _record_import_from_aliases(node, aliases, pkg_parts)


def _extract_symbol_rebinds(node: ast.AST) -> list[tuple[str, ast.expr]]:
    if isinstance(node, ast.Assign):
        out: list[tuple[str, ast.expr]] = []
        for tgt in node.targets:
            if isinstance(tgt, ast.Name):
                out.append((tgt.id, node.value))
            elif (
                isinstance(tgt, ast.Tuple | ast.List)
                and isinstance(node.value, ast.Tuple | ast.List)
                and len(tgt.elts) == len(node.value.elts)
            ):
                out.extend(
                    (lhs.id, rhs)
                    for lhs, rhs in zip(tgt.elts, node.value.elts, strict=True)
                    if isinstance(lhs, ast.Name)
                )
        return out
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
        return [(node.target.id, node.value)]
    if isinstance(node, ast.NamedExpr):
        return [(node.target.id, node.value)]
    return []


def _is_trackable_resolved_symbol(resolved: str) -> bool:
    if not _is_utf8_scalar_str(resolved):
        return False
    head = resolved.partition(".")[0]
    return "." in resolved or resolved in TRACKED_BARE_BUILTINS or head in TRACKED_MODULE_ROOTS


def _propagate_rebinds(
    rebinds: Sequence[tuple[str, ast.expr]], aliases: dict[str, str], str_vars: Mapping[str, str]
) -> None:
    for _ in range(4):
        for lhs, rhs in rebinds:
            if 1 <= len(lhs) <= 256:
                res = _resolve_expr_canonical(rhs, aliases, str_vars, remaining_depth=16)
                if lhs != res and _is_trackable_resolved_symbol(res):
                    aliases[lhs] = res[:65_536]


def _build_symbol_aliases_raw(
    nodes: Sequence[ast.AST],
    pkg: Sequence[str] = (),
    sv: Mapping[str, str] = MappingProxyType({}),
    base: Mapping[str, str] = MappingProxyType({}),
) -> Mapping[str, str]:
    aliases, rebinds = dict(base), list[tuple[str, ast.expr]]()
    reb_t, imp_t = (ast.Assign, ast.AnnAssign, ast.NamedExpr), (ast.Import, ast.ImportFrom)
    for n in nodes:
        if isinstance(n, reb_t):
            rebinds.extend(_extract_symbol_rebinds(n))
        elif isinstance(n, imp_t):
            _record_import_aliases(n, aliases, pkg)
    if rebinds:
        _propagate_rebinds(rebinds, aliases, sv)
    return MappingProxyType(
        {k: v for k, v in aliases.items() if 1 <= len(k) <= 256 and _is_utf8_scalar_str(v)}
    )


@jezz_callable
def build_python_symbol_aliases(
    nodes: Annotated[Sequence[ast.AST], InstanceGuard(Sequence)],
    base_aliases: Annotated[Mapping[str, str], InstanceGuard(Mapping)] = MappingProxyType({}),
    str_vars: Annotated[Mapping[str, str] | None, InstanceGuard((Mapping, type(None)))] = None,
) -> Annotated[Mapping[IdentifierStr, BoundedText], InstanceGuard(Mapping)]:
    """Resolve module imports, dynamic imports, getattr, and local rebinds to canonical names."""
    eff_strs = collect_python_container_bindings(nodes).str_vars if str_vars is None else str_vars
    return _build_symbol_aliases_raw(nodes, (), eff_strs, base_aliases)


@jezz_callable
def resolve_aliased_dotted_name(
    expr: _GExpr,
    aliases: Annotated[Mapping[IdentifierStr, BoundedText], InstanceGuard(Mapping)],
) -> BoundedText:
    """Resolve ``expr`` into a canonical dotted symbol name using ``aliases``."""
    res = _resolve_expr_canonical(expr, aliases, remaining_depth=32)[:65_536]
    return res if _is_utf8_scalar_str(res) else ""


@jezz_callable
def collect_python_const_bindings(
    nodes: Annotated[Sequence[ast.AST], InstanceGuard(Sequence)],
) -> Annotated[
    tuple[Mapping[IdentifierStr, BoundedText], Mapping[IdentifierStr, Mapping[str, ast.expr]]],
    InstanceGuard(tuple),
]:
    """Collect unambiguous local string-literal and dict-literal bindings across ``nodes``."""
    snap = collect_python_container_bindings(nodes)
    return snap.str_vars, snap.dict_vars


@jezz_callable
def iter_effective_call_keywords(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
    dict_vars: Annotated[
        Mapping[IdentifierStr, Mapping[str, ast.expr]], InstanceGuard(Mapping)
    ] = MappingProxyType({}),
) -> Annotated[tuple[tuple[str, ast.expr | None], ...], InstanceGuard(tuple)]:
    """Expand explicit keywords and static ``**{...}`` / ``**opts`` unpacks on ``call``."""
    expanded: list[tuple[str, ast.expr | None]] = []
    for kw in call.keywords:
        if kw.arg is not None:
            expanded.append((kw.arg, kw.value))
            continue
        if isinstance(kw.value, ast.Name) and kw.value.id in dict_vars:
            expanded.extend(dict_vars[kw.value.id].items())
            continue
        inline_map = extract_dict_expr_entries(kw.value, dict_vars)
        if inline_map is not None:
            expanded.extend(inline_map.items())
            continue
        expanded.append(("**", kw.value))
    return tuple(expanded)


@jezz_callable
def effective_call_view(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
    bindings: Annotated[PythonUnitBindings, InstanceGuard(PythonUnitBindings)],
) -> Annotated[ast.Call, InstanceGuard(ast.Call)]:
    """Merge pre-applied ``functools.partial`` positional and keyword arguments onto ``call``."""
    spec: PartialSpec | None = bindings.partial_calls.get(id(call.func))
    if spec is None and isinstance(call.func, ast.Name):
        spec = bindings.partial_vars.get(call.func.id)
    if spec is None or (not spec.args and not spec.keywords):
        return call
    merged = ast.Call(
        func=call.func,
        args=[*spec.args, *call.args],
        keywords=[*spec.keywords, *call.keywords],
    )
    return ast.copy_location(merged, call)


def _has_disallowed_contract_kw(kws: Sequence[tuple[str, ast.expr | None]]) -> bool:
    for k, v in kws:
        if k == "**":
            return True
        if k == "enabled" and not (isinstance(v, ast.Constant) and v.value is True):
            return True
    return False


def _is_plain_lambda(node: ast.expr | None) -> bool:
    if not isinstance(node, ast.Lambda):
        return False
    la = node.args
    return not (la.vararg or la.kwarg or la.defaults or any(d is not None for d in la.kw_defaults))


@jezz_callable
def extract_icontract_cond_lambda(
    dec: Annotated[ast.expr, InstanceGuard(ast.expr)],
    dict_vars: Annotated[
        Mapping[IdentifierStr, Mapping[str, ast.expr]], InstanceGuard(Mapping)
    ] = MappingProxyType({}),
) -> Annotated[ast.Lambda | None, InstanceGuard((ast.Lambda, type(None)))]:
    """Extract positional or ``condition=`` ``ast.Lambda`` from an ``icontract`` decorator."""
    if not isinstance(dec, ast.Call):
        return None
    kws = iter_effective_call_keywords(dec, dict_vars)
    if _has_disallowed_contract_kw(kws):
        return None
    kw_conds = [v for k, v in kws if k == "condition" and v is not None]
    if dec.args and kw_conds:
        return None
    cand = dec.args[0] if dec.args else (kw_conds[0] if len(kw_conds) == 1 else None)
    return cand if isinstance(cand, ast.Lambda) and _is_plain_lambda(cand) else None


@jezz_callable
def has_strict_call_breaker(
    fn: Annotated[
        ast.FunctionDef | ast.AsyncFunctionDef,
        InstanceGuard((ast.FunctionDef, ast.AsyncFunctionDef)),
    ],
    sym_aliases: Annotated[Mapping[IdentifierStr, BoundedText], InstanceGuard(Mapping)],
) -> bool:
    """Return True iff ``fn`` carries ``@jezz_callable`` or ``@validate_call`` runtime checks."""
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        resolved = _resolve_expr_canonical(target, sym_aliases, remaining_depth=32).rsplit(
            ".", maxsplit=1
        )[-1]
        if resolved in {"jezz_callable", "jezz_generator", "validate_call"}:
            return True
    return False


def _class_base_tails_raw(cls_node: ast.ClassDef) -> frozenset[str]:
    return frozenset(
        d.rsplit(".", maxsplit=1)[-1]
        for base in cls_node.bases
        if (d := _dotted_expr_bounded(base, remaining_depth=32))
    )


@jezz_callable
def is_type_checking_guard(test: _GExpr) -> bool:
    """Return True iff ``test`` guards an ``if TYPE_CHECKING:`` static-only block."""
    return _dotted_expr_bounded(test, remaining_depth=32) in {
        "TYPE_CHECKING",
        "typing.TYPE_CHECKING",
    }


@jezz_callable
def class_base_tails(
    cls_node: _GCls,
) -> Annotated[frozenset[IdentifierStr], InstanceGuard(frozenset)]:
    """Return simple tail names of all direct base classes of ``cls_node``."""
    return _class_base_tails_raw(cls_node)


@jezz_callable
def is_pydantic_model_class(cls_node: _GCls) -> bool:
    """Return True iff ``cls_node`` directly subclasses Pydantic ``BaseModel``."""
    return "BaseModel" in _class_base_tails_raw(cls_node)


@jezz_callable
def is_enum_class(cls_node: _GCls) -> bool:
    """Return True iff ``cls_node`` subclasses standard ``Enum`` / ``StrEnum`` / ``Flag``."""
    return bool(_class_base_tails_raw(cls_node) & {"Enum", "StrEnum", "IntEnum", "Flag", "IntFlag"})


@jezz_callable
def is_protocol_class(cls_node: _GCls) -> bool:
    """Return True iff ``cls_node`` is a ``typing.Protocol`` interface."""
    return "Protocol" in _class_base_tails_raw(cls_node)


@jezz_callable
def is_node_visitor_class(cls_node: _GCls) -> bool:
    """Return True iff ``cls_node`` subclasses ``ast.NodeVisitor`` or ``NodeTransformer``."""
    return bool(_class_base_tails_raw(cls_node) & {"NodeVisitor", "NodeTransformer"})


@jezz_callable
def is_abstract_or_overload(ctx: _GCtx) -> bool:
    """Return True iff ``ctx`` is an abstractmethod, typing overload, or Protocol stub."""
    if ctx.in_type_checking or (
        ctx.enclosing_class is not None and "Protocol" in _class_base_tails_raw(ctx.enclosing_class)
    ):
        return True
    return any(
        _dotted_expr_bounded(dec, remaining_depth=32).rsplit(".", maxsplit=1)[-1]
        in {"abstractmethod", "overload"}
        for dec in ctx.node.decorator_list
    )


def _iter_local_scope_raw(root: ast.AST) -> Iterator[ast.AST]:
    stack: list[ast.AST] = list(ast.iter_child_nodes(root))
    nested = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    budget = LoopBudget(max_steps=_MAX_SCOPE_WALK)
    while stack:
        budget.tick()
        current = stack.pop()
        yield current
        if not isinstance(current, nested):
            stack.extend(ast.iter_child_nodes(current))


def _collect_local_scope_nodes(root: ast.AST) -> tuple[ast.AST, ...]:
    return tuple(_iter_local_scope_raw(root))


@jezz_generator
def iter_local_scope_nodes(root: Annotated[ast.AST, InstanceGuard(ast.AST)]) -> Iterator[ast.AST]:
    """Yield descendants of ``root`` without crossing into nested def/class scopes."""
    yield from _iter_local_scope_raw(root)


def _extract_comment_tokens_fast(source: str) -> tuple[CommentToken, ...]:
    if "#" not in source:
        return ()
    return tuple(
        CommentToken.model_construct(
            line=max(1, min(1_000_000, tok.start[0])),
            column=max(0, min(100_000, tok.start[1])),
            text=str(_scrub_lone_surrogates(tok.string))[:65_536],
        )
        for tok in tokenize.generate_tokens(io.StringIO(source).readline)
        if tok.type == tokenize.COMMENT
    )


@jezz_callable
def extract_comment_tokens(source: SourceCodeText) -> tuple[CommentToken, ...]:
    """Extract all Python ``COMMENT`` tokens via ``tokenize`` without matching string literals."""
    return _extract_comment_tokens_fast(source)


class _UnitCollector(ast.NodeVisitor):
    """Depth-bounded collector of callables and classes with enclosing lexical context."""

    def __init__(self) -> None:
        self.callables: list[CallableContext] = []
        self.classes: list[ast.ClassDef] = []
        self._cursor = _ScopeCursor(scope_names=[], class_stack=[])
        self._budget = RecursionBudget(max_depth=_MAX_COLLECTOR_DEPTH)

    def visit(self, node: ast.AST) -> None:
        with self._budget:
            if isinstance(node, (ast.If, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                super().visit(node)
                return
            stmt_like = (ast.stmt, ast.ExceptHandler, ast.match_case)
            for c in ast.iter_child_nodes(node):
                if isinstance(c, stmt_like):
                    self.visit(c)

    def visit_If(self, node: ast.If) -> None:
        delta = int(
            _dotted_expr_bounded(node.test, remaining_depth=32)
            in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}
        )
        self._cursor.type_checking_depth += delta
        for stmt in node.body:
            self.visit(stmt)
        self._cursor.type_checking_depth -= delta
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.classes.append(node)
        self._cursor.scope_names.append(node.name)
        self._cursor.class_stack.append(node)
        self.generic_visit(node)
        self._cursor.class_stack.pop()
        self._cursor.scope_names.pop()

    def _record_callable(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        qual = ".".join((*self._cursor.scope_names, node.name))
        enclosing = self._cursor.class_stack[-1] if self._cursor.class_stack else None
        in_tc = self._cursor.type_checking_depth > 0
        self.callables.append(
            CallableContext(node, qual, enclosing, in_tc, _collect_local_scope_nodes(node))
        )
        self._cursor.scope_names.append(node.name)
        self._visit_function_body(node.body)
        self._cursor.scope_names.pop()

    def _visit_function_body(self, body: Sequence[ast.stmt]) -> None:
        saved = self._cursor.class_stack
        self._cursor.class_stack = []
        for stmt in body:
            self.visit(stmt)
        self._cursor.class_stack = saved

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._record_callable(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._record_callable(node)


@jezz_callable
def infer_is_test_file(file_path: IdentifierStr) -> bool:
    """Infer whether ``file_path`` belongs to a verification/test suite."""
    posix = PurePosixPath(file_path.replace("\\", "/"))
    nm = posix.name
    return (
        bool({"tests", "test"} & set(posix.parts))
        or nm.startswith("test_")
        or nm.endswith("_test.py")
        or nm == "conftest.py"
    )


@jezz_callable
def infer_module_name(file_path: IdentifierStr) -> BoundedText:
    """Derive a dotted Python module name from ``file_path`` (stripping member/``src/``)."""
    parts = list(PurePosixPath(file_path.replace("\\", "/")).parts)
    if len(parts) >= 3 and parts[0] in _MEMBER_CONTAINERS:
        parts = parts[2:]
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1].endswith(".py"):
        stem = parts[-1][:-3]
        parts = parts[:-1] if stem == "__init__" else [*parts[:-1], stem]
    return ".".join(parts)


def _extract_partial_spec(
    call: ast.Call,
    p_calls: Mapping[int, PartialSpec],
    p_vars: Mapping[str, PartialSpec],
    sym_aliases: Mapping[str, str],
    str_vars: Mapping[str, str],
) -> PartialSpec | None:
    fn = call.func
    if not call.args or (
        isinstance(fn, ast.Name)
        and fn.id != "partial"
        and fn.id not in sym_aliases
        and fn.id not in str_vars
    ):
        return None
    canon = _resolve_expr_canonical(fn, sym_aliases, str_vars, remaining_depth=16)
    if canon not in {"functools.partial", "partial"}:
        return None
    first = call.args[0]
    base = p_calls.get(id(first)) or (p_vars.get(first.id) if isinstance(first, ast.Name) else None)
    tgt = (
        base.target_callee
        if base
        else _resolve_expr_canonical(first, sym_aliases, str_vars, remaining_depth=16)
    )
    args = (*(base.args if base else ()), *call.args[1:])[:64]
    kws = (*(base.keywords if base else ()), *call.keywords)[:64]
    return PartialSpec(tgt, args, kws)


def _collect_partial_specs(
    ordered_nodes: Sequence[ast.AST], sym_aliases: Mapping[str, str], str_vars: Mapping[str, str]
) -> tuple[dict[str, PartialSpec], dict[int, PartialSpec]]:
    p_vars: dict[str, PartialSpec] = {}
    p_calls: dict[int, PartialSpec] = {}
    rebinds: list[tuple[str, ast.expr]] = []
    reb_t = (ast.Assign, ast.AnnAssign, ast.NamedExpr)
    for node in ordered_nodes:
        if isinstance(node, reb_t):
            rebinds.extend(_extract_symbol_rebinds(node))
        elif isinstance(node, ast.Call) and (
            spec := _extract_partial_spec(node, p_calls, p_vars, sym_aliases, str_vars)
        ):
            p_calls[id(node)] = spec
    if not p_calls:
        return p_vars, p_calls
    for _ in range(3):
        for lhs, rhs in rebinds:
            if id(rhs) in p_calls:
                p_vars[lhs] = p_calls[id(rhs)]
            elif isinstance(rhs, ast.Name) and rhs.id in p_vars:
                p_vars[lhs] = p_vars[rhs.id]
    return p_vars, p_calls


def _resolve_dict_var_callee(
    func: ast.expr,
    sym_aliases: Mapping[str, str],
    str_vars: Mapping[str, str],
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
) -> str:
    if isinstance(func, ast.Subscript) and isinstance(func.value, ast.Name):
        d_map, k = dict_vars.get(func.value.id), eval_python_const_str(func.slice, str_vars)
        if d_map is not None and k is not None and k in d_map:
            return _resolve_expr_canonical(d_map[k], sym_aliases, str_vars, remaining_depth=16)
    if (
        isinstance(func, ast.Call)
        and isinstance(func.func, ast.Attribute)
        and func.func.attr == "get"
        and isinstance(func.func.value, ast.Name)
        and func.args
    ):
        d_map, k = dict_vars.get(func.func.value.id), eval_python_const_str(func.args[0], str_vars)
        if d_map is not None and k is not None and k in d_map:
            return _resolve_expr_canonical(d_map[k], sym_aliases, str_vars, remaining_depth=16)
    return ""


def _resolve_call_callee_raw(
    call: ast.Call,
    sym_aliases: Mapping[str, str],
    str_vars: Mapping[str, str],
    dict_vars: Mapping[str, Mapping[str, ast.expr]] = MappingProxyType({}),
) -> str:
    d_hit = _resolve_dict_var_callee(call.func, sym_aliases, str_vars, dict_vars)
    resolved = (
        d_hit or _resolve_expr_canonical(call.func, sym_aliases, str_vars, remaining_depth=32)
    )[:65_536]
    if resolved.startswith("__attrgetter__.") and call.args:
        base = _resolve_expr_canonical(call.args[0], sym_aliases, str_vars, remaining_depth=16)
        resolved = _resolve_dict_lookup_target(
            base, resolved.removeprefix("__attrgetter__."), sym_aliases
        )
    return resolved if _is_utf8_scalar_str(resolved) else ""


@jezz_callable
def resolve_call_callee(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
    sym_aliases: Annotated[Mapping[str, str], InstanceGuard(Mapping)],
    str_vars: Annotated[Mapping[str, str], InstanceGuard(Mapping)],
    dict_vars: Annotated[
        Mapping[str, Mapping[str, ast.expr]], InstanceGuard(Mapping)
    ] = MappingProxyType({}),
) -> BoundedText:
    """Resolve ``call`` callee via dict-var dispatch, ``attrgetter``, and symbol aliases."""
    return _resolve_call_callee_raw(call, sym_aliases, str_vars, dict_vars)


def _record_scope_callees(
    scope_nodes: Sequence[ast.AST],
    sym_aliases: Mapping[str, str],
    snap: ContainerBindingSnapshot,
    call_callees: dict[int, str],
    p_vars: dict[str, PartialSpec],
    p_calls: dict[int, PartialSpec],
) -> None:
    sub_pv, sub_pc = _collect_partial_specs(scope_nodes, sym_aliases, snap.str_vars)
    p_vars.update(sub_pv)
    p_calls.update(sub_pc)
    for node in scope_nodes:
        if isinstance(node, ast.Call) and (
            res := _resolve_call_callee_raw(node, sym_aliases, snap.str_vars, snap.dict_vars)
        ):
            call_callees[id(node)] = res


def _build_unit_bindings(
    tree: ast.Module,
    callables: Sequence[CallableContext],
    ordered_nodes: Sequence[ast.AST],
    mod_name: str,
    file_path: str,
) -> PythonUnitBindings:
    is_init = file_path.replace("\\", "/").endswith("/__init__.py") or file_path == "__init__.py"
    mod_parts = mod_name.split(".") if mod_name else []
    pkg = mod_parts if is_init else mod_parts[:-1]
    top_nodes = iter_python_scope_nodes(tree)
    top_snap, all_snap = (
        collect_python_container_bindings(top_nodes),
        collect_python_container_bindings(ordered_nodes),
    )
    sym_al = _build_symbol_aliases_raw(top_nodes, pkg, top_snap.str_vars)
    callees: dict[int, str] = {}
    p_vars: dict[str, PartialSpec] = {}
    p_calls: dict[int, PartialSpec] = {}
    _record_scope_callees(top_nodes, sym_al, top_snap, callees, p_vars, p_calls)
    snap_q: dict[str, ContainerBindingSnapshot] = {}
    alias_q: dict[str, Mapping[str, str]] = {}
    scoped: dict[int, _ScopedCtx] = {}
    for cctx in callables:
        pq = cctx.qualname.rsplit(".", 1)[0] if "." in cctx.qualname else ""
        fn_nodes = iter_python_scope_nodes(cctx.node)
        sh = collect_local_shadowed_names(cctx.node, fn_nodes)
        fn_snap = merge_scoped_container_bindings(
            snap_q.get(pq, top_snap), cctx.node, fn_nodes, shadowed=sh
        )
        base_al = {k: v for k, v in alias_q.get(pq, sym_al).items() if k not in sh}
        fn_al = _build_symbol_aliases_raw(fn_nodes, pkg, fn_snap.str_vars, base_al)
        snap_q[cctx.qualname], alias_q[cctx.qualname] = fn_snap, fn_al
        scoped[id(cctx.node)] = (fn_nodes, fn_snap, fn_al)
        _record_scope_callees(fn_nodes, fn_al, fn_snap, callees, p_vars, p_calls)
    mp = MappingProxyType
    sa, sv, dv, qv = sym_al, top_snap.str_vars, all_snap.dict_vars, top_snap.seq_vars
    return PythonUnitBindings(
        sa, sv, dv, qv, mp(callees), mp(p_vars), mp(p_calls), (top_nodes, top_snap), mp(scoped)
    )


@jezz_callable
def parse_source_unit(
    file_path: IdentifierStr,
    source: SourceCodeText,
    *,
    module_name: BoundedText = "",
    is_test_file: bool | None = None,
) -> GuardedSourceUnit:
    """Parse ``source`` into an immutable ``SourceUnit`` with AST and comment tokens."""
    tree = ast.parse(source, filename=file_path)
    collector = _UnitCollector()
    collector.visit(tree)
    nodes = _iter_preorder_ast(tree)
    calls = tuple(n for n in nodes if isinstance(n, ast.Call))
    mod = module_name or infer_module_name(file_path)
    fns, cls = tuple(collector.callables), tuple(collector.classes)
    is_t = infer_is_test_file(file_path) if is_test_file is None else is_test_file
    cmts = _extract_comment_tokens_fast(source)
    bnd = _build_unit_bindings(tree, fns, nodes, mod, file_path)
    return SourceUnit(file_path, mod, source, tree, cmts, is_t, fns, cls, nodes, calls, bnd)
