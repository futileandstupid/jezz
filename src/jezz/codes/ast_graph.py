"""Deterministic AST/CST import, call, topological layer, and symbol-slice graph."""

import ast
from collections import deque
from collections.abc import Mapping, Sequence
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

import icontract
from pydantic import BaseModel, Field

from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    SourceUnit,
    is_type_checking_guard,
    resolve_aliased_dotted_name,
)
from jezz.codes.dep_graph import resolve_polyglot_import_target
from jezz.codes.polyglot_ir import InspectedUnit, PolyglotUnit, SupportedLanguage
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    IdentifierStr,
    InstanceGuard,
    LineNumber,
    LoopBudget,
    NonNegativeInt,
    PositiveInt,
    ShortText,
    SourceCodeText,
    jezz_callable,
)

_MAX_SLICE_LINES: Final[int] = 240
_MAX_CALLEES_PER_SYMBOL: Final[int] = 128
_MAX_GRAPH_SYMBOLS: Final[int] = 2_000_000
_PYDANTIC_MODEL_ROOT_TAILS: Final[frozenset[str]] = frozenset({"BaseModel", "RootModel"})


class SymbolNodeKind(StrEnum):
    """Structural category of a compiled symbol in ``WorkspaceAstGraph``."""

    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    TYPE_ALIAS = "type_alias"


class SymbolGraphEntry(BaseModel):
    """Compiled workspace symbol with file span, signature summary, and outgoing call edges."""

    model_config = STRICT_FROZEN_CONFIG

    qualname: IdentifierStr
    module_name: BoundedText
    file_path: IdentifierStr
    kind: SymbolNodeKind
    start_line: LineNumber
    end_line: LineNumber
    signature_summary: ShortText
    calls: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=512),
    ] = ()
    bases: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()


class ModuleGraphEntry(BaseModel):
    """Module vertex in the workspace import DAG with topological layer and symbol inventory."""

    model_config = STRICT_FROZEN_CONFIG

    file_path: IdentifierStr
    module_name: BoundedText
    imports: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=10_000),
    ] = ()
    imported_by: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=50_000),
    ] = ()
    topological_layer: NonNegativeInt = 0
    public_symbols: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=10_000),
    ] = ()


def _matches_call_target(callee: str, target_symbol: str) -> bool:
    norm_callee = callee.replace("::", ".")
    norm_target = target_symbol.replace("::", ".")
    if norm_callee == norm_target:
        return True
    tail = norm_callee.rsplit(".", maxsplit=1)[-1]
    target_tail = norm_target.rsplit(".", maxsplit=1)[-1]
    if "." in norm_target:
        return norm_callee.endswith(f".{norm_target}")
    return tail == target_tail


def _symbol_matches_query(sym: SymbolGraphEntry, query: str) -> bool:
    norm_q = query.replace("::", ".")
    norm_qual = sym.qualname.replace("::", ".")
    if norm_qual == norm_q or norm_qual.rsplit(".", maxsplit=1)[-1] == norm_q:
        return True
    return f"{sym.module_name}.{norm_qual}" == norm_q


def _next_base_symbol_key(
    base_ref: str,
    keys_by_fqn: Mapping[str, str],
    unique_tail_keys: Mapping[str, str],
) -> tuple[bool, str]:
    if base_ref in keys_by_fqn:
        return False, keys_by_fqn[base_ref]
    tail = base_ref.rsplit(".", maxsplit=1)[-1]
    if tail in _PYDANTIC_MODEL_ROOT_TAILS:
        return True, ""
    if "." not in base_ref and tail in unique_tail_keys:
        return False, unique_tail_keys[tail]
    return False, ""


def _class_symbol_reaches_pydantic(
    seed_key: str,
    bases_by_key: Mapping[str, tuple[str, ...]],
    keys_by_fqn: Mapping[str, str],
    unique_tail_keys: Mapping[str, str],
    budget: LoopBudget,
) -> bool:
    queue: deque[str] = deque([seed_key])
    visited: set[str] = {seed_key}
    while queue:
        budget.tick()
        curr = queue.popleft()
        for base_ref in bases_by_key.get(curr, ()):
            is_root, nxt_key = _next_base_symbol_key(base_ref, keys_by_fqn, unique_tail_keys)
            if is_root:
                return True
            if nxt_key and nxt_key not in visited:
                visited.add(nxt_key)
                queue.append(nxt_key)
    return False


class WorkspaceAstGraph(BaseModel):
    """Deterministic whole-workspace import, call, and symbol property graph."""

    model_config = STRICT_FROZEN_CONFIG

    modules: Annotated[
        tuple[ModuleGraphEntry, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=100_000),
    ] = ()
    symbols: Annotated[
        tuple[SymbolGraphEntry, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=2_000_000),
    ] = ()
    has_import_cycles: bool = False

    @jezz_callable
    def find_callers(
        self,
        target_symbol: IdentifierStr,
    ) -> Annotated[tuple[SymbolGraphEntry, ...], Field(max_length=4096)]:
        """Return all workspace symbols whose AST/CST body invokes ``target_symbol``."""
        matched = [
            sym
            for sym in self.symbols
            if any(_matches_call_target(callee, target_symbol) for callee in sym.calls)
        ]
        return tuple(matched[:4096])

    @jezz_callable
    def find_symbols(
        self,
        symbol_query: IdentifierStr,
    ) -> Annotated[tuple[SymbolGraphEntry, ...], Field(max_length=1024)]:
        """Return symbols matching ``symbol_query`` by exact qualname, tail, or module qualname."""
        matched = [sym for sym in self.symbols if _symbol_matches_query(sym, symbol_query)]
        return tuple(matched[:1024])

    @jezz_callable
    def module_neighbors(self, file_or_module: IdentifierStr) -> ModuleGraphEntry | None:
        """Look up a ``ModuleGraphEntry`` by relative ``file_path`` or dotted ``module_name``."""
        for entry in self.modules:
            if file_or_module in (entry.file_path, entry.module_name):
                return entry
        return None

    @jezz_callable
    def to_compact_brief(self, *, max_modules: PositiveInt = 32) -> BoundedText:
        """Render a high-density topological summary of workspace modules, imports, and symbols."""
        if not self.modules:
            return "Workspace AST Graph: 0 source modules."
        ordered = sorted(self.modules, key=lambda m: (m.topological_layer, m.file_path))
        lines = [
            f"Workspace AST Graph ({len(self.modules)} module(s), "
            f"{len(self.symbols)} symbol(s), cycles={self.has_import_cycles}):"
        ]
        for mod in ordered[:max_modules]:
            deps = list(mod.imports[:8])
            syms = list(mod.public_symbols[:10])
            lines.append(
                f"- [L{mod.topological_layer}] {mod.file_path} ({mod.module_name}): "
                f"imports={deps}, symbols={syms}"
            )
        extra = len(ordered) - max_modules
        if extra > 0:
            lines.append(f"- ... (+{extra} additional module(s))")
        return "\n".join(lines)[:60_000]

    @jezz_callable
    def pydantic_model_classes(self) -> frozenset[IdentifierStr]:
        """Return qualified and file-scoped identifiers for all transitive Pydantic model classes."""
        cls_syms = [s for s in self.symbols if s.kind == SymbolNodeKind.CLASS]
        if not cls_syms:
            return frozenset()
        bases_by_key: dict[str, tuple[str, ...]] = {}
        keys_by_fqn: dict[str, str] = {}
        tail_buckets: dict[str, list[str]] = {}
        for sym in cls_syms:
            key = f"{sym.file_path}::{sym.qualname}"
            bases_by_key[key] = sym.bases
            if sym.module_name:
                keys_by_fqn[f"{sym.module_name}.{sym.qualname}"] = key
            tail_buckets.setdefault(sym.qualname, []).append(key)
        unique_tails = {t: ks[0] for t, ks in tail_buckets.items() if len(ks) == 1}
        budget = LoopBudget(max_steps=max(64, len(cls_syms) * 16 + 64))
        matched: set[str] = set()
        for sym in cls_syms:
            key = f"{sym.file_path}::{sym.qualname}"
            if _class_symbol_reaches_pydantic(key, bases_by_key, keys_by_fqn, unique_tails, budget):
                matched.add(key)
                if sym.module_name:
                    matched.add(f"{sym.module_name}.{sym.qualname}")
        return frozenset(matched)


def _start_line_with_decorators(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
) -> int:
    if node.decorator_list:
        return min(node.lineno, *(dec.lineno for dec in node.decorator_list))
    return node.lineno


def _fast_dotted_expr(expr: ast.expr, *, remaining_depth: int = 32) -> str:
    if remaining_depth <= 0:
        return ""
    target = expr.value if isinstance(expr, ast.Subscript) else expr
    if isinstance(target, ast.Call):
        target = target.func
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        prefix = _fast_dotted_expr(target.value, remaining_depth=remaining_depth - 1)
        return f"{prefix}.{target.attr}" if prefix else target.attr
    return ""


def _collect_local_callees(ctx: CallableContext) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for sub in ctx.local_nodes:
        if not isinstance(sub, ast.Call):
            continue
        dotted = _fast_dotted_expr(sub.func)
        if dotted and len(dotted) <= 256 and dotted not in seen:
            seen[dotted] = None
            if len(seen) >= _MAX_CALLEES_PER_SYMBOL:
                break
    return tuple(seen)


def _format_arg_item(arg: ast.arg, *, prefix: str = "", suffix: str = "") -> str:
    ann = f": {ast.unparse(arg.annotation)}" if arg.annotation is not None else ""
    return f"{prefix}{arg.arg}{ann}{suffix}"


def _format_callable_signature(ctx: CallableContext) -> str:
    fn = ctx.node
    prefix = "async def" if isinstance(fn, ast.AsyncFunctionDef) else "def"
    arg_parts = [_format_arg_item(a) for a in fn.args.posonlyargs + fn.args.args]
    if fn.args.vararg is not None:
        arg_parts.append(_format_arg_item(fn.args.vararg, prefix="*"))
    arg_parts.extend(_format_arg_item(a, suffix="=...") for a in fn.args.kwonlyargs)
    if fn.args.kwarg is not None:
        arg_parts.append(_format_arg_item(fn.args.kwarg, prefix="**"))
    ret_str = f" -> {ast.unparse(fn.returns)}" if fn.returns is not None else ""
    raw = f"{prefix} {ctx.qualname}({', '.join(arg_parts)}){ret_str}"
    return raw[:512]


def _format_class_member_item(stmt: ast.stmt) -> str | None:
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        name = stmt.target.id
        if not name.startswith("_") and name != "model_config":
            return f"{name}: {ast.unparse(stmt.annotation)}"
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
        first_target = stmt.targets[0]
        if isinstance(first_target, ast.Name):
            name = first_target.id
            if not name.startswith("_") and name != "model_config":
                return f"{name}={ast.unparse(stmt.value)}"
    return None


def _format_class_signature(cls_node: ast.ClassDef) -> str:
    bases = [ast.unparse(b) for b in cls_node.bases[:4]]
    base_str = f"({', '.join(bases)})" if bases else ""
    members = [
        m for stmt in cls_node.body[:16] if (m := _format_class_member_item(stmt)) is not None
    ]
    member_str = f" {{{', '.join(members[:12])}}}" if members else ""
    return f"class {cls_node.name}{base_str}{member_str}"[:512]


def _safe_str(val: str, limit: int) -> str:
    if not val.isascii():
        try:
            val.encode("utf-8")
        except UnicodeEncodeError:
            val = val.encode("utf-8", errors="backslashreplace").decode("utf-8")
    return val[:limit]


def _follow_reexport_aliases(
    target: str,
    workspace_aliases: Mapping[str, Mapping[str, str]],
) -> str:
    curr = target
    seen: set[str] = set()
    budget = LoopBudget(max_steps=32)
    while "." in curr and curr not in seen:
        budget.tick()
        seen.add(curr)
        mod_part, sym_part = curr.rsplit(".", maxsplit=1)
        mod_aliases = workspace_aliases.get(mod_part)
        if mod_aliases is None or sym_part not in mod_aliases:
            break
        curr = mod_aliases[sym_part]
    return curr


def _extract_class_bases(
    unit: SourceUnit,
    cls_node: ast.ClassDef,
    local_cls: frozenset[str],
    workspace_aliases: Mapping[str, Mapping[str, str]],
) -> tuple[str, ...]:
    resolved: dict[str, None] = {}
    for base_expr in cls_node.bases[:64]:
        raw = resolve_aliased_dotted_name(base_expr, unit.bindings.sym_aliases)
        if not raw:
            continue
        if "." not in raw and raw in local_cls:
            raw = f"{unit.module_name}.{raw}" if unit.module_name else raw
        canon = _safe_str(_follow_reexport_aliases(raw, workspace_aliases), 256)
        if canon:
            resolved[canon] = None
    return tuple(resolved)


def _extract_python_unit_symbols(
    unit: SourceUnit,
    workspace_aliases: Mapping[str, Mapping[str, str]] = MappingProxyType({}),
) -> list[SymbolGraphEntry]:
    entries: list[SymbolGraphEntry] = []
    mod = _safe_str(unit.module_name, 65_536)
    fp = _safe_str(unit.file_path, 256)
    local_cls = frozenset(c.name for c in unit.classes)
    for cls_node in unit.classes:
        start_ln = max(1, _start_line_with_decorators(cls_node))
        entries.append(
            SymbolGraphEntry.model_construct(
                qualname=_safe_str(cls_node.name, 256),
                module_name=mod,
                file_path=fp,
                kind=SymbolNodeKind.CLASS,
                start_line=start_ln,
                end_line=max(start_ln, cls_node.end_lineno or start_ln),
                signature_summary=_safe_str(_format_class_signature(cls_node), 512),
                calls=(),
                bases=_extract_class_bases(unit, cls_node, local_cls, workspace_aliases),
            )
        )
    for stmt in unit.tree.body:
        if isinstance(stmt, ast.TypeAlias):
            start_ln = max(1, stmt.lineno)
            entries.append(
                SymbolGraphEntry.model_construct(
                    qualname=_safe_str(stmt.name.id, 256),
                    module_name=mod,
                    file_path=fp,
                    kind=SymbolNodeKind.TYPE_ALIAS,
                    start_line=start_ln,
                    end_line=max(start_ln, stmt.end_lineno or start_ln),
                    signature_summary=_safe_str(
                        f"type {stmt.name.id} = {ast.unparse(stmt.value)}", 512
                    ),
                    calls=(),
                )
            )
    for ctx in unit.callables:
        if ctx.in_type_checking:
            continue
        start_ln = max(1, _start_line_with_decorators(ctx.node))
        kind = SymbolNodeKind.METHOD if ctx.enclosing_class is not None else SymbolNodeKind.FUNCTION
        entries.append(
            SymbolGraphEntry.model_construct(
                qualname=_safe_str(ctx.qualname, 256),
                module_name=mod,
                file_path=fp,
                kind=kind,
                start_line=start_ln,
                end_line=max(start_ln, ctx.node.end_lineno or start_ln),
                signature_summary=_safe_str(_format_callable_signature(ctx), 512),
                calls=tuple(_safe_str(c, 256) for c in _collect_local_callees(ctx)),
            )
        )
    return entries


def _extract_polyglot_unit_symbols(unit: PolyglotUnit) -> list[SymbolGraphEntry]:
    entries: list[SymbolGraphEntry] = []
    for decl in unit.types:
        kind = SymbolNodeKind.TYPE_ALIAS if decl.kind == "type_alias" else SymbolNodeKind.CLASS
        entries.append(
            SymbolGraphEntry(
                qualname=decl.name,
                module_name=unit.module_name,
                file_path=unit.file_path,
                kind=kind,
                start_line=decl.line,
                end_line=max(decl.line, decl.end_line),
                signature_summary=(decl.signature_summary or f"{decl.kind} {decl.name}")[:512],
            )
        )
    for fn in unit.callables:
        kind = SymbolNodeKind.METHOD if fn.enclosing_type else SymbolNodeKind.FUNCTION
        entries.append(
            SymbolGraphEntry(
                qualname=fn.qualname,
                module_name=unit.module_name,
                file_path=unit.file_path,
                kind=kind,
                start_line=fn.start_line,
                end_line=max(fn.start_line, fn.end_line),
                signature_summary=(fn.signature_summary or f"fn {fn.qualname}")[:512],
                calls=fn.calls[:128],
            )
        )
    return entries


def _extract_unit_symbols(
    unit: InspectedUnit,
    workspace_aliases: Mapping[str, Mapping[str, str]] = MappingProxyType({}),
) -> list[SymbolGraphEntry]:
    if isinstance(unit, SourceUnit):
        return _extract_python_unit_symbols(unit, workspace_aliases)
    return _extract_polyglot_unit_symbols(unit)


def _resolve_relative_import(
    current_module: str,
    level: int,
    target_mod: str | None,
) -> str:
    if level <= 0:
        return target_mod or ""
    parts = current_module.split(".") if current_module else []
    keep = max(0, len(parts) - level)
    prefix = ".".join(parts[:keep])
    if prefix and target_mod:
        return f"{prefix}.{target_mod}"
    return prefix or (target_mod or "")


def _iter_runtime_import_candidates(unit: SourceUnit) -> list[str]:
    candidates: list[str] = []
    stack: list[ast.AST] = list(reversed(unit.tree.body))
    budget = LoopBudget(max_steps=100_000)
    while stack:
        budget.tick()
        node = stack.pop()
        if isinstance(node, ast.If):
            if not is_type_checking_guard(node.test):
                stack.extend(reversed(node.body))
            stack.extend(reversed(node.orelse))
            continue
        if isinstance(node, ast.Import):
            candidates.extend(alias.name for alias in node.names)
            continue
        if isinstance(node, ast.ImportFrom):
            base = _resolve_relative_import(unit.module_name, node.level, node.module)
            if base:
                candidates.append(base)
                candidates.extend(
                    f"{base}.{alias.name}" for alias in node.names if alias.name != "*"
                )
            continue
        if isinstance(node, ast.Try | ast.With | ast.AsyncWith | ast.For | ast.AsyncFor):
            stack.extend(reversed(list(ast.iter_child_nodes(node))))
    return candidates


def _resolve_polyglot_import_edge(
    unit: PolyglotUnit,
    known_same_lang: frozenset[str],
) -> set[str]:
    return {
        hit
        for imp in unit.imports
        if (hit := resolve_polyglot_import_target(unit.language, imp, known_same_lang))
    }


def _unit_graph_key(unit: InspectedUnit) -> str:
    lang = "py" if isinstance(unit, SourceUnit) else str(unit.language)
    return f"{lang}:{unit.module_name or unit.file_path}"


def _index_known_modules_by_lang(
    units: Sequence[InspectedUnit],
) -> tuple[frozenset[str], dict[SupportedLanguage, frozenset[str]]]:
    py_known = frozenset(
        u.module_name for u in units if isinstance(u, SourceUnit) and u.module_name
    )
    poly_known: dict[SupportedLanguage, frozenset[str]] = {}
    for lang in SupportedLanguage:
        if lang != SupportedLanguage.PYTHON:
            poly_known[lang] = frozenset(
                u.module_name
                for u in units
                if isinstance(u, PolyglotUnit) and u.language == lang and u.module_name
            )
    return py_known, poly_known


def _record_edge(
    outgoing: dict[str, set[str]],
    incoming: dict[str, set[str]],
    src_key: str,
    dst_key: str,
) -> None:
    if dst_key in outgoing and dst_key != src_key:
        outgoing[src_key].add(dst_key)
        incoming[dst_key].add(src_key)


def _match_prefix_fast(candidate: str, known_mods: frozenset[str]) -> str:
    probe = candidate
    for _ in range(32):
        if not probe:
            return ""
        if probe in known_mods:
            return probe
        if "." not in probe:
            return ""
        probe = probe.rsplit(".", maxsplit=1)[0]
    return ""


def _record_python_unit_edges(
    unit: SourceUnit,
    py_known: frozenset[str],
    outgoing: dict[str, set[str]],
    incoming: dict[str, set[str]],
) -> None:
    if not unit.module_name:
        return
    src_key = _unit_graph_key(unit)
    for raw in _iter_runtime_import_candidates(unit):
        hit = _match_prefix_fast(raw, py_known)
        if hit and hit != unit.module_name:
            _record_edge(outgoing, incoming, src_key, f"py:{hit}")


def _record_polyglot_unit_edges(
    unit: PolyglotUnit,
    lang_known: frozenset[str],
    outgoing: dict[str, set[str]],
    incoming: dict[str, set[str]],
) -> None:
    src_key = _unit_graph_key(unit)
    for hit in _resolve_polyglot_import_edge(unit, lang_known):
        if hit != unit.module_name:
            _record_edge(outgoing, incoming, src_key, f"{unit.language}:{hit}")


def _build_import_edges(
    units: Sequence[InspectedUnit],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    py_known, poly_known = _index_known_modules_by_lang(units)
    keys = [_unit_graph_key(u) for u in units]
    outgoing: dict[str, set[str]] = {k: set() for k in keys}
    incoming: dict[str, set[str]] = {k: set() for k in keys}
    for unit in units:
        if isinstance(unit, SourceUnit):
            _record_python_unit_edges(unit, py_known, outgoing, incoming)
        else:
            lang_known = poly_known.get(unit.language, frozenset())
            _record_polyglot_unit_edges(unit, lang_known, outgoing, incoming)
    return outgoing, incoming


def _compute_topological_layers(
    outgoing: Mapping[str, set[str]],
    incoming: Mapping[str, set[str]],
) -> tuple[dict[str, int], bool]:
    rem_deps: dict[str, int] = {mod: len(deps) for mod, deps in outgoing.items()}
    layers: dict[str, int] = {mod: 0 for mod in outgoing}
    queue: deque[str] = deque(sorted(mod for mod, deg in rem_deps.items() if deg == 0))
    visited = 0
    budget = LoopBudget(max_steps=max(32, len(outgoing) * 8))
    while queue:
        budget.tick()
        curr = queue.popleft()
        visited += 1
        next_layer = layers[curr] + 1
        for dependent in sorted(incoming.get(curr, set())):
            layers[dependent] = max(layers[dependent], next_layer)
            rem_deps[dependent] -= 1
            if rem_deps[dependent] == 0:
                queue.append(dependent)
    has_cycles = visited < len(outgoing)
    return layers, has_cycles


def _strip_lang_prefix(graph_key: str) -> str:
    return graph_key.split(":", maxsplit=1)[1] if ":" in graph_key else graph_key


@jezz_callable
def build_workspace_import_map(
    units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
) -> Annotated[dict[str, tuple[str, ...]], InstanceGuard(dict)]:
    """Compute resolved intra-workspace module imports per ``file_path``."""
    outgoing, _ = _build_import_edges(units)
    return {
        unit.file_path: tuple(
            sorted(
                {_strip_lang_prefix(k)[:256] for k in outgoing.get(_unit_graph_key(unit), set())}
            )
        )[:256]
        for unit in units
    }


@icontract.ensure(lambda units, result: len(result.modules) == len(units))
@jezz_callable
def build_workspace_ast_graph(
    units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
) -> WorkspaceAstGraph:
    """Build a deterministic import, call, and topological-layer graph across ``units``."""
    outgoing, incoming = _build_import_edges(units)
    layers, has_cycles = _compute_topological_layers(outgoing, incoming)
    workspace_aliases: dict[str, Mapping[str, str]] = {
        u.module_name: u.bindings.sym_aliases
        for u in units
        if isinstance(u, SourceUnit) and u.module_name
    }
    all_symbols: list[SymbolGraphEntry] = []
    module_entries: list[ModuleGraphEntry] = []

    for unit in sorted(units, key=lambda u: u.file_path):
        unit_syms = _extract_unit_symbols(unit, workspace_aliases)
        all_symbols.extend(unit_syms)
        pub_names = tuple(
            sym.qualname
            for sym in unit_syms
            if "." not in sym.qualname and not sym.qualname.startswith("_")
        )
        g_key = _unit_graph_key(unit)
        dep_names = sorted({_strip_lang_prefix(k)[:256] for k in outgoing.get(g_key, set())})
        rev_names = sorted({_strip_lang_prefix(k)[:256] for k in incoming.get(g_key, set())})
        module_entries.append(
            ModuleGraphEntry.model_construct(
                file_path=_safe_str(unit.file_path, 256),
                module_name=_safe_str(unit.module_name, 65_536),
                imports=tuple(dep_names)[:256],
                imported_by=tuple(rev_names)[:256],
                topological_layer=max(0, layers.get(g_key, 0)),
                public_symbols=pub_names[:512],
            )
        )

    return WorkspaceAstGraph.model_construct(
        modules=tuple(module_entries),
        symbols=tuple(all_symbols[:_MAX_GRAPH_SYMBOLS]),
        has_import_cycles=has_cycles,
    )


def _format_line_window(unit: InspectedUnit, entry: SymbolGraphEntry) -> str:
    src_lines = unit.source.splitlines()
    lo = max(1, entry.start_line)
    hi = min(len(src_lines), entry.end_line, lo + _MAX_SLICE_LINES - 1)
    snippet = "\n".join(src_lines[lo - 1 : hi])
    return f"# {entry.file_path}:L{lo}-L{hi} ({entry.kind} {entry.qualname})\n{snippet}\n"


@jezz_callable
def extract_symbol_source_slice(
    units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)],
    symbol_query: IdentifierStr,
    *,
    file_path: IdentifierStr | None = None,
) -> SourceCodeText:
    """Extract the exact AST/CST source lines for ``symbol_query`` without loading full files."""
    filtered_units = (
        tuple(u for u in units if u.file_path == file_path) if file_path is not None else units
    )
    graph = build_workspace_ast_graph(filtered_units)
    matches = graph.find_symbols(symbol_query)
    if not matches:
        scope_note = f" in '{file_path}'" if file_path is not None else ""
        return f"# NOT_FOUND: Symbol '{symbol_query}' was not found{scope_note}.\n"
    by_path = {u.file_path: u for u in filtered_units}
    rendered: list[str] = []
    for entry in matches[:4]:
        unit = by_path.get(entry.file_path)
        if unit is not None:
            rendered.append(_format_line_window(unit, entry))
    return "\n".join(rendered)[:65_536]


def _base_is_unit_pydantic(
    raw_base: str,
    local_cls: frozenset[str],
    local_pyd: set[str],
    known_pyd: frozenset[str],
) -> bool:
    if raw_base in known_pyd or raw_base in local_pyd:
        return True
    if raw_base in local_cls:
        return False
    return raw_base.rsplit(".", maxsplit=1)[-1] in _PYDANTIC_MODEL_ROOT_TAILS


@jezz_callable
def resolve_unit_pydantic_classes(
    unit: GuardedSourceUnit,
    *,
    ast_graph: WorkspaceAstGraph | None = None,
) -> frozenset[IdentifierStr]:
    """Return class names in ``unit`` whose transitive base closure reaches BaseModel/RootModel."""
    if not unit.classes:
        return frozenset()
    active_graph = ast_graph if ast_graph is not None else build_workspace_ast_graph((unit,))
    known_pyd = active_graph.pydantic_model_classes()
    local_cls = frozenset(c.name for c in unit.classes)
    local_pyd: set[str] = {
        c.name
        for c in unit.classes
        if f"{unit.file_path}::{c.name}" in known_pyd
        or (bool(unit.module_name) and f"{unit.module_name}.{c.name}" in known_pyd)
    }
    budget = LoopBudget(max_steps=max(32, len(unit.classes) * len(unit.classes) + 16))
    changed = True
    while changed:
        budget.tick()
        changed = False
        for cls_node in unit.classes:
            if cls_node.name in local_pyd:
                continue
            if any(
                _base_is_unit_pydantic(
                    resolve_aliased_dotted_name(b, unit.bindings.sym_aliases),
                    local_cls,
                    local_pyd,
                    known_pyd,
                )
                for b in cls_node.bases
            ):
                local_pyd.add(cls_node.name)
                changed = True
    return frozenset(local_pyd)
