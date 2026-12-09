"""Static AST inspectors for Article III (SEC) and Article V (OBS) Building Codes."""

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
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
from jezz.codes.permits import Sec001AllowlistPolicy
from jezz.codes.polyglot.cst import extract_env_kv_prefix, has_shell_exec_vector
from jezz.codes.rules.dbc import (
    bind_helper_call_params,
    check_banned_exec_subclasses,
    check_sec_003,
    check_sec_004,
    collect_falsy_vars,
    collect_non_value_ast_ids,
    collect_sql_vars,
    extract_assign_pair,
    find_local_callable,
    is_dynamic_sql_query,
)
from jezz.codes.rules.vrf import (
    check_obs_001,
    check_obs_002,
    check_obs_003,
    check_sec_002,
    check_sec_005,
    check_sec_006,
    uninvoked_partial_ids,
    unit_has_non_call_sink_candidate,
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
    "eval exec compile builtins.eval builtins.exec builtins.compile "
    "code.InteractiveInterpreter code.InteractiveConsole code.interact "
    "code.compile_command codeop.compile_command codeop.Compile codeop.CommandCompiler "
    "timeit.timeit timeit.repeat timeit.Timer pdb.run pdb.runeval pdb.runcall pdb.Pdb "
    "bdb.run bdb.runeval bdb.runcall bdb.Bdb bdb.Bdb.run bdb.Bdb.runeval bdb.Bdb.runcall "
    "cProfile.run cProfile.runctx cProfile.Profile profile.run profile.runctx profile.Profile "
    "trace.Trace tkinter.Tcl _tkinter.create doctest.script_from_examples "
    "doctest.testsource doctest.run_docstring_examples doctest.testmod doctest.testfile "
    "importlib.machinery.SourceFileLoader importlib.machinery.ExtensionFileLoader "
    "importlib.machinery.SourcelessFileLoader SourceFileLoader ExtensionFileLoader "
    "SourcelessFileLoader imp.load_source imp.load_compiled imp.load_dynamic "
    "pickle.load pickle.loads pickle.Unpickler _pickle.load _pickle.loads _pickle.Unpickler "
    "dill.load dill.loads dill.Unpickler dill.load_session dill.load_module "
    "cloudpickle.load cloudpickle.loads jsonpickle.decode jsonpickle.loads jsonpickle.load "
    "joblib.load pandas.read_pickle mako.template.Template mako.lookup.TemplateLookup "
    "marshal.load marshal.loads shelve.open yaml.unsafe_load yaml.unsafe_load_all "
    "yaml.full_load yaml.full_load_all os.system os.popen pty.spawn runpy.run_path "
    "subprocess.getoutput subprocess.getstatusoutput asyncio.create_subprocess_shell"
)
_PEP451_LOADER_CALLS: Final[frozenset[str]] = _words(
    "importlib.util.spec_from_file_location importlib.util.spec_from_loader "
    "importlib.util.module_from_spec importlib.machinery.FileFinder "
    "importlib.machinery.PathFinder importlib.machinery.PathFinder.find_spec "
    "pkgutil.ImpImporter pkgutil.get_importer pkgutil.iter_importers zipimport.zipimporter"
)
_CONDITIONAL_LOADER_CALLS: Final[frozenset[str]] = _words(
    "torch.load torch.serialization.load numpy.load ruamel.yaml.YAML "
    "keras.models.load_model keras.saving.load_model tensorflow.keras.models.load_model"
)
_INTERNAL_LOADER_KERNELS: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("jezz/codes/taxonomy.py", "_load_cached_plugin_module"),
        ("jezz/agents/workspace.py", "_OverlayPatchFinder.find_spec"),
        ("jezz/evals/verifier.py", "_load_module_from_contained"),
    }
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
_SQL_SINK_METHODS: Final[frozenset[str]] = _words("execute executemany executescript raw")
_LOADER_EXEC_METHODS: Final[frozenset[str]] = _words("load_module exec_module create_module")
_SAFE_YAML_LOADERS: Final[frozenset[str]] = frozenset({"SafeLoader", "CSafeLoader"})
_SEQ_CAST_BUILTINS: Final[frozenset[str]] = _words("tuple list builtins.tuple builtins.list")
_DYN_IMPORT_FNS: Final[frozenset[str]] = _words(
    "importlib.import_module import_module __import__ builtins.__import__"
)
_DYN_ELT: Final[ast.Name] = ast.Name(id="__dyn__", ctx=ast.Load())


def _sec_hit(unit: SourceUnit, node: ast.AST, msg: str, rem: str) -> RawDiscrepancy:
    ln, col = getattr(node, "lineno", 1), getattr(node, "col_offset", 0)
    span = SourceSpan(file_path=unit.file_path, line=ln, column=col)
    return RawDiscrepancy(code_id="JBC-SEC-001", location=span, message=msg, remediation=rem)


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
    sec001_policy: Sec001AllowlistPolicy | None = None
    uninvoked: frozenset[int] = frozenset()
    arg_expr_ids: frozenset[int] = frozenset()
    flagged_ids: set[int] = field(default_factory=set)


def _is_internal_loader_ctx(unit_path: str, ctx: _Sec001Context) -> bool:
    if ctx.enclosing_fn is None:
        return False
    qn = ctx.enclosing_fn.qualname
    return any(unit_path.endswith(sfx) and qn == fn_q for sfx, fn_q in _INTERNAL_LOADER_KERNELS)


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
        return key in {"SHELL", "COMSPEC"} and callee in _words(
            "os.getenv getenv os.environ.get environ.get"
        )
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
        and (rhs := (p := extract_assign_pair(n))[1]) is not None
        and (lhs := p[0])
    ]
    mutated = collect_python_mutated_names(scope_nodes)
    return _Sec001Context(
        sql_vars=collect_sql_vars(pairs),
        falsy_vars=collect_falsy_vars(pairs, mutated),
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


def _build_unit_sec_state(
    unit: SourceUnit,
    sec001_policy: Sec001AllowlistPolicy | None,
    uninvoked: frozenset[int],
    arg_expr_ids: frozenset[int],
) -> _UnitSecState:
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
    return _UnitSecState(
        unit,
        top_ctx,
        MappingProxyType(call_map),
        MappingProxyType(fn_map),
        sec001_policy,
        uninvoked,
        arg_expr_ids,
    )


def _resolve_joined_str_prefix(node: ast.JoinedStr) -> str | None:
    if not node.values or not isinstance(node.values[0], ast.Constant):
        return None
    head = node.values[0].value
    if not isinstance(head, str):
        return None
    if head.startswith("./"):
        return "./__dyn__"
    return extract_env_kv_prefix(head)


def _resolve_py_str_elt(node: ast.expr, ctx: _Sec001Context) -> str | None:
    folded = eval_python_const_str(node, ctx.str_vars)
    if folded is not None:
        return folded
    if resolve_aliased_dotted_name(node, ctx.sym_aliases) == "sys.executable":
        return "python3"
    if isinstance(node, ast.JoinedStr) and (jp := _resolve_joined_str_prefix(node)) is not None:
        return jp
    if isinstance(node, ast.Name) and node.id in ctx.env_shell_vars:
        return "$shell"
    return "$shell" if _is_py_env_shell_expr(node, ctx.sym_aliases, ctx.str_vars) else None


def _expand_starred_seq(
    elts: Sequence[ast.expr],
    ctx: _Sec001Context,
    ust: _UnitSecState,
    *,
    remaining_depth: int = 16,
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


def _freeze_seq_in_ctx(seq: Sequence[ast.expr], ctx: _Sec001Context) -> tuple[ast.expr, ...]:
    return tuple(
        ast.Constant(value=s) if (s := _resolve_py_str_elt(e, ctx)) is not None else _DYN_ELT
        for e in seq
    )


def _freeze_arg_cands(
    expr: ast.expr, ctx: _Sec001Context, ust: _UnitSecState, *, remaining_depth: int
) -> tuple[ast.expr, ...]:
    if remaining_depth <= 0:
        return (_DYN_ELT,)
    if (s := _resolve_py_str_elt(expr, ctx)) is not None:
        return (ast.Constant(value=s),)
    if isinstance(expr, ast.List | ast.Tuple | ast.Name | ast.IfExp):
        cands = _resolve_py_seq_cands(expr, ctx, ust, remaining_depth=remaining_depth - 1)
        if cands != ((_DYN_ELT,),):
            return tuple(
                ast.Tuple(elts=list(_freeze_seq_in_ctx(seq, ctx)), ctx=ast.Load())
                for seq in cands[:8]
            )
    return (_DYN_ELT,)


def _build_arg_maps(
    bound_res: tuple[dict[str, tuple[ast.expr, bool]], set[str]],
    caller_ctx: _Sec001Context,
    callee_ctx: _Sec001Context,
    ust: _UnitSecState,
    *,
    remaining_depth: int,
) -> list[dict[str, ast.expr]]:
    maps: list[dict[str, ast.expr]] = [{p: _DYN_ELT for p in bound_res[1]}]
    for p, (ex, in_c) in bound_res[0].items():
        opts = _freeze_arg_cands(
            ex, caller_ctx if in_c else callee_ctx, ust, remaining_depth=remaining_depth
        )
        maps = [{**m, p: o} for m in maps for o in opts][:8]
    return maps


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
    target = find_local_callable(call, ust.unit)
    if target is None or remaining_depth <= 0:
        return ((_DYN_ELT,),)
    fn_nodes = iter_python_scope_nodes(target.node)
    returns = [n.value for n in fn_nodes if isinstance(n, ast.Return) and n.value is not None]
    params = non_self_param_names(target.node, is_method=target.enclosing_class is not None)
    bound_res = bind_helper_call_params(target.node, params, call)
    if not returns or bound_res is None:
        return ((_DYN_ELT,),)
    callee_ctx = ust.fn_ctx_map.get(id(target.node), ust.top_ctx)
    nxt = remaining_depth - 1
    arg_maps = _build_arg_maps(bound_res, caller_ctx, callee_ctx, ust, remaining_depth=nxt)
    out = [
        _freeze_seq_in_ctx(seq, callee_ctx)
        for ret in returns[:8]
        for am in arg_maps
        for seq in _resolve_py_seq_cands(
            _select_ret_elt(ret, tuple_idx), callee_ctx, ust, remaining_depth=nxt, param_subst=am
        )
    ]
    return tuple(out[:32]) if out else ((_DYN_ELT,),)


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
        sub_elts = [subst_python_seq_elt(e, param_subst) for e in ctx.seq_vars[name_id]]
        return _expand_starred_seq(
            sub_elts, ctx, ust, remaining_depth=remaining_depth - 1, param_subst=param_subst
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


def _resolve_call_seq_cands(
    call: ast.Call,
    ctx: _Sec001Context,
    ust: _UnitSecState,
    param_subst: Mapping[str, ast.expr],
    *,
    remaining_depth: int,
) -> tuple[tuple[ast.expr, ...], ...]:
    if (
        len(call.args) == 1
        and not call.keywords
        and resolve_aliased_dotted_name(call.func, ctx.sym_aliases) in _SEQ_CAST_BUILTINS
    ):
        return _resolve_py_seq_cands(
            call.args[0], ctx, ust, remaining_depth=remaining_depth, param_subst=param_subst
        )
    return _resolve_helper_return_cands(call, None, ctx, ust, remaining_depth=remaining_depth)


def _resolve_py_seq_cands(
    expr: ast.expr | None,
    ctx: _Sec001Context,
    ust: _UnitSecState,
    *,
    remaining_depth: int = 16,
    param_subst: Mapping[str, ast.expr] = MappingProxyType({}),
) -> tuple[tuple[ast.expr, ...], ...]:
    if expr is None:
        return ((),)
    if remaining_depth <= 0:
        return ((_DYN_ELT,),)
    nxt = remaining_depth - 1
    if isinstance(expr, ast.IfExp):
        b_c = _resolve_py_seq_cands(
            expr.body, ctx, ust, remaining_depth=nxt, param_subst=param_subst
        )
        o_c = _resolve_py_seq_cands(
            expr.orelse, ctx, ust, remaining_depth=nxt, param_subst=param_subst
        )
        return (*b_c, *o_c)[:16]
    if isinstance(expr, ast.List | ast.Tuple):
        sub_elts = [subst_python_seq_elt(e, param_subst) for e in expr.elts]
        return _expand_starred_seq(sub_elts, ctx, ust, remaining_depth=nxt, param_subst=param_subst)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        lc = _resolve_py_seq_cands(
            expr.left, ctx, ust, remaining_depth=nxt, param_subst=param_subst
        )
        rc = _resolve_py_seq_cands(
            expr.right, ctx, ust, remaining_depth=nxt, param_subst=param_subst
        )
        return tuple((*l_s, *r_s)[:64] for l_s in lc for r_s in rc)[:16]
    if isinstance(expr, ast.Call):
        return _resolve_call_seq_cands(expr, ctx, ust, param_subst, remaining_depth=nxt)
    if isinstance(expr, ast.Name):
        return _resolve_name_seq_cands(expr.id, ctx, ust, param_subst, remaining_depth=nxt)
    return ((_DYN_ELT,),)


def _is_exec_path_argv_shell(
    path_expr: ast.expr,
    argv_elts: Sequence[ast.expr],
    ctx: _Sec001Context,
    policy: Sec001AllowlistPolicy | None,
) -> bool:
    exec_tok = _resolve_py_str_elt(path_expr, ctx)
    argv_toks = [_resolve_py_str_elt(e, ctx) for e in argv_elts]
    replaced_arg0 = [exec_tok, *argv_toks[1:]] if argv_toks else [exec_tok]
    arg0_flag = bool(argv_toks) and (argv_toks[0] or "").strip().startswith("-")
    return (
        has_shell_exec_vector(replaced_arg0, policy=policy)
        or (bool(argv_toks) and has_shell_exec_vector(argv_toks, policy=policy))
        or (arg0_flag and has_shell_exec_vector([exec_tok, *argv_toks], policy=policy))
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
    pol = ust.sec001_policy
    cands = _resolve_py_seq_cands(args_expr, ctx, ust)
    if exec_expr is not None:
        return any(_is_exec_path_argv_shell(exec_expr, seq, ctx, pol) for seq in cands)
    return any(
        has_shell_exec_vector([_resolve_py_str_elt(e, ctx) for e in seq], policy=pol)
        for seq in cands
    )


def _check_os_proc_args(
    pos_args: Sequence[ast.expr], callee: str, ctx: _Sec001Context, ust: _UnitSecState
) -> bool:
    pol = ust.sec001_policy
    if callee in _OS_EXECV_CALLS:
        return len(pos_args) < 2 or any(
            _is_exec_path_argv_shell(pos_args[0], s, ctx, pol)
            for s in _resolve_py_seq_cands(pos_args[1], ctx, ust)
        )
    if callee in _OS_EXECL_CALLS:
        return len(pos_args) < 2 or _is_exec_path_argv_shell(pos_args[0], pos_args[1:], ctx, pol)
    if callee in _OS_SPAWNV_CALLS:
        return len(pos_args) < 3 or any(
            _is_exec_path_argv_shell(pos_args[1], s, ctx, pol)
            for s in _resolve_py_seq_cands(pos_args[2], ctx, ust)
        )
    return len(pos_args) < 3 or _is_exec_path_argv_shell(pos_args[1], pos_args[2:], ctx, pol)


def _check_single_os_or_async_args(
    pos_args: Sequence[ast.expr], callee: str, ctx: _Sec001Context, ust: _UnitSecState
) -> bool:
    if callee in _ALL_OS_PROC_CALLS:
        return _check_os_proc_args(pos_args, callee, ctx, ust)
    pol = ust.sec001_policy
    if callee == "asyncio.create_subprocess_exec":
        return not pos_args or has_shell_exec_vector(
            [_resolve_py_str_elt(a, ctx) for a in pos_args], policy=pol
        )
    return len(pos_args) < 2 or has_shell_exec_vector(
        [_resolve_py_str_elt(a, ctx) for a in pos_args[1:]], policy=pol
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


def _kw_bool_const(eff_kws: Sequence[tuple[str, ast.expr | None]], key: str) -> bool | str:
    for k, v in eff_kws:
        if k == key and v is not None:
            return v.value if isinstance(v, ast.Constant) and isinstance(v.value, bool) else "dyn"
    return "absent"


def _is_unsafe_ruamel_yaml(
    call: ast.Call, eff_kws: Sequence[tuple[str, ast.expr | None]], ctx: _Sec001Context
) -> bool:
    typ_expr = (
        call.args[0]
        if call.args
        else next((v for k, v in eff_kws if k == "typ" and v is not None), None)
    )
    if typ_expr is None:
        return True
    return (eval_python_const_str(typ_expr, ctx.str_vars) or "") not in {"safe", "csafe"}


def _is_unsafe_conditional_loader(callee: str, call: ast.Call, ctx: _Sec001Context) -> bool:
    if callee not in _CONDITIONAL_LOADER_CALLS:
        return False
    eff_kws = iter_effective_call_keywords(call, ctx.dict_vars)
    if any(k == "**" for k, _ in eff_kws):
        return True
    if callee in {"torch.load", "torch.serialization.load"}:
        return _kw_bool_const(eff_kws, "weights_only") is not True
    if callee == "ruamel.yaml.YAML":
        return _is_unsafe_ruamel_yaml(call, eff_kws, ctx)
    want_bool = callee != "numpy.load"
    kw_name = "allow_pickle" if callee == "numpy.load" else "safe_mode"
    pos_bad = len(call.args) >= 4 and not (
        isinstance(call.args[3], ast.Constant) and call.args[3].value is want_bool
    )
    return pos_bad or _kw_bool_const(eff_kws, kw_name) not in ("absent", want_bool)


def _normalize_sec_001_callee(callee: str) -> str:
    if not callee.startswith(_DYN_MOD_PREFIXES) or callee.endswith(_SAFE_DUNDER_DICT_READS):
        return callee
    return f"__banned_dyn_mod__.{callee.rsplit('.', maxsplit=1)[-1]}"


def _is_already_banned_loader_ctor(recv: ast.expr, ctx: _Sec001Context, ust: _UnitSecState) -> bool:
    if id(recv) in ust.flagged_ids or not isinstance(recv, ast.Call):
        return id(recv) in ust.flagged_ids
    rc = ust.unit.bindings.call_callees.get(id(recv), "") or resolve_call_callee(
        recv, ctx.sym_aliases, ctx.str_vars, ctx.dict_vars
    )
    return _normalize_sec_001_callee(rc) in (_BANNED_EXEC_CALLS | _PEP451_LOADER_CALLS)


def _is_banned_loader_call(
    callee: str, cite_node: ast.Call, ctx: _Sec001Context, ust: _UnitSecState
) -> bool:
    if ust.unit.is_test_file or _is_internal_loader_ctx(ust.unit.file_path, ctx):
        return False
    if callee in _PEP451_LOADER_CALLS:
        return True
    return (
        isinstance(cite_node.func, ast.Attribute)
        and cite_node.func.attr in _LOADER_EXEC_METHODS
        and not _is_already_banned_loader_ctor(cite_node.func.value, ctx, ust)
    )


def _is_banned_exec_callee(
    callee: str, eff_call: ast.Call, cite_node: ast.Call, ctx: _Sec001Context, ust: _UnitSecState
) -> bool:
    is_test = ust.unit.is_test_file
    if callee in _BANNED_EXEC_CALLS or _is_unsafe_conditional_loader(callee, eff_call, ctx):
        return True
    if _is_banned_loader_call(callee, cite_node, ctx, ust):
        return True
    if not is_test and callee.startswith(("ctypes.", "_ctypes.", "cffi.")):
        return True
    if callee == "runpy.run_module":
        return (
            not is_test
            or not eff_call.args
            or eval_python_const_str(eff_call.args[0], ctx.str_vars) is None
        )
    if callee.startswith(("__dynamic_getattr__.", "__banned_dyn_mod__.")):
        return True
    return isinstance(cite_node.func, ast.Attribute) and cite_node.func.attr == "subprocess_shell"


def _inspect_sql_sink_call(
    unit: SourceUnit, cite_node: ast.Call, eff_call: ast.Call, ctx: _Sec001Context
) -> RawDiscrepancy | None:
    if not (isinstance(cite_node.func, ast.Attribute) and cite_node.func.attr in _SQL_SINK_METHODS):
        return None
    kws = iter_effective_call_keywords(eff_call, ctx.dict_vars)
    sql_arg = (
        eff_call.args[0]
        if eff_call.args
        else next(
            (v for k, v in kws if k in {"sql", "query", "statement", "stmt"} and v is not None),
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
        return _sec_hit(unit, cite_node, msg, rem)
    return None


def _inspect_sec_001_call(
    ust: _UnitSecState,
    cite_node: ast.Call,
    eff_call: ast.Call,
    raw_callee: str,
    ctx: _Sec001Context,
) -> RawDiscrepancy | None:
    unit, callee = ust.unit, _normalize_sec_001_callee(raw_callee)
    if _is_banned_exec_callee(callee, eff_call, cite_node, ctx, ust):
        lbl = raw_callee or f".{getattr(cite_node.func, 'attr', 'exec')}"
        m = f"Prohibited dynamic execution or deserialization sink '{lbl}()'."
        return _sec_hit(unit, cite_node, m, "Use safe typed parsers or arg-list subprocesses.")
    if callee in {"yaml.load", "yaml.load_all"} and not _has_safe_yaml_loader(eff_call, ctx):
        m = f"{callee}() invoked without SafeLoader/CSafeLoader."
        return _sec_hit(unit, cite_node, m, "Use yaml.safe_load() or pass Loader=yaml.SafeLoader.")
    if (callee in _SUBPROCESS_CALLS and _is_subprocess_shell_hazard(eff_call, ctx, ust)) or (
        not unit.is_test_file and _is_os_or_async_shell_hazard(eff_call, callee, ctx, ust)
    ):
        lbl = raw_callee or dotted_expr_name(cite_node.func)
        m = f"'{lbl}()' invoked with shell=True or unresolved/unsafe executable argv."
        return _sec_hit(unit, cite_node, m, "Pass a static non-shell executable and safe argv.")
    return _inspect_sql_sink_call(unit, cite_node, eff_call, ctx)


def _synth_partial_call(node: ast.Call, spec: PartialSpec, *, passed_as_arg: bool) -> ast.Call:
    fn = node.args[0] if node.args else node.func
    extra = (_DYN_ELT,) if passed_as_arg else ()
    return ast.copy_location(
        ast.Call(func=fn, args=[*spec.args, *extra], keywords=list(spec.keywords)), node
    )


_SEC_001_CAND_ATTRS: Final[frozenset[str]] = (
    _SQL_SINK_METHODS | _LOADER_EXEC_METHODS | _words("subprocess_shell subprocess_exec")
)
_SEC_001_CAND_CALLEES: Final[frozenset[str]] = (
    _BANNED_EXEC_CALLS
    | _PEP451_LOADER_CALLS
    | _CONDITIONAL_LOADER_CALLS
    | _SUBPROCESS_CALLS
    | _ALL_OS_PROC_CALLS
    | _words("yaml.load yaml.load_all runpy.run_module asyncio.create_subprocess_exec")
)
_FIRST_CLASS_SINK_REFS: Final[frozenset[str]] = _SEC_001_CAND_CALLEES | _words(
    "__import__ importlib.import_module"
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
    ust: _UnitSecState, node: ast.Call, cached: str, *, has_p: bool
) -> RawDiscrepancy | None:
    b = ust.unit.bindings
    ctx = ust.call_ctx_map.get(id(node), ust.top_ctx)
    if id(node) in ust.uninvoked:
        ps = b.partial_calls[id(node)]
        s_call = _synth_partial_call(node, ps, passed_as_arg=(id(node) in ust.arg_expr_ids))
        if (p_hit := _inspect_sec_001_call(ust, node, s_call, ps.target_callee, ctx)) is not None:
            return p_hit
    callee = cached or resolve_call_callee(node, ctx.sym_aliases, ctx.str_vars, ctx.dict_vars)
    return _inspect_sec_001_call(
        ust, node, effective_call_view(node, b) if has_p else node, callee, ctx
    )


def _is_imported_module_var(node: ast.expr, ctx: _Sec001Context) -> bool:
    if not isinstance(node, ast.Name) or node.id not in ctx.call_assigns:
        return False
    c_node, t_idx = ctx.call_assigns[node.id]
    return (
        t_idx is None
        and resolve_aliased_dotted_name(c_node.func, ctx.sym_aliases) in _DYN_IMPORT_FNS
    )


def _is_sink_value_ref(resolved: str, *, is_test: bool) -> bool:
    if resolved in _FIRST_CLASS_SINK_REFS:
        return not (is_test and resolved in _PEP451_LOADER_CALLS)
    if resolved.startswith(("__dynamic_getattr__.", "__banned_dyn_mod__.")):
        return True
    return not is_test and resolved.startswith(("ctypes.", "_ctypes.", "cffi."))


def _classify_sink_ref_hit(
    node: ast.Name | ast.Attribute, ctx: _Sec001Context, unit: SourceUnit
) -> RawDiscrepancy | None:
    rem = "Invoke static argument vectors directly rather than passing sink callables."
    if isinstance(node, ast.Name) and node.id in unit.bindings.partial_vars:
        return _sec_hit(unit, node, f"Partial sink '{node.id}' passed as callable.", rem)
    if _is_imported_module_var(node, ctx):
        return None
    res = _normalize_sec_001_callee(resolve_aliased_dotted_name(node, ctx.sym_aliases))
    if not _is_sink_value_ref(res, is_test=unit.is_test_file):
        return None
    return _sec_hit(unit, node, f"Sink '{res}' referenced as callable bypasses inspection.", rem)


def _check_scope_sink_refs(
    scope_nodes: Sequence[ast.AST], ctx: _Sec001Context, unit: SourceUnit, skip_ids: set[int]
) -> list[RawDiscrepancy]:
    if _is_internal_loader_ctx(unit.file_path, ctx):
        return []
    return [
        hit
        for node in scope_nodes
        if isinstance(node, ast.Name | ast.Attribute)
        and id(node) not in skip_ids
        and isinstance(node.ctx, ast.Load)
        and (hit := _classify_sink_ref_hit(node, ctx, unit)) is not None
    ]


def _check_first_class_sink_refs(ust: _UnitSecState) -> list[RawDiscrepancy]:
    unit, b = ust.unit, ust.unit.bindings
    callee_ids = {id(c.func) for c in unit.calls} | {
        id(c.args[0]) for c in unit.calls if id(c) in b.partial_calls and c.args
    }
    attr_parents = {id(n.value) for n in unit.all_nodes if isinstance(n, ast.Attribute)}
    skip_ids = callee_ids | attr_parents | collect_non_value_ast_ids(unit)
    top_nodes = b.top_scope[0] if b.top_scope is not None else iter_python_scope_nodes(unit.tree)
    out = _check_scope_sink_refs(top_nodes, ust.top_ctx, unit, skip_ids)
    for cctx in unit.callables:
        fn_nodes = (
            b.scoped_contexts[id(cctx.node)][0]
            if id(cctx.node) in b.scoped_contexts
            else iter_python_scope_nodes(cctx.node)
        )
        out.extend(
            _check_scope_sink_refs(
                fn_nodes, ust.fn_ctx_map.get(id(cctx.node), ust.top_ctx), unit, skip_ids
            )
        )
    return out


@jezz_callable
def check_sec_001(
    unit: GuardedSourceUnit, *, sec001_policy: Sec001AllowlistPolicy | None = None
) -> _GDiscList:
    """Inspect ``unit`` for JBC-SEC-001 (injection immunity & eval/deserialization ban)."""
    b = unit.bindings
    has_p = bool(b.partial_calls or b.partial_vars)
    uninv = uninvoked_partial_ids(unit)
    arg_ids = (
        frozenset(id(a) for c in unit.calls for a in (*c.args, *(kw.value for kw in c.keywords)))
        if uninv
        else frozenset()
    )
    need_refs = unit_has_non_call_sink_candidate(unit)
    ust: _UnitSecState | None = (
        _build_unit_sec_state(unit, sec001_policy, uninv, arg_ids) if (has_p or need_refs) else None
    )
    out = check_banned_exec_subclasses(unit)
    for node in unit.calls:
        cached = b.call_callees.get(id(node), "")
        if ust is None and _is_sec_001_fast_safe(node, cached):
            continue
        ust = ust or _build_unit_sec_state(unit, sec001_policy, uninv, arg_ids)
        if (hit := _eval_sec_001_node(ust, node, cached, has_p=has_p)) is not None:
            ust.flagged_ids.add(id(node))
            out.append(hit)
    if need_refs and ust is not None:
        out.extend(_check_first_class_sink_refs(ust))
    return out
