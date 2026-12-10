"""Polyglot AST/CST -> Z3 symbolic contract verification compartment (Track 27)."""

import ast
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import Field

import jezz.codes.polyglot_ir as _pir
import jezz.codes.smt.summaries as _sum
import jezz.codes.smt.vcgen as _vcg
import jezz.codes.smt.vcgen_py as _vpy
import jezz.codes.smt.vcgen_py_ext as _pye
import jezz.guards as _g
from jezz.codes.ast_utils import (
    CallableContext,
    CommentToken,
    GuardedSourceUnit,
    SourceUnit,
    dotted_expr_name,
    resolve_aliased_dotted_name,
)
from jezz.codes.smt.ir import (
    BUILTIN_PYTHON_TYPE_SPECS,
    SMT_SCHEMA_VERSION,
    BoundedSolverTimeoutMs,
    ContractObligation,
    ContractProofStatus,
    ObligationProofResult,
    SmtAssert,
    SmtAssign,
    SmtAssume,
    SmtBinary,
    SmtBinaryOp,
    SmtBranch,
    SmtConstBool,
    SmtConstInt,
    SmtConstReal,
    SmtConstStr,
    SmtExpr,
    SmtIte,
    SmtLen,
    SmtRegexMatch,
    SmtReturn,
    SmtRound,
    SmtSort,
    SmtStmt,
    SmtStrSlice,
    SmtStrStrip,
    SmtUnary,
    SmtUnaryOp,
    SmtVar,
    SymbolicIntLiteral,
    SymbolicVar,
    TypeBoundSpec,
    build_bound_exprs,
    extract_comment_directives,
    fold_binary_chain,
    infer_smt_expr_sort,
    to_bool_smt_expr,
)
from jezz.codes.smt.solver import (
    SmtProofReport,
    clamp_solver_timeout_ms,
    compute_smt_proof_digest,
    discharge_obligation,
    prove_obligations,
    seal_proof_report,
)
from jezz.codes.smt.vcgen import extract_polyglot_unit_obligations
from jezz.codes.smt.vcgen_py import parse_contract_directive_expr

_DBC_ROOT_MARKERS: Final[frozenset[str]] = frozenset(
    ("DBC", "icontract.DBC", "DBCMeta", "icontract.DBCMeta")
)
_NON_DBC_RAW: Final[str] = (
    "object builtins.object BaseModel pydantic.BaseModel Enum enum.Enum StrEnum enum.StrEnum "
    "IntEnum enum.IntEnum Flag enum.Flag IntFlag enum.IntFlag Protocol typing.Protocol "
    "typing_extensions.Protocol NamedTuple typing.NamedTuple typing_extensions.NamedTuple "
    "ABC abc.ABC Generic typing.Generic Exception BaseException RuntimeError ValueError "
    "TypeError LookupError KeyError IndexError OSError ArithmeticError NodeVisitor "
    "ast.NodeVisitor NodeTransformer ast.NodeTransformer MetaPathFinder "
    "importlib.abc.MetaPathFinder Model pydantic_ai.models.Model WrapperModel "
    "pydantic_ai.models.wrapper.WrapperModel BaseNode pydantic_graph.BaseNode "
    "pydantic_graph.nodes.BaseNode"
)
_KNOWN_NON_DBC_BASES: Final[frozenset[str]] = frozenset(_NON_DBC_RAW.split())


@dataclass(frozen=True)
class _ClsRecord:
    key: str
    unit: SourceUnit
    cls_node: ast.ClassDef
    mod_ctx: _pye.ModuleSmtContext
    methods: Mapping[str, CallableContext]


@dataclass(frozen=True)
class _ResolvedHierarchy:
    lineage: tuple[_ClsRecord, ...]
    is_dbc: bool
    has_unresolved_base: bool


@dataclass(frozen=True)
class _PyWorkspaceRegistry:
    mod_ctxs: Mapping[str, _pye.ModuleSmtContext]
    by_key: Mapping[str, _ClsRecord]
    by_cls_id: Mapping[int, _ResolvedHierarchy]
    ext_muts: _pir.ExternalAttrMutations


def _lookup_parent_record(
    raw: str, resolved: str, current: _ClsRecord, by_key: Mapping[str, _ClsRecord]
) -> _ClsRecord | None:
    cands = (
        (resolved,)
        if raw in current.unit.bindings.sym_aliases
        else (f"{current.unit.file_path}::{raw}", resolved, f"{current.unit.module_name}.{raw}")
    )
    for cand in cands:
        if (rec := by_key.get(cand)) is not None and rec.cls_node is not current.cls_node:
            return rec
    return None


def _inspect_cls_metaclass(rec: _ClsRecord) -> tuple[bool, bool]:
    for kw in rec.cls_node.keywords:
        if kw.arg is None:
            return False, True
        if kw.arg != "metaclass":
            continue
        m_res = resolve_aliased_dotted_name(kw.value, rec.unit.bindings.sym_aliases)
        m_raw = dotted_expr_name(kw.value)
        if m_res in _DBC_ROOT_MARKERS or m_raw in _DBC_ROOT_MARKERS:
            return True, False
        if m_res not in {"ABCMeta", "abc.ABCMeta", "type", "builtins.type"}:
            return False, True
    return False, False


def _inspect_direct_cls_bases(
    rec: _ClsRecord, by_key: Mapping[str, _ClsRecord]
) -> tuple[list[_ClsRecord], bool, bool]:
    parents: list[_ClsRecord] = []
    direct_dbc, unresolved = _inspect_cls_metaclass(rec)
    for base_expr in rec.cls_node.bases:
        tgt = base_expr.value if isinstance(base_expr, ast.Subscript) else base_expr
        raw = dotted_expr_name(tgt)
        resolved = resolve_aliased_dotted_name(tgt, rec.unit.bindings.sym_aliases)
        if resolved in _DBC_ROOT_MARKERS or raw in _DBC_ROOT_MARKERS:
            direct_dbc = True
        elif (parent := _lookup_parent_record(raw, resolved, rec, by_key)) is not None:
            parents.append(parent)
        else:
            is_known = resolved in _KNOWN_NON_DBC_BASES or (
                raw in _KNOWN_NON_DBC_BASES and "." not in resolved
            )
            unresolved = unresolved or (not is_known)
    return parents, direct_dbc, unresolved


def _resolve_cls_hierarchy(rec: _ClsRecord, by_key: Mapping[str, _ClsRecord]) -> _ResolvedHierarchy:
    lineage: list[_ClsRecord] = []
    visited: set[str] = set()
    stack: list[tuple[_ClsRecord, bool]] = [(rec, False)]
    is_dbc = unresolved = False
    budget = _g.LoopBudget(max_steps=128)
    while stack:
        budget.tick()
        cur, expanded = stack.pop()
        if expanded:
            lineage.append(cur)
            continue
        if cur.key in visited:
            continue
        visited.add(cur.key)
        parents, d_dbc, d_unres = _inspect_direct_cls_bases(cur, by_key)
        is_dbc, unresolved = is_dbc or d_dbc, unresolved or d_unres
        stack.append((cur, True))
        for p_rec in reversed(parents):
            if p_rec.key not in visited:
                stack.append((p_rec, False))
    return _ResolvedHierarchy(tuple(lineage), is_dbc, unresolved)


def _bind_unique_cls_key(
    by_key: dict[str, _ClsRecord], seen_keys: set[str], key: str, target: _ClsRecord | None
) -> None:
    if key in seen_keys:
        by_key.pop(key, None)
        return
    seen_keys.add(key)
    if target is not None:
        by_key[key] = target


def _record_cls_alias_entry(
    lk: str,
    cands: tuple[str, ...],
    by_key: dict[str, _ClsRecord],
    seen_keys: set[str],
    ambig: set[str],
    entries: list[tuple[str, tuple[str, ...]]],
) -> None:
    if lk in seen_keys:
        by_key.pop(lk, None)
        ambig.add(lk)
    else:
        seen_keys.add(lk)
        entries.append((lk, cands))


def _collect_cls_alias_entries(
    py_units: Sequence[SourceUnit],
    by_key: dict[str, _ClsRecord],
    seen_keys: set[str],
    ambig: set[str],
) -> list[tuple[str, tuple[str, ...]]]:
    entries: list[tuple[str, tuple[str, ...]]] = []
    for unit in py_units:
        for stmt in unit.tree.body:
            for nm, cands in _pir.extract_stmt_cls_alias_specs(unit, stmt):
                _record_cls_alias_entry(
                    f"{unit.file_path}::{nm}", cands, by_key, seen_keys, ambig, entries
                )
                if unit.module_name:
                    _record_cls_alias_entry(
                        f"{unit.module_name}.{nm}", cands, by_key, seen_keys, ambig, entries
                    )
    return entries


def _register_module_cls_aliases(
    py_units: Sequence[SourceUnit], by_key: dict[str, _ClsRecord], seen_keys: set[str]
) -> None:
    ambig: set[str] = set()
    entries = _collect_cls_alias_entries(py_units, by_key, seen_keys, ambig)
    for _ in range(3):
        for lk, cands in entries:
            if lk not in ambig and (tgt := next((by_key[c] for c in cands if c in by_key), None)):
                by_key[lk] = tgt


def _index_unit_classes(
    unit: SourceUnit,
    m_ctx: _pye.ModuleSmtContext,
    by_key: dict[str, _ClsRecord],
    seen_keys: set[str],
    all_recs: list[_ClsRecord],
    nested_ids: set[int],
) -> None:
    top_set = {id(s) for s in unit.tree.body if isinstance(s, ast.ClassDef)}
    for idx, cls_n in enumerate(unit.classes):
        is_top = id(cls_n) in top_set
        key = f"{unit.file_path}::{cls_n.name if is_top else f'__nested_{idx}_{cls_n.name}'}"
        methods = {
            c.node.name: c
            for c in unit.callables
            if c.enclosing_class is cls_n and not c.in_type_checking
        }
        rec = _ClsRecord(key, unit, cls_n, m_ctx, methods)
        all_recs.append(rec)
        _bind_unique_cls_key(by_key, seen_keys, key, rec)
        if is_top and unit.module_name:
            _bind_unique_cls_key(by_key, seen_keys, f"{unit.module_name}.{cls_n.name}", rec)
        if not is_top:
            nested_ids.add(id(cls_n))


def _build_py_workspace_registry(
    py_units: Sequence[SourceUnit],
    shared_contracts: Mapping[str, _pir.SharedContractSpec] = MappingProxyType({}),
) -> _PyWorkspaceRegistry:
    indexed = [u for u in py_units if _pir.should_index_smt_py_unit(u, shared_contracts)]
    mod_ctxs = {u.file_path: _vpy.build_py_module_smt_context(u) for u in indexed}
    by_key: dict[str, _ClsRecord] = {}
    seen_keys: set[str] = set()
    all_recs: list[_ClsRecord] = []
    nested_ids: set[int] = set()
    for unit in indexed:
        _index_unit_classes(unit, mod_ctxs[unit.file_path], by_key, seen_keys, all_recs, nested_ids)
    _register_module_cls_aliases(indexed, by_key, seen_keys)
    by_cls_id = {
        id(rec.cls_node): (
            _ResolvedHierarchy(h.lineage, h.is_dbc, True)
            if (id(rec.cls_node) in nested_ids and rec.cls_node.bases)
            else h
        )
        for rec in all_recs
        if (h := _resolve_cls_hierarchy(rec, by_key)) is not None
    }
    lineages = {
        cid: (tuple((r.unit, r.cls_node, r.mod_ctx) for r in h.lineage), h.has_unresolved_base)
        for cid, h in by_cls_id.items()
    }
    _sum.enrich_py_workspace_models(indexed, mod_ctxs, lineages)
    return _PyWorkspaceRegistry(
        mod_ctxs, by_key, by_cls_id, _pir.collect_external_attr_mutations(py_units)
    )


def _opaque_py_cls_ob(unit: SourceUnit, cls_node: ast.ClassDef, reason: str) -> ContractObligation:
    return ContractObligation(
        obligation_id=f"{unit.file_path}::{cls_node.name}",
        file_path=unit.file_path,
        line=max(1, cls_node.lineno),
        language=_pir.SupportedLanguage.PYTHON,
        symbol=cls_node.name,
        body_stmts=None,
        has_opaque_postcondition=True,
        opaque_reason=reason,
    )


def _lower_py_cls_invariants(
    owned_specs: Sequence[tuple[_ClsRecord, _pir.SharedContractSpec]],
    fields: Mapping[str, SmtExpr],
    var_sorts: Mapping[str, SmtSort],
) -> tuple[list[SmtExpr], bool]:
    posts: list[SmtExpr] = []
    opaque = False
    for owner, (kind, lam) in owned_specs:
        if kind != "invariant" or lam is None or len(lam.args.args) != 1:
            opaque = True
            continue
        inst = lam.args.args[0].arg
        fmap = {
            f"{inst}.{k}": SmtVar(name=f"result__{k}", sort=infer_smt_expr_sort(v))
            for k, v in fields.items()
        }
        le = _vpy.lower_py_expr_with_fields(
            lam.body, var_sorts, fmap, owner.mod_ctx.constants, owner.unit.bindings.sym_aliases
        )
        if le is None:
            opaque = True
        else:
            posts.append(to_bool_smt_expr(le, infer_smt_expr_sort(le)))
    return posts, opaque


def _has_lineage_or_ext_mutator(
    rec: _ClsRecord,
    hier: _ResolvedHierarchy,
    allowed_fields: frozenset[str],
    reg: _PyWorkspaceRegistry,
) -> bool:
    if hier.has_unresolved_base:
        return True
    ext = reg.ext_muts
    if ext.has_wildcard_reflective_mut or bool(ext.unscoped_attrs & allowed_fields):
        return True
    related_cls = {r.cls_node for r in hier.lineage}
    for sub_h in reg.by_cls_id.values():
        if sub_h.has_unresolved_base or any(a.cls_node is rec.cls_node for a in sub_h.lineage):
            related_cls.update(r.cls_node for r in sub_h.lineage)
    return any(
        bool(ext.cls_self_mutated_attrs.get(id(c), frozenset()) & allowed_fields)
        or _pir.class_has_self_mutator(c, allowed_fields)
        for c in related_cls
    )


def _extract_invariant_cls_ob(
    rec: _ClsRecord,
    hier: _ResolvedHierarchy,
    owned_specs: Sequence[tuple[_ClsRecord, _pir.SharedContractSpec]],
    reg: _PyWorkspaceRegistry,
) -> ContractObligation:
    init_owner = next((r for r in reversed(hier.lineage) if "__init__" in r.methods), None)
    init_ctx = init_owner.methods["__init__"] if init_owner is not None else None
    assigns = _pir.extract_init_self_assigns(init_ctx.node) if init_ctx is not None else None
    if not (init_owner and init_ctx and assigns is not None) or (
        init_ctx.node.args.vararg or init_ctx.node.args.kwarg
    ):
        return _opaque_py_cls_ob(rec.unit, rec.cls_node, "Class invariant needs decidable __init__")
    params = _pye.collect_py_callable_params(init_ctx, init_owner.mod_ctx)
    if params.unmodeled:
        return _opaque_py_cls_ob(
            rec.unit, rec.cls_node, f"Constructor arg '{params.unmodeled}' unmodeled."
        )
    c_map, s_al = init_owner.mod_ctx.constants, init_owner.unit.bindings.sym_aliases
    fields: dict[str, SmtExpr] = {}
    for attr, rhs in assigns:
        if (low := _vpy.lower_py_expr_with_fields(rhs, params.var_sorts, {}, c_map, s_al)) is None:
            return _opaque_py_cls_ob(rec.unit, rec.cls_node, f"Field 'self.{attr}' opaque.")
        fields[attr] = low
    posts, inv_opaque = _lower_py_cls_invariants(owned_specs, fields, {})
    if not posts:
        return _opaque_py_cls_ob(rec.unit, rec.cls_node, "Invariant outside SMT fragment.")
    g_pres = _pye.extract_leading_raise_preconditions(
        init_ctx.node.body,
        lambda n: _vpy.lower_py_expr_with_fields(n, params.var_sorts, {}, c_map, s_al),
    )
    opaque = inv_opaque or _has_lineage_or_ext_mutator(rec, hier, frozenset(fields), reg)
    rvars = [
        SymbolicVar(name=f"result__{k}", sort=infer_smt_expr_sort(v)) for k, v in fields.items()
    ]
    reason = (
        "Class fields mutated or escaped internally or externally; invariant preservation unproved."
        if opaque
        else ""
    )
    return ContractObligation(
        obligation_id=f"{rec.unit.file_path}::{rec.cls_node.name}",
        file_path=rec.unit.file_path,
        line=max(1, rec.cls_node.lineno),
        language=_pir.SupportedLanguage.PYTHON,
        symbol=rec.cls_node.name,
        variables=tuple([*params.variables, *rvars]),
        preconditions=tuple([*params.type_pres, *g_pres]),
        postconditions=tuple(posts),
        body_stmts=(SmtReturn(value=SmtConstBool(value=True), fields=fields),),
        has_opaque_postcondition=opaque,
        opaque_reason=reason,
    )


@dataclass
class _ContractAcc:
    pres: list[SmtExpr]
    posts: list[SmtExpr]
    has_contract: bool = False
    opaque_pre: bool = False
    opaque_post: bool = False


def _record_contract_expr(acc: _ContractAcc, expr: SmtExpr | None, *, is_req: bool) -> None:
    if expr is not None:
        (acc.pres if is_req else acc.posts).append(
            to_bool_smt_expr(expr, infer_smt_expr_sort(expr))
        )
    elif is_req:
        acc.opaque_pre = True
    else:
        acc.opaque_post = True


def _classify_effective_method_specs(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_unit: SourceUnit,
    frame: _vpy.LoweredPyCallableFrame,
    shared_contracts: Mapping[str, _pir.SharedContractSpec],
) -> tuple[list[_pir.SharedContractSpec], bool]:
    raw_specs = _pir.classify_py_decorators(fn_node.decorator_list, owner_unit, shared_contracts)
    is_after = (
        "self" in frame.params.model_var_types
        and sum(1 for s in raw_specs if s[0] == "opaque") == 1
        and _pye.is_after_model_validator_fn(fn_node, owner_unit.bindings.sym_aliases)
    )
    eff = (
        [s for s in raw_specs if s[0] != "opaque"]
        if (owner_unit.is_test_file or is_after)
        else list(raw_specs)
    )
    return eff, is_after


def _collect_single_method_specs(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_unit: SourceUnit,
    owner_mod_ctx: _pye.ModuleSmtContext,
    frame: _vpy.LoweredPyCallableFrame,
    helpers: Mapping[str, _sum.PureHelperSpec],
    shared_contracts: Mapping[str, _pir.SharedContractSpec],
) -> tuple[bool, list[SmtExpr], list[SmtExpr], bool, bool]:
    reqs: list[SmtExpr] = []
    posts: list[SmtExpr] = []
    had_req = op_pre = op_post = False
    s_al = owner_unit.bindings.sym_aliases
    specs, is_after = _classify_effective_method_specs(fn_node, owner_unit, frame, shared_contracts)
    for kind, lam in specs:
        if kind not in {"require", "ensure"}:
            op_post = True
            continue
        is_req = kind == "require"
        expr = (
            _vpy.lower_py_contract_lambda(
                lam.body, frame, owner_mod_ctx, s_al, helpers, is_post=not is_req
            )
            if lam
            else None
        )
        if is_req:
            had_req, op_pre = True, op_pre or (expr is None)
            if expr is not None:
                reqs.append(to_bool_smt_expr(expr, infer_smt_expr_sort(expr)))
        elif expr is None:
            op_post = True
        else:
            posts.append(to_bool_smt_expr(expr, infer_smt_expr_sort(expr)))
    return (bool(specs) or is_after), (reqs if had_req else []), posts, op_pre, op_post


def _extract_method_chain_contracts(
    chain: Sequence[
        tuple[SourceUnit, _pye.ModuleSmtContext, ast.FunctionDef | ast.AsyncFunctionDef]
    ],
    frame: _vpy.LoweredPyCallableFrame,
    helpers: Mapping[str, _sum.PureHelperSpec],
    shared_contracts: Mapping[str, _pir.SharedContractSpec],
) -> _ContractAcc:
    acc = _ContractAcc(pres=[], posts=[])
    req_groups: list[list[SmtExpr]] = []
    unguarded_anc = False
    for idx, (o_unit, o_ctx, fn_n) in enumerate(chain):
        has_any, reqs, posts, op_pre, op_post = _collect_single_method_specs(
            fn_n, o_unit, o_ctx, frame, helpers, shared_contracts
        )
        acc.has_contract = acc.has_contract or has_any
        acc.opaque_pre, acc.opaque_post = acc.opaque_pre or op_pre, acc.opaque_post or op_post
        acc.posts.extend(posts)
        if reqs:
            if unguarded_anc:
                acc.opaque_pre = True
            req_groups.append(reqs)
        elif idx < len(chain) - 1 and not op_pre:
            unguarded_anc = True
    if len(req_groups) == 1:
        acc.pres.extend(req_groups[0])
    elif len(req_groups) >= 2:
        acc.pres.append(
            fold_binary_chain(
                SmtBinaryOp.OR, [fold_binary_chain(SmtBinaryOp.AND, g) for g in req_groups]
            )
        )
    return acc


def _apply_comment_directives(
    acc: _ContractAcc,
    comments: Sequence[CommentToken],
    start_line: int,
    end_line: int,
    var_sorts: Mapping[str, SmtSort],
) -> None:
    req_dirs, ens_dirs = extract_comment_directives(comments, max(1, start_line), max(1, end_line))
    acc.has_contract = acc.has_contract or bool(req_dirs or ens_dirs)
    for raw in req_dirs:
        _record_contract_expr(acc, parse_contract_directive_expr(raw, var_sorts), is_req=True)
    for raw in ens_dirs:
        _record_contract_expr(acc, parse_contract_directive_expr(raw, var_sorts), is_req=False)


def _method_inheritance_chain(
    unit: SourceUnit,
    mod_ctx: _pye.ModuleSmtContext,
    ctx: CallableContext,
    reg: _PyWorkspaceRegistry,
) -> tuple[
    list[tuple[SourceUnit, _pye.ModuleSmtContext, ast.FunctionDef | ast.AsyncFunctionDef]], bool
]:
    hier = reg.by_cls_id.get(id(ctx.enclosing_class)) if ctx.enclosing_class is not None else None
    if hier is None:
        return [(unit, mod_ctx, ctx.node)], False
    if not hier.is_dbc or ctx.node.name == "__init__":
        return [(unit, mod_ctx, ctx.node)], hier.has_unresolved_base
    ancs = [
        (r.unit, r.mod_ctx, r.methods[ctx.node.name].node)
        for r in hier.lineage[:-1]
        if ctx.node.name in r.methods
    ]
    return [*ancs, (unit, mod_ctx, ctx.node)], hier.has_unresolved_base


def _has_unguarded_dbc_param_narrowing(
    chain: Sequence[
        tuple[SourceUnit, _pye.ModuleSmtContext, ast.FunctionDef | ast.AsyncFunctionDef]
    ],
    frame: _vpy.LoweredPyCallableFrame,
) -> bool:
    if len(chain) < 2 or frame.strict_int_guard or not frame.params.type_pres:
        return False
    sub_pres = set(frame.params.type_pres)
    for anc_unit, anc_ctx, anc_fn in chain[:-1]:
        anc_c = next((c for c in anc_unit.callables if c.node is anc_fn), None)
        if anc_c is None or (
            sub_pres - set(_pye.collect_py_callable_params(anc_c, anc_ctx).type_pres)
        ):
            return True
    return False


@dataclass(frozen=True)
class _PyUnitExtractionEnv:
    reg: _PyWorkspaceRegistry
    helpers: dict[str, _sum.PureHelperSpec]
    shared_contracts: Mapping[str, _pir.SharedContractSpec]
    modular: _sum.PyModularLowerSpec | None = None


def _is_cross_mod_only_ret_alias(
    returns_ann: ast.expr | None, mod_ctx: _pye.ModuleSmtContext
) -> bool:
    ret_tail = (
        dotted_expr_name(returns_ann).rsplit(".", maxsplit=1)[-1] if returns_ann is not None else ""
    )
    return (
        bool(ret_tail)
        and ret_tail in mod_ctx.type_aliases
        and ret_tail not in mod_ctx.local_type_aliases
        and ret_tail not in BUILTIN_PYTHON_TYPE_SPECS
    )


def _build_py_callable_obligation(
    unit: SourceUnit,
    ctx: CallableContext,
    mod_ctx: _pye.ModuleSmtContext,
    u_env: _PyUnitExtractionEnv,
) -> tuple[ContractObligation, _vpy.LoweredPyCallableFrame] | None:
    fn = ctx.node
    frame = _vpy.lower_py_callable_frame(unit, ctx, mod_ctx, u_env.helpers, modular=u_env.modular)
    chain, unres_base = _method_inheritance_chain(unit, mod_ctx, ctx, u_env.reg)
    acc = _extract_method_chain_contracts(chain, frame, u_env.helpers, u_env.shared_contracts)
    if _has_unguarded_dbc_param_narrowing(chain, frame):
        acc.opaque_post = True
    end_ln = getattr(fn, "end_lineno", fn.lineno) or fn.lineno
    _apply_comment_directives(acc, unit.comments, fn.lineno, end_ln, frame.params.var_sorts)
    ret_spec = frame.ret_spec
    has_ret_bound = (
        not unit.is_test_file
        and ret_spec is not None
        and ret_spec.has_explicit_bound
        and ret_spec.sort != SmtSort.STRING
        and (not _is_cross_mod_only_ret_alias(fn.returns, mod_ctx) or frame.body_stmts is not None)
    )
    if not (acc.has_contract or has_ret_bound):
        return None
    body_stmts, opaque_reason = frame.body_stmts, frame.opaque_reason
    if acc.opaque_pre:
        body_stmts, opaque_reason = None, "Precondition uses opaque helper; callable unproved."
    if unres_base:
        acc.opaque_post = True
        opaque_reason = (
            opaque_reason or "Base class outside workspace; inherited contracts unproved."
        )
    ret_posts = list(build_bound_exprs("result", ret_spec)) if ret_spec is not None else []
    is_after = "self" in frame.params.model_var_types and _pye.is_after_model_validator_fn(
        fn, unit.bindings.sym_aliases
    )
    if is_after and not ret_posts and not acc.posts:
        ret_posts.append(SmtConstBool(value=True))
    seen = {v.name for v in frame.params.variables}
    extra = [sv for name, sv in sorted(frame.extra_vars.items()) if name not in seen]
    ob = ContractObligation(
        obligation_id=f"{unit.file_path}::{ctx.qualname}",
        file_path=unit.file_path,
        line=max(1, fn.lineno),
        language=_pir.SupportedLanguage.PYTHON,
        symbol=ctx.qualname,
        variables=tuple([*frame.params.variables, *extra]),
        preconditions=tuple([*frame.params.type_pres, *frame.guard_pres, *acc.pres]),
        postconditions=tuple([*ret_posts, *acc.posts]),
        body_stmts=body_stmts,
        summary_calls=frame.summary_calls,
        has_opaque_postcondition=acc.opaque_post,
        opaque_reason=opaque_reason[:2048],
    )
    return ob, frame


def _extract_single_py_cls_ob(
    unit: SourceUnit,
    cls_n: ast.ClassDef,
    mod_ctx: _pye.ModuleSmtContext,
    reg: _PyWorkspaceRegistry,
    shared_contracts: Mapping[str, _pir.SharedContractSpec],
) -> tuple[ContractObligation | None, ContractObligation | None]:
    hier = reg.by_cls_id[id(cls_n)]
    rec = hier.lineage[-1]
    owned_specs = [
        (r, spec)
        for r in hier.lineage
        for spec in _pir.classify_py_decorators(r.cls_node.decorator_list, r.unit, shared_contracts)
        if not r.unit.is_test_file or spec[0] != "opaque"
    ]
    if owned_specs:
        return _extract_invariant_cls_ob(rec, hier, owned_specs, reg), None
    if unit.is_test_file:
        return None, None
    if (
        sc := _pye.extract_pydantic_schema_obligation(unit.file_path, cls_n, mod_ctx.type_aliases)
    ) is not None:
        return None, sc
    if hier.has_unresolved_base and rec.methods:
        return _opaque_py_cls_ob(
            unit, cls_n, "Base class outside workspace; inherited contracts unverified."
        ), None
    return None, None


type _UnitFrameEntry = tuple[
    _vpy.LoweredPyCallableFrame,
    CallableContext,
    _pye.ModuleSmtContext,
    dict[str, _sum.PureHelperSpec],
]
type _SharedContractsArg = (
    Annotated[Mapping[_g.BoundedText, _pir.SharedContractSpec], Field(max_length=100_000)] | None
)


def _extract_py_unit_with_registry(
    unit: SourceUnit,
    reg: _PyWorkspaceRegistry,
    shared_contracts: Mapping[str, _pir.SharedContractSpec],
) -> tuple[tuple[ContractObligation, ...], dict[str, _UnitFrameEntry]]:
    if (mod_ctx := reg.mod_ctxs.get(unit.file_path)) is None:
        return (), {}
    skip_ids = _pir.collect_test_nested_ast_ids(unit)
    cls_obs: list[ContractObligation] = []
    schemas: list[ContractObligation] = []
    for cls_n in unit.classes:
        if id(cls_n) not in skip_ids:
            c_ob, s_ob = _extract_single_py_cls_ob(unit, cls_n, mod_ctx, reg, shared_contracts)
            if c_ob is not None:
                cls_obs.append(c_ob)
            elif s_ob is not None:
                schemas.append(s_ob)
    helpers: dict[str, _sum.PureHelperSpec] = {}
    u_env = _PyUnitExtractionEnv(reg, helpers, shared_contracts)
    indexed_fns: list[tuple[int, ContractObligation]] = []
    frames: dict[str, _UnitFrameEntry] = {}
    ordered = sorted(enumerate(unit.callables), key=lambda p: p[1].enclosing_class is not None)
    for idx, ctx in ordered:
        if (
            not ctx.in_type_checking
            and id(ctx.node) not in skip_ids
            and (pair := _build_py_callable_obligation(unit, ctx, mod_ctx, u_env)) is not None
        ):
            indexed_fns.append((idx, pair[0]))
            frames[pair[0].obligation_id] = (pair[1], ctx, mod_ctx, dict(helpers))
    indexed_fns.sort(key=lambda item: item[0])
    return (*cls_obs, *schemas, *(ob for _, ob in indexed_fns)), frames


@_g.jezz_callable
def extract_python_unit_obligations(
    unit: GuardedSourceUnit, *, shared_contracts: _SharedContractsArg = None
) -> tuple[ContractObligation, ...]:
    """Extract class invariant, schema, and callable ``ContractObligation`` items from ``unit``."""
    eff = _pir.collect_unit_shared_contracts(unit) if shared_contracts is None else shared_contracts
    return _extract_py_unit_with_registry(unit, _build_py_workspace_registry((unit,), eff), eff)[0]


@_g.jezz_callable
def extract_unit_obligations(
    unit: _pir.InspectedUnit, *, shared_contracts: _SharedContractsArg = None
) -> tuple[ContractObligation, ...]:
    """Extract all decidable/partially-decidable ``ContractObligation`` items from ``unit``."""
    if isinstance(unit, SourceUnit):
        return extract_python_unit_obligations(unit, shared_contracts=shared_contracts)
    return extract_polyglot_unit_obligations(unit)


def _build_py_summary_from_frame(
    ob: ContractObligation, frame: _vpy.LoweredPyCallableFrame, mod_ctx: _pye.ModuleSmtContext
) -> _sum.CalleeContractSummary | None:
    p = frame.params
    if p.unmodeled or p.model_var_types or p.opt_exprs or frame.defaults is None:
        return None
    p_sorts = tuple(p.var_sorts[nm] for nm in frame.scalar_param_names)
    if frame.ret_spec is not None:
        r_sort, r_mod, f_sorts = frame.ret_spec.sort, "", {}
    elif frame.return_model_name and (ms := mod_ctx.models.get(frame.return_model_name)):
        r_sort, r_mod = None, frame.return_model_name
        f_sorts = {fn: fs.spec.sort for fn, fs in ms.fields.items() if fs.spec is not None}
    else:
        return None
    oid, sym, lang, p_nms = ob.obligation_id, ob.symbol, ob.language, frame.scalar_param_names
    return _sum.CalleeContractSummary(
        oid, sym, lang, p_nms, p_sorts, frame.defaults, r_sort, r_mod, f_sorts, ob
    )


type _PyBundleEntry = tuple[
    SourceUnit,
    CallableContext,
    _pye.ModuleSmtContext,
    dict[str, _sum.PureHelperSpec],
    dict[str, str],
]


@dataclass
class _WorkspaceModularBundle:
    initial_obs: dict[str, ContractObligation]
    call_graph: dict[str, frozenset[str]]
    py_reg: _PyWorkspaceRegistry
    shared_contracts: Mapping[str, _pir.SharedContractSpec]
    py_entries: dict[str, _PyBundleEntry]
    py_frames: dict[str, tuple[_vpy.LoweredPyCallableFrame, _pye.ModuleSmtContext]]
    poly_units_by_ob: dict[str, _pir.PolyglotUnit]
    poly_sigs: dict[str, tuple[tuple[str, ...], tuple[SmtSort, ...], SmtSort]]
    poly_records: _sum.PolyWorkspaceRecords
    poly_aliases: dict[str, str]


def _collect_workspace_modular_bundle(
    units: Sequence[_pir.InspectedUnit],
) -> _WorkspaceModularBundle:
    py_units = [u for u in units if isinstance(u, SourceUnit)]
    poly_units = [u for u in units if isinstance(u, _pir.PolyglotUnit)]
    sh_c = _pir.build_workspace_shared_contracts(py_units)
    py_reg = _build_py_workspace_registry(py_units, sh_c)
    py_aliases = _sum.build_py_call_aliases([u for u in py_units if u.file_path in py_reg.mod_ctxs])
    poly_rec = _vcg.build_poly_workspace_records(poly_units)
    poly_al = _sum.build_poly_call_aliases(poly_units)
    obs: dict[str, ContractObligation] = {}
    cgraph: dict[str, frozenset[str]] = {}
    py_ent: dict[str, _PyBundleEntry] = {}
    py_frm: dict[str, tuple[_vpy.LoweredPyCallableFrame, _pye.ModuleSmtContext]] = {}
    poly_u: dict[str, _pir.PolyglotUnit] = {}
    poly_s: dict[str, tuple[tuple[str, ...], tuple[SmtSort, ...], SmtSort]] = {}
    for unit in sorted(units, key=lambda item: item.file_path):
        if isinstance(unit, SourceUnit):
            u_obs, u_frames = _extract_py_unit_with_registry(unit, py_reg, sh_c)
            u_aliases = _sum.build_unit_py_call_aliases(unit, py_aliases)
            for ob in u_obs:
                obs[ob.obligation_id] = ob
            for ob_id, (frm, ctx, m_ctx, h_map) in u_frames.items():
                py_ent[ob_id] = (unit, ctx, m_ctx, h_map, u_aliases)
                py_frm[ob_id] = (frm, m_ctx)
                cgraph[ob_id] = _sum.collect_py_call_targets(unit, ctx, u_aliases)
        else:
            p_obs, p_edges, p_sigs = _vcg.extract_polyglot_unit_with_context(
                unit, poly_rec, poly_al
            )
            for ob in p_obs:
                obs[ob.obligation_id], poly_u[ob.obligation_id] = ob, unit
            cgraph.update(p_edges)
            poly_s.update(p_sigs)
    return _WorkspaceModularBundle(
        obs, cgraph, py_reg, sh_c, py_ent, py_frm, poly_u, poly_s, poly_rec, poly_al
    )


def _parse_symbol_filter(symbol_filter: str | None) -> set[str] | None:
    if symbol_filter is None:
        return None
    return {p.strip() for p in symbol_filter.split(",") if p.strip()}


@_g.jezz_callable
def extract_workspace_obligations(
    units: Annotated[Sequence[_pir.InspectedUnit], Field(max_length=100_000)],
    *,
    symbol_filter: _g.BoundedText | None = None,
) -> tuple[ContractObligation, ...]:
    """Extract sorted ``ContractObligation`` items across all production ``units``."""
    wanted = _parse_symbol_filter(symbol_filter)
    bundle = _collect_workspace_modular_bundle(units)
    return tuple(
        ob
        for ob_id, ob in sorted(bundle.initial_obs.items())
        if wanted is None or bool(wanted & {ob.symbol, ob_id})
    )


def _build_bundle_summary(
    bundle: _WorkspaceModularBundle, ob: ContractObligation
) -> _sum.CalleeContractSummary | None:
    if ob.language == _pir.SupportedLanguage.PYTHON:
        entry = bundle.py_frames.get(ob.obligation_id)
        return _build_py_summary_from_frame(ob, entry[0], entry[1]) if entry is not None else None
    sig = bundle.poly_sigs.get(ob.obligation_id)
    return (
        _sum.CalleeContractSummary(
            ob.obligation_id, ob.symbol, ob.language, sig[0], sig[1], {}, sig[2], "", {}, ob
        )
        if sig is not None
        else None
    )


def _relower_bundle_caller(
    bundle: _WorkspaceModularBundle,
    ob_id: str,
    prev_ob: ContractObligation,
    avail: Mapping[str, _sum.CalleeContractSummary],
    timeout_ms: BoundedSolverTimeoutMs,
) -> ContractObligation:
    if (py_e := bundle.py_entries.get(ob_id)) is not None:
        u, ctx, m_ctx, h_map, u_aliases = py_e
        mod = _sum.PyModularLowerSpec(avail, u_aliases, prev_ob.preconditions, timeout_ms)
        u_env = _PyUnitExtractionEnv(bundle.py_reg, dict(h_map), bundle.shared_contracts, mod)
        pair = _build_py_callable_obligation(u, ctx, m_ctx, u_env)
        if pair is not None and pair[0].body_stmts is not None:
            bundle.py_frames[ob_id] = (pair[1], m_ctx)
            return pair[0]
        return prev_ob
    if (p_unit := bundle.poly_units_by_ob.get(ob_id)) is not None:
        p_obs, _, _ = _vcg.extract_polyglot_unit_with_context(
            p_unit, bundle.poly_records, bundle.poly_aliases, summaries=avail, timeout_ms=timeout_ms
        )
        hit = next((cand for cand in p_obs if cand.obligation_id == ob_id), None)
        if hit is not None and hit.body_stmts is not None:
            return hit
    return prev_ob


@_g.jezz_callable
def prove_workspace_contracts(
    units: Annotated[Sequence[_pir.InspectedUnit], Field(max_length=100_000)],
    *,
    symbol_filter: _g.BoundedText | None = None,
    timeout_ms: BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> SmtProofReport:
    """Extract and prove all polyglot ``ContractObligation`` items across ``units`` via Z3."""
    bundle = _collect_workspace_modular_bundle(units)
    wanted = _parse_symbol_filter(symbol_filter)
    needed_ids = (
        frozenset(oid for oid, ob in bundle.initial_obs.items() if wanted & {ob.symbol, oid})
        if wanted is not None
        else None
    )
    plan = _sum.ModularStrataPlan(
        bundle.initial_obs,
        bundle.call_graph,
        lambda ob: _build_bundle_summary(bundle, ob),
        lambda oid, prev, av: _relower_bundle_caller(bundle, oid, prev, av, timeout_ms),
    )
    return seal_proof_report(
        _sum.discharge_modular_strata(
            plan, needed_ids=needed_ids, timeout_ms=timeout_ms, clock=clock
        )
    )


__all__ = [
    "SMT_SCHEMA_VERSION",
    "BoundedSolverTimeoutMs",
    "ContractObligation",
    "ContractProofStatus",
    "ObligationProofResult",
    "SmtAssert",
    "SmtAssign",
    "SmtAssume",
    "SmtBinary",
    "SmtBinaryOp",
    "SmtBranch",
    "SmtConstBool",
    "SmtConstInt",
    "SmtConstReal",
    "SmtConstStr",
    "SmtExpr",
    "SmtIte",
    "SmtLen",
    "SmtProofReport",
    "SmtRegexMatch",
    "SmtReturn",
    "SmtRound",
    "SmtSort",
    "SmtStmt",
    "SmtStrSlice",
    "SmtStrStrip",
    "SmtUnary",
    "SmtUnaryOp",
    "SmtVar",
    "SymbolicIntLiteral",
    "SymbolicVar",
    "TypeBoundSpec",
    "build_bound_exprs",
    "clamp_solver_timeout_ms",
    "compute_smt_proof_digest",
    "discharge_obligation",
    "extract_comment_directives",
    "extract_polyglot_unit_obligations",
    "extract_python_unit_obligations",
    "extract_unit_obligations",
    "extract_workspace_obligations",
    "parse_contract_directive_expr",
    "prove_obligations",
    "prove_workspace_contracts",
]
