"""Class duty isolation, LCOM4 state-cohesion graph, and WMC panel capacity analysis."""

import ast
from collections import deque
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    SourceUnit,
    class_base_tails,
    dotted_expr_name,
    is_enum_class,
    is_node_visitor_class,
    is_protocol_class,
    iter_local_scope_nodes,
    resolve_aliased_dotted_name,
)
from jezz.codes.complexity import (
    ContainerBindingSnapshot,
    collect_python_container_bindings,
    compute_callable_metrics,
    eval_python_const_str,
    iter_python_scope_nodes,
    merge_scoped_container_bindings,
    strip_leading_docstring,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    InstanceGuard,
    LineNumber,
    LoopBudget,
    NonNegativeInt,
    jezz_callable,
)

MAX_CLASS_WMC_LIMIT: Final[int] = 35
MAX_PUBLIC_METHODS_LIMIT: Final[int] = 7
MAX_BEHAVIORAL_FIELDS_LIMIT: Final[int] = 5
MAX_LCOM4_COMPONENTS: Final[int] = 1

_EXTERNAL_IO_CALLS: Final[frozenset[str]] = frozenset(
    {
        "open",
        "read_bounded_text",
        "socket.socket",
        "subprocess.run",
        "subprocess.Popen",
        "subprocess.call",
        "subprocess.check_output",
        "urllib.request.urlopen",
        "requests.get",
        "requests.post",
        "httpx.get",
        "httpx.post",
    }
)
_EXEMPT_METHOD_DEC_TAILS: Final[frozenset[str]] = frozenset(
    {"classmethod", "staticmethod", "abstractmethod", "overload", "property"}
)


class ClassCohesionMetrics(BaseModel):
    """Cohesion, role-purity, and structural panel-capacity measurements for a class."""

    model_config = STRICT_FROZEN_CONFIG

    class_name: IdentifierStr
    line: LineNumber
    is_schema_or_value: bool
    performs_external_io: bool
    wmc: NonNegativeInt
    public_method_count: NonNegativeInt
    instance_field_count: NonNegativeInt
    lcom4: NonNegativeInt
    stateless_methods: Annotated[tuple[IdentifierStr, ...], Field(max_length=1024)]


def _direct_methods(cls_node: ast.ClassDef) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [
        stmt for stmt in cls_node.body if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _decorator_tails(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    return {dotted_expr_name(dec).rsplit(".", maxsplit=1)[-1] for dec in func.decorator_list}


def _is_pure_dataclass(cls_node: ast.ClassDef, methods: Sequence[ast.AST]) -> bool:
    dec_tails = {dotted_expr_name(d).rsplit(".", maxsplit=1)[-1] for d in cls_node.decorator_list}
    return "dataclass" in dec_tails and len(methods) == 0


def _class_performs_io(methods: Sequence[ast.FunctionDef | ast.AsyncFunctionDef]) -> bool:
    for method in methods:
        for node in iter_local_scope_nodes(method):
            if not isinstance(node, ast.Call):
                continue
            callee = dotted_expr_name(node.func)
            if callee in _EXTERNAL_IO_CALLS:
                return True
            if isinstance(node.func, ast.Attribute) and node.func.attr in {
                "execute",
                "executemany",
            }:
                return True
    return False


def _collect_written_instance_fields(
    cls_node: ast.ClassDef,
    methods: Sequence[ast.FunctionDef | ast.AsyncFunctionDef],
) -> set[str]:
    fields: set[str] = set()
    for stmt in cls_node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            ann_name = dotted_expr_name(stmt.annotation).rsplit(".", maxsplit=1)[-1]
            if ann_name != "ClassVar":
                fields.add(stmt.target.id)
    for method in methods:
        for node in iter_local_scope_nodes(method):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "self"
                and isinstance(node.ctx, ast.Store)
            ):
                fields.add(node.attr)
    return fields


def _is_not_implemented_sentinel(method: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    body = strip_leading_docstring(method.body)
    if len(body) != 1:
        return False
    first = body[0]
    if not isinstance(first, ast.Raise) or first.exc is None:
        return False
    return dotted_expr_name(first.exc).rsplit(".", maxsplit=1)[-1] == "NotImplementedError"


def _collect_attr_self_ids(scope_nodes: Sequence[ast.AST]) -> set[int]:
    ids: set[int] = set()
    for node in scope_nodes:
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
        ):
            ids.add(id(node.value))
    return ids


def _extract_method_self_footprint(
    method: ast.FunctionDef | ast.AsyncFunctionDef,
    all_method_names: frozenset[str],
    written_fields: frozenset[str],
) -> tuple[set[str], set[str], bool]:
    """Return ``(accessed_fields, called_self_methods, uses_super_or_self_ref)``."""
    scope_nodes = list(iter_local_scope_nodes(method))
    attr_self_ids = _collect_attr_self_ids(scope_nodes)
    fields: set[str] = set()
    calls: set[str] = set()
    uses_self_or_super = False
    for node in scope_nodes:
        if isinstance(node, ast.Call) and dotted_expr_name(node.func) == "super":
            uses_self_or_super = True
        if isinstance(node, ast.Name) and node.id == "self" and id(node) not in attr_self_ids:
            uses_self_or_super = True
            fields |= set(written_fields)
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
        ):
            uses_self_or_super = True
            if node.attr in all_method_names:
                calls.add(node.attr)
            else:
                fields.add(node.attr)
    return fields, calls, uses_self_or_super


def _count_connected_components(adjacency: Mapping[str, set[str]]) -> int:
    """Count connected components in an undirected method-cohesion graph."""
    if not adjacency:
        return 0
    visited: set[str] = set()
    components = 0
    budget = LoopBudget(max_steps=max(32, len(adjacency) * 8))
    for seed in sorted(adjacency):
        if seed in visited:
            continue
        components += 1
        visited.add(seed)
        queue: deque[str] = deque([seed])
        while queue:
            budget.tick()
            curr = queue.popleft()
            for nxt in adjacency[curr]:
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
    return components


def _build_method_adjacency(
    method_fields: Mapping[str, set[str]],
    method_calls: Mapping[str, set[str]],
) -> dict[str, set[str]]:
    active = sorted(method_fields)
    adjacency: dict[str, set[str]] = {name: set() for name in active}
    for idx, m1 in enumerate(active):
        for m2 in active[idx + 1 :]:
            if (method_fields[m1] & method_fields[m2]) or (
                m2 in method_calls[m1] or m1 in method_calls[m2]
            ):
                adjacency[m1].add(m2)
                adjacency[m2].add(m1)
    return adjacency


def _analyze_lcom4_and_stateless(
    methods: Sequence[ast.FunctionDef | ast.AsyncFunctionDef],
    *,
    written_fields: frozenset[str],
    is_visitor: bool,
) -> tuple[int, tuple[str, ...]]:
    all_names = frozenset(m.name for m in methods)
    method_fields: dict[str, set[str]] = {}
    method_calls: dict[str, set[str]] = {}
    stateless: list[str] = []

    for m in methods:
        is_dunder = m.name.startswith("__") and m.name.endswith("__")
        decs = _decorator_tails(m)
        if (
            is_dunder
            or (decs & {"classmethod", "staticmethod", "abstractmethod", "overload"})
            or _is_not_implemented_sentinel(m)
        ):
            continue
        fields, calls, touched = _extract_method_self_footprint(m, all_names, written_fields)
        if not touched:
            if not (is_visitor and m.name.startswith("visit_")):
                stateless.append(m.name)
            continue
        if is_visitor and m.name == "visit":
            calls |= {other.name for other in methods if other.name.startswith("visit_")}
        method_fields[m.name] = fields
        method_calls[m.name] = calls

    adjacency = _build_method_adjacency(method_fields, method_calls)
    return _count_connected_components(adjacency), tuple(stateless)


@jezz_callable
def compute_class_cohesion(
    cls_node: ast.ClassDef,
    *,
    is_pydantic_schema: bool = False,
) -> ClassCohesionMetrics:
    """Compute role purity, WMC, public method arity, field count, and LCOM4 for ``cls_node``."""
    methods = _direct_methods(cls_node)
    is_visitor = is_node_visitor_class(cls_node)
    is_pyd = is_pydantic_schema or bool(class_base_tails(cls_node) & {"BaseModel", "RootModel"})
    is_val = is_enum_class(cls_node) or is_protocol_class(cls_node)
    is_schema = is_pyd or is_val or _is_pure_dataclass(cls_node, methods)
    wmc = sum(
        compute_callable_metrics(
            m,
            qualname=f"{cls_node.name}.{m.name}",
            is_method=True,
        ).cognitive_complexity
        for m in methods
    )
    public_count = sum(
        1
        for m in methods
        if not m.name.startswith("_")
        and not (_decorator_tails(m) & _EXEMPT_METHOD_DEC_TAILS)
        and not (is_visitor and m.name.startswith("visit_"))
    )
    fields = _collect_written_instance_fields(cls_node, methods)
    lcom4, stateless = (
        (0, ())
        if is_schema
        else _analyze_lcom4_and_stateless(
            methods,
            written_fields=frozenset(fields),
            is_visitor=is_visitor,
        )
    )
    return ClassCohesionMetrics(
        class_name=cls_node.name,
        line=cls_node.lineno,
        is_schema_or_value=is_schema,
        performs_external_io=_class_performs_io(methods),
        wmc=wmc,
        public_method_count=public_count,
        instance_field_count=len(fields),
        lcom4=lcom4,
        stateless_methods=stateless,
    )


_REFLECTIVE_MUT_TAILS: Final[frozenset[str]] = frozenset(
    {
        "locals",
        "vars",
        "eval",
        "exec",
        "setattr",
        "delattr",
        "__setattr__",
        "__delattr__",
        "__new__",
        "_getframe",
        "currentframe",
    }
)
_SAFE_METHOD_DECORATOR_TAILS: Final[frozenset[str]] = frozenset(
    {
        "require",
        "ensure",
        "jezz_callable",
        "jezz_generator",
        "validate_call",
        "property",
        "cached_property",
        "staticmethod",
        "classmethod",
        "abstractmethod",
        "overload",
        "override",
        "final",
        "lru_cache",
    }
)
_FORBIDDEN_CLS_DUNDERS: Final[frozenset[str]] = frozenset(
    {
        "__setattr__",
        "__delattr__",
        "__getattribute__",
        "__getattr__",
        "__init_subclass__",
        "__new__",
    }
)
_PURE_UF_METHODS: Final[frozenset[str]] = frozenset(
    {
        "get",
        "format",
        "strip",
        "lstrip",
        "rstrip",
        "lower",
        "upper",
        "startswith",
        "endswith",
        "removeprefix",
        "removesuffix",
        "replace",
        "join",
        "split",
    }
)
_PURE_UF_BUILTINS: Final[frozenset[str]] = frozenset(
    {"len", "min", "max", "abs", "bool", "int", "str", "tuple", "frozenset", "any", "all"}
)
_IMMUT_GLOBAL_CTORS: Final[frozenset[str]] = frozenset(
    {"MappingProxyType", "frozenset", "tuple", "compile"}
)
_IMPURE_UF_NODES: Final[tuple[type[ast.AST], ...]] = (
    ast.Raise,
    ast.Yield,
    ast.YieldFrom,
    ast.Global,
    ast.Nonlocal,
    ast.Delete,
    ast.AugAssign,
    ast.Await,
    ast.With,
    ast.AsyncWith,
    ast.Try,
)


def _has_reflective_mut_call(node: ast.AST) -> bool:
    return any(
        (
            isinstance(sub, ast.Call)
            and dotted_expr_name(sub.func).rsplit(".", maxsplit=1)[-1] in _REFLECTIVE_MUT_TAILS
        )
        or (isinstance(sub, ast.Attribute) and sub.attr.startswith("__"))
        for sub in ast.walk(node)
    )


def _extract_self_attr_assign(stmt: ast.stmt, recv_id: str) -> tuple[str, ast.expr] | None:
    tgt: ast.expr | None = None
    val: ast.expr | None = None
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
        tgt, val = stmt.targets[0], stmt.value
    elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        tgt, val = stmt.target, stmt.value
    if (
        isinstance(tgt, ast.Attribute)
        and isinstance(tgt.value, ast.Name)
        and tgt.value.id == recv_id
        and not tgt.attr.startswith("__")
        and val is not None
    ):
        return tgt.attr, val
    return None


@jezz_callable
def extract_init_self_assigns(
    fn_node: Annotated[
        ast.FunctionDef | ast.AsyncFunctionDef,
        InstanceGuard((ast.FunctionDef, ast.AsyncFunctionDef)),
    ],
) -> tuple[tuple[IdentifierStr, ast.expr], ...] | None:
    """Extract straight-line ``self.<attr> = <rhs>`` assignments after leading raise guards."""
    pos_args = [*fn_node.args.posonlyargs, *fn_node.args.args]
    if (
        not pos_args
        or pos_args[0].arg != "self"
        or _has_reflective_mut_call(fn_node)
        or any(isinstance(sub, ast.NamedExpr) for sub in ast.walk(fn_node))
    ):
        return None
    recv_id = pos_args[0].arg
    pairs: list[tuple[str, ast.expr]] = []
    past_guards = False
    for stmt in fn_node.body:
        if (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        ):
            continue
        if (
            not past_guards
            and isinstance(stmt, ast.If)
            and not stmt.orelse
            and stmt.body
            and isinstance(stmt.body[-1], ast.Raise)
            and not any(isinstance(sub, ast.Name) and sub.id == recv_id for sub in ast.walk(stmt))
        ):
            continue
        past_guards = True
        hit = _extract_self_attr_assign(stmt, recv_id)
        if hit is None:
            return None
        pairs.append(hit)
    return tuple(pairs) if pairs else None


def _is_safe_cls_body_assign(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.AnnAssign):
        return (
            isinstance(stmt.target, ast.Name)
            and not stmt.target.id.startswith("__")
            and (stmt.value is None or isinstance(stmt.value, ast.Constant))
        )
    if isinstance(stmt, ast.Assign):
        return isinstance(stmt.value, ast.Constant) and all(
            isinstance(t, ast.Name) and not t.id.startswith("__") for t in stmt.targets
        )
    return False


def _is_pure_recv_projection(
    sub: ast.Name,
    parent_of: Mapping[int, ast.AST],
    allowed_fields: AbstractSet[str] | None,
) -> bool:
    parent = parent_of.get(id(sub))
    if not (
        isinstance(sub.ctx, ast.Load)
        and isinstance(parent, ast.Attribute)
        and parent.value is sub
        and isinstance(parent.ctx, ast.Load)
    ):
        return False
    if parent.attr.startswith("__") or (
        allowed_fields is not None and parent.attr not in allowed_fields
    ):
        return False
    gp = parent_of.get(id(parent))
    if isinstance(gp, ast.Call) and gp.func is parent:
        return False
    return not (
        isinstance(gp, ast.Subscript | ast.Attribute)
        and gp.value is parent
        and not isinstance(gp.ctx, ast.Load)
    )


def _method_mutates_or_escapes_recv(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    allowed_fields: AbstractSet[str] | None,
) -> bool:
    if fn.name in _FORBIDDEN_CLS_DUNDERS:
        return True
    if fn.name == "__init__":
        return False
    tails = {
        dotted_expr_name(d.func if isinstance(d, ast.Call) else d).rsplit(".", maxsplit=1)[-1]
        for d in fn.decorator_list
    }
    if not tails.issubset(_SAFE_METHOD_DECORATOR_TAILS):
        return True
    if any(
        isinstance(sub, ast.Attribute | ast.Subscript) and not isinstance(sub.ctx, ast.Load)
        for sub in ast.walk(fn)
    ):
        return True
    if tails & {"staticmethod", "classmethod"}:
        return False
    pos_args = [*fn.args.posonlyargs, *fn.args.args]
    if not pos_args or pos_args[0].arg != "self" or fn.args.vararg is not None:
        return True
    recv = pos_args[0].arg
    parent_of = {id(ch): p for p in ast.walk(fn) for ch in ast.iter_child_nodes(p)}
    return any(
        isinstance(sub, ast.Name)
        and sub.id == recv
        and not _is_pure_recv_projection(sub, parent_of, allowed_fields)
        for sub in ast.walk(fn)
    )


def _returns_mapping_proxy(fn: ast.FunctionDef) -> bool:
    rets = [s for s in ast.walk(fn) if isinstance(s, ast.Return)]
    return bool(rets) and all(
        r.value is not None
        and isinstance(r.value, ast.Call)
        and dotted_expr_name(r.value.func).rsplit(".", maxsplit=1)[-1] == "MappingProxyType"
        for r in rets
    )


def _is_immut_global_rhs(val: ast.expr, safe_ctors: AbstractSet[str], max_depth: int = 8) -> bool:
    if max_depth <= 0:
        return False
    if isinstance(val, ast.Constant | ast.Name | ast.Attribute):
        return True
    if isinstance(val, ast.Tuple):
        return all(_is_immut_global_rhs(e, safe_ctors, max_depth - 1) for e in val.elts)
    if (
        isinstance(val, ast.BinOp)
        and isinstance(val.op, ast.BitOr)
        and not isinstance(val.left, ast.Set)
    ):
        rhs_ok = (
            all(_is_immut_global_rhs(e, safe_ctors, max_depth - 1) for e in val.right.elts)
            if isinstance(val.right, ast.Set)
            else _is_immut_global_rhs(val.right, safe_ctors, max_depth - 1)
        )
        return _is_immut_global_rhs(val.left, safe_ctors, max_depth - 1) and rhs_ok
    return (
        isinstance(val, ast.Call)
        and dotted_expr_name(val.func).rsplit(".", maxsplit=1)[-1] in safe_ctors
    )


def _extract_top_global_bind(stmt: ast.stmt) -> tuple[tuple[str, ...], ast.expr | None]:
    if isinstance(stmt, ast.Assign):
        return tuple(t.id for t in stmt.targets if isinstance(t, ast.Name)), stmt.value
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return (stmt.target.id,), stmt.value
    return (), None


@jezz_callable
def collect_mutable_module_globals(
    tree: Annotated[ast.Module, InstanceGuard(ast.Module)],
) -> frozenset[str]:
    """Return top-level names bound to mutable/stateful values or reassigned globals."""
    safe_ctors = _IMMUT_GLOBAL_CTORS | {
        s.name for s in tree.body if isinstance(s, ast.FunctionDef) and _returns_mapping_proxy(s)
    }
    mut: set[str] = {n for sub in ast.walk(tree) if isinstance(sub, ast.Global) for n in sub.names}
    counts: dict[str, int] = {}
    deps: list[tuple[str, str]] = []
    for stmt in tree.body:
        names, val = _extract_top_global_bind(stmt)
        if val is None or not names:
            continue
        for nm in names:
            counts[nm] = counts.get(nm, 0) + 1
            deps.extend((nm, sub.id) for sub in ast.walk(val) if isinstance(sub, ast.Name))
        if not _is_immut_global_rhs(val, safe_ctors):
            mut.update(names)
    mut.update(k for k, c in counts.items() if c > 1)
    for _ in range(3):
        mut.update(lhs for lhs, rhs in deps if rhs in mut)
    return frozenset(mut)


def _is_pure_uf_call(call: ast.Call, allowed_calls: AbstractSet[str]) -> bool:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr in _PURE_UF_METHODS
    return dotted_expr_name(call.func) in allowed_calls


def _has_only_safe_uf_decorators(fn_node: ast.FunctionDef) -> bool:
    return all(
        dotted_expr_name(d.func if isinstance(d, ast.Call) else d).rsplit(".", maxsplit=1)[-1]
        in {"jezz_callable", "ensure"}
        for d in fn_node.decorator_list
    )


def _is_impure_uf_subnode(
    sub: ast.AST,
    mutable_globals: AbstractSet[str],
    allowed_calls: AbstractSet[str],
) -> bool:
    if isinstance(sub, _IMPURE_UF_NODES):
        return True
    if isinstance(sub, ast.Attribute | ast.Subscript) and not isinstance(sub.ctx, ast.Load):
        return True
    if isinstance(sub, ast.Name) and sub.id in mutable_globals:
        return True
    return isinstance(sub, ast.Call) and not _is_pure_uf_call(sub, allowed_calls)


@jezz_callable
def is_pure_total_uf_body(
    fn_node: Annotated[ast.FunctionDef, InstanceGuard(ast.FunctionDef)],
    mutable_globals: Annotated[AbstractSet[str], Field(default_factory=frozenset)],
    known_pure_fns: Annotated[AbstractSet[str], Field(default_factory=frozenset)],
) -> bool:
    """Return True iff ``fn_node`` is total, side-effect-free, and reads no mutable globals."""
    a = fn_node.args
    if (
        a.vararg
        or a.kwarg
        or a.kwonlyargs
        or a.defaults
        or not _has_only_safe_uf_decorators(fn_node)
    ):
        return False
    allowed_calls = _PURE_UF_BUILTINS | set(known_pure_fns)
    return not any(
        _is_impure_uf_subnode(sub, mutable_globals, allowed_calls)
        for stmt in fn_node.body
        for sub in ast.walk(stmt)
    )


@jezz_callable
def class_has_self_mutator(
    cls_node: Annotated[ast.ClassDef, InstanceGuard(ast.ClassDef)],
    allowed_fields: Annotated[
        AbstractSet[IdentifierStr] | None,
        Field(default=None),
    ] = None,
) -> bool:
    """Return True iff ``cls_node`` can mutate or escape ``self`` outside ``__init__``."""
    if _has_reflective_mut_call(cls_node):
        return True
    for item in cls_node.body:
        is_doc = (
            isinstance(item, ast.Expr)
            and isinstance(item.value, ast.Constant)
            and isinstance(item.value.value, str)
        )
        if is_doc or isinstance(item, ast.Pass) or _is_safe_cls_body_assign(item):
            continue
        if not isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
            return True
        if _method_mutates_or_escapes_recv(item, allowed_fields):
            return True
    return False


@dataclass(frozen=True)
class ExternalAttrMutations:
    """Summary of external attribute writes, subclass self-writes, and reflective writes."""

    unscoped_attrs: frozenset[str] = frozenset()
    cls_self_mutated_attrs: Mapping[int, frozenset[str]] = MappingProxyType({})
    has_wildcard_reflective_mut: bool = False


def _is_unrebound_instance_method(cctx: CallableContext) -> bool:
    if cctx.enclosing_class is None:
        return False
    if _decorator_tails(cctx.node) & {"staticmethod", "classmethod"}:
        return False
    pos_args = [*cctx.node.args.posonlyargs, *cctx.node.args.args]
    if not pos_args or pos_args[0].arg != "self":
        return False
    return not any(
        isinstance(s, ast.Name) and s.id == "self" and not isinstance(s.ctx, ast.Load)
        for s in cctx.local_nodes
    )


def _record_unit_attr_writes(
    unit: SourceUnit,
    unscoped: set[str],
    cls_mut: dict[int, set[str]],
    cls_method_mut: dict[tuple[int, str], set[str]],
) -> None:
    node_to_cctx = {
        id(n): cctx
        for cctx in unit.callables
        for n in cctx.local_nodes
        if isinstance(n, ast.Attribute)
    }
    valid_self_cctxs = {id(c.node) for c in unit.callables if _is_unrebound_instance_method(c)}
    for n in unit.all_nodes:
        if not (isinstance(n, ast.Attribute) and not isinstance(n.ctx, ast.Load)):
            continue
        cctx = node_to_cctx.get(id(n))
        if (
            cctx is not None
            and id(cctx.node) in valid_self_cctxs
            and isinstance(n.value, ast.Name)
            and n.value.id == "self"
            and cctx.enclosing_class is not None
        ):
            cls_method_mut.setdefault((id(cctx.enclosing_class), cctx.node.name), set()).add(n.attr)
            if cctx.node.name != "__init__":
                cls_mut.setdefault(id(cctx.enclosing_class), set()).add(n.attr)
            continue
        unscoped.add(n.attr)


def _reflective_name_arg_index(callee: str, tail: str, argc: int) -> int:
    if callee in {"setattr", "builtins.setattr"}:
        return 1 if argc == 3 else -1
    if callee in {"delattr", "builtins.delattr"}:
        return 1 if argc == 2 else -1
    if tail == "__setattr__":
        return 1 if argc == 3 else (0 if argc == 2 else -1)
    return 1 if argc == 2 else (0 if argc == 1 else -1)


def _check_getattr_dunder_call(
    callee: str, tail: str, call: ast.Call, str_vars: Mapping[str, str], has_star: bool
) -> bool | None:
    if callee not in {"getattr", "builtins.getattr"} and tail not in {
        "__getattribute__",
        "__getattr__",
    }:
        return None
    idx = 1 if (callee in {"getattr", "builtins.getattr"} or len(call.args) >= 2) else 0
    if has_star or len(call.args) <= idx:
        return True
    g_str = eval_python_const_str(call.args[idx], str_vars)
    return g_str is None or g_str in {"__dict__", "__class__", "__setattr__", "__delattr__"}


def _record_reflective_call(
    unit: SourceUnit,
    call: ast.Call,
    str_vars: Mapping[str, str],
    unscoped: set[str],
    handled_fn_ids: set[int],
) -> bool:
    callee = unit.bindings.call_callees.get(id(call), "") or dotted_expr_name(call.func)
    tail = callee.rsplit(".", maxsplit=1)[-1]
    if callee in {"vars", "builtins.vars"}:
        handled_fn_ids.add(id(call.func))
        return True
    has_star = bool(call.keywords) or any(isinstance(a, ast.Starred) for a in call.args)
    if (ga_hit := _check_getattr_dunder_call(callee, tail, call, str_vars, has_star)) is not None:
        return ga_hit
    if callee not in {
        "setattr",
        "builtins.setattr",
        "delattr",
        "builtins.delattr",
    } and tail not in {
        "__setattr__",
        "__delattr__",
    }:
        return False
    handled_fn_ids.add(id(call.func))
    n_idx = -1 if has_star else _reflective_name_arg_index(callee, tail, len(call.args))
    attr_str = eval_python_const_str(call.args[n_idx], str_vars) if n_idx >= 0 else None
    if attr_str is None:
        return True
    unscoped.add(attr_str)
    return False


def _has_unescaped_reflective_refs(unit: SourceUnit, handled_fn_ids: AbstractSet[int]) -> bool:
    refl_attrs = {
        "__dict__",
        "__class__",
        "__setattr__",
        "__delattr__",
        "setattr",
        "delattr",
        "vars",
    }
    for n in unit.all_nodes:
        if (
            isinstance(n, ast.Attribute)
            and n.attr in refl_attrs
            and (n.attr in {"__dict__", "__class__"} or id(n) not in handled_fn_ids)
        ):
            return True
        if (
            isinstance(n, ast.Name)
            and isinstance(n.ctx, ast.Load)
            and n.id in {"setattr", "delattr", "vars"}
            and id(n) not in handled_fn_ids
        ):
            return True
    return False


def _build_call_str_vars(unit: SourceUnit) -> Mapping[int, Mapping[str, str]]:
    top_snap = collect_python_container_bindings(iter_python_scope_nodes(unit.tree))
    snap_by_q: dict[str, ContainerBindingSnapshot] = {}
    out: dict[int, Mapping[str, str]] = {}
    for cctx in unit.callables:
        pq = cctx.qualname.rsplit(".", 1)[0] if "." in cctx.qualname else ""
        fn_nodes = iter_python_scope_nodes(cctx.node)
        fn_snap = merge_scoped_container_bindings(snap_by_q.get(pq, top_snap), cctx.node, fn_nodes)
        snap_by_q[cctx.qualname] = fn_snap
        for sub in fn_nodes:
            if isinstance(sub, ast.Call):
                out[id(sub)] = fn_snap.str_vars
    return out


def _node_non_runtime_exprs(node: ast.AST) -> Sequence[ast.expr | None]:
    if isinstance(node, ast.ClassDef):
        return [*node.bases, *node.decorator_list, *(kw.value for kw in node.keywords)]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        fn_a = node.args
        all_a = [*fn_a.posonlyargs, *fn_a.args, *fn_a.kwonlyargs]
        return [
            *(a.annotation for a in all_a),
            fn_a.vararg.annotation if fn_a.vararg else None,
            fn_a.kwarg.annotation if fn_a.kwarg else None,
            node.returns,
            *node.decorator_list,
        ]
    return [node.annotation] if isinstance(node, ast.AnnAssign) else ()


def _collect_non_runtime_cls_ref_ids(unit: SourceUnit) -> set[int]:
    skip: set[int] = {id(c.func) for c in unit.calls}
    for c in unit.calls:
        if dotted_expr_name(c.func) in {"isinstance", "issubclass"} and len(c.args) >= 2:
            skip.update(id(s) for s in ast.walk(c.args[1]))
    for node in unit.all_nodes:
        for ex in _node_non_runtime_exprs(node):
            if ex is not None:
                skip.update(id(s) for s in ast.walk(ex))
    return skip


def _index_cls_body_escapes(
    py_units: Sequence[SourceUnit],
    cls_method_mut: Mapping[tuple[int, str], set[str]],
    unscoped: set[str],
) -> dict[str, list[ast.ClassDef]]:
    cls_by_name: dict[str, list[ast.ClassDef]] = {}
    for u in py_units:
        for cls in u.classes:
            cls_by_name.setdefault(cls.name, []).append(cls)
            if u.module_name:
                cls_by_name.setdefault(f"{u.module_name}.{cls.name}", []).append(cls)
            m_names = {
                s.name for s in cls.body if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef)
            }
            body_nodes = [
                sub
                for st in cls.body
                if not isinstance(st, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
                for sub in ast.walk(st)
            ]
            for sub in body_nodes:
                if (
                    isinstance(sub, ast.Name)
                    and isinstance(sub.ctx, ast.Load)
                    and sub.id in m_names
                ):
                    unscoped.update(cls_method_mut.get((id(cls), sub.id), ()))
    return cls_by_name


def _scan_attr_cls_escape(
    n: ast.Attribute,
    u: SourceUnit,
    cls_by_name: Mapping[str, Sequence[ast.ClassDef]],
    cls_method_mut: Mapping[tuple[int, str], set[str]],
    method_muts: Mapping[str, set[str]],
    unscoped: set[str],
) -> None:
    if isinstance(n.value, ast.Call) and dotted_expr_name(n.value.func) in {
        "type",
        "builtins.type",
    }:
        unscoped.update(method_muts.get(n.attr, ()))
    raw = dotted_expr_name(n.value)
    r_key = resolve_aliased_dotted_name(n.value, u.bindings.sym_aliases) or raw
    for cls in [*cls_by_name.get(r_key, ()), *cls_by_name.get(raw, ())]:
        unscoped.update(cls_method_mut.get((id(cls), n.attr), ()))


def _scan_unit_unbound_cls_escapes(
    u: SourceUnit,
    cls_by_name: Mapping[str, Sequence[ast.ClassDef]],
    cls_method_mut: Mapping[tuple[int, str], set[str]],
    method_muts: Mapping[str, set[str]],
    cls_all: Mapping[int, set[str]],
    unscoped: set[str],
) -> None:
    skip_ids = _collect_non_runtime_cls_ref_ids(u)
    attr_val_ids: set[int] = set()
    for n in u.all_nodes:
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
            attr_val_ids.add(id(n.value))
            _scan_attr_cls_escape(n, u, cls_by_name, cls_method_mut, method_muts, unscoped)
    blocked = skip_ids | attr_val_ids
    for n in u.all_nodes:
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and id(n) not in blocked:
            r_key = u.bindings.sym_aliases.get(n.id, n.id)
            for cls in [*cls_by_name.get(r_key, ()), *cls_by_name.get(n.id, ())]:
                unscoped.update(cls_all.get(id(cls), ()))


def _collect_unbound_cls_muts(
    py_units: Sequence[SourceUnit],
    cls_method_mut: Mapping[tuple[int, str], set[str]],
    unscoped: set[str],
) -> None:
    method_muts: dict[str, set[str]] = {}
    cls_all: dict[int, set[str]] = {}
    for (cid, m_nm), attrs in cls_method_mut.items():
        method_muts.setdefault(m_nm, set()).update(attrs)
        cls_all.setdefault(cid, set()).update(attrs)
    cls_by_name = _index_cls_body_escapes(py_units, cls_method_mut, unscoped)
    for u in py_units:
        _scan_unit_unbound_cls_escapes(
            u, cls_by_name, cls_method_mut, method_muts, cls_all, unscoped
        )


_SUITE_TEST_DIRS: Final[frozenset[str]] = frozenset({"tests", "test", "__tests__", "benches"})


@jezz_callable
def is_suite_test_dir(file_path: IdentifierStr) -> bool:
    """Return True iff ``file_path`` resides under a dedicated test-suite directory."""
    raw_parts = PurePosixPath(file_path.replace("\\", "/")).parts[:-1]
    parts = [p.lower() for p in raw_parts if p and p != "."]
    if not parts or parts[0] in {"src", "cmd", "internal", "pkg"}:
        return False
    return bool(_SUITE_TEST_DIRS & set(parts))


@jezz_callable
def collect_external_attr_mutations(
    units: Annotated[Sequence[GuardedSourceUnit], Field(max_length=100_000)],
) -> ExternalAttrMutations:
    """Scan production and targeted ``units`` for external and reflective field mutations."""
    unscoped: set[str] = set()
    cls_mut: dict[int, set[str]] = {}
    cls_method_mut: dict[tuple[int, str], set[str]] = {}
    wildcard = False
    active = [u for u in units if not (u.is_test_file and is_suite_test_dir(u.file_path))] or list(
        units
    )
    for unit in active:
        _record_unit_attr_writes(unit, unscoped, cls_mut, cls_method_mut)
        call_sv = _build_call_str_vars(unit)
        handled_fns: set[int] = set()
        for call in unit.calls:
            sv = call_sv.get(id(call), unit.bindings.str_vars)
            wildcard = _record_reflective_call(unit, call, sv, unscoped, handled_fns) or wildcard
        wildcard = wildcard or _has_unescaped_reflective_refs(unit, handled_fns)
    _collect_unbound_cls_muts(active, cls_method_mut, unscoped)
    return ExternalAttrMutations(
        unscoped_attrs=frozenset(unscoped),
        cls_self_mutated_attrs=MappingProxyType({k: frozenset(v) for k, v in cls_mut.items()}),
        has_wildcard_reflective_mut=wildcard,
    )
