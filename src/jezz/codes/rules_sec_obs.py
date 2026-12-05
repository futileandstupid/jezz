"""Static AST inspectors for Article III (SEC) and Article V (OBS) Building Codes."""

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    PartialSpec,
    RawDiscrepancy,
    SourceSpan,
    SourceUnit,
    build_python_symbol_aliases,
    dotted_expr_name,
    effective_call_view,
    is_enum_class,
    is_pydantic_model_class,
    iter_effective_call_keywords,
    resolve_aliased_dotted_name,
    resolve_call_callee,
)
from jezz.codes.complexity import (
    ContainerBindingSnapshot,
    collect_local_shadowed_names,
    collect_python_call_assigns,
    collect_python_container_bindings,
    collect_python_mutated_names,
    eval_python_const_str,
    iter_python_scope_nodes,
    matches_private_py_call,
    merge_scoped_container_bindings,
    non_self_param_names,
    subst_python_seq_elt,
)
from jezz.codes.dep_graph import (
    bind_helper_call_params,
    collect_sql_vars,
    is_dynamic_sql_query,
    is_untyped_object_bag,
    model_is_strictly_closed,
)
from jezz.codes.polyglot_cst import (
    CREDENTIAL_LITERAL_RE,
    extract_env_kv_prefix,
    has_shell_exec_vector,
    is_sensitive_identifier,
)
from jezz.codes.rules_vrf import (
    check_obs_001,
    check_obs_002,
    check_obs_003,
    check_sec_005,
    check_sec_006,
)
from jezz.guards import InstanceGuard, jezz_callable

type _GDiscList = Annotated[list[RawDiscrepancy], InstanceGuard(list)]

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


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


_BANNED_EXEC_CALLS: Final[frozenset[str]] = _words(
    "eval exec compile code.InteractiveInterpreter code.InteractiveConsole code.interact "
    "code.compile_command codeop.compile_command codeop.Compile codeop.CommandCompiler "
    "timeit.timeit timeit.repeat timeit.Timer pdb.run pdb.runeval pdb.runcall bdb.run "
    "bdb.runeval bdb.runcall bdb.Bdb.run bdb.Bdb.runeval bdb.Bdb.runcall cProfile.run "
    "cProfile.runctx profile.run profile.runctx doctest.script_from_examples "
    "doctest.testsource doctest.run_docstring_examples doctest.testmod doctest.testfile "
    "importlib.machinery.SourceFileLoader importlib.machinery.ExtensionFileLoader "
    "importlib.machinery.SourcelessFileLoader SourceFileLoader ExtensionFileLoader "
    "SourcelessFileLoader imp.load_source imp.load_compiled imp.load_dynamic "
    "pickle.load pickle.loads pickle.Unpickler _pickle.load _pickle.loads _pickle.Unpickler "
    "dill.load dill.loads dill.Unpickler cloudpickle.load cloudpickle.loads jsonpickle.decode "
    "marshal.load marshal.loads shelve.open yaml.unsafe_load yaml.unsafe_load_all "
    "yaml.full_load yaml.full_load_all os.system os.popen pty.spawn runpy.run_path "
    "subprocess.getoutput subprocess.getstatusoutput asyncio.create_subprocess_shell"
)
_OS_EXECV_CALLS: Final[frozenset[str]] = _words(
    "os.execv os.execve os.execvp os.execvpe os.posix_spawn os.posix_spawnp"
)
_OS_EXECL_CALLS: Final[frozenset[str]] = _words(
    "os.execl os.execle os.execlp os.execclpe os.execlpe"
)
_OS_SPAWNV_CALLS: Final[frozenset[str]] = _words("os.spawnv os.spawnve os.spawnvp os.spawnvpe")
_OS_SPAWNL_CALLS: Final[frozenset[str]] = _words("os.spawnl os.spawnle os.spawnlp os.spawnlpe")
_ALL_OS_PROC_CALLS: Final[frozenset[str]] = (
    _OS_EXECV_CALLS | _OS_EXECL_CALLS | _OS_SPAWNV_CALLS | _OS_SPAWNL_CALLS
)
_DYN_MOD_PREFIXES: Final[tuple[str, ...]] = tuple(
    _words("__dynamic_sys_module__. importlib.import_module. import_module. __import__.")
)
_SAFE_DUNDER_DICT_READS: Final[tuple[str, ...]] = tuple(
    _words(".__dict__.get .__dict__.keys .__dict__.items .__dict__.values")
)
_SUBPROCESS_CALLS: Final[frozenset[str]] = _words(
    "subprocess.run subprocess.Popen subprocess.call subprocess.check_call subprocess.check_output"
)
_SQL_SINK_METHODS: Final[frozenset[str]] = frozenset(
    {"execute", "executemany", "executescript", "raw"}
)
_SAFE_YAML_LOADERS: Final[frozenset[str]] = frozenset({"SafeLoader", "CSafeLoader"})
_DYN_ELT: Final[ast.Name] = ast.Name(id="__dyn__", ctx=ast.Load())
_LOG_METHODS: Final[frozenset[str]] = frozenset(
    {"debug", "info", "warning", "warn", "error", "critical", "exception"}
)
_UNTYPED_JSON_CALLS: Final[frozenset[str]] = frozenset({"json.loads", "json.load"})


def _node_hit(
    cid: str, unit: SourceUnit, node: ast.AST, msg: str, rem: str, *, symbol: str = ""
) -> RawDiscrepancy:
    ln, col = getattr(node, "lineno", 1), getattr(node, "col_offset", 0)
    span = SourceSpan(file_path=unit.file_path, line=ln, column=col, symbol=symbol)
    return RawDiscrepancy(code_id=cid, location=span, message=msg, remediation=rem)


_dotted_expr = dotted_expr_name


@dataclass(frozen=True)
class _Sec001Context:
    sql_vars: frozenset[str]
    falsy_vars: frozenset[str]
    env_shell_vars: frozenset[str]
    sym_aliases: Mapping[str, str]
    str_vars: Mapping[str, str]
    dict_vars: Mapping[str, Mapping[str, ast.expr]]
    seq_vars: Mapping[str, tuple[ast.expr, ...]]
    call_assigns: Mapping[str, tuple[ast.Call, int | None]] = MappingProxyType({})
    ifexp_vars: Mapping[str, ast.IfExp] = MappingProxyType({})
    enclosing_fn: CallableContext | None = None


@dataclass(frozen=True)
class _UnitSecState:
    unit: SourceUnit
    top_ctx: _Sec001Context
    call_ctx_map: Mapping[int, _Sec001Context]
    fn_ctx_map: Mapping[int, _Sec001Context] = MappingProxyType({})


def _assign_pair(stmt: ast.AST) -> tuple[str, ast.expr | None]:
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
    ):
        return stmt.targets[0].id, stmt.value
    return (
        (stmt.target.id, stmt.value)
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
        else ("", None)
    )


def _collect_falsy_vars(
    pairs: Sequence[tuple[str, ast.expr]], mutated: frozenset[str]
) -> frozenset[str]:
    return frozenset(
        lhs
        for lhs, rhs in pairs
        if lhs not in mutated
        and isinstance(rhs, ast.Constant)
        and rhs.value in (False, 0, "", None)
        and rhs.value is not True
    )


def _collect_ifexp_vars(
    pairs: Sequence[tuple[str, ast.expr]], scope_nodes: Sequence[ast.AST], mutated: frozenset[str]
) -> Mapping[str, ast.IfExp]:
    if not any(isinstance(rhs, ast.IfExp) for _, rhs in pairs):
        return MappingProxyType({})
    mut = set(mutated)
    attr_sub = (ast.Attribute, ast.Subscript)
    mut.update(
        n.value.id for n in scope_nodes if isinstance(n, attr_sub) and isinstance(n.value, ast.Name)
    )
    return MappingProxyType(
        {lhs: rhs for lhs, rhs in pairs if lhs not in mut and isinstance(rhs, ast.IfExp)}
    )


def _is_direct_env_shell_lookup(
    expr: ast.expr, sym_aliases: Mapping[str, str], str_vars: Mapping[str, str]
) -> bool:
    if isinstance(expr, ast.Subscript):
        base = resolve_aliased_dotted_name(expr.value, sym_aliases)
        key = (eval_python_const_str(expr.slice, str_vars) or "").upper()
        return base in {"os.environ", "environ"} and key in {"SHELL", "COMSPEC"}
    if isinstance(expr, ast.Call) and expr.args:
        callee = resolve_aliased_dotted_name(expr.func, sym_aliases)
        key = (eval_python_const_str(expr.args[0], str_vars) or "").upper()
        return callee in _words("os.getenv getenv os.environ.get environ.get") and key in {
            "SHELL",
            "COMSPEC",
        }
    return False


def _is_py_env_shell_expr(
    expr: ast.expr, al: Mapping[str, str], sv: Mapping[str, str], *, remaining_depth: int = 6
) -> bool:
    if remaining_depth <= 0:
        return False
    if _is_direct_env_shell_lookup(expr, al, sv):
        return True
    nxt = remaining_depth - 1
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        return any(_is_py_env_shell_expr(v, al, sv, remaining_depth=nxt) for v in expr.values)
    if isinstance(expr, ast.IfExp):
        return _is_py_env_shell_expr(expr.body, al, sv, remaining_depth=nxt) or (
            _is_py_env_shell_expr(expr.orelse, al, sv, remaining_depth=nxt)
        )
    return False


def _collect_env_shell_vars(
    pairs: Sequence[tuple[str, ast.expr]], al: Mapping[str, str], sv: Mapping[str, str]
) -> frozenset[str]:
    sh_vars = {lhs for lhs, rhs in pairs if _is_py_env_shell_expr(rhs, al, sv)}
    for _ in range(3):
        sh_vars.update(lhs for lhs, rhs in pairs if isinstance(rhs, ast.Name) and rhs.id in sh_vars)
    return frozenset(sh_vars)


def _make_scope_ctx(
    scope_nodes: Sequence[ast.AST],
    snap: ContainerBindingSnapshot,
    sym_aliases: Mapping[str, str],
    enclosing_fn: CallableContext | None,
) -> _Sec001Context:
    assign_t = (ast.Assign, ast.AnnAssign)
    pairs = [
        (lhs, rhs)
        for n in scope_nodes
        if isinstance(n, assign_t)
        and (rhs := (p := _assign_pair(n))[1]) is not None
        and (lhs := p[0])
    ]
    mutated = collect_python_mutated_names(scope_nodes)
    return _Sec001Context(
        sql_vars=collect_sql_vars(pairs),
        falsy_vars=_collect_falsy_vars(pairs, mutated),
        env_shell_vars=_collect_env_shell_vars(pairs, sym_aliases, snap.str_vars),
        sym_aliases=sym_aliases,
        str_vars=snap.str_vars,
        dict_vars=snap.dict_vars,
        seq_vars=snap.seq_vars,
        call_assigns=collect_python_call_assigns(scope_nodes, mutated=mutated),
        ifexp_vars=_collect_ifexp_vars(pairs, scope_nodes, mutated),
        enclosing_fn=enclosing_fn,
    )


def _resolve_fn_scope_bundle(
    cctx: CallableContext,
    top_snap: ContainerBindingSnapshot,
    unit: SourceUnit,
    snap_by_q: dict[str, ContainerBindingSnapshot],
    alias_by_q: dict[str, Mapping[str, str]],
) -> tuple[tuple[ast.AST, ...], ContainerBindingSnapshot, Mapping[str, str]]:
    cached = unit.bindings.scoped_contexts.get(id(cctx.node))
    if cached is not None:
        return cached
    pq = cctx.qualname.rsplit(".", 1)[0] if "." in cctx.qualname else ""
    fn_nodes = iter_python_scope_nodes(cctx.node)
    shadowed = collect_local_shadowed_names(cctx.node, fn_nodes)
    fn_snap = merge_scoped_container_bindings(snap_by_q.get(pq, top_snap), cctx.node, fn_nodes)
    base_al = {
        k: v for k, v in alias_by_q.get(pq, unit.bindings.sym_aliases).items() if k not in shadowed
    }
    fn_aliases = build_python_symbol_aliases(fn_nodes, base_al, fn_snap.str_vars)
    snap_by_q[cctx.qualname], alias_by_q[cctx.qualname] = fn_snap, fn_aliases
    return fn_nodes, fn_snap, fn_aliases


def _build_unit_sec_state(unit: SourceUnit) -> _UnitSecState:
    b = unit.bindings
    top_nodes = b.top_scope[0] if b.top_scope is not None else iter_python_scope_nodes(unit.tree)
    top_snap = (
        b.top_scope[1] if b.top_scope is not None else collect_python_container_bindings(top_nodes)
    )
    top_ctx = _make_scope_ctx(top_nodes, top_snap, b.sym_aliases, None)
    call_map: dict[int, _Sec001Context] = {}
    fn_map: dict[int, _Sec001Context] = {}
    snap_q: dict[str, ContainerBindingSnapshot] = {}
    alias_q: dict[str, Mapping[str, str]] = {}
    for cctx in unit.callables:
        fn_nodes, fn_snap, fn_al = _resolve_fn_scope_bundle(cctx, top_snap, unit, snap_q, alias_q)
        fn_ctx = _make_scope_ctx(fn_nodes, fn_snap, fn_al, cctx)
        fn_map[id(cctx.node)] = fn_ctx
        for sub in fn_nodes:
            if isinstance(sub, ast.Call):
                call_map[id(sub)] = fn_ctx
    return _UnitSecState(unit, top_ctx, MappingProxyType(call_map), MappingProxyType(fn_map))


def _resolve_py_str_elt(node: ast.expr, ctx: _Sec001Context) -> str | None:
    folded = eval_python_const_str(node, ctx.str_vars)
    if folded is not None:
        return folded
    if resolve_aliased_dotted_name(node, ctx.sym_aliases) == "sys.executable":
        return "python3"
    if isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant):
        head = node.values[0].value
        if isinstance(head, str) and (kv := extract_env_kv_prefix(head)) is not None:
            return kv
    if isinstance(node, ast.Name) and node.id in ctx.env_shell_vars:
        return "$shell"
    return "$shell" if _is_py_env_shell_expr(node, ctx.sym_aliases, ctx.str_vars) else None


def _expand_starred_seq(
    elts: Sequence[ast.expr],
    ctx: _Sec001Context,
    ust: _UnitSecState,
    *,
    remaining_depth: int = 12,
    param_subst: Mapping[str, ast.expr] = MappingProxyType({}),
) -> tuple[tuple[ast.expr, ...], ...]:
    if remaining_depth <= 0:
        return ((_DYN_ELT,),)
    acc: list[tuple[ast.expr, ...]] = [()]
    for elt in elts[:64]:
        if not isinstance(elt, ast.Starred):
            acc = [(*cur, elt)[:64] for cur in acc]
            continue
        sub_cands = _resolve_py_seq_cands(
            elt.value, ctx, ust, remaining_depth=remaining_depth - 1, param_subst=param_subst
        )
        acc = [(*cur, *sub)[:64] for cur in acc for sub in sub_cands][:16]
    return tuple(acc) if acc else ((_DYN_ELT,),)


def _find_local_callable(call: ast.Call, unit: SourceUnit) -> CallableContext | None:
    if isinstance(call.func, ast.Name):
        hits = [
            c for c in unit.callables if c.enclosing_class is None and c.node.name == call.func.id
        ]
        return hits[0] if len(hits) == 1 else None
    is_self = (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
    )
    if not is_self or not isinstance(call.func, ast.Attribute):
        return None
    attr = call.func.attr
    hits = [c for c in unit.callables if c.enclosing_class is not None and c.node.name == attr]
    return hits[0] if len(hits) == 1 else None


def _freeze_seq_in_ctx(seq: Sequence[ast.expr], ctx: _Sec001Context) -> tuple[ast.expr, ...]:
    return tuple(
        ast.Constant(value=s) if (s := _resolve_py_str_elt(e, ctx)) is not None else _DYN_ELT
        for e in seq
    )


def _freeze_arg_expr(
    expr: ast.expr, ctx: _Sec001Context, ust: _UnitSecState, *, remaining_depth: int
) -> ast.expr:
    if remaining_depth <= 0:
        return _DYN_ELT
    if (s := _resolve_py_str_elt(expr, ctx)) is not None:
        return ast.Constant(value=s)
    if isinstance(expr, ast.List | ast.Tuple) or (
        isinstance(expr, ast.Name) and expr.id in ctx.seq_vars
    ):
        cands = _resolve_py_seq_cands(expr, ctx, ust, remaining_depth=remaining_depth - 1)
        if len(cands) == 1:
            return ast.Tuple(elts=list(_freeze_seq_in_ctx(cands[0], ctx)), ctx=ast.Load())
    return _DYN_ELT


def _select_ret_elt(ret: ast.expr, tuple_idx: int | None) -> ast.expr:
    if tuple_idx is None:
        return ret
    return (
        ret.elts[tuple_idx]
        if isinstance(ret, ast.Tuple) and tuple_idx < len(ret.elts)
        else _DYN_ELT
    )


def _resolve_helper_return_cands(
    call: ast.Call,
    tuple_idx: int | None,
    caller_ctx: _Sec001Context,
    ust: _UnitSecState,
    *,
    remaining_depth: int,
) -> tuple[tuple[ast.expr, ...], ...]:
    target = _find_local_callable(call, ust.unit)
    if target is None or remaining_depth <= 0:
        return ((_DYN_ELT,),)
    fn_nodes = iter_python_scope_nodes(target.node)
    returns = [n.value for n in fn_nodes if isinstance(n, ast.Return) and n.value is not None]
    params = non_self_param_names(target.node, is_method=target.enclosing_class is not None)
    bound_res = bind_helper_call_params(target.node, params, call)
    if not returns or bound_res is None:
        return ((_DYN_ELT,),)
    callee_ctx = ust.fn_ctx_map.get(id(target.node), ust.top_ctx)
    arg_map = {p: _DYN_ELT for p in bound_res[1]} | {
        p: _freeze_arg_expr(
            ex, caller_ctx if in_c else callee_ctx, ust, remaining_depth=remaining_depth - 1
        )
        for p, (ex, in_c) in bound_res[0].items()
    }
    out: list[tuple[ast.expr, ...]] = []
    for ret in returns[:8]:
        cands = _resolve_py_seq_cands(
            _select_ret_elt(ret, tuple_idx),
            callee_ctx,
            ust,
            remaining_depth=remaining_depth - 1,
            param_subst=arg_map,
        )
        out.extend(_freeze_seq_in_ctx(seq, callee_ctx) for seq in cands)
    return tuple(out[:16]) if out else ((_DYN_ELT,),)


def _private_caller_cands(
    param_name: str,
    cctx: CallableContext,
    ust: _UnitSecState,
    *,
    remaining_depth: int,
) -> tuple[tuple[ast.expr, ...], ...]:
    fn_name = cctx.node.name
    is_m = cctx.enclosing_class is not None
    params = non_self_param_names(cctx.node, is_method=is_m)
    if (
        not fn_name.startswith("_")
        or fn_name.startswith("__")
        or remaining_depth <= 0
        or param_name not in params
    ):
        return ((_DYN_ELT,),)
    p_idx = params.index(param_name)
    sites: list[tuple[ast.expr, _Sec001Context]] = []
    for c in ust.unit.calls:
        if matches_private_py_call(c, fn_name, is_method=is_m):
            if p_idx >= len(c.args):
                return ((_DYN_ELT,),)
            sites.append((c.args[p_idx], ust.call_ctx_map.get(id(c), ust.top_ctx)))
    if not sites:
        return ((_DYN_ELT,),)
    out = [
        seq
        for arg_expr, site_ctx in sites[:16]
        for seq in _resolve_py_seq_cands(
            arg_expr, site_ctx, ust, remaining_depth=remaining_depth - 1
        )
    ]
    return tuple(out[:32]) if out else ((_DYN_ELT,),)


def _resolve_name_seq_cands(
    name_id: str,
    ctx: _Sec001Context,
    ust: _UnitSecState,
    param_subst: Mapping[str, ast.expr],
    *,
    remaining_depth: int,
) -> tuple[tuple[ast.expr, ...], ...]:
    if remaining_depth <= 0:
        return ((_DYN_ELT,),)
    if name_id in param_subst and param_subst[name_id] is not None:
        sub = param_subst[name_id]
        if not (isinstance(sub, ast.Name) and sub.id == name_id):
            return _resolve_py_seq_cands(sub, ctx, ust, remaining_depth=remaining_depth - 1)
    if name_id in ctx.seq_vars:
        return _expand_starred_seq(
            ctx.seq_vars[name_id], ctx, ust, remaining_depth=remaining_depth - 1
        )
    if name_id in ctx.ifexp_vars:
        return _resolve_py_seq_cands(
            ctx.ifexp_vars[name_id], ctx, ust, remaining_depth=remaining_depth - 1
        )
    if name_id in ctx.call_assigns:
        c_node, t_idx = ctx.call_assigns[name_id]
        return _resolve_helper_return_cands(
            c_node, t_idx, ctx, ust, remaining_depth=remaining_depth - 1
        )
    if ctx.enclosing_fn is not None:
        return _private_caller_cands(
            name_id, ctx.enclosing_fn, ust, remaining_depth=remaining_depth - 1
        )
    return ((_DYN_ELT,),)


def _resolve_py_seq_cands(
    expr: ast.expr | None,
    ctx: _Sec001Context,
    ust: _UnitSecState,
    *,
    remaining_depth: int = 12,
    param_subst: Mapping[str, ast.expr] = MappingProxyType({}),
) -> tuple[tuple[ast.expr, ...], ...]:
    if expr is None:
        return ((),)
    if remaining_depth <= 0:
        return ((_DYN_ELT,),)
    nxt_d = remaining_depth - 1
    if isinstance(expr, ast.IfExp):
        return (
            *_resolve_py_seq_cands(
                expr.body, ctx, ust, remaining_depth=nxt_d, param_subst=param_subst
            ),
            *_resolve_py_seq_cands(
                expr.orelse, ctx, ust, remaining_depth=nxt_d, param_subst=param_subst
            ),
        )[:16]
    if isinstance(expr, ast.List | ast.Tuple):
        return _expand_starred_seq(
            [subst_python_seq_elt(e, param_subst) for e in expr.elts],
            ctx,
            ust,
            remaining_depth=nxt_d,
            param_subst=param_subst,
        )
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        lc = _resolve_py_seq_cands(
            expr.left, ctx, ust, remaining_depth=nxt_d, param_subst=param_subst
        )
        rc = _resolve_py_seq_cands(
            expr.right, ctx, ust, remaining_depth=nxt_d, param_subst=param_subst
        )
        return tuple((*l_s, *r_s)[:64] for l_s in lc for r_s in rc)[:16]
    if isinstance(expr, ast.Call):
        return _resolve_helper_return_cands(expr, None, ctx, ust, remaining_depth=nxt_d)
    if isinstance(expr, ast.Name):
        return _resolve_name_seq_cands(expr.id, ctx, ust, param_subst, remaining_depth=nxt_d)
    return ((_DYN_ELT,),)


def _is_exec_path_argv_shell(
    path_expr: ast.expr, argv_elts: Sequence[ast.expr], ctx: _Sec001Context
) -> bool:
    exec_tok = _resolve_py_str_elt(path_expr, ctx)
    argv_toks = [_resolve_py_str_elt(e, ctx) for e in argv_elts]
    replaced_arg0 = [exec_tok, *argv_toks[1:]] if argv_toks else [exec_tok]
    arg0_flag = bool(argv_toks) and (argv_toks[0] or "").strip().startswith("-")
    return (
        has_shell_exec_vector(replaced_arg0)
        or (bool(argv_toks) and has_shell_exec_vector(argv_toks))
        or (arg0_flag and has_shell_exec_vector([exec_tok, *argv_toks]))
    )


def _is_falsy_shell_expr(expr: ast.expr, falsy_vars: frozenset[str]) -> bool:
    if isinstance(expr, ast.Constant):
        return expr.value in (False, 0, "", None) and expr.value is not True
    return isinstance(expr, ast.Name) and expr.id in falsy_vars


def _is_subprocess_shell_hazard(call: ast.Call, ctx: _Sec001Context, ust: _UnitSecState) -> bool:
    is_test = ust.unit.is_test_file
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
    cands = _resolve_py_seq_cands(args_expr, ctx, ust)
    if exec_expr is not None:
        return any(_is_exec_path_argv_shell(exec_expr, seq, ctx) for seq in cands)
    return any(has_shell_exec_vector([_resolve_py_str_elt(e, ctx) for e in seq]) for seq in cands)


def _check_os_proc_args(
    pos_args: Sequence[ast.expr], callee: str, ctx: _Sec001Context, ust: _UnitSecState
) -> bool:
    if callee in _OS_EXECV_CALLS:
        return len(pos_args) < 2 or any(
            _is_exec_path_argv_shell(pos_args[0], s, ctx)
            for s in _resolve_py_seq_cands(pos_args[1], ctx, ust)
        )
    if callee in _OS_EXECL_CALLS:
        return len(pos_args) < 2 or _is_exec_path_argv_shell(pos_args[0], pos_args[1:], ctx)
    if callee in _OS_SPAWNV_CALLS:
        return len(pos_args) < 3 or any(
            _is_exec_path_argv_shell(pos_args[1], s, ctx)
            for s in _resolve_py_seq_cands(pos_args[2], ctx, ust)
        )
    return len(pos_args) < 3 or _is_exec_path_argv_shell(pos_args[1], pos_args[2:], ctx)


def _check_single_os_or_async_args(
    pos_args: Sequence[ast.expr], callee: str, ctx: _Sec001Context, ust: _UnitSecState
) -> bool:
    if callee in _ALL_OS_PROC_CALLS:
        return _check_os_proc_args(pos_args, callee, ctx, ust)
    if callee == "asyncio.create_subprocess_exec":
        return not pos_args or has_shell_exec_vector(
            [_resolve_py_str_elt(a, ctx) for a in pos_args]
        )
    return len(pos_args) < 2 or has_shell_exec_vector(
        [_resolve_py_str_elt(a, ctx) for a in pos_args[1:]]
    )


def _is_os_or_async_shell_hazard(
    call: ast.Call, callee: str, ctx: _Sec001Context, ust: _UnitSecState
) -> bool:
    is_sub_exec = isinstance(call.func, ast.Attribute) and call.func.attr == "subprocess_exec"
    if (
        callee not in _ALL_OS_PROC_CALLS
        and callee != "asyncio.create_subprocess_exec"
        and not is_sub_exec
    ):
        return False
    return any(
        _check_single_os_or_async_args(pos_args, callee, ctx, ust)
        for pos_args in _expand_starred_seq(call.args, ctx, ust)
    )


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
    if not callee.startswith(_DYN_MOD_PREFIXES) or callee.endswith(_SAFE_DUNDER_DICT_READS):
        return callee
    return f"__banned_dyn_mod__.{callee.rsplit('.', maxsplit=1)[-1]}"


def _is_banned_exec_callee(
    callee: str, eff_call: ast.Call, cite_node: ast.Call, ctx: _Sec001Context, *, is_test: bool
) -> bool:
    if callee in _BANNED_EXEC_CALLS:
        return True
    if not is_test and callee.startswith(("ctypes.", "_ctypes.", "cffi.")):
        return True
    if callee == "runpy.run_module":
        return (
            not is_test
            or not eff_call.args
            or (eval_python_const_str(eff_call.args[0], ctx.str_vars) is None)
        )
    if callee.startswith(("__dynamic_getattr__.", "__banned_dyn_mod__.")):
        return True
    if not isinstance(cite_node.func, ast.Attribute):
        return False
    return cite_node.func.attr == "subprocess_shell" or (
        cite_node.func.attr == "load_module" and not isinstance(cite_node.func.value, ast.Call)
    )


def _inspect_sql_sink_call(
    unit: SourceUnit, cite_node: ast.Call, eff_call: ast.Call, ctx: _Sec001Context
) -> RawDiscrepancy | None:
    if not (isinstance(cite_node.func, ast.Attribute) and cite_node.func.attr in _SQL_SINK_METHODS):
        return None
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
    if sql_arg is None:
        return None
    if is_dynamic_sql_query(sql_arg) or (
        isinstance(sql_arg, ast.Name) and sql_arg.id in ctx.sql_vars
    ):
        msg = f"SQL sink '.{cite_node.func.attr}()' receives a dynamically interpolated query."
        rem = "Use parameterized query placeholders and bound parameter tuples/dicts."
        return _node_hit("JBC-SEC-001", unit, cite_node, msg, rem)
    return None


def _inspect_sec_001_call(
    ust: _UnitSecState,
    cite_node: ast.Call,
    eff_call: ast.Call,
    raw_callee: str,
    ctx: _Sec001Context,
) -> RawDiscrepancy | None:
    unit = ust.unit
    callee = _normalize_sec_001_callee(raw_callee)
    if _is_banned_exec_callee(callee, eff_call, cite_node, ctx, is_test=unit.is_test_file):
        lbl = raw_callee or ".subprocess_shell"
        msg = f"Prohibited dynamic execution or deserialization sink '{lbl}()'."
        rem = "Use safe typed parsers (tomllib/Pydantic) or arg-list subprocesses."
        return _node_hit("JBC-SEC-001", unit, cite_node, msg, rem)
    if callee in {"yaml.load", "yaml.load_all"} and not _has_safe_yaml_loader(eff_call, ctx):
        msg = f"{callee}() invoked without SafeLoader/CSafeLoader."
        rem = "Use yaml.safe_load() / yaml.safe_load_all() or pass Loader=yaml.SafeLoader."
        return _node_hit("JBC-SEC-001", unit, cite_node, msg, rem)
    if (callee in _SUBPROCESS_CALLS and _is_subprocess_shell_hazard(eff_call, ctx, ust)) or (
        not unit.is_test_file and _is_os_or_async_shell_hazard(eff_call, callee, ctx, ust)
    ):
        lbl = raw_callee or _dotted_expr(cite_node.func)
        msg = f"'{lbl}()' invoked with shell=True or unresolved/unsafe executable argv."
        rem = "Pass a statically resolved non-shell executable and safe argument vector."
        return _node_hit("JBC-SEC-001", unit, cite_node, msg, rem)
    return _inspect_sql_sink_call(unit, cite_node, eff_call, ctx)


def _uninvoked_partial_ids(unit: SourceUnit) -> set[int]:
    b = unit.bindings
    if not b.partial_calls:
        return set()
    invoked_ids = {id(c.func) for c in unit.calls if isinstance(c.func, ast.Call)}
    bound_specs = {
        id(b.partial_vars[c.func.id])
        for c in unit.calls
        if isinstance(c.func, ast.Name) and c.func.id in b.partial_vars
    }
    return {
        cid
        for cid, spec in b.partial_calls.items()
        if cid not in invoked_ids and id(spec) not in bound_specs
    }


def _synth_partial_call(node: ast.Call, spec: PartialSpec) -> ast.Call:
    fn = node.args[0] if node.args else node.func
    return ast.copy_location(
        ast.Call(func=fn, args=list(spec.args), keywords=list(spec.keywords)), node
    )


_SEC_001_CAND_ATTRS: Final[frozenset[str]] = _SQL_SINK_METHODS | _words(
    "subprocess_shell load_module subprocess_exec"
)
_SEC_001_CAND_CALLEES: Final[frozenset[str]] = (
    _BANNED_EXEC_CALLS
    | _SUBPROCESS_CALLS
    | _ALL_OS_PROC_CALLS
    | _words("yaml.load yaml.load_all runpy.run_module asyncio.create_subprocess_exec")
)


def _is_sec_001_fast_safe(node: ast.Call, raw_callee: str) -> bool:
    if not raw_callee:
        return False
    c = _normalize_sec_001_callee(raw_callee)
    dyn_pfx = ("ctypes.", "_ctypes.", "cffi.", "__dynamic_getattr__.", "__banned_dyn_mod__.")
    if c in _SEC_001_CAND_CALLEES or c.startswith(dyn_pfx):
        return False
    return not (isinstance(node.func, ast.Attribute) and node.func.attr in _SEC_001_CAND_ATTRS)


def _eval_sec_001_node(
    ust: _UnitSecState, node: ast.Call, cached: str, uninvoked: set[int], *, has_p: bool
) -> RawDiscrepancy | None:
    b = ust.unit.bindings
    ctx = ust.call_ctx_map.get(id(node), ust.top_ctx)
    if id(node) in uninvoked:
        ps = b.partial_calls[id(node)]
        p_hit = _inspect_sec_001_call(
            ust, node, _synth_partial_call(node, ps), ps.target_callee, ctx
        )
        if p_hit is not None:
            return p_hit
    callee = cached or resolve_call_callee(node, ctx.sym_aliases, ctx.str_vars, ctx.dict_vars)
    return _inspect_sec_001_call(
        ust, node, effective_call_view(node, b) if has_p else node, callee, ctx
    )


@jezz_callable
def check_sec_001(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-SEC-001 (injection immunity & eval/deserialization ban)."""
    b = unit.bindings
    has_p = bool(b.partial_calls or b.partial_vars)
    uninvoked = _uninvoked_partial_ids(unit) if b.partial_calls else set()
    ust: _UnitSecState | None = _build_unit_sec_state(unit) if has_p else None
    out: list[RawDiscrepancy] = []
    for node in unit.calls:
        cached = b.call_callees.get(id(node), "")
        if ust is None and _is_sec_001_fast_safe(node, cached):
            continue
        ust = ust or _build_unit_sec_state(unit)
        if (hit := _eval_sec_001_node(ust, node, cached, uninvoked, has_p=has_p)) is not None:
            out.append(hit)
    return out


def _expr_references_sensitive_var(expr: ast.expr) -> str | None:
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Name) and is_sensitive_identifier(sub.id):
            return sub.id
        if isinstance(sub, ast.Attribute) and is_sensitive_identifier(sub.attr):
            return sub.attr
    return None


def _extract_assigned_str(node: ast.AST) -> tuple[str, str]:
    lhs, rhs = _assign_pair(node)
    return (
        (lhs, rhs.value)
        if (lhs and isinstance(rhs, ast.Constant) and isinstance(rhs.value, str))
        else ("", "")
    )


def _check_hardcoded_credentials(unit: SourceUnit) -> list[RawDiscrepancy]:
    enum_ids = {id(s) for c in unit.classes if is_enum_class(c) for s in ast.walk(c)}
    assign_t = (ast.Assign, ast.AnnAssign)
    out: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        if id(node) in enum_ids:
            continue
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and CREDENTIAL_LITERAL_RE.search(node.value)
        ):
            msg = "Source contains a hardcoded credential or private-key literal."
            rem = "Load secrets from a vault or injected SecretStr configuration."
            out.append(_node_hit("JBC-SEC-002", unit, node, msg, rem))
            continue
        if not isinstance(node, assign_t):
            continue
        t_name, a_val = _extract_assigned_str(node)
        if t_name and a_val and is_sensitive_identifier(t_name) and a_val.lower() != t_name.lower():
            msg = f"Sensitive identifier '{t_name}' assigned a hardcoded literal."
            rem = "Inject credentials at runtime rather than embedding literals."
            out.append(_node_hit("JBC-SEC-002", unit, node, msg, rem))
    return out


def _sink_args_for_node(node: ast.AST) -> list[ast.expr]:
    if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
        return list(node.exc.args)
    if not isinstance(node, ast.Call):
        return []
    fn = node.func
    if isinstance(fn, ast.Name):
        return list(node.args) if fn.id == "print" or fn.id in _LOG_METHODS else []
    if isinstance(fn, ast.Attribute):
        return list(node.args) if fn.attr in _LOG_METHODS else []
    callee = _dotted_expr(fn)
    return (
        list(node.args)
        if callee == "print" or callee.rsplit(".", maxsplit=1)[-1] in _LOG_METHODS
        else []
    )


def _check_sensitive_sink_interpolation(unit: SourceUnit) -> list[RawDiscrepancy]:
    rem = "Redact sensitive values before logging or raising errors."
    sink_t = (ast.Call, ast.Raise)
    return [
        _node_hit(
            "JBC-SEC-002", unit, n, f"Sensitive variable '{v}' leaked into log/error output.", rem
        )
        for n in unit.all_nodes
        if isinstance(n, sink_t)
        for a in _sink_args_for_node(n)
        if (v := _expr_references_sensitive_var(a)) is not None
    ]


def _field_is_redacted(stmt: ast.AnnAssign) -> bool:
    if any(
        isinstance(s, ast.Name) and s.id in {"SecretStr", "SecretBytes"}
        for s in ast.walk(stmt.annotation)
    ):
        return True
    if isinstance(stmt.value, ast.Call) and _dotted_expr(stmt.value.func).endswith("Field"):
        return any(
            kw.arg == "repr" and isinstance(kw.value, ast.Constant) and kw.value.value is False
            for kw in stmt.value.keywords
        )
    return False


def _check_pydantic_sensitive_fields(unit: SourceUnit) -> list[RawDiscrepancy]:
    rem = "Type field as SecretStr or pass repr=False to Field()."
    out: list[RawDiscrepancy] = []
    for c in unit.classes:
        if not is_pydantic_model_class(c):
            continue
        for s in c.body:
            if (
                isinstance(s, ast.AnnAssign)
                and isinstance(s.target, ast.Name)
                and is_sensitive_identifier(s.target.id)
                and not _field_is_redacted(s)
            ):
                sym = f"{c.name}.{s.target.id}"
                m = f"Sensitive field '{sym}' lacks SecretStr or Field(repr=False)."
                out.append(_node_hit("JBC-SEC-002", unit, s, m, rem, symbol=sym))
    return out


@jezz_callable
def check_sec_002(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-SEC-002 (secret containment & redaction)."""
    return [
        *_check_hardcoded_credentials(unit),
        *_check_sensitive_sink_interpolation(unit),
        *_check_pydantic_sensitive_fields(unit),
    ]


@jezz_callable
def check_sec_003(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-SEC-003 (extra='forbid', strict=True, allow_inf_nan=False)."""
    rem = "Set model_config = STRICT_FROZEN_CONFIG or STRICT_MUTABLE_CONFIG."
    out: list[RawDiscrepancy] = []
    for c in unit.classes:
        if is_pydantic_model_class(c) and not model_is_strictly_closed(c):
            m = f"BaseModel '{c.name}' omits extra='forbid', strict=True, or allow_inf_nan=False."
            out.append(_node_hit("JBC-SEC-003", unit, c, m, rem, symbol=c.name))
    return out


def _check_public_bag_signatures(unit: SourceUnit, ctx: CallableContext) -> list[RawDiscrepancy]:
    args = [*ctx.node.args.posonlyargs, *ctx.node.args.args, *ctx.node.args.kwonlyargs]
    qn, in_r = ctx.qualname, "Accept a closed Pydantic BaseModel ingress schema."
    out: list[RawDiscrepancy] = []
    for a in args:
        if a.annotation is not None and is_untyped_object_bag(a.annotation):
            m = f"Public parameter '{a.arg}' in '{qn}' accepts an untyped dict/Mapping."
            out.append(_node_hit("JBC-SEC-004", unit, a, m, in_r, symbol=qn))
    if ctx.node.returns is not None and is_untyped_object_bag(ctx.node.returns):
        eg_m = f"Public callable '{qn}' returns an untyped dict/Mapping egress bag."
        eg_r = "Project egress data through a dedicated frozen BaseModel."
        out.append(_node_hit("JBC-SEC-004", unit, ctx.node.returns, eg_m, eg_r, symbol=qn))
    return out


@jezz_callable
def check_sec_004(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-SEC-004 (typed wire ingress & explicit egress projection)."""
    if unit.is_test_file:
        return []
    j_r = "Use Model.model_validate_json() or TypeAdapter(T).validate_json()."
    out: list[RawDiscrepancy] = []
    for n in unit.calls:
        if (
            isinstance(n.func, ast.Attribute)
            and n.func.attr in {"loads", "load"}
            and (c := _dotted_expr(n.func)) in _UNTYPED_JSON_CALLS
        ):
            m = f"Untyped '{c}()' produces unvalidated dict/list trees."
            out.append(_node_hit("JBC-SEC-004", unit, n, m, j_r))
    for ctx in unit.callables:
        if not ctx.node.name.startswith("_"):
            out.extend(_check_public_bag_signatures(unit, ctx))
    return out
