"""Static AST inspectors for Article III (SEC) and Article V (OBS) Building Codes."""

import ast
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    PartialSpec,
    RawDiscrepancy,
    SourceSpan,
    SourceUnit,
    dotted_expr_name,
    effective_call_view,
    is_enum_class,
    is_pydantic_model_class,
    iter_effective_call_keywords,
    resolve_aliased_dotted_name,
)
from jezz.codes.complexity import eval_python_const_str
from jezz.codes.polyglot_cst import (
    CREDENTIAL_LITERAL_RE as _CREDENTIAL_LITERAL_RE,
)
from jezz.codes.polyglot_cst import (
    NON_SECRET_PREFIXES as _NON_SECRET_NAME_PREFIXES,
)
from jezz.codes.polyglot_cst import (
    NON_SECRET_SUFFIXES as _NON_SECRET_NAME_SUFFIXES,
)
from jezz.codes.polyglot_cst import (
    has_shell_exec_vector,
)
from jezz.codes.rules_vrf import (
    check_obs_001,
    check_obs_002,
    check_obs_003,
    check_sec_005,
    check_sec_006,
)
from jezz.guards import jezz_callable

__all__ = [
    "check_obs_001",
    "check_obs_002",
    "check_obs_003",
    "check_sec_001",
    "check_sec_002",
    "check_sec_003",
    "check_sec_004",
    "check_sec_005",
    "check_sec_006",
]

_BANNED_EXEC_CALLS: Final[frozenset[str]] = frozenset(
    {
        "eval",
        "exec",
        "code.InteractiveInterpreter",
        "code.InteractiveConsole",
        "code.interact",
        "pickle.load",
        "pickle.loads",
        "pickle.Unpickler",
        "_pickle.load",
        "_pickle.loads",
        "_pickle.Unpickler",
        "marshal.load",
        "marshal.loads",
        "shelve.open",
        "yaml.unsafe_load",
        "yaml.unsafe_load_all",
        "yaml.full_load",
        "yaml.full_load_all",
        "os.system",
        "os.popen",
        "pty.spawn",
        "runpy.run_path",
        "subprocess.getoutput",
        "subprocess.getstatusoutput",
        "asyncio.create_subprocess_shell",
    }
)
_OS_EXECV_CALLS: Final[frozenset[str]] = frozenset(
    {"os.execv", "os.execve", "os.execvp", "os.execvpe", "os.posix_spawn", "os.posix_spawnp"}
)
_OS_EXECL_CALLS: Final[frozenset[str]] = frozenset(
    {"os.execl", "os.execle", "os.execlp", "os.execclpe", "os.execlpe"}
)
_OS_SPAWNV_CALLS: Final[frozenset[str]] = frozenset(
    {"os.spawnv", "os.spawnve", "os.spawnvp", "os.spawnvpe"}
)
_OS_SPAWNL_CALLS: Final[frozenset[str]] = frozenset(
    {"os.spawnl", "os.spawnle", "os.spawnlp", "os.spawnlpe"}
)
_ALL_OS_PROC_CALLS: Final[frozenset[str]] = (
    _OS_EXECV_CALLS | _OS_EXECL_CALLS | _OS_SPAWNV_CALLS | _OS_SPAWNL_CALLS
)
_DYN_MOD_PREFIXES: Final[tuple[str, ...]] = (
    "__dynamic_sys_module__.",
    "importlib.import_module.",
    "__import__.",
)
_DYN_MOD_EXEC_TAILS: Final[frozenset[str]] = frozenset(
    {
        "system",
        "popen",
        "eval",
        "exec",
        "getoutput",
        "getstatusoutput",
        "create_subprocess_shell",
        "unsafe_load",
        "unsafe_load_all",
        "full_load",
        "full_load_all",
        "loads",
        "load",
        "Unpickler",
        "InteractiveInterpreter",
        "InteractiveConsole",
        "interact",
    }
)
_SUBPROCESS_EXEC_TAILS: Final[frozenset[str]] = frozenset(
    {"run", "Popen", "call", "check_call", "check_output"}
)
_SQL_SINK_METHODS: Final[frozenset[str]] = frozenset(
    {"execute", "executemany", "executescript", "raw"}
)
_SAFE_YAML_LOADERS: Final[frozenset[str]] = frozenset({"SafeLoader", "CSafeLoader"})

_SENSITIVE_NAME_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:^|_)(?:password|passwd|secret|api_key|apikey|access_token|"
    r"auth_token|private_key|client_secret|bearer_token|ssn)(?:$|_)",
    re.IGNORECASE,
)
_LOG_METHODS: Final[frozenset[str]] = frozenset(
    {"debug", "info", "warning", "warn", "error", "critical", "exception"}
)
_STRICT_CONFIG_PRESETS: Final[frozenset[str]] = frozenset(
    {"STRICT_FROZEN_CONFIG", "STRICT_MUTABLE_CONFIG"}
)
_UNTYPED_JSON_CALLS: Final[frozenset[str]] = frozenset({"json.loads", "json.load"})


def _node_hit(
    code_id: str,
    unit: SourceUnit,
    node: ast.AST,
    message: str,
    remediation: str,
    *,
    symbol: str = "",
) -> RawDiscrepancy:
    return RawDiscrepancy(
        code_id=code_id,
        location=SourceSpan(
            file_path=unit.file_path,
            line=getattr(node, "lineno", 1),
            column=getattr(node, "col_offset", 0),
            symbol=symbol,
        ),
        message=message,
        remediation=remediation,
    )


_dotted_expr = dotted_expr_name


def _is_dynamic_sql_query(expr: ast.expr) -> bool:
    if isinstance(expr, ast.JoinedStr):
        return True
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add | ast.Mod):
        return True
    return (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "format"
    )


def _extract_assign_pair(stmt: ast.AST) -> tuple[str, ast.expr | None]:
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
    ):
        return stmt.targets[0].id, stmt.value
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return stmt.target.id, stmt.value
    return "", None


@dataclass(frozen=True)
class _Sec001Context:
    sql_vars: frozenset[str]
    falsy_vars: frozenset[str]
    env_shell_vars: frozenset[str]
    sym_aliases: Mapping[str, str]
    str_vars: Mapping[str, str]
    dict_vars: Mapping[str, Mapping[str, ast.expr]]
    seq_vars: Mapping[str, tuple[ast.expr, ...]]


def _record_assign_mut_counts(
    targets: Sequence[ast.expr],
    counts: dict[str, int],
    mut: set[str],
) -> None:
    for t in targets:
        if isinstance(t, ast.Name):
            counts[t.id] = counts.get(t.id, 0) + 1
        else:
            mut.update(sub.id for sub in ast.walk(t) if isinstance(sub, ast.Name))


def _collect_mutated_names(nodes: Sequence[ast.AST]) -> set[str]:
    counts: dict[str, int] = {}
    mut: set[str] = set()
    for n in nodes:
        if isinstance(
            n,
            ast.AugAssign
            | ast.Delete
            | ast.For
            | ast.AsyncFor
            | ast.NamedExpr
            | ast.With
            | ast.AsyncWith,
        ):
            mut.update(
                sub.id
                for sub in ast.walk(n)
                if isinstance(sub, ast.Name) and not isinstance(sub.ctx, ast.Load)
            )
            continue
        if isinstance(n, ast.MatchAs | ast.ExceptHandler) and n.name:
            mut.add(n.name)
            continue
        if isinstance(n, ast.Global | ast.Nonlocal):
            mut.update(n.names)
            continue
        if isinstance(n, ast.Assign):
            _record_assign_mut_counts(n.targets, counts, mut)
            continue
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            counts[n.target.id] = counts.get(n.target.id, 0) + 1
    mut.update(k for k, c in counts.items() if c > 1)
    return mut


def _collect_falsy_vars(
    pairs: Sequence[tuple[str, ast.expr]],
    all_nodes: Sequence[ast.AST] = (),
) -> frozenset[str]:
    mutated = _collect_mutated_names(all_nodes)
    falsy_vars: set[str] = set()
    for lhs, rhs in pairs:
        if (
            lhs not in mutated
            and isinstance(rhs, ast.Constant)
            and rhs.value in (False, 0, "", None)
            and rhs.value is not True
        ):
            falsy_vars.add(lhs)
    return frozenset(falsy_vars)


def _collect_sql_vars(pairs: Sequence[tuple[str, ast.expr]]) -> frozenset[str]:
    sql_vars: set[str] = set()
    for _ in range(4):
        for lhs, rhs in pairs:
            if _is_dynamic_sql_query(rhs) or (isinstance(rhs, ast.Name) and rhs.id in sql_vars):
                sql_vars.add(lhs)
    return frozenset(sql_vars)


def _is_direct_env_shell_lookup(
    expr: ast.expr,
    sym_aliases: Mapping[str, str],
    str_vars: Mapping[str, str],
) -> bool:
    if isinstance(expr, ast.Subscript):
        base = resolve_aliased_dotted_name(expr.value, sym_aliases)
        key = (eval_python_const_str(expr.slice, str_vars) or "").upper()
        return base in {"os.environ", "environ"} and key in {"SHELL", "COMSPEC"}
    if isinstance(expr, ast.Call) and expr.args:
        callee = resolve_aliased_dotted_name(expr.func, sym_aliases)
        key = (eval_python_const_str(expr.args[0], str_vars) or "").upper()
        return callee in {"os.getenv", "getenv", "os.environ.get", "environ.get"} and key in {
            "SHELL",
            "COMSPEC",
        }
    return False


def _is_py_env_shell_expr(
    expr: ast.expr,
    sym_aliases: Mapping[str, str],
    str_vars: Mapping[str, str],
    *,
    remaining_depth: int = 6,
) -> bool:
    if remaining_depth <= 0:
        return False
    if _is_direct_env_shell_lookup(expr, sym_aliases, str_vars):
        return True
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        return any(
            _is_py_env_shell_expr(v, sym_aliases, str_vars, remaining_depth=remaining_depth - 1)
            for v in expr.values
        )
    if isinstance(expr, ast.IfExp):
        return _is_py_env_shell_expr(
            expr.body, sym_aliases, str_vars, remaining_depth=remaining_depth - 1
        ) or _is_py_env_shell_expr(
            expr.orelse, sym_aliases, str_vars, remaining_depth=remaining_depth - 1
        )
    return False


def _collect_env_shell_vars(
    pairs: Sequence[tuple[str, ast.expr]],
    sym_aliases: Mapping[str, str],
    str_vars: Mapping[str, str],
) -> frozenset[str]:
    sh_vars: set[str] = {
        lhs for lhs, rhs in pairs if _is_py_env_shell_expr(rhs, sym_aliases, str_vars)
    }
    for _ in range(3):
        for lhs, rhs in pairs:
            if isinstance(rhs, ast.Name) and rhs.id in sh_vars:
                sh_vars.add(lhs)
    return frozenset(sh_vars)


def _build_sec_001_context(unit: SourceUnit) -> _Sec001Context:
    b = unit.bindings
    pairs = [
        (lhs, rhs)
        for n in unit.all_nodes
        if (rhs := (p := _extract_assign_pair(n))[1]) is not None and (lhs := p[0])
    ]
    return _Sec001Context(
        sql_vars=_collect_sql_vars(pairs),
        falsy_vars=_collect_falsy_vars(pairs, unit.all_nodes),
        env_shell_vars=_collect_env_shell_vars(pairs, b.sym_aliases, b.str_vars),
        sym_aliases=b.sym_aliases,
        str_vars=b.str_vars,
        dict_vars=b.dict_vars,
        seq_vars=b.seq_vars,
    )


def _resolve_py_str_elt(node: ast.expr, ctx: _Sec001Context) -> str | None:
    folded = eval_python_const_str(node, ctx.str_vars)
    if folded is not None:
        return folded
    if isinstance(node, ast.Name) and node.id in ctx.env_shell_vars:
        return "$shell"
    if _is_py_env_shell_expr(node, ctx.sym_aliases, ctx.str_vars):
        return "$shell"
    return None


def _expand_starred_seq(
    elts: Sequence[ast.expr],
    seq_vars: Mapping[str, tuple[ast.expr, ...]],
    remaining_depth: int,
) -> tuple[ast.expr, ...]:
    out: list[ast.expr] = []
    for elt in elts[:64]:
        if not isinstance(elt, ast.Starred):
            out.append(elt)
            continue
        sub = _resolve_py_seq_elts(elt.value, seq_vars, remaining_depth=remaining_depth - 1)
        out.extend(sub if sub else (ast.Name(id="__dyn__", ctx=ast.Load()),))
    return tuple(out[:64])


def _resolve_py_seq_elts(
    expr: ast.expr | None,
    seq_vars: Mapping[str, tuple[ast.expr, ...]],
    *,
    remaining_depth: int = 6,
) -> tuple[ast.expr, ...]:
    if expr is None or remaining_depth <= 0:
        return ()
    if isinstance(expr, ast.List | ast.Tuple):
        return _expand_starred_seq(expr.elts, seq_vars, remaining_depth)
    if isinstance(expr, ast.Name):
        return seq_vars.get(expr.id, ())
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        left = _resolve_py_seq_elts(expr.left, seq_vars, remaining_depth=remaining_depth - 1)
        right = _resolve_py_seq_elts(expr.right, seq_vars, remaining_depth=remaining_depth - 1)
        return (*left, *right)[:64] if (left or right) else ()
    return ()


def _is_exec_path_argv_shell(
    path_expr: ast.expr,
    argv_elts: Sequence[ast.expr],
    ctx: _Sec001Context,
) -> bool:
    exec_tok = _resolve_py_str_elt(path_expr, ctx)
    argv_toks = [_resolve_py_str_elt(e, ctx) for e in argv_elts]
    replaced_arg0 = [exec_tok, *argv_toks[1:]] if argv_toks else [exec_tok]
    return (
        has_shell_exec_vector(replaced_arg0)
        or has_shell_exec_vector([exec_tok, *argv_toks])
        or has_shell_exec_vector(argv_toks)
    )


def _is_falsy_shell_expr(expr: ast.expr, falsy_vars: frozenset[str]) -> bool:
    if isinstance(expr, ast.Constant):
        return expr.value in (False, 0, "", None) and expr.value is not True
    return isinstance(expr, ast.Name) and expr.id in falsy_vars


def _is_subprocess_shell_hazard(
    call: ast.Call,
    ctx: _Sec001Context,
    is_test: bool,
) -> bool:
    eff_kws = iter_effective_call_keywords(call, ctx.dict_vars)
    for k, v in eff_kws:
        if k == "**" and not is_test:
            return True
        if k == "shell" and v is not None and not _is_falsy_shell_expr(v, ctx.falsy_vars):
            return True
    if is_test:
        return False
    args_expr = (
        call.args[0]
        if call.args
        else next((v for k, v in eff_kws if k == "args" and v is not None), None)
    )
    exec_expr = next(
        (
            v
            for k, v in eff_kws
            if k == "executable"
            and v is not None
            and not (isinstance(v, ast.Constant) and v.value is None)
        ),
        None,
    )
    argv_elts = _resolve_py_seq_elts(args_expr, ctx.seq_vars)
    if exec_expr is not None:
        return _is_exec_path_argv_shell(exec_expr, argv_elts, ctx)
    return has_shell_exec_vector([_resolve_py_str_elt(e, ctx) for e in argv_elts])


def _is_os_or_async_shell_hazard(
    call: ast.Call,
    callee: str,
    ctx: _Sec001Context,
) -> bool:
    pos_args = _expand_starred_seq(call.args, ctx.seq_vars, remaining_depth=4)
    if callee in _OS_EXECV_CALLS and len(pos_args) >= 2:
        return _is_exec_path_argv_shell(
            pos_args[0], _resolve_py_seq_elts(pos_args[1], ctx.seq_vars), ctx
        )
    if callee in _OS_EXECL_CALLS and len(pos_args) >= 2:
        return _is_exec_path_argv_shell(pos_args[0], pos_args[1:], ctx)
    if callee in _OS_SPAWNV_CALLS and len(pos_args) >= 3:
        return _is_exec_path_argv_shell(
            pos_args[1], _resolve_py_seq_elts(pos_args[2], ctx.seq_vars), ctx
        )
    if callee in _OS_SPAWNL_CALLS and len(pos_args) >= 3:
        return _is_exec_path_argv_shell(pos_args[1], pos_args[2:], ctx)
    if callee == "asyncio.create_subprocess_exec" and pos_args:
        return has_shell_exec_vector([_resolve_py_str_elt(a, ctx) for a in pos_args])
    if (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "subprocess_exec"
        and len(pos_args) >= 2
    ):
        return has_shell_exec_vector([_resolve_py_str_elt(a, ctx) for a in pos_args[1:]])
    return False


def _has_safe_yaml_loader(call: ast.Call, ctx: _Sec001Context) -> bool:
    eff_kws = iter_effective_call_keywords(call, ctx.dict_vars)
    if any(k == "**" for k, _ in eff_kws):
        return False
    return any(
        k == "Loader"
        and v is not None
        and resolve_aliased_dotted_name(v, ctx.sym_aliases).rsplit(".", maxsplit=1)[-1]
        in _SAFE_YAML_LOADERS
        for k, v in eff_kws
    )


def _normalize_sec_001_callee(callee: str) -> str:
    if not callee.startswith(_DYN_MOD_PREFIXES):
        return callee
    tail = callee.rsplit(".", maxsplit=1)[-1]
    if tail in _DYN_MOD_EXEC_TAILS:
        return f"__banned_dyn_mod__.{tail}"
    if tail in _SUBPROCESS_EXEC_TAILS:
        return f"subprocess.{tail}"
    if f"os.{tail}" in _ALL_OS_PROC_CALLS:
        return f"os.{tail}"
    return callee


def _is_banned_exec_callee(
    callee: str,
    eff_call: ast.Call,
    cite_node: ast.Call,
    ctx: _Sec001Context,
    *,
    is_test: bool,
) -> bool:
    if callee in _BANNED_EXEC_CALLS:
        return True
    if callee == "runpy.run_module":
        return (
            not is_test
            or not eff_call.args
            or (eval_python_const_str(eff_call.args[0], ctx.str_vars) is None)
        )
    if callee.startswith(("__dynamic_getattr__.", "__banned_dyn_mod__.")):
        return True
    return isinstance(cite_node.func, ast.Attribute) and cite_node.func.attr == "subprocess_shell"


def _inspect_sec_001_call(
    unit: SourceUnit,
    cite_node: ast.Call,
    eff_call: ast.Call,
    raw_callee: str,
    ctx: _Sec001Context,
) -> RawDiscrepancy | None:
    callee = _normalize_sec_001_callee(raw_callee)
    if _is_banned_exec_callee(callee, eff_call, cite_node, ctx, is_test=unit.is_test_file):
        label = raw_callee or ".subprocess_shell"
        return _node_hit(
            "JBC-SEC-001",
            unit,
            cite_node,
            f"Prohibited dynamic execution or deserialization sink '{label}()'.",
            "Use safe typed parsers (tomllib/Pydantic) or arg-list subprocesses.",
        )
    if callee in {"yaml.load", "yaml.load_all"} and not _has_safe_yaml_loader(eff_call, ctx):
        return _node_hit(
            "JBC-SEC-001",
            unit,
            cite_node,
            f"{callee}() invoked without SafeLoader/CSafeLoader.",
            "Use yaml.safe_load() / yaml.safe_load_all() or pass Loader=yaml.SafeLoader.",
        )
    if (
        callee.startswith("subprocess.")
        and _is_subprocess_shell_hazard(eff_call, ctx, unit.is_test_file)
    ) or (not unit.is_test_file and _is_os_or_async_shell_hazard(eff_call, callee, ctx)):
        label = raw_callee or _dotted_expr(cite_node.func)
        return _node_hit(
            "JBC-SEC-001",
            unit,
            cite_node,
            f"'{label}()' invoked with shell=True or '-c' command-injection hazard.",
            "Pass an explicit non-shell argument sequence with shell=False.",
        )
    sql_arg = (
        eff_call.args[0]
        if eff_call.args
        else next(
            (
                v
                for k, v in iter_effective_call_keywords(eff_call, ctx.dict_vars)
                if k in {"sql", "query", "statement", "stmt"} and v is not None
            ),
            None,
        )
    )
    if (
        isinstance(cite_node.func, ast.Attribute)
        and cite_node.func.attr in _SQL_SINK_METHODS
        and sql_arg is not None
        and (
            _is_dynamic_sql_query(sql_arg)
            or (isinstance(sql_arg, ast.Name) and sql_arg.id in ctx.sql_vars)
        )
    ):
        return _node_hit(
            "JBC-SEC-001",
            unit,
            cite_node,
            f"SQL sink '.{cite_node.func.attr}()' receives a dynamically interpolated query.",
            "Use parameterized query placeholders and bound parameter tuples/dicts.",
        )
    return None


def _uninvoked_partial_ids(unit: SourceUnit) -> set[int]:
    b = unit.bindings
    if not b.partial_calls:
        return set()
    invoked_ids = {id(c.func) for c in unit.calls if isinstance(c.func, ast.Call)}
    invoked_vars = {
        c.func.id
        for c in unit.calls
        if isinstance(c.func, ast.Name) and c.func.id in b.partial_vars
    }
    bound_invoked_specs = {id(b.partial_vars[v]) for v in invoked_vars}
    return {
        cid
        for cid, spec in b.partial_calls.items()
        if cid not in invoked_ids and id(spec) not in bound_invoked_specs
    }


def _synth_partial_call(node: ast.Call, spec: PartialSpec) -> ast.Call:
    fn = node.args[0] if node.args else node.func
    synth = ast.Call(func=fn, args=list(spec.args), keywords=list(spec.keywords))
    return ast.copy_location(synth, node)


@jezz_callable
def check_sec_001(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-SEC-001 (injection immunity & eval/deserialization ban)."""
    ctx = _build_sec_001_context(unit)
    b = unit.bindings
    uninvoked_partials = _uninvoked_partial_ids(unit)
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.calls:
        if id(node) in uninvoked_partials:
            pspec = b.partial_calls[id(node)]
            p_hit = _inspect_sec_001_call(
                unit, node, _synth_partial_call(node, pspec), pspec.target_callee, ctx
            )
            if p_hit is not None:
                discrepancies.append(p_hit)
                continue
        eff_call = effective_call_view(node, b)
        finding = _inspect_sec_001_call(unit, node, eff_call, b.call_callees.get(id(node), ""), ctx)
        if finding is not None:
            discrepancies.append(finding)
    return discrepancies


def _is_sensitive_identifier(name: str) -> bool:
    low = name.lower().lstrip("_")
    if low.startswith(_NON_SECRET_NAME_PREFIXES) or low.endswith(_NON_SECRET_NAME_SUFFIXES):
        return False
    return _SENSITIVE_NAME_RE.search(name) is not None


def _expr_references_sensitive_var(expr: ast.expr) -> str | None:
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Name) and _is_sensitive_identifier(sub.id):
            return sub.id
        if isinstance(sub, ast.Attribute) and _is_sensitive_identifier(sub.attr):
            return sub.attr
    return None


def _extract_assigned_str(node: ast.AST) -> tuple[str, str]:
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        first_target = node.targets[0]
        if (
            isinstance(first_target, ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return first_target.id, node.value.value
    if (
        isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    ):
        return node.target.id, node.value.value
    return "", ""


def _check_hardcoded_credentials(unit: SourceUnit) -> list[RawDiscrepancy]:
    enum_node_ids = {
        id(sub)
        for cls_node in unit.classes
        if is_enum_class(cls_node)
        for sub in ast.walk(cls_node)
    }
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        if id(node) in enum_node_ids:
            continue
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _CREDENTIAL_LITERAL_RE.search(node.value)
        ):
            discrepancies.append(
                _node_hit(
                    "JBC-SEC-002",
                    unit,
                    node,
                    "Source contains a hardcoded credential or private-key literal.",
                    "Load secrets from a vault or injected SecretStr configuration.",
                )
            )
        target_name, assigned_val = _extract_assigned_str(node)
        if (
            target_name
            and assigned_val
            and _is_sensitive_identifier(target_name)
            and assigned_val.lower() != target_name.lower()
        ):
            discrepancies.append(
                _node_hit(
                    "JBC-SEC-002",
                    unit,
                    node,
                    f"Sensitive identifier '{target_name}' assigned a hardcoded literal.",
                    "Inject credentials at runtime rather than embedding literals.",
                )
            )
    return discrepancies


def _sink_args_for_node(node: ast.AST) -> list[ast.expr]:
    if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
        return list(node.exc.args)
    if isinstance(node, ast.Call):
        callee = _dotted_expr(node.func)
        tail = callee.rsplit(".", maxsplit=1)[-1]
        if callee == "print" or tail in _LOG_METHODS:
            return list(node.args)
    return []


def _check_sensitive_sink_interpolation(unit: SourceUnit) -> list[RawDiscrepancy]:
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        for arg in _sink_args_for_node(node):
            leaked = _expr_references_sensitive_var(arg)
            if leaked is not None:
                discrepancies.append(
                    _node_hit(
                        "JBC-SEC-002",
                        unit,
                        node,
                        f"Sensitive variable '{leaked}' leaked into log/error output.",
                        "Redact sensitive values before logging or raising errors.",
                    )
                )
    return discrepancies


def _field_is_redacted(stmt: ast.AnnAssign) -> bool:
    for sub in ast.walk(stmt.annotation):
        if isinstance(sub, ast.Name) and sub.id in {"SecretStr", "SecretBytes"}:
            return True
    if isinstance(stmt.value, ast.Call) and _dotted_expr(stmt.value.func).endswith("Field"):
        return any(
            kw.arg == "repr" and isinstance(kw.value, ast.Constant) and kw.value.value is False
            for kw in stmt.value.keywords
        )
    return False


def _check_pydantic_sensitive_fields(unit: SourceUnit) -> list[RawDiscrepancy]:
    discrepancies: list[RawDiscrepancy] = []
    for cls_node in unit.classes:
        if not is_pydantic_model_class(cls_node):
            continue
        for stmt in cls_node.body:
            if (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and _is_sensitive_identifier(stmt.target.id)
                and not _field_is_redacted(stmt)
            ):
                sym = f"{cls_node.name}.{stmt.target.id}"
                discrepancies.append(
                    _node_hit(
                        "JBC-SEC-002",
                        unit,
                        stmt,
                        f"Sensitive field '{sym}' lacks SecretStr or Field(repr=False).",
                        "Type field as SecretStr or pass repr=False to Field().",
                        symbol=sym,
                    )
                )
    return discrepancies


@jezz_callable
def check_sec_002(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-SEC-002 (secret containment & redaction)."""
    return [
        *_check_hardcoded_credentials(unit),
        *_check_sensitive_sink_interpolation(unit),
        *_check_pydantic_sensitive_fields(unit),
    ]


def _extract_model_config_value(stmt: ast.stmt) -> ast.expr | None:
    if isinstance(stmt, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == "model_config" for t in stmt.targets
    ):
        return stmt.value
    if (
        isinstance(stmt, ast.AnnAssign)
        and isinstance(stmt.target, ast.Name)
        and stmt.target.id == "model_config"
    ):
        return stmt.value
    return None


def _keywords_satisfy_strict_schema(keywords: list[ast.keyword]) -> bool:
    kw_map: dict[str, object] = {}
    for kw in keywords:
        val_node = kw.value
        if kw.arg is not None and isinstance(val_node, ast.Constant):
            kw_map[kw.arg] = val_node.value
    return (
        kw_map.get("extra") == "forbid"
        and kw_map.get("strict") is True
        and kw_map.get("allow_inf_nan") is False
    )


def _model_is_strictly_closed(cls_node: ast.ClassDef) -> bool:
    if _keywords_satisfy_strict_schema(cls_node.keywords):
        return True
    for stmt in cls_node.body:
        val = _extract_model_config_value(stmt)
        if val is None:
            continue
        if _dotted_expr(val).rsplit(".", maxsplit=1)[-1] in _STRICT_CONFIG_PRESETS:
            return True
        if isinstance(val, ast.Call) and _keywords_satisfy_strict_schema(val.keywords):
            return True
    return False


@jezz_callable
def check_sec_003(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-SEC-003 (extra='forbid', strict=True, allow_inf_nan=False)."""
    discrepancies: list[RawDiscrepancy] = []
    for cls_node in unit.classes:
        if is_pydantic_model_class(cls_node) and not _model_is_strictly_closed(cls_node):
            discrepancies.append(
                _node_hit(
                    "JBC-SEC-003",
                    unit,
                    cls_node,
                    (
                        f"BaseModel '{cls_node.name}' omits extra='forbid', strict=True, "
                        "or allow_inf_nan=False."
                    ),
                    "Set model_config = STRICT_FROZEN_CONFIG or STRICT_MUTABLE_CONFIG.",
                    symbol=cls_node.name,
                )
            )
    return discrepancies


def _is_untyped_object_bag(expr: ast.expr, *, remaining_depth: int = 16) -> bool:
    """Return True iff ``expr`` is bare dict/Mapping or dict[str, object]/Mapping[str, object]."""
    if remaining_depth <= 0:
        return False
    if isinstance(expr, ast.Name) and expr.id in {"dict", "Mapping"}:
        return True
    if not isinstance(expr, ast.Subscript):
        return False
    root = _dotted_expr(expr.value).rsplit(".", maxsplit=1)[-1]
    if root == "Annotated" and isinstance(expr.slice, ast.Tuple) and expr.slice.elts:
        return _is_untyped_object_bag(expr.slice.elts[0], remaining_depth=remaining_depth - 1)
    if root not in {"dict", "Mapping"}:
        return False
    if isinstance(expr.slice, ast.Tuple) and len(expr.slice.elts) == 2:
        val_type = expr.slice.elts[1]
        return isinstance(val_type, ast.Name) and val_type.id in {"object", "Any"}
    return False


def _check_public_bag_signatures(unit: SourceUnit, ctx: CallableContext) -> list[RawDiscrepancy]:
    discrepancies: list[RawDiscrepancy] = []
    args = [*ctx.node.args.posonlyargs, *ctx.node.args.args, *ctx.node.args.kwonlyargs]
    for arg in args:
        if arg.annotation is not None and _is_untyped_object_bag(arg.annotation):
            discrepancies.append(
                _node_hit(
                    "JBC-SEC-004",
                    unit,
                    arg,
                    (
                        f"Public parameter '{arg.arg}' in '{ctx.qualname}' accepts an "
                        "untyped dict/Mapping object bag."
                    ),
                    "Accept a closed Pydantic BaseModel ingress schema.",
                    symbol=ctx.qualname,
                )
            )
    if ctx.node.returns is not None and _is_untyped_object_bag(ctx.node.returns):
        discrepancies.append(
            _node_hit(
                "JBC-SEC-004",
                unit,
                ctx.node.returns,
                (
                    f"Public callable '{ctx.qualname}' returns an untyped dict/Mapping "
                    "egress bag (OWASP API3:2023)."
                ),
                "Project egress data through a dedicated frozen BaseModel.",
                symbol=ctx.qualname,
            )
        )
    return discrepancies


@jezz_callable
def check_sec_004(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-SEC-004 (typed wire ingress & explicit egress projection)."""
    if unit.is_test_file:
        return []
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.calls:
        callee = _dotted_expr(node.func)
        if callee in _UNTYPED_JSON_CALLS:
            discrepancies.append(
                _node_hit(
                    "JBC-SEC-004",
                    unit,
                    node,
                    f"Untyped '{callee}()' produces unvalidated dict/list trees.",
                    "Use Model.model_validate_json() or TypeAdapter(T).validate_json().",
                )
            )
    for ctx in unit.callables:
        if not ctx.node.name.startswith("_"):
            discrepancies.extend(_check_public_bag_signatures(unit, ctx))
    return discrepancies
