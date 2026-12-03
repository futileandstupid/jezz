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
_TRACKED_BARE_BUILTINS: Final[frozenset[str]] = frozenset(
    {"eval", "exec", "open", "breakpoint", "print", "getattr", "__import__"}
)
_TRACKED_MODULE_ROOTS: Final[frozenset[str]] = frozenset(
    {
        "asyncio",
        "builtins",
        "contextlib",
        "httpx",
        "icontract",
        "importlib",
        "io",
        "json",
        "marshal",
        "os",
        "pickle",
        "pydantic",
        "re",
        "requests",
        "shelve",
        "shutil",
        "socket",
        "subprocess",
        "tempfile",
        "tenacity",
        "urllib",
        "yaml",
    }
)


def _scrub_lone_surrogates(val: object) -> object:
    if isinstance(val, str) and any(0xD800 <= ord(ch) <= 0xDFFF for ch in val):
        return val.encode("utf-8", errors="backslashreplace").decode("utf-8")
    return val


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


type GuardedSourceUnit = Annotated[SourceUnit, InstanceGuard(SourceUnit)]


@dataclass
class _ScopeCursor:
    """Mutable scope stack state held as a single cohesive field on _UnitCollector."""

    scope_names: list[str]
    class_stack: list[ast.ClassDef]
    type_checking_depth: int = 0


@jezz_callable
def dotted_expr_name(expr: ast.expr) -> BoundedText:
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
    if mapped is None:
        return raw
    return f"{mapped}.{tail}" if dot else mapped


def _extract_const_str_arg(
    call: ast.Call,
    pos_index: int,
    kw_name: str | None = None,
) -> str | None:
    if len(call.args) > pos_index:
        arg = call.args[pos_index]
        return arg.value if (isinstance(arg, ast.Constant) and isinstance(arg.value, str)) else None
    if kw_name is None:
        return None
    for kw in call.keywords:
        if kw.arg == kw_name and isinstance(kw.value, ast.Constant):
            return kw.value.value if isinstance(kw.value.value, str) else None
    return None


def _has_relative_import_pkg(call: ast.Call) -> bool:
    if len(call.args) >= 2:
        pkg = call.args[1]
        return not (isinstance(pkg, ast.Constant) and pkg.value in (None, ""))
    return any(
        kw.arg == "package"
        and not (isinstance(kw.value, ast.Constant) and kw.value.value in (None, ""))
        for kw in call.keywords
    )


def _resolve_dynamic_call_expr(
    call: ast.Call,
    aliases: Mapping[str, str],
    *,
    remaining_depth: int,
) -> str:
    fn_canon = _resolve_expr_canonical(call.func, aliases, remaining_depth=remaining_depth - 1)
    if fn_canon in {
        "importlib.import_module",
        "import_module",
        "__import__",
        "builtins.__import__",
    }:
        if _has_relative_import_pkg(call):
            return fn_canon
        mod_name = _extract_const_str_arg(call, 0, "name")
        return mod_name.strip() if mod_name else fn_canon
    if fn_canon in {"getattr", "builtins.getattr"} and not call.keywords and len(call.args) >= 2:
        attr_name = _extract_const_str_arg(call, 1)
        base = _resolve_expr_canonical(call.args[0], aliases, remaining_depth=remaining_depth - 1)
        if attr_name and base:
            return attr_name if base in {"builtins", "__builtins__"} else f"{base}.{attr_name}"
    return fn_canon


def _resolve_expr_canonical(
    expr: ast.expr,
    aliases: Mapping[str, str],
    *,
    remaining_depth: int,
) -> str:
    if remaining_depth <= 0:
        return ""
    if isinstance(expr, ast.Name):
        resolved = _resolve_alias_str(expr.id, aliases)
        return resolved.removeprefix("builtins.") if resolved != "builtins" else resolved
    if isinstance(expr, ast.Attribute):
        prefix = _resolve_expr_canonical(expr.value, aliases, remaining_depth=remaining_depth - 1)
        joined = f"{prefix}.{expr.attr}" if prefix else expr.attr
        resolved = _resolve_alias_str(joined, aliases)
        return resolved.removeprefix("builtins.") if resolved != "builtins" else resolved
    if isinstance(expr, ast.Call):
        return _resolve_dynamic_call_expr(expr, aliases, remaining_depth=remaining_depth)
    if isinstance(expr, ast.Subscript):
        return _resolve_expr_canonical(expr.value, aliases, remaining_depth=remaining_depth - 1)
    return ""


def _record_import_from_aliases(node: ast.ImportFrom, aliases: dict[str, str]) -> None:
    if node.level != 0 or not node.module:
        return
    for item in node.names:
        target = item.asname or item.name
        if item.name != "*" and target.isidentifier():
            aliases[target] = f"{node.module}.{item.name}"


def _record_import_aliases(node: ast.AST, aliases: dict[str, str]) -> None:
    if isinstance(node, ast.Import):
        for item in node.names:
            if item.asname and item.asname.isidentifier():
                aliases[item.asname] = item.name
        return
    if isinstance(node, ast.ImportFrom):
        _record_import_from_aliases(node, aliases)


def _extract_symbol_rebinds(node: ast.AST) -> list[tuple[str, ast.expr]]:
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        tgt = node.targets[0]
        if isinstance(tgt, ast.Name):
            return [(tgt.id, node.value)]
        if (
            isinstance(tgt, ast.Tuple)
            and isinstance(node.value, ast.Tuple)
            and len(tgt.elts) == len(node.value.elts)
        ):
            return [
                (lhs.id, rhs)
                for lhs, rhs in zip(tgt.elts, node.value.elts, strict=True)
                if isinstance(lhs, ast.Name)
            ]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
        return [(node.target.id, node.value)]
    return []


def _is_utf8_scalar_str(val: str) -> bool:
    return not any(0xD800 <= ord(ch) <= 0xDFFF for ch in val)


def _is_trackable_resolved_symbol(resolved: str) -> bool:
    if not _is_utf8_scalar_str(resolved):
        return False
    head = resolved.partition(".")[0]
    return "." in resolved or resolved in _TRACKED_BARE_BUILTINS or head in _TRACKED_MODULE_ROOTS


def _propagate_rebinds(
    rebinds: Sequence[tuple[str, ast.expr]],
    aliases: dict[str, str],
) -> None:
    for _ in range(4):
        for lhs, rhs_expr in rebinds:
            if not (1 <= len(lhs) <= 256):
                continue
            resolved = _resolve_expr_canonical(rhs_expr, aliases, remaining_depth=16)
            if lhs != resolved and _is_trackable_resolved_symbol(resolved):
                aliases[lhs] = resolved[:65_536]


@jezz_callable
def build_python_symbol_aliases(
    nodes: Annotated[Sequence[ast.AST], Field(max_length=2_000_000)],
) -> Mapping[IdentifierStr, BoundedText]:
    """Resolve module imports, dynamic imports, getattr, and local rebinds to canonical names."""
    aliases: dict[str, str] = {}
    rebinds: list[tuple[str, ast.expr]] = []
    for node in nodes:
        _record_import_aliases(node, aliases)
        rebinds.extend(_extract_symbol_rebinds(node))
    _propagate_rebinds(rebinds, aliases)
    return MappingProxyType(
        {k: v for k, v in aliases.items() if 1 <= len(k) <= 256 and _is_utf8_scalar_str(v)}
    )


@jezz_callable
def resolve_aliased_dotted_name(
    expr: ast.expr,
    aliases: Annotated[Mapping[IdentifierStr, BoundedText], Field(max_length=50_000)],
) -> BoundedText:
    """Resolve ``expr`` into a canonical dotted symbol name using ``aliases``."""
    res = _resolve_expr_canonical(expr, aliases, remaining_depth=32)[:65_536]
    return res if _is_utf8_scalar_str(res) else ""


def _extract_dict_expr_entries(rhs: ast.expr) -> dict[str, ast.expr] | None:
    if isinstance(rhs, ast.Dict):
        out: dict[str, ast.expr] = {}
        for k_node, v_node in zip(rhs.keys, rhs.values, strict=True):
            if not (
                isinstance(k_node, ast.Constant)
                and isinstance(k_node.value, str)
                and _is_utf8_scalar_str(k_node.value)
            ):
                return None
            out[k_node.value] = v_node
        return out
    if isinstance(rhs, ast.Call) and dotted_expr_name(rhs.func) == "dict" and not rhs.args:
        if any(kw.arg is None or not _is_utf8_scalar_str(kw.arg) for kw in rhs.keywords):
            return None
        return {kw.arg: kw.value for kw in rhs.keywords if kw.arg is not None}
    return None


def _store_or_invalidate_str(
    lhs: str,
    val: str,
    str_vars: dict[str, str],
    ambiguous: set[str],
) -> None:
    if not _is_utf8_scalar_str(val):
        str_vars.pop(lhs, None)
        ambiguous.add(lhs)
        return
    if lhs in str_vars and str_vars[lhs] != val:
        str_vars.pop(lhs, None)
        ambiguous.add(lhs)
        return
    str_vars[lhs] = val[:4096]


def _record_const_binding(
    lhs: str,
    rhs: ast.expr,
    str_vars: dict[str, str],
    dict_vars: dict[str, dict[str, ast.expr]],
    ambiguous: set[str],
) -> None:
    if lhs in ambiguous or not (1 <= len(lhs) <= 256):
        return
    if isinstance(rhs, ast.Constant) and isinstance(rhs.value, str):
        _store_or_invalidate_str(lhs, rhs.value, str_vars, ambiguous)
        return
    d_entries = _extract_dict_expr_entries(rhs)
    if d_entries is not None:
        if lhs in dict_vars:
            dict_vars.pop(lhs, None)
            ambiguous.add(lhs)
            return
        dict_vars[lhs] = d_entries
        return
    if lhs in str_vars or lhs in dict_vars:
        str_vars.pop(lhs, None)
        dict_vars.pop(lhs, None)
        ambiguous.add(lhs)


def _step_const_rebind(
    lhs: str,
    src_name: str,
    str_vars: dict[str, str],
    dict_vars: dict[str, dict[str, ast.expr]],
    ambiguous: set[str],
) -> None:
    if lhs in ambiguous or not (1 <= len(lhs) <= 256):
        return
    if src_name in str_vars and lhs not in str_vars:
        str_vars[lhs] = str_vars[src_name]
        return
    if src_name in dict_vars and lhs not in dict_vars:
        dict_vars[lhs] = dict_vars[src_name]


@jezz_callable
def collect_python_const_bindings(
    nodes: Annotated[Sequence[ast.AST], Field(max_length=2_000_000)],
) -> tuple[Mapping[IdentifierStr, BoundedText], Mapping[IdentifierStr, Mapping[str, ast.expr]]]:
    """Collect unambiguous local string-literal and dict-literal bindings across ``nodes``."""
    str_vars: dict[str, str] = {}
    dict_vars: dict[str, dict[str, ast.expr]] = {}
    ambiguous: set[str] = set()
    rebinds: list[tuple[str, str]] = []
    for node in nodes:
        for lhs, rhs in _extract_symbol_rebinds(node):
            if isinstance(rhs, ast.Name):
                rebinds.append((lhs, rhs.id))
            else:
                _record_const_binding(lhs, rhs, str_vars, dict_vars, ambiguous)
    for _ in range(3):
        for lhs, src_name in rebinds:
            _step_const_rebind(lhs, src_name, str_vars, dict_vars, ambiguous)
    return MappingProxyType(str_vars), MappingProxyType(dict_vars)


@jezz_callable
def iter_effective_call_keywords(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
    dict_vars: Annotated[
        Mapping[IdentifierStr, Mapping[str, ast.expr]],
        Field(max_length=50_000),
    ] = MappingProxyType({}),
) -> tuple[tuple[str, ast.expr | None], ...]:
    """Expand explicit keywords and static ``**{...}`` / ``**opts`` unpacks on ``call``."""
    expanded: list[tuple[str, ast.expr | None]] = []
    for kw in call.keywords:
        if kw.arg is not None:
            expanded.append((kw.arg, kw.value))
            continue
        inline_map = _extract_dict_expr_entries(kw.value)
        if inline_map is not None:
            expanded.extend(inline_map.items())
            continue
        if isinstance(kw.value, ast.Name) and kw.value.id in dict_vars:
            expanded.extend(dict_vars[kw.value.id].items())
            continue
        expanded.append(("**", kw.value))
    return tuple(expanded)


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
        Mapping[IdentifierStr, Mapping[str, ast.expr]],
        Field(max_length=50_000),
    ] = MappingProxyType({}),
) -> ast.Lambda | None:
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
    sym_aliases: Annotated[Mapping[IdentifierStr, BoundedText], Field(max_length=50_000)],
) -> bool:
    """Return True iff ``fn`` carries ``@jezz_callable`` or ``@validate_call`` runtime checks."""
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        resolved = resolve_aliased_dotted_name(target, sym_aliases).rsplit(".", maxsplit=1)[-1]
        if resolved in {"jezz_callable", "jezz_generator", "validate_call"}:
            return True
    return False


def _class_base_tails_raw(cls_node: ast.ClassDef) -> frozenset[str]:
    tails: set[str] = set()
    for base in cls_node.bases:
        dotted = _dotted_expr_bounded(base, remaining_depth=32)
        if dotted:
            tails.add(dotted.rsplit(".", maxsplit=1)[-1])
    return frozenset(tails)


@jezz_callable
def is_type_checking_guard(test: ast.expr) -> bool:
    """Return True iff ``test`` guards an ``if TYPE_CHECKING:`` static-only block."""
    return _dotted_expr_bounded(test, remaining_depth=32) in {
        "TYPE_CHECKING",
        "typing.TYPE_CHECKING",
    }


@jezz_callable
def class_base_tails(cls_node: ast.ClassDef) -> frozenset[IdentifierStr]:
    """Return simple tail names of all direct base classes of ``cls_node``."""
    return _class_base_tails_raw(cls_node)


@jezz_callable
def is_pydantic_model_class(cls_node: ast.ClassDef) -> bool:
    """Return True iff ``cls_node`` directly subclasses Pydantic ``BaseModel``."""
    return "BaseModel" in _class_base_tails_raw(cls_node)


@jezz_callable
def is_enum_class(cls_node: ast.ClassDef) -> bool:
    """Return True iff ``cls_node`` subclasses standard ``Enum`` / ``StrEnum`` / ``Flag``."""
    return bool(_class_base_tails_raw(cls_node) & {"Enum", "StrEnum", "IntEnum", "Flag", "IntFlag"})


@jezz_callable
def is_protocol_class(cls_node: ast.ClassDef) -> bool:
    """Return True iff ``cls_node`` is a ``typing.Protocol`` interface."""
    return "Protocol" in _class_base_tails_raw(cls_node)


@jezz_callable
def is_node_visitor_class(cls_node: ast.ClassDef) -> bool:
    """Return True iff ``cls_node`` subclasses ``ast.NodeVisitor`` or ``NodeTransformer``."""
    return bool(_class_base_tails_raw(cls_node) & {"NodeVisitor", "NodeTransformer"})


@jezz_callable
def is_abstract_or_overload(ctx: CallableContext) -> bool:
    """Return True iff ``ctx`` is an abstractmethod, typing overload, or Protocol stub."""
    if ctx.in_type_checking:
        return True
    if ctx.enclosing_class is not None and "Protocol" in _class_base_tails_raw(ctx.enclosing_class):
        return True
    decorator_tails = {
        _dotted_expr_bounded(dec, remaining_depth=32).rsplit(".", maxsplit=1)[-1]
        for dec in ctx.node.decorator_list
    }
    return bool(decorator_tails & {"abstractmethod", "overload"})


def _collect_local_scope_nodes(root: ast.AST) -> tuple[ast.AST, ...]:
    nodes: list[ast.AST] = []
    stack: list[ast.AST] = list(ast.iter_child_nodes(root))
    budget = LoopBudget(max_steps=_MAX_SCOPE_WALK)
    while stack:
        budget.tick()
        current = stack.pop()
        nodes.append(current)
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        stack.extend(ast.iter_child_nodes(current))
    return tuple(nodes)


@jezz_generator
def iter_local_scope_nodes(root: ast.AST) -> Iterator[ast.AST]:
    """Yield descendants of ``root`` without crossing into nested def/class scopes."""
    stack: list[ast.AST] = list(ast.iter_child_nodes(root))
    budget = LoopBudget(max_steps=_MAX_SCOPE_WALK)
    while stack:
        budget.tick()
        current = stack.pop()
        yield current
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        stack.extend(ast.iter_child_nodes(current))


@jezz_callable
def extract_comment_tokens(source: SourceCodeText) -> tuple[CommentToken, ...]:
    """Extract all Python ``COMMENT`` tokens via ``tokenize`` without matching string literals."""
    comments: list[CommentToken] = []
    reader = io.StringIO(source).readline
    for tok in tokenize.generate_tokens(reader):
        if tok.type == tokenize.COMMENT:
            comments.append(
                CommentToken(
                    line=tok.start[0],
                    column=tok.start[1],
                    text=tok.string,
                )
            )
    return tuple(comments)


class _UnitCollector(ast.NodeVisitor):
    """Depth-bounded collector of callables and classes with enclosing lexical context."""

    def __init__(self) -> None:
        self.callables: list[CallableContext] = []
        self.classes: list[ast.ClassDef] = []
        self._cursor = _ScopeCursor(scope_names=[], class_stack=[])
        self._budget = RecursionBudget(max_depth=_MAX_COLLECTOR_DEPTH)

    def visit(self, node: ast.AST) -> None:
        with self._budget:
            super().visit(node)

    def visit_If(self, node: ast.If) -> None:
        is_tc = _dotted_expr_bounded(node.test, remaining_depth=32) in {
            "TYPE_CHECKING",
            "typing.TYPE_CHECKING",
        }
        if is_tc:
            self._cursor.type_checking_depth += 1
        for stmt in node.body:
            self.visit(stmt)
        if is_tc:
            self._cursor.type_checking_depth -= 1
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
        self.callables.append(
            CallableContext(
                node=node,
                qualname=qual,
                enclosing_class=enclosing,
                in_type_checking=self._cursor.type_checking_depth > 0,
                local_nodes=_collect_local_scope_nodes(node),
            )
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
    name = posix.name
    return (
        bool({"tests", "test"} & set(posix.parts))
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


@jezz_callable
def infer_module_name(file_path: IdentifierStr) -> BoundedText:
    """Derive a dotted Python module name from ``file_path`` (stripping member/``src/``)."""
    posix = PurePosixPath(file_path.replace("\\", "/"))
    parts = list(posix.parts)
    if len(parts) >= 3 and parts[0] in _MEMBER_CONTAINERS:
        parts = parts[2:]
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1].endswith(".py"):
        stem = parts[-1][:-3]
        parts = parts[:-1] if stem == "__init__" else [*parts[:-1], stem]
    return ".".join(parts)


@jezz_callable
def collect_split_subscript_pairs(
    stmt: Annotated[ast.stmt, InstanceGuard(ast.stmt)],
    split_names: Annotated[Sequence[IdentifierStr], Field(max_length=5_000)],
) -> tuple[tuple[str, int], ...]:
    """Return ``(list_var, int_index)`` subscript accesses inside non-branch ``stmt``."""
    if not split_names or isinstance(stmt, ast.If):
        return ()
    tracked = set(split_names)
    pairs: list[tuple[str, int]] = []
    for sub in ast.walk(stmt):
        if (
            isinstance(sub, ast.Subscript)
            and isinstance(sub.value, ast.Name)
            and sub.value.id in tracked
            and isinstance(sub.slice, ast.Constant)
            and isinstance(sub.slice.value, int)
            and not isinstance(sub.slice.value, bool)
        ):
            pairs.append((sub.value.id, sub.slice.value))
    return tuple(pairs)


@jezz_callable
def match_optional_model_or_pair(
    rhs_ast: Annotated[ast.expr, InstanceGuard(ast.expr)],
) -> tuple[str, str] | None:
    """Match ``lhs_var or Cls()`` and return ``(lhs_var_name, cls_short_name)``."""
    if not (
        isinstance(rhs_ast, ast.BoolOp)
        and isinstance(rhs_ast.op, ast.Or)
        and len(rhs_ast.values) == 2
    ):
        return None
    lhs, rhs = rhs_ast.values
    if not (
        isinstance(lhs, ast.Name)
        and isinstance(rhs, ast.Call)
        and not rhs.args
        and not rhs.keywords
    ):
        return None
    return lhs.id, dotted_expr_name(rhs.func).rsplit(".", maxsplit=1)[-1]


@jezz_callable
def extract_strip_receiver(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
) -> ast.expr | None:
    """Return receiver of ``s.strip()`` / ``s.strip(None)``, or ``None`` if custom chars."""
    if not isinstance(call.func, ast.Attribute) or call.func.attr != "strip" or call.keywords:
        return None
    if len(call.args) > 1:
        return None
    if len(call.args) == 1 and not (
        isinstance(call.args[0], ast.Constant) and call.args[0].value is None
    ):
        return None
    return call.func.value


@jezz_callable
def extract_re_literal_call(
    resolved_fn: BoundedText,
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
) -> tuple[str, ast.expr, bool] | None:
    """Match ``re.match('pat', s)`` or ``re.fullmatch('pat', s)``."""
    if resolved_fn not in {"re.match", "re.fullmatch"} or call.keywords or len(call.args) != 2:
        return None
    pat_arg = call.args[0]
    if not (isinstance(pat_arg, ast.Constant) and isinstance(pat_arg.value, str)):
        return None
    return pat_arg.value, call.args[1], (resolved_fn == "re.fullmatch")


@jezz_callable
def iter_icontract_decorator_specs(
    fn_node: Annotated[
        ast.FunctionDef | ast.AsyncFunctionDef,
        InstanceGuard((ast.FunctionDef, ast.AsyncFunctionDef)),
    ],
    sym_aliases: Annotated[Mapping[IdentifierStr, BoundedText], Field(max_length=50_000)],
    dict_vars: Annotated[Mapping[IdentifierStr, Mapping[str, ast.expr]], Field(max_length=50_000)],
) -> tuple[tuple[str, ast.Lambda | None], ...]:
    """Yield ``('require'|'ensure'|'opaque', lambda_or_none)`` for icontract decorators."""
    specs: list[tuple[str, ast.Lambda | None]] = []
    for dec in fn_node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        dname = resolve_aliased_dotted_name(target, sym_aliases)
        if dname in {"icontract.snapshot", "snapshot", "icontract.invariant", "invariant"}:
            specs.append(("opaque", None))
        elif dname in {"icontract.require", "require", "icontract.ensure", "ensure"}:
            kind = "require" if dname.endswith("require") else "ensure"
            specs.append((kind, extract_icontract_cond_lambda(dec, dict_vars)))
    return tuple(specs)


@jezz_callable
def extract_isinstance_bool_var(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
) -> str | None:
    """Match ``isinstance(x, bool)`` and return ``x``'s identifier."""
    if len(call.args) != 2 or not isinstance(call.args[0], ast.Name):
        return None
    return call.args[0].id if dotted_expr_name(call.args[1]) == "bool" else None


@jezz_callable
def extract_uf_call_arg_ids(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
    known_vars: Annotated[frozenset[IdentifierStr], Field(max_length=50_000)],
) -> tuple[str, ...] | None:
    """Return tuple of ``ast.Name`` arg ids if ``call`` is positional over ``known_vars``."""
    if call.keywords or not call.args:
        return None
    ids: list[str] = []
    for arg in call.args:
        if not isinstance(arg, ast.Name) or arg.id not in known_vars:
            return None
        ids.append(arg.id)
    return tuple(ids)


@jezz_callable
def extract_simple_fstring_parts(
    node: Annotated[ast.JoinedStr, InstanceGuard(ast.JoinedStr)],
) -> tuple[str | ast.expr, ...] | None:
    """Return literal strings and unformatted value ASTs for a plain f-string."""
    parts: list[str | ast.expr] = []
    for part in node.values:
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            parts.append(part.value[:65_536])
        elif (
            isinstance(part, ast.FormattedValue)
            and part.format_spec is None
            and part.conversion < 0
        ):
            parts.append(part.value)
        else:
            return None
    return tuple(parts)


@jezz_callable
def extract_round_call_args(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
) -> tuple[ast.expr, int] | None:
    """Match ``round(x)`` or ``round(x, k)`` with literal ``0 <= k <= 12``."""
    if call.keywords or len(call.args) not in {1, 2}:
        return None
    if len(call.args) == 1:
        return call.args[0], 0
    k_node = call.args[1]
    if (
        isinstance(k_node, ast.Constant)
        and isinstance(k_node.value, int)
        and not isinstance(k_node.value, bool)
        and 0 <= k_node.value <= 12
    ):
        return call.args[0], k_node.value
    return None


@jezz_callable
def extract_open_suffix_slice(
    node: Annotated[ast.Subscript, InstanceGuard(ast.Subscript)],
) -> tuple[ast.expr, ast.expr] | None:
    """Match ``seq[start:]`` (no upper bound, no step)."""
    if (
        isinstance(node.slice, ast.Slice)
        and node.slice.lower is not None
        and node.slice.upper is None
        and node.slice.step is None
    ):
        return node.value, node.slice.lower
    return None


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
    all_nodes = tuple(ast.walk(tree))
    return SourceUnit(
        file_path=file_path,
        module_name=module_name or infer_module_name(file_path),
        source=source,
        tree=tree,
        comments=extract_comment_tokens(source),
        is_test_file=infer_is_test_file(file_path) if is_test_file is None else is_test_file,
        callables=tuple(collector.callables),
        classes=tuple(collector.classes),
        all_nodes=all_nodes,
        calls=tuple(n for n in all_nodes if isinstance(n, ast.Call)),
    )
