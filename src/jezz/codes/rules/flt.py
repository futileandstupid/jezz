"""Static AST inspectors for Article II (FLT — Fault Isolation, Termination & Resources)."""

import ast
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Annotated, Final

from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    RawDiscrepancy,
    SourceSpan,
    SourceUnit,
    dotted_expr_name,
    effective_call_view,
    is_abstract_or_overload,
    is_node_visitor_class,
    iter_effective_call_keywords,
    iter_local_scope_nodes,
    resolve_aliased_dotted_name,
)
from jezz.codes.rules.cog import check_flt_006 as check_flt_006
from jezz.guards import InstanceGuard, LoopBudget, jezz_callable

type _GDiscList = Annotated[list[RawDiscrepancy], InstanceGuard(list)]
_WITH_TYPES: Final = (ast.With, ast.AsyncWith)
_FLT_BIND_TYPES: Final = (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.With, ast.AsyncWith)

_BROAD_EXCEPTIONS: Final[frozenset[str]] = frozenset({"Exception", "BaseException"})
_CONTROL_FLOW_EXITS: Final[frozenset[str]] = frozenset(
    {"SystemExit", "Exit", "Abort", "StopIteration", "StopAsyncIteration", "KeyboardInterrupt"}
)
_MANAGED_RESOURCE_CALLS: Final[frozenset[str]] = frozenset(
    {"open", "io.open", "socket.socket", "tempfile.NamedTemporaryFile", "subprocess.Popen"}
)


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


_TIMEOUT_REQUIRED_CALLS: Final[frozenset[str]] = _words(
    "subprocess.run subprocess.call subprocess.check_call subprocess.check_output "
    "socket.create_connection urllib.request.urlopen "
    "requests.get requests.post requests.put requests.delete requests.head "
    "requests.patch requests.options requests.request "
    "httpx.get httpx.post httpx.put httpx.delete httpx.head httpx.patch "
    "httpx.options httpx.request httpx.stream"
)
_HTTP_CLIENT_METHODS: Final[frozenset[str]] = frozenset(
    {"get", "post", "put", "delete", "head", "patch", "options", "request", "send", "stream"}
)
_FUEL_PARAM_NAMES: Final[frozenset[str]] = frozenset(
    {"max_depth", "remaining_depth", "fuel", "depth_budget", "budget"}
)
_FIRE_AND_FORGET_CALLS: Final[frozenset[str]] = frozenset(
    {"asyncio.create_task", "create_task", "asyncio.ensure_future", "ensure_future"}
)
_EXTERNAL_ASYNC_IO_PREFIXES: Final[tuple[str, ...]] = (
    "httpx.",
    "aiohttp.",
    "asyncio.open_connection",
    "asyncio.create_subprocess",
    "anyio.connect_",
)
_ASYNC_DEADLINE_MANAGERS: Final[frozenset[str]] = frozenset(
    {"timeout", "timeout_at", "fail_after", "move_on_after"}
)


def _catches_broad_type(exc_type: ast.expr, *, remaining_depth: int = 8) -> bool:
    if remaining_depth <= 0:
        return False
    if isinstance(exc_type, ast.Tuple):
        return any(
            _catches_broad_type(elt, remaining_depth=remaining_depth - 1) for elt in exc_type.elts
        )
    tail = dotted_expr_name(exc_type).rsplit(".", maxsplit=1)[-1]
    return tail in _BROAD_EXCEPTIONS


def _is_noop_body(stmts: Sequence[ast.stmt]) -> bool:
    for stmt in stmts:
        if isinstance(stmt, ast.Pass):
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        return False
    return True


def _inspect_except_handler(
    unit: SourceUnit,
    node: ast.ExceptHandler,
) -> RawDiscrepancy | None:
    if node.type is None:
        return RawDiscrepancy(
            code_id="JBC-FLT-001",
            location=SourceSpan(file_path=unit.file_path, line=node.lineno, column=node.col_offset),
            message="Bare 'except:' clause catches SystemExit/KeyboardInterrupt.",
            remediation="Catch narrow exception types and log or re-raise with cause.",
        )
    if _is_noop_body(node.body):
        return RawDiscrepancy(
            code_id="JBC-FLT-001",
            location=SourceSpan(file_path=unit.file_path, line=node.lineno, column=node.col_offset),
            message="Exception handler silently discards fault with pass/ellipsis.",
            remediation="Propagate exception, translate with 'from', or log context.",
        )
    act_t = (ast.Raise, ast.Call)
    has_action = any(isinstance(sub, act_t) for sub in iter_local_scope_nodes(node))
    if _catches_broad_type(node.type) and not has_action:
        return RawDiscrepancy(
            code_id="JBC-FLT-001",
            location=SourceSpan(file_path=unit.file_path, line=node.lineno, column=node.col_offset),
            message="Broad Exception handler returns fallback without fault action.",
            remediation="Narrow caught exception type or record structured diagnostics.",
        )
    return None


@jezz_callable
def check_flt_001(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-FLT-001 (prohibition of silent fault suppression)."""
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        if (
            isinstance(node, ast.ExceptHandler)
            and (finding := _inspect_except_handler(unit, node)) is not None
        ):
            discrepancies.append(finding)
        if isinstance(node, ast.Call):
            tail = dotted_expr_name(node.func).rsplit(".", maxsplit=1)[-1]
            if tail == "suppress" and any(_catches_broad_type(arg) for arg in node.args):
                discrepancies.append(
                    RawDiscrepancy(
                        code_id="JBC-FLT-001",
                        location=SourceSpan(
                            file_path=unit.file_path, line=node.lineno, column=node.col_offset
                        ),
                        message="contextlib.suppress() used with broad Exception/BaseException.",
                        remediation="Restrict suppress() to a specific recoverable exception type.",
                    )
                )
    return discrepancies


def _iter_handler_raises(handler: ast.ExceptHandler) -> list[ast.Raise]:
    raises: list[ast.Raise] = []
    stack: list[ast.AST] = list(handler.body)
    budget = LoopBudget(max_steps=50_000)
    while stack:
        budget.tick()
        curr = stack.pop()
        if isinstance(curr, ast.Raise):
            raises.append(curr)
        if isinstance(
            curr, ast.ExceptHandler | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
        ):
            continue
        stack.extend(ast.iter_child_nodes(curr))
    return raises


def _inspect_raise_expr(unit: SourceUnit, node: ast.Raise) -> list[RawDiscrepancy]:
    if node.exc is None:
        return []
    tail = dotted_expr_name(node.exc).rsplit(".", maxsplit=1)[-1]
    if tail in _CONTROL_FLOW_EXITS:
        return []
    loc = SourceSpan(file_path=unit.file_path, line=node.lineno, column=node.col_offset)
    discrepancies: list[RawDiscrepancy] = []
    if tail in _BROAD_EXCEPTIONS:
        discrepancies.append(
            RawDiscrepancy(
                code_id="JBC-FLT-002",
                location=loc,
                message=f"Raising generic '{tail}' obscures failure semantics.",
                remediation="Raise a specific exception subclass (ValueError, etc.).",
            )
        )
    is_empty_call = isinstance(node.exc, ast.Call) and not node.exc.args and not node.exc.keywords
    if is_empty_call or (isinstance(node.exc, ast.Name) and node.exc.id[:1].isupper()):
        discrepancies.append(
            RawDiscrepancy(
                code_id="JBC-FLT-002",
                location=loc,
                message="Exception raised with an empty diagnostic message.",
                remediation="Provide an actionable message naming the violated invariant.",
            )
        )
    return discrepancies


def _inspect_handler_chaining(
    unit: SourceUnit,
    handler: ast.ExceptHandler,
) -> list[RawDiscrepancy]:
    discrepancies: list[RawDiscrepancy] = []
    for r_node in _iter_handler_raises(handler):
        if r_node.exc is None or r_node.cause is not None:
            continue
        if isinstance(r_node.exc, ast.Name) and r_node.exc.id == handler.name:
            continue
        discrepancies.append(
            RawDiscrepancy(
                code_id="JBC-FLT-002",
                location=SourceSpan(
                    file_path=unit.file_path,
                    line=r_node.lineno,
                    column=r_node.col_offset,
                ),
                message="Replacement exception raised in except block without 'from'.",
                remediation="Chain cause via 'raise NewError(...) from err'.",
            )
        )
    return discrepancies


@jezz_callable
def check_flt_002(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-FLT-002 (causal exception chaining & diagnostic messages)."""
    abstract_ids = {
        id(sub)
        for ctx in unit.callables
        if is_abstract_or_overload(ctx)
        for sub in ast.walk(ctx.node)
    }
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        if id(node) in abstract_ids:
            continue
        if isinstance(node, ast.Raise):
            discrepancies.extend(_inspect_raise_expr(unit, node))
        if isinstance(node, ast.ExceptHandler):
            discrepancies.extend(_inspect_handler_chaining(unit, node))
    return discrepancies


def _unwrap_with_ctx_id(ctx_expr: ast.expr) -> int:
    return id(ctx_expr.value) if isinstance(ctx_expr, ast.NamedExpr) else id(ctx_expr)


def _managed_call_ids(nodes: Sequence[ast.AST]) -> set[int]:
    managed: set[int] = set()
    for node in nodes:
        if isinstance(node, _WITH_TYPES):
            managed.update(_unwrap_with_ctx_id(item.context_expr) for item in node.items)
        elif (
            isinstance(node, ast.Call)
            and node.args
            and dotted_expr_name(node.func).rsplit(".", maxsplit=1)[-1]
            in {"enter_context", "enter_async_context"}
        ):
            managed.add(id(node.args[0]))
    return managed


def _check_retry_decorators(
    unit: SourceUnit,
    ctx: CallableContext,
    sym_aliases: Mapping[str, str],
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
) -> list[RawDiscrepancy]:
    discrepancies: list[RawDiscrepancy] = []
    for dec in ctx.node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        tail = resolve_aliased_dotted_name(target, sym_aliases).rsplit(".", maxsplit=1)[-1]
        if tail != "retry":
            continue
        span = SourceSpan(
            file_path=unit.file_path,
            line=dec.lineno,
            column=dec.col_offset,
            symbol=ctx.qualname,
        )
        if not isinstance(dec, ast.Call):
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-003",
                    location=span,
                    message=f"Bare '@retry' on '{ctx.qualname}' defaults to infinite retries.",
                    remediation="Specify finite stop/attempts cap and narrow exception filter.",
                )
            )
            continue
        kw_names = {k for k, _ in iter_effective_call_keywords(dec, dict_vars)}
        has_stop = bool(kw_names & {"stop", "attempts", "max_attempts"})
        has_filter = bool(kw_names & {"retry", "on", "retry_on"})
        if not (has_stop and has_filter):
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-003",
                    location=span,
                    message=(
                        f"'@retry(...)' on '{ctx.qualname}' omits attempt cap or narrow filter."
                    ),
                    remediation="Pass both stop/max_attempts and narrow retry/on exception filter.",
                )
            )
    return discrepancies


def _is_direct_none_or_inf_val(val: ast.expr) -> bool:
    if isinstance(val, ast.Constant) and val.value is None:
        return True
    if dotted_expr_name(val) in {"math.inf", "inf", "numpy.inf", "np.inf"}:
        return True
    return (
        isinstance(val, ast.Call)
        and dotted_expr_name(val.func) == "float"
        and len(val.args) == 1
        and isinstance(val.args[0], ast.Constant)
        and str(val.args[0].value).lower() in {"inf", "infinity", "+inf"}
    )


def _extract_assign_names_and_val(n: ast.AST) -> tuple[list[str], ast.expr | None]:
    if isinstance(n, ast.Assign):
        return [t.id for t in n.targets if isinstance(t, ast.Name)], n.value
    if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
        return [n.target.id], n.value
    return [], None


def _collect_none_or_inf_vars(nodes: Sequence[ast.AST]) -> frozenset[str]:
    bad: set[str] = set()
    rebinds: list[tuple[list[str], str]] = []
    for n in nodes:
        names, val = _extract_assign_names_and_val(n)
        if val is None or not names:
            continue
        if _is_direct_none_or_inf_val(val):
            bad.update(names)
        elif isinstance(val, ast.Name):
            rebinds.append((names, val.id))
    for _ in range(3):
        bad.update(lhs for lhs_list, rhs_id in rebinds if rhs_id in bad for lhs in lhs_list)
    return frozenset(bad)


def _is_valid_timeout_expr(expr: ast.expr | None, bad_vars: frozenset[str]) -> bool:
    if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
        return False
    if isinstance(expr, ast.Name) and expr.id in bad_vars:
        return False
    if dotted_expr_name(expr) in {"math.inf", "inf"}:
        return False
    return not (
        isinstance(expr, ast.Call)
        and dotted_expr_name(expr.func) == "float"
        and len(expr.args) == 1
        and isinstance(expr.args[0], ast.Constant)
        and str(expr.args[0].value).lower() in {"inf", "infinity"}
    )


def _has_non_none_timeout_kwarg(
    call: ast.Call,
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
    bad_vars: frozenset[str] = frozenset(),
) -> bool:
    return any(
        k == "timeout" and _is_valid_timeout_expr(v, bad_vars)
        for k, v in iter_effective_call_keywords(call, dict_vars)
    )


def _has_non_none_pos_arg(
    args: Sequence[ast.expr],
    pos_idx: int,
    bad_vars: frozenset[str] = frozenset(),
) -> bool:
    return len(args) > pos_idx and _is_valid_timeout_expr(args[pos_idx], bad_vars)


def _has_sync_call_timeout(
    callee: str,
    eff_call: ast.Call,
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
    bad_vars: frozenset[str] = frozenset(),
) -> bool:
    if _has_non_none_timeout_kwarg(eff_call, dict_vars, bad_vars):
        return True
    if callee == "socket.create_connection":
        return _has_non_none_pos_arg(eff_call.args, 1, bad_vars)
    if callee == "urllib.request.urlopen":
        return _has_non_none_pos_arg(eff_call.args, 2, bad_vars)
    return False


def _target_slot_key(expr: ast.AST | None) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return dotted_expr_name(expr)
    return ""


def _is_untimed_http_client_ctor(expr: ast.AST, unit: SourceUnit) -> bool:
    if not isinstance(expr, ast.Call):
        return False
    callee = unit.bindings.call_callees.get(id(expr), "")
    if callee == "requests.Session":
        return True
    if callee in {"httpx.Client", "httpx.AsyncClient"}:
        eff = effective_call_view(expr, unit.bindings)
        return not _has_non_none_timeout_kwarg(eff, unit.bindings.dict_vars)
    return False


def _is_popen_ctor(expr: ast.AST, unit: SourceUnit) -> bool:
    return (
        isinstance(expr, ast.Call)
        and unit.bindings.call_callees.get(id(expr), "") == "subprocess.Popen"
    )


def _extract_flt_bind_pairs(node: ast.AST) -> list[tuple[str, ast.expr]]:
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        key = _target_slot_key(node.targets[0])
        return [(key, node.value)] if key else []
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        key = _target_slot_key(node.target)
        return [(key, node.value)] if key else []
    if isinstance(node, ast.NamedExpr):
        return [(node.target.id, node.value)]
    if isinstance(node, _WITH_TYPES):
        return [
            (key, item.context_expr)
            for item in node.items
            if (key := _target_slot_key(item.optional_vars))
        ]
    return []


def _record_handle_binding(
    lhs: str,
    rhs: ast.expr,
    unit: SourceUnit,
    untimed_clients: set[str],
    popen_vars: set[str],
    rebinds: list[tuple[str, str]],
) -> None:
    if _is_untimed_http_client_ctor(rhs, unit):
        untimed_clients.add(lhs)
        return
    if _is_popen_ctor(rhs, unit):
        popen_vars.add(lhs)
        return
    rhs_key = _target_slot_key(rhs)
    if rhs_key:
        rebinds.append((lhs, rhs_key))


def _propagate_handle_rebinds(
    rebinds: Sequence[tuple[str, str]],
    untimed_clients: set[str],
    popen_vars: set[str],
) -> None:
    for _ in range(2):
        for lhs, src in rebinds:
            if src in untimed_clients:
                untimed_clients.add(lhs)
            if src in popen_vars:
                popen_vars.add(lhs)


def _collect_io_handle_vars(unit: SourceUnit) -> tuple[frozenset[str], frozenset[str]]:
    untimed_clients, popen_vars = set[str](), set[str]()
    rebinds: list[tuple[str, str]] = []
    for node in unit.all_nodes:
        if isinstance(node, _FLT_BIND_TYPES):
            for lhs, rhs in _extract_flt_bind_pairs(node):
                _record_handle_binding(lhs, rhs, unit, untimed_clients, popen_vars, rebinds)
    if untimed_clients or popen_vars:
        _propagate_handle_rebinds(rebinds, untimed_clients, popen_vars)
    return frozenset(untimed_clients), frozenset(popen_vars)


def _has_popen_method_timeout(
    eff_call: ast.Call,
    method: str,
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
    bad_vars: frozenset[str] = frozenset(),
) -> bool:
    if _has_non_none_timeout_kwarg(eff_call, dict_vars, bad_vars):
        return True
    return _has_non_none_pos_arg(eff_call.args, 1 if method == "communicate" else 0, bad_vars)


def _inspect_handle_timeout_call(
    unit: SourceUnit,
    call: ast.Call,
    eff_call: ast.Call,
    untimed_clients: frozenset[str],
    popen_vars: frozenset[str],
    bad_vars: frozenset[str] = frozenset(),
) -> RawDiscrepancy | None:
    if not isinstance(call.func, ast.Attribute):
        return None
    attr = call.func.attr
    recv = call.func.value
    recv_key = _target_slot_key(recv)
    dict_vars = unit.bindings.dict_vars
    is_http = attr in _HTTP_CLIENT_METHODS and (
        _is_untimed_http_client_ctor(recv, unit) or recv_key in untimed_clients
    )
    if is_http and not _has_non_none_timeout_kwarg(eff_call, dict_vars, bad_vars):
        return RawDiscrepancy(
            code_id="JBC-FLT-003",
            location=SourceSpan(file_path=unit.file_path, line=call.lineno, column=call.col_offset),
            message=f"HTTP session/client call '.{attr}()' omits an explicit 'timeout='.",
            remediation="Configure Client(timeout=...) or pass explicit per-call timeout=.",
        )
    is_popen = attr in {"communicate", "wait"} and (
        _is_popen_ctor(recv, unit) or recv_key in popen_vars
    )
    if is_popen and not _has_popen_method_timeout(eff_call, attr, dict_vars, bad_vars):
        return RawDiscrepancy(
            code_id="JBC-FLT-003",
            location=SourceSpan(file_path=unit.file_path, line=call.lineno, column=call.col_offset),
            message=f"Subprocess handle '.{attr}()' omits an explicit 'timeout='.",
            remediation=f"Pass an explicit numeric 'timeout=' to '.{attr}(timeout=...)'.",
        )
    return None


def _body_has_timed_popen(
    stmts: Sequence[ast.stmt],
    v_key: str,
    unit: SourceUnit,
    bad_vars: frozenset[str],
) -> bool:
    return bool(v_key) and any(
        isinstance(sub, ast.Call)
        and isinstance(sub.func, ast.Attribute)
        and _target_slot_key(sub.func.value) == v_key
        and (
            sub.func.attr in {"kill", "terminate"}
            or (
                sub.func.attr in {"communicate", "wait"}
                and _has_popen_method_timeout(
                    effective_call_view(sub, unit.bindings),
                    sub.func.attr,
                    unit.bindings.dict_vars,
                    bad_vars,
                )
            )
        )
        for stmt in stmts
        for sub in ast.walk(stmt)
    )


def _is_enter_ctx_popen(node: ast.AST, unit: SourceUnit) -> bool:
    return (
        isinstance(node, ast.Call)
        and bool(node.args)
        and dotted_expr_name(node.func).rsplit(".", maxsplit=1)[-1] == "enter_context"
        and _is_popen_ctor(node.args[0], unit)
    )


def _with_item_lacks_popen_timeout(
    item: ast.withitem,
    body: Sequence[ast.stmt],
    unit: SourceUnit,
    bad_vars: frozenset[str],
) -> bool:
    raw_ctx = item.context_expr
    ctx_expr = raw_ctx.value if isinstance(raw_ctx, ast.NamedExpr) else raw_ctx
    if not _is_popen_ctor(ctx_expr, unit):
        return False
    v_key = _target_slot_key(item.optional_vars) or (
        _target_slot_key(raw_ctx.target) if isinstance(raw_ctx, ast.NamedExpr) else ""
    )
    return not _body_has_timed_popen(body, v_key, unit, bad_vars)


def _check_with_popen_exit(unit: SourceUnit, bad_vars: frozenset[str]) -> list[RawDiscrepancy]:
    hits = [
        RawDiscrepancy(
            code_id="JBC-FLT-003",
            location=SourceSpan(file_path=unit.file_path, line=n.lineno, column=n.col_offset),
            message="'enter_context(Popen(...))' registers unbounded __exit__ wait().",
            remediation="Manage Popen explicitly with communicate(timeout=...) + kill().",
        )
        for n in unit.calls
        if _is_enter_ctx_popen(n, unit)
    ]
    for node in unit.all_nodes:
        if isinstance(node, _WITH_TYPES) and any(
            _with_item_lacks_popen_timeout(it, node.body, unit, bad_vars) for it in node.items
        ):
            hits.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-003",
                    location=SourceSpan(
                        file_path=unit.file_path, line=node.lineno, column=node.col_offset
                    ),
                    message="'with Popen(...)' exits via unbounded __exit__ wait().",
                    remediation="Invoke proc.communicate(timeout=...) or proc.wait(timeout=...).",
                )
            )
    return hits


def _is_blocking_os_proc_wait(callee: str, eff_call: ast.Call) -> bool:
    if callee == "os.waitpid":
        if len(eff_call.args) < 2:
            return True
        opt = dotted_expr_name(eff_call.args[1])
        return "WNOHANG" not in opt and not (
            isinstance(eff_call.args[1], ast.Constant)
            and isinstance(eff_call.args[1].value, int)
            and eff_call.args[1].value > 0
        )
    if callee in {
        "os.spawnv",
        "os.spawnve",
        "os.spawnvp",
        "os.spawnvpe",
        "os.spawnl",
        "os.spawnle",
        "os.spawnlp",
        "os.spawnlpe",
    }:
        if not eff_call.args:
            return False
        m_name = dotted_expr_name(eff_call.args[0]).rsplit(".", maxsplit=1)[-1]
        return m_name == "P_WAIT" or (
            isinstance(eff_call.args[0], ast.Constant) and eff_call.args[0].value == 0
        )
    return False


def _collect_async_subproc_vars(
    local: Sequence[ast.AST],
    callees: Mapping[int, str],
) -> set[str]:
    return {
        lhs
        for s in local
        for lhs, rhs in _extract_flt_bind_pairs(s)
        if isinstance(rhs, ast.Await)
        and isinstance(rhs.value, ast.Call)
        and (callees.get(id(rhs.value), "") or dotted_expr_name(rhs.value.func)).startswith(
            "asyncio.create_subprocess"
        )
    }


def _is_valid_wait_for_call(call: ast.Call, unit: SourceUnit, bad_vars: frozenset[str]) -> bool:
    callee = unit.bindings.call_callees.get(id(call), "") or dotted_expr_name(call.func)
    if not callee.endswith("wait_for"):
        return False
    eff = effective_call_view(call, unit.bindings)
    t_expr = (
        eff.args[1]
        if len(eff.args) >= 2
        else next(
            (
                v
                for k, v in iter_effective_call_keywords(eff, unit.bindings.dict_vars)
                if k == "timeout"
            ),
            None,
        )
    )
    return _is_valid_timeout_expr(t_expr, bad_vars)


def _check_async_subproc_waits(
    unit: SourceUnit,
    bad_vars: frozenset[str] = frozenset(),
) -> list[RawDiscrepancy]:
    hits: list[RawDiscrepancy] = []
    callees = unit.bindings.call_callees
    for ctx in unit.callables:
        if not isinstance(ctx.node, ast.AsyncFunctionDef):
            continue
        local = [sub for stmt in ctx.node.body for sub in ast.walk(stmt)]
        has_wait_for = any(
            isinstance(s, ast.Call) and _is_valid_wait_for_call(s, unit, bad_vars) for s in local
        )
        if _async_fn_has_deadline_scope(local) or has_wait_for:
            continue
        async_procs = _collect_async_subproc_vars(local, callees)
        for s in local:
            if (
                isinstance(s, ast.Call)
                and isinstance(s.func, ast.Attribute)
                and s.func.attr in {"wait", "communicate"}
                and _target_slot_key(s.func.value) in async_procs
            ):
                hits.append(
                    RawDiscrepancy(
                        code_id="JBC-FLT-003",
                        location=SourceSpan(
                            file_path=unit.file_path, line=s.lineno, column=s.col_offset
                        ),
                        message="Async subprocess '.wait()/.communicate()' lacks deadline.",
                        remediation="Wrap in 'async with asyncio.timeout(...)' or wait_for.",
                    )
                )
    return hits


@jezz_callable
def check_flt_003(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-FLT-003 (managed handles, sync timeouts, & bounded retries)."""
    discrepancies: list[RawDiscrepancy] = []
    managed_ids = _managed_call_ids(unit.all_nodes)
    sym_aliases = unit.bindings.sym_aliases
    dict_vars = unit.bindings.dict_vars
    call_callees = unit.bindings.call_callees
    bad_vars = _collect_none_or_inf_vars(unit.all_nodes)
    untimed_clients, popen_vars = _collect_io_handle_vars(unit)
    for ctx in unit.callables:
        if ctx.node.decorator_list:
            discrepancies.extend(_check_retry_decorators(unit, ctx, sym_aliases, dict_vars))
    discrepancies.extend(_check_with_popen_exit(unit, bad_vars))
    discrepancies.extend(_check_async_subproc_waits(unit, bad_vars))

    for node in unit.calls:
        callee = call_callees.get(id(node), "")
        eff_call = effective_call_view(node, unit.bindings)
        if callee in _MANAGED_RESOURCE_CALLS and id(node) not in managed_ids:
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-003",
                    location=SourceSpan(
                        file_path=unit.file_path, line=node.lineno, column=node.col_offset
                    ),
                    message=f"Resource '{callee}()' acquired outside a 'with' context manager.",
                    remediation=f"Acquire '{callee}(...)' inside a 'with' statement.",
                )
            )
        if (
            callee in _TIMEOUT_REQUIRED_CALLS
            and not _has_sync_call_timeout(callee, eff_call, dict_vars, bad_vars)
        ) or _is_blocking_os_proc_wait(callee, eff_call):
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-003",
                    location=SourceSpan(
                        file_path=unit.file_path, line=node.lineno, column=node.col_offset
                    ),
                    message=f"Blocking I/O call '{callee}()' omits an explicit 'timeout='.",
                    remediation="Pass an explicit numeric 'timeout=' keyword argument.",
                )
            )
        handle_hit = _inspect_handle_timeout_call(
            unit, node, eff_call, untimed_clients, popen_vars, bad_vars
        )
        if handle_hit is not None:
            discrepancies.append(handle_hit)
    return discrepancies


def _while_ticks_budget(while_node: ast.While) -> bool:
    """Return True iff ``while_node`` calls ``.tick()`` directly inside its own loop body."""
    stack: list[ast.AST] = list(while_node.body)
    budget = LoopBudget(max_steps=50_000)
    while stack:
        budget.tick()
        curr = stack.pop()
        if (
            isinstance(curr, ast.Call)
            and isinstance(curr.func, ast.Attribute)
            and curr.func.attr == "tick"
        ):
            return True
        if isinstance(curr, ast.While | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        stack.extend(ast.iter_child_nodes(curr))
    return False


def _callable_has_fuel_guard(ctx: CallableContext) -> bool:
    """Return True iff ``ctx`` enforces a fuel parameter or class RecursionBudget."""
    params = {
        a.arg for a in (*ctx.node.args.posonlyargs, *ctx.node.args.args, *ctx.node.args.kwonlyargs)
    }
    if params & _FUEL_PARAM_NAMES:
        return True
    if ctx.enclosing_class is not None:
        return any(
            isinstance(sub, ast.Call) and dotted_expr_name(sub.func).endswith("RecursionBudget")
            for sub in ast.walk(ctx.enclosing_class)
        )
    return False


def _resolve_local_callee(
    sub: ast.AST,
    ctx: CallableContext,
    known: set[str],
) -> str | None:
    if not isinstance(sub, ast.Call):
        return None
    if isinstance(sub.func, ast.Name) and sub.func.id in known:
        return sub.func.id
    if (
        ctx.enclosing_class is not None
        and isinstance(sub.func, ast.Attribute)
        and isinstance(sub.func.value, ast.Name)
        and sub.func.value.id == "self"
    ):
        candidate = f"{ctx.enclosing_class.name}.{sub.func.attr}"
        if candidate in known:
            return candidate
    return None


def _build_local_call_graph(unit: SourceUnit) -> Mapping[str, set[str]]:
    known = {ctx.qualname for ctx in unit.callables}
    graph: dict[str, set[str]] = {ctx.qualname: set() for ctx in unit.callables}
    for ctx in unit.callables:
        for sub in ctx.local_nodes:
            callee = _resolve_local_callee(sub, ctx, known)
            if callee is not None:
                graph[ctx.qualname].add(callee)
    return graph


def _node_in_call_cycle(start: str, graph: Mapping[str, set[str]]) -> bool:
    visited: set[str] = set()
    queue: deque[str] = deque(graph.get(start, set()))
    budget = LoopBudget(max_steps=max(32, len(graph) * 4))
    while queue:
        budget.tick()
        curr = queue.popleft()
        if curr == start:
            return True
        if curr not in visited:
            visited.add(curr)
            queue.extend(graph.get(curr, set()))
    return False


@jezz_callable
def check_flt_004(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-FLT-004 (LoopBudget on while & fuel bounds on recursion)."""
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        if isinstance(node, ast.While) and not _while_ticks_budget(node):
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-004",
                    location=SourceSpan(
                        file_path=unit.file_path, line=node.lineno, column=node.col_offset
                    ),
                    message="While loop omits a deterministic LoopBudget.tick() step guard.",
                    remediation="Instantiate LoopBudget(max_steps=...) and call budget.tick().",
                )
            )
    for cls_node in unit.classes:
        if is_node_visitor_class(cls_node):
            has_budget = any(
                isinstance(sub, ast.Call) and dotted_expr_name(sub.func).endswith("RecursionBudget")
                for sub in ast.walk(cls_node)
            )
            if not has_budget:
                discrepancies.append(
                    RawDiscrepancy(
                        code_id="JBC-FLT-004",
                        location=SourceSpan(
                            file_path=unit.file_path,
                            line=cls_node.lineno,
                            column=cls_node.col_offset,
                            symbol=cls_node.name,
                        ),
                        message=f"AST visitor '{cls_node.name}' lacks a RecursionBudget guard.",
                        remediation="Guard visit() with RecursionBudget(max_depth=...).",
                    )
                )

    call_graph = _build_local_call_graph(unit)
    for ctx in unit.callables:
        if _node_in_call_cycle(ctx.qualname, call_graph) and not _callable_has_fuel_guard(ctx):
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-004",
                    location=SourceSpan(
                        file_path=unit.file_path,
                        line=ctx.node.lineno,
                        column=ctx.node.col_offset,
                        symbol=ctx.qualname,
                    ),
                    message=f"Recursive callable '{ctx.qualname}' lacks a fuel/max_depth ceiling.",
                    remediation="Pass a decreasing remaining_depth/max_depth parameter or budget.",
                )
            )
    return discrepancies


def _async_fn_awaits_external_io(
    local_nodes: Sequence[ast.AST],
    call_callees: Mapping[int, str],
) -> bool:
    for node in local_nodes:
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
            callee = call_callees.get(id(node.value), "") or dotted_expr_name(node.value.func)
            if callee.startswith(_EXTERNAL_ASYNC_IO_PREFIXES):
                return True
    return False


def _async_fn_has_deadline_scope(local_nodes: Sequence[ast.AST]) -> bool:
    for node in local_nodes:
        if isinstance(node, ast.AsyncWith):
            for item in node.items:
                tail = dotted_expr_name(item.context_expr).rsplit(".", maxsplit=1)[-1]
                if tail in _ASYNC_DEADLINE_MANAGERS:
                    return True
    return False


def _task_group_var_names(nodes: Sequence[ast.AST]) -> set[str]:
    names: set[str] = set()
    for node in nodes:
        if not isinstance(node, ast.AsyncWith):
            continue
        for item in node.items:
            tail = dotted_expr_name(item.context_expr).rsplit(".", maxsplit=1)[-1]
            if tail == "TaskGroup" and isinstance(item.optional_vars, ast.Name):
                names.add(item.optional_vars.id)
    return names


def _is_unstructured_spawn_call(call: ast.Call, tg_vars: set[str]) -> bool:
    callee = dotted_expr_name(call.func)
    is_tg_spawn = (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "create_task"
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id in tg_vars
    )
    if not is_tg_spawn and (callee in _FIRE_AND_FORGET_CALLS or callee.endswith(".create_task")):
        return True
    return (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "start"
        and dotted_expr_name(call.func.value).rsplit(".", maxsplit=1)[-1] == "Thread"
    )


@jezz_callable
def check_flt_005(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-FLT-005 (structured concurrency & async wall-clock deadlines)."""
    discrepancies: list[RawDiscrepancy] = []
    tg_vars = _task_group_var_names(unit.all_nodes)
    for node in unit.calls:
        if _is_unstructured_spawn_call(node, tg_vars):
            callee = dotted_expr_name(node.func)
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-005",
                    location=SourceSpan(
                        file_path=unit.file_path, line=node.lineno, column=node.col_offset
                    ),
                    message=f"Unstructured background spawn '{callee}()' leaks task lifecycle.",
                    remediation="Spawn concurrent work inside 'async with asyncio.TaskGroup():'.",
                )
            )
    for ctx in unit.callables:
        if (
            isinstance(ctx.node, ast.AsyncFunctionDef)
            and _async_fn_awaits_external_io(ctx.local_nodes, unit.bindings.call_callees)
            and not _async_fn_has_deadline_scope(ctx.local_nodes)
        ):
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-005",
                    location=SourceSpan(
                        file_path=unit.file_path,
                        line=ctx.node.lineno,
                        column=ctx.node.col_offset,
                        symbol=ctx.qualname,
                    ),
                    message=(
                        f"Async I/O coroutine '{ctx.qualname}' lacks an "
                        f"asyncio.timeout() wall-clock deadline."
                    ),
                    remediation="Wrap external async I/O in 'async with asyncio.timeout(sec):'.",
                )
            )
    return discrepancies
