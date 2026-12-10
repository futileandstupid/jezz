"""Two-phase modular callee summaries and closed polyglot record projection (jezz#16)."""

import ast
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

import icontract
import tree_sitter as ts
from pydantic import Field

import jezz.codes.polyglot_ir as _pir
import jezz.codes.smt.ir as _ir
import jezz.codes.smt.vcgen_py_ext as _pye
import jezz.guards as _g
from jezz.codes.ast_utils import (
    CallableContext,
    SourceUnit,
    dotted_expr_name,
    resolve_aliased_dotted_name,
)
from jezz.codes.dep_graph import find_tarjan_cycles
from jezz.codes.polyglot import iter_cst_nodes, node_text
from jezz.codes.smt.solver import discharge_obligation, prove_entailment_z3

TS_READONLY_WRAP_RE: Final[re.Pattern[str]] = re.compile(
    r"^Readonly<\s*([A-Za-z_][A-Za-z0-9_]*)\s*>$"
)
_RS_SHARED_REF_RE: Final[re.Pattern[str]] = re.compile(r"^&(?:'[A-Za-z0-9_]+\s+)?(.+)$")


@icontract.ensure(lambda result: 10 <= result <= 100)
@_g.jezz_callable
def clamp_entailment_timeout_ms(
    solver_timeout_ms: _ir.BoundedSolverTimeoutMs,
) -> _ir.BoundedSolverTimeoutMs:
    """Cap per-call-site precondition entailment checks to ``[10, 100]`` ms."""
    return 100 if solver_timeout_ms > 100 else solver_timeout_ms


@icontract.ensure(lambda depth, result: 0 <= result <= depth)
@_g.jezz_callable
def decrement_projection_depth(depth: _g.NonNegativeInt) -> _g.NonNegativeInt:
    """Decrement bounded record-field projection depth without underflowing below zero."""
    return depth - 1 if depth > 0 else 0


@dataclass(frozen=True)
class PureHelperSpec:
    """Inlinable pure or raise-guarded helper signature and folded body expression."""

    params: tuple[str, ...]
    defaults: Mapping[str, _ir.SmtExpr]
    body_expr: _ir.SmtExpr
    guard_expr: _ir.SmtExpr = field(default_factory=lambda: _ir.SmtConstBool(value=True))
    is_total: bool = True


@dataclass(frozen=True)
class PyModularLowerSpec:
    """Verified lower-stratum summaries, call alias table, and caller preconditions."""

    summaries: Mapping[str, CalleeContractSummary] = MappingProxyType({})
    call_aliases: Mapping[str, str] = MappingProxyType({})
    caller_pres: tuple[_ir.SmtExpr, ...] = ()
    timeout_ms: _ir.BoundedSolverTimeoutMs = 500


@dataclass
class SummaryCallSink:
    """Mutable per-callable accumulator for verified modular callee summary assumptions."""

    sym_env: dict[str, _ir.SmtExpr]
    path_facts: list[_ir.SmtExpr]
    extra_vars: dict[str, _ir.SymbolicVar]
    pending_stmts: list[_ir.SmtStmt]
    summary_calls: list[_ir.SummaryCallSpec]
    step_counter: int = 0


def _fold_branch_clause(
    branch: _ir.SmtBranch,
    rest: Sequence[_ir.SmtStmt],
    env: Mapping[str, _ir.SmtExpr],
    remaining_depth: int,
) -> _ir.SmtExpr | None:
    cond_e = _ir.subst_smt_vars(branch.cond, env)
    then_e = _fold_total_stmts(branch.then_body, env, remaining_depth - 1)
    else_stmts = (
        branch.else_body
        if (branch.else_body and not rest)
        else (rest if (not branch.else_body and rest) else ())
    )
    if not else_stmts or cond_e is None or then_e is None:
        return None
    else_e = _fold_total_stmts(else_stmts, env, remaining_depth - 1)
    return (
        _ir.SmtIte(cond=cond_e, then_expr=then_e, else_expr=else_e) if else_e is not None else None
    )


def _fold_total_stmts(
    stmts: Sequence[_ir.SmtStmt], env: Mapping[str, _ir.SmtExpr], remaining_depth: int
) -> _ir.SmtExpr | None:
    if remaining_depth <= 0 or not stmts:
        return None
    head, rest = stmts[0], stmts[1:]
    if isinstance(head, _ir.SmtReturn):
        return None if head.fields else _ir.subst_smt_vars(head.value, env)
    if isinstance(head, _ir.SmtAssign):
        sub = _ir.subst_smt_vars(head.value, env)
        return (
            _fold_total_stmts(rest, {**env, head.target: sub}, remaining_depth - 1) if sub else None
        )
    return (
        _fold_branch_clause(head, rest, env, remaining_depth - 1)
        if isinstance(head, _ir.SmtBranch)
        else None
    )


def _fold_guarded_helper_stmts(
    stmts: Sequence[_ir.SmtStmt],
) -> tuple[_ir.SmtExpr, _ir.SmtExpr] | None:
    if not stmts or not isinstance(stmts[-1], _ir.SmtReturn) or stmts[-1].fields:
        return None
    env: dict[str, _ir.SmtExpr] = {}
    guards: list[_ir.SmtExpr] = []
    for st in stmts[:-1]:
        if isinstance(st, _ir.SmtAssign) and (sub := _ir.subst_smt_vars(st.value, env)) is not None:
            env[st.target] = sub
        elif isinstance(st, _ir.SmtAssume) and (gs := _ir.subst_smt_vars(st.cond, env)) is not None:
            guards.append(gs)
        else:
            return None
    if (ret_sub := _ir.subst_smt_vars(stmts[-1].value, env)) is None:
        return None
    g_op = _ir.SmtBinaryOp.AND
    guard = _ir.fold_binary_chain(g_op, guards) if guards else _ir.SmtConstBool(value=True)
    return guard, ret_sub


@_g.jezz_callable
def build_pure_helper_spec(
    params: Annotated[Sequence[_g.IdentifierStr], Field(max_length=128)],
    defaults: Annotated[Mapping[_g.IdentifierStr, _ir.SmtExpr], Field(max_length=128)],
    body_stmts: Annotated[Sequence[_ir.SmtStmt], Field(max_length=4_096)],
) -> PureHelperSpec | None:
    """Fold ``body_stmts`` into a ``PureHelperSpec`` when straight-line or raise-guarded."""
    if (folded := _fold_total_stmts(body_stmts, {}, 32)) is not None:
        return PureHelperSpec(params=tuple(params), defaults=defaults, body_expr=folded)
    if (guarded := _fold_guarded_helper_stmts(body_stmts)) is not None:
        return PureHelperSpec(tuple(params), defaults, guarded[1], guarded[0], is_total=False)
    return None


def _reflective_attr_arg(call: ast.Call, sym_aliases: Mapping[str, str]) -> tuple[bool, str | None]:
    callee = resolve_aliased_dotted_name(call.func, sym_aliases)
    tail = dotted_expr_name(call.func).rsplit(".", maxsplit=1)[-1]
    is_set = callee in {"setattr", "builtins.setattr"} or tail == "__setattr__"
    is_del = callee in {"delattr", "builtins.delattr"} or tail == "__delattr__"
    if not (is_set or is_del):
        return False, None
    if call.keywords or any(isinstance(a, ast.Starred) for a in call.args):
        return True, None
    exp = 3 if is_set else 2
    idx = 1 if len(call.args) == exp else (0 if len(call.args) == exp - 1 else -1)
    arg = call.args[idx] if idx >= 0 else None
    return True, (
        arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None
    )


def _has_dict_dunder_mutation(unit: SourceUnit) -> bool:
    for n in unit.all_nodes:
        if (
            isinstance(n, ast.Subscript)
            and isinstance(n.ctx, ast.Store | ast.Del)
            and isinstance(n.value, ast.Attribute)
            and n.value.attr == "__dict__"
        ):
            return True
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr in {"update", "pop", "clear", "setdefault"}
            and isinstance(n.func.value, ast.Attribute)
            and n.func.value.attr == "__dict__"
        ):
            return True
    return False


def _collect_reflective_mutated_fields(
    py_units: Sequence[SourceUnit],
) -> tuple[frozenset[str], bool]:
    fields: set[str] = set()
    wildcard = False
    for unit in py_units:
        wildcard = wildcard or _has_dict_dunder_mutation(unit)
        for call in unit.calls:
            matched, attr_name = _reflective_attr_arg(call, unit.bindings.sym_aliases)
            if matched and attr_name is None:
                wildcard = True
            elif matched and attr_name is not None:
                fields.add(attr_name)
    return frozenset(fields), wildcard


def _refresh_unit_local_scalars(u: SourceUnit, ctx: _pye.ModuleSmtContext) -> None:
    mut_g = _pir.collect_mutable_module_globals(u.tree)
    for stmt in u.tree.body:
        if isinstance(stmt, ast.TypeAlias) and stmt.name.id not in ctx.type_aliases:
            if (sp := _pye.resolve_py_type_spec(stmt.value, ctx.type_aliases)) is not None:
                ctx.type_aliases[stmt.name.id] = sp
                ctx.local_type_aliases.add(stmt.name.id)
        elif (
            isinstance(stmt, ast.FunctionDef)
            and stmt.returns is not None
            and _pir.is_pure_total_uf_body(stmt, mut_g, frozenset(ctx.total_fn_sorts))
        ):
            rt = dotted_expr_name(stmt.returns).rsplit(".", maxsplit=1)[-1]
            sp = ctx.type_aliases.get(rt) or _ir.BUILTIN_PYTHON_TYPE_SPECS.get(rt)
            if sp is not None and sp.sort in {_ir.SmtSort.BOOL, _ir.SmtSort.STRING}:
                ctx.total_fn_sorts[stmt.name] = sp.sort
                ctx.total_fn_arities[stmt.name] = len(stmt.args.posonlyargs) + len(stmt.args.args)


def _copy_prefixed_consts(
    local_nm: str, target: str, const_exp: Mapping[str, _ir.SmtExpr], ctx: _pye.ModuleSmtContext
) -> None:
    pfx = f"{target}."
    for c_k, c_v in const_exp.items():
        if c_k.startswith(pfx):
            ctx.constants.setdefault(f"{local_nm}.{c_k[len(pfx) :]}", c_v)


def _import_unit_scalars(
    u: SourceUnit,
    ctx: _pye.ModuleSmtContext,
    alias_exp: Mapping[str, _ir.TypeBoundSpec],
    const_exp: Mapping[str, _ir.SmtExpr],
    uf_exp: Mapping[str, tuple[_ir.SmtSort, int]],
    fcfg_exp: frozenset[str],
) -> None:
    for local_nm, target in u.bindings.sym_aliases.items():
        if target in alias_exp and local_nm not in ctx.type_aliases:
            ctx.type_aliases[local_nm] = alias_exp[target]
            _copy_prefixed_consts(local_nm, target, const_exp, ctx)
        if target in const_exp:
            ctx.constants.setdefault(local_nm, const_exp[target])
        if target in uf_exp:
            ctx.total_fn_sorts.setdefault(local_nm, uf_exp[target][0])
            ctx.total_fn_arities.setdefault(local_nm, uf_exp[target][1])
        if target in fcfg_exp:
            ctx.frozen_configs.add(local_nm)
    _refresh_unit_local_scalars(u, ctx)


def _propagate_py_scalar_exports(
    py_units: Sequence[SourceUnit], mod_ctxs: Mapping[str, _pye.ModuleSmtContext]
) -> None:
    alias_exp: dict[str, _ir.TypeBoundSpec] = {}
    const_exp: dict[str, _ir.SmtExpr] = {}
    uf_exp: dict[str, tuple[_ir.SmtSort, int]] = {}
    fcfg_exp: set[str] = set()
    for u in py_units:
        if u.module_name:
            ctx, pfx = mod_ctxs[u.file_path], f"{u.module_name}."
            alias_exp.update({f"{pfx}{k}": v for k, v in ctx.type_aliases.items()})
            const_exp.update({f"{pfx}{k}": v for k, v in ctx.constants.items()})
            uf_exp.update(
                {
                    f"{pfx}{k}": (sv, ctx.total_fn_arities[k])
                    for k, sv in ctx.total_fn_sorts.items()
                    if k in ctx.total_fn_arities
                }
            )
            fcfg_exp.update(f"{pfx}{fc}" for fc in ctx.frozen_configs)
    frozen_fcfg = frozenset(fcfg_exp)
    for u in py_units:
        _import_unit_scalars(u, mod_ctxs[u.file_path], alias_exp, const_exp, uf_exp, frozen_fcfg)


def _extract_lineage_model(
    cls_n: ast.ClassDef,
    lin_entry: tuple[tuple[tuple[SourceUnit, ast.ClassDef, _pye.ModuleSmtContext], ...], bool]
    | None,
    refl_fields: frozenset[str],
    wildcard: bool,
) -> _pye.ModelClassSpec | None:
    if lin_entry is None or wildcard or lin_entry[1]:
        return None
    frozen = False
    for _, anc_cls, anc_ctx in lin_entry[0]:
        verdict = _pye.classify_cls_frozen_mode(anc_cls, anc_ctx.frozen_configs)
        if verdict is False:
            return None
        frozen = frozen or (verdict is True)
    if not frozen:
        return None
    merged: dict[str, _pye.ModelFieldSpec] = {}
    for _, anc_cls, anc_ctx in lin_entry[0]:
        for st in anc_cls.body:
            if (fs := _pye.extract_model_field_spec(st, anc_ctx)) is not None:
                merged[fs.name] = fs
    return (
        _pye.ModelClassSpec(name=cls_n.name, fields=merged)
        if (merged and not (frozenset(merged) & refl_fields))
        else None
    )


def _import_exported_models(
    u: SourceUnit, u_ctx: _pye.ModuleSmtContext, exported: Mapping[str, _pye.ModelClassSpec]
) -> None:
    for local_nm, target in u.bindings.sym_aliases.items():
        if target in exported:
            u_ctx.models.setdefault(local_nm, exported[target])
    for stmt in u.tree.body:
        for nm, cands in _pir.extract_stmt_cls_alias_specs(u, stmt):
            if (hit := next((exported[c] for c in cands if c in exported), None)) is not None:
                u_ctx.models.setdefault(nm, hit)


def _propagate_py_model_exports(
    py_units: Sequence[SourceUnit],
    mod_ctxs: Mapping[str, _pye.ModuleSmtContext],
    lineages: Mapping[
        int, tuple[tuple[tuple[SourceUnit, ast.ClassDef, _pye.ModuleSmtContext], ...], bool]
    ],
    refl_fields: frozenset[str],
    wildcard: bool,
) -> None:
    exported: dict[str, _pye.ModelClassSpec] = {}
    for u in py_units:
        u_ctx = mod_ctxs[u.file_path]
        for cls_n in u.classes:
            if ms := _extract_lineage_model(cls_n, lineages.get(id(cls_n)), refl_fields, wildcard):
                u_ctx.models[cls_n.name] = ms
                exported[f"{u.file_path}::{cls_n.name}"] = ms
                if u.module_name:
                    exported[f"{u.module_name}.{cls_n.name}"] = ms
    for u in py_units:
        _import_exported_models(u, mod_ctxs[u.file_path], exported)


@_g.jezz_callable
def enrich_py_workspace_models(
    py_units: Annotated[Sequence[SourceUnit], Field(max_length=100_000)],
    mod_ctxs: Annotated[Mapping[str, _pye.ModuleSmtContext], _g.InstanceGuard(Mapping)],
    lineages: Annotated[
        Mapping[
            int, tuple[tuple[tuple[SourceUnit, ast.ClassDef, _pye.ModuleSmtContext], ...], bool]
        ],
        _g.InstanceGuard(Mapping),
    ],
) -> None:
    """Propagate cross-module aliases, transitive frozen records, and reflective mutation guards."""
    refl_fields, wildcard = _collect_reflective_mutated_fields(py_units)
    for ctx in mod_ctxs.values():
        ctx.models.clear()
        if not wildcard:
            ctx.models.update(
                {
                    k: v
                    for k, v in _pye.BUILTIN_MODEL_SPECS.items()
                    if not (frozenset(v.fields) & refl_fields)
                }
            )
    budget = _g.LoopBudget(max_steps=12)
    for _ in range(4):
        budget.tick()
        _propagate_py_scalar_exports(py_units, mod_ctxs)
    for _ in range(4):
        budget.tick()
        _propagate_py_model_exports(py_units, mod_ctxs, lineages, refl_fields, wildcard)


@dataclass(frozen=True)
class PolyRecordField:
    """Scalar or nested-record field entry in a TypeScript, Rust, or Go record definition."""

    name: str
    spec: _ir.TypeBoundSpec | None = None
    nested_type: str = ""


@dataclass(frozen=True)
class PolyRecordSpec:
    """Closed record schema with language-specific static immutability classification."""

    name: str
    language: _pir.SupportedLanguage
    fields: Mapping[str, PolyRecordField]
    is_readonly_type: bool = True


@dataclass(frozen=True)
class PolyWorkspaceRecords:
    """Indexed TypeScript, Rust, and Go record schemas across a workspace."""

    by_lang_name: Mapping[tuple[_pir.SupportedLanguage, str], PolyRecordSpec] = MappingProxyType({})


def _matches_target_prefix(raw: str, param_name: str) -> bool:
    cleaned = raw.strip().lstrip("(").rstrip(")").strip()
    return cleaned == param_name or cleaned.startswith(f"{param_name}.")


def _is_ts_or_rs_param_mutated(body_node: ts.Node | None, param_name: str) -> bool:
    if body_node is None:
        return False
    asg_t = {"assignment_expression", "augmented_assignment_expression", "compound_assignment_expr"}
    for n in iter_cst_nodes(body_node):
        tgt = (
            n.child_by_field_name("left")
            if n.type in asg_t
            else (n.child_by_field_name("argument") if n.type == "update_expression" else None)
        )
        if tgt is not None and _matches_target_prefix(node_text(tgt), param_name):
            return True
    return False


def _extract_rs_mut_param_names(fn_cst_node: ts.Node | None) -> frozenset[str]:
    p_list = fn_cst_node.child_by_field_name("parameters") if fn_cst_node is not None else None
    muts: set[str] = set()
    for p_node in p_list.named_children if p_list is not None else ():
        if (pat := p_node.child_by_field_name("pattern")) is not None:
            txt = node_text(pat).strip()
            if pat.type == "mut_pattern" or txt.startswith("mut "):
                muts.add(txt.replace("mut ", "").strip().lstrip("&"))
    return frozenset(muts)


def _go_node_mutates_param(n: ts.Node, param_name: str) -> bool:
    if n.type in {"assignment_statement", "short_var_declaration"}:
        lhs = n.child_by_field_name("left")
        return bool(
            lhs
            and any(_matches_target_prefix(node_text(c), param_name) for c in lhs.named_children)
        )
    if n.type in {"inc_statement", "dec_statement"} and n.named_children:
        return _matches_target_prefix(node_text(n.named_children[0]), param_name)
    if n.type == "unary_expression" and node_text(n).lstrip().startswith("&"):
        op = n.child_by_field_name("operand")
        return op is not None and _matches_target_prefix(node_text(op), param_name)
    return False


def _resolve_ts_immutable_record(
    raw_t: str, param_name: str, body_node: ts.Node | None, records: PolyWorkspaceRecords
) -> PolyRecordSpec | None:
    if _is_ts_or_rs_param_mutated(body_node, param_name):
        return None
    lang = _pir.SupportedLanguage.TYPESCRIPT
    if (ro_m := TS_READONLY_WRAP_RE.match(raw_t)) is not None:
        return records.by_lang_name.get((lang, ro_m.group(1)))
    rec = records.by_lang_name.get((lang, raw_t))
    return rec if (rec is not None and rec.is_readonly_type) else None


def _resolve_rs_immutable_record(
    raw_t: str,
    param_name: str,
    fn_cst_node: ts.Node | None,
    body_node: ts.Node | None,
    records: PolyWorkspaceRecords,
) -> PolyRecordSpec | None:
    if (
        param_name in _extract_rs_mut_param_names(fn_cst_node)
        or raw_t.startswith(("&mut", "*"))
        or "mut " in raw_t
        or _is_ts_or_rs_param_mutated(body_node, param_name)
    ):
        return None
    ref_m = _RS_SHARED_REF_RE.match(raw_t)
    return records.by_lang_name.get(
        (_pir.SupportedLanguage.RUST, ref_m.group(1).strip() if ref_m else raw_t)
    )


def _resolve_immutable_poly_record(
    language: _pir.SupportedLanguage,
    param: _pir.PolyglotParam,
    fn_cst_node: ts.Node | None,
    body_node: ts.Node | None,
    records: PolyWorkspaceRecords,
) -> PolyRecordSpec | None:
    raw_t = param.type_text.strip().removeprefix(":").strip()
    if not raw_t:
        return None
    if language == _pir.SupportedLanguage.TYPESCRIPT:
        return _resolve_ts_immutable_record(raw_t, param.name, body_node, records)
    if language == _pir.SupportedLanguage.RUST:
        return _resolve_rs_immutable_record(raw_t, param.name, fn_cst_node, body_node, records)
    if language == _pir.SupportedLanguage.GO:
        escaped = body_node is not None and any(
            _go_node_mutates_param(n, param.name) for n in iter_cst_nodes(body_node)
        )
        bad = raw_t.startswith(("*", "[", "map[", "chan ", "func(")) or escaped
        return (
            None if bad else records.by_lang_name.get((language, raw_t.rsplit(".", maxsplit=1)[-1]))
        )
    return None


@dataclass
class _PolyFieldAcc:
    sym_vars: list[_ir.SymbolicVar] = field(default_factory=list)
    var_sorts: dict[str, _ir.SmtSort] = field(default_factory=dict)
    pres: list[_ir.SmtExpr] = field(default_factory=list)
    rewrites: dict[str, str] = field(default_factory=dict)


def _project_poly_record_fields(
    var_prefix: str,
    dot_prefix: str,
    rec: PolyRecordSpec,
    records: PolyWorkspaceRecords,
    remaining_depth: int,
    acc: _PolyFieldAcc,
) -> bool:
    if remaining_depth <= 0:
        return False
    for fname, fentry in rec.fields.items():
        vname, dkey = f"{var_prefix}__{fname}", f"{dot_prefix}.{fname}"
        if fentry.spec is not None:
            acc.sym_vars.append(_ir.SymbolicVar(name=vname, sort=fentry.spec.sort))
            acc.var_sorts[vname] = fentry.spec.sort
            acc.pres.extend(_ir.build_bound_exprs(vname, fentry.spec))
            acc.rewrites[dkey] = vname
            continue
        sub = (
            records.by_lang_name.get((rec.language, fentry.nested_type))
            if fentry.nested_type
            else None
        )
        if sub is None or (
            rec.language == _pir.SupportedLanguage.TYPESCRIPT and not sub.is_readonly_type
        ):
            return False
        if not _project_poly_record_fields(
            vname, dkey, sub, records, decrement_projection_depth(remaining_depth), acc
        ):
            return False
    return True


@_g.jezz_callable
def collect_immutable_poly_record_param(
    language: _pir.SupportedLanguage,
    param: Annotated[_pir.PolyglotParam, _g.InstanceGuard(_pir.PolyglotParam)],
    fn_cst_node: Annotated[ts.Node, _g.InstanceGuard(ts.Node)] | None,
    body_node: Annotated[ts.Node, _g.InstanceGuard(ts.Node)] | None,
    records: Annotated[PolyWorkspaceRecords, _g.InstanceGuard(PolyWorkspaceRecords)],
) -> tuple[list[_ir.SymbolicVar], dict[str, _ir.SmtSort], list[_ir.SmtExpr], dict[str, str]] | None:
    """Project an immutable TS, Rust, or Go record parameter into bounded scalar variables."""
    rec = _resolve_immutable_poly_record(language, param, fn_cst_node, body_node, records)
    acc = _PolyFieldAcc()
    ok = rec is not None and _project_poly_record_fields(
        param.name, param.name, rec, records, 3, acc
    )
    return (acc.sym_vars, acc.var_sorts, acc.pres, acc.rewrites) if (ok and acc.sym_vars) else None


@dataclass(frozen=True)
class CalleeContractSummary:
    """Independently PROVED_DEDUCTIVE lower-stratum callee summary eligible for call sites."""

    obligation_id: str
    symbol: str
    language: _pir.SupportedLanguage
    param_names: tuple[str, ...]
    param_sorts: tuple[_ir.SmtSort, ...]
    defaults: Mapping[str, _ir.SmtExpr]
    return_sort: _ir.SmtSort | None
    return_model_name: str
    return_field_sorts: Mapping[str, _ir.SmtSort]
    obligation: _ir.ContractObligation


@dataclass(frozen=True)
class LoweredSummaryCall:
    """Result of verified call-site postcondition summary instantiation."""

    skolem_expr: _ir.SmtExpr
    return_model_name: str
    field_exprs: Mapping[str, _ir.SmtExpr]
    extra_vars: tuple[_ir.SymbolicVar, ...]
    assume_stmts: tuple[_ir.SmtStmt, ...]
    new_path_facts: tuple[_ir.SmtExpr, ...]
    call_spec: _ir.SummaryCallSpec


def _dag_callees(cur: str, cgraph: Mapping[str, frozenset[str]], cyc: frozenset[str]) -> list[str]:
    return [t for t in sorted(cgraph.get(cur, ())) if t in cgraph and t not in cyc and t != cur]


def _compute_single_stratum(
    root: str,
    call_graph: Mapping[str, frozenset[str]],
    cyclic: frozenset[str],
    strata: dict[str, int],
    budget: _g.LoopBudget,
) -> None:
    stack: list[tuple[str, bool]] = [(root, False)]
    visiting: set[str] = set()
    while stack:
        budget.tick()
        cur, done = stack.pop()
        if cur in strata:
            continue
        if done:
            visiting.discard(cur)
            deps = [strata[t] for t in _dag_callees(cur, call_graph, cyclic) if t in strata]
            strata[cur] = (1 + max(deps)) if deps else 0
            continue
        if cur in visiting:
            strata[cur] = 0
            continue
        visiting.add(cur)
        stack.append((cur, True))
        stack.extend(
            (nxt, False) for nxt in _dag_callees(cur, call_graph, cyclic) if nxt not in strata
        )


def _compute_call_dag_strata(
    call_graph: Mapping[str, frozenset[str]],
) -> tuple[dict[str, int], frozenset[str]]:
    cyclic = frozenset(
        {n for scc in find_tarjan_cycles(call_graph) for n in scc}
        | {n for n, tgts in call_graph.items() if n in tgts}
    )
    strata: dict[str, int] = {}
    budget = _g.LoopBudget(max_steps=max(32, len(call_graph) * 4 + 8))
    for key in sorted(call_graph):
        _compute_single_stratum(key, call_graph, cyclic, strata, budget)
    return strata, cyclic


def _all_preconditions_entailed(
    summary: CalleeContractSummary,
    eval_args: Mapping[str, _ir.SmtExpr],
    premises: tuple[_ir.SmtExpr, ...],
    caller_vars: Sequence[_ir.SymbolicVar],
    entail_budget: _ir.BoundedSolverTimeoutMs,
) -> bool:
    for req in summary.obligation.preconditions:
        if (goal := _ir.subst_smt_vars(req, eval_args)) is None:
            return False
        if isinstance(goal, _ir.SmtConstBool) and goal.value is True:
            continue
        if not prove_entailment_z3(
            premises, goal, caller_vars, summary.language, timeout_ms=entail_budget
        ):
            return False
    return True


def _bind_summary_skolem_outputs(
    summary: CalleeContractSummary,
    sk_name: str,
    extra: list[_ir.SymbolicVar],
    post_map: dict[str, _ir.SmtExpr],
    fact_map: dict[str, _ir.SmtExpr],
) -> tuple[_ir.SmtExpr, dict[str, str], dict[str, _ir.SmtExpr]]:
    if summary.return_sort is not None:
        extra.append(_ir.SymbolicVar(name=sk_name, sort=summary.return_sort))
        sk_expr: _ir.SmtExpr = _ir.SmtVar(name=sk_name, sort=summary.return_sort)
        post_map["result"] = fact_map["result"] = sk_expr
        return sk_expr, {}, {}
    extra.append(_ir.SymbolicVar(name=sk_name, sort=_ir.SmtSort.BOOL))
    sk_fields: dict[str, str] = {}
    field_exprs: dict[str, _ir.SmtExpr] = {}
    for fname, fsort in summary.return_field_sorts.items():
        f_sk = f"{sk_name}__{fname}"[:200]
        extra.append(_ir.SymbolicVar(name=f_sk, sort=fsort))
        f_var = _ir.SmtVar(name=f_sk, sort=fsort)
        sk_fields[fname], field_exprs[fname] = f_sk, f_var
        post_map[f"result__{fname}"] = fact_map[f"result__{fname}"] = f_var
    return _ir.SmtVar(name=sk_name, sort=_ir.SmtSort.BOOL), sk_fields, field_exprs


@dataclass(frozen=True)
class SummaryCallSiteCtx:
    """Caller context for call-site precondition entailment and Skolem variable naming."""

    sym_env: Mapping[str, _ir.SmtExpr]
    premises: tuple[_ir.SmtExpr, ...]
    caller_vars: Sequence[_ir.SymbolicVar]
    step_id: int
    timeout_ms: _ir.BoundedSolverTimeoutMs = 500


@_g.jezz_callable
def instantiate_verified_summary_call(
    summary: Annotated[CalleeContractSummary, _g.InstanceGuard(CalleeContractSummary)],
    raw_arg_exprs: Annotated[Mapping[_g.IdentifierStr, _ir.SmtExpr], Field(max_length=256)],
    site_ctx: Annotated[SummaryCallSiteCtx, _g.InstanceGuard(SummaryCallSiteCtx)],
) -> LoweredSummaryCall | None:
    """Verify ``UNSAT(P_g ∧ Γ ∧ ¬P_f(args))`` and emit Skolemized ``Q_f`` assumptions."""
    ob_f = summary.obligation
    if (
        ob_f.body_stmts is None
        or not ob_f.postconditions
        or any(p not in raw_arg_exprs for p in summary.param_names)
    ):
        return None
    eval_args = {
        p: (_ir.subst_smt_vars(e, site_ctx.sym_env) or e) for p, e in raw_arg_exprs.items()
    }
    budget_ms = clamp_entailment_timeout_ms(site_ctx.timeout_ms)
    if not _all_preconditions_entailed(
        summary, eval_args, site_ctx.premises, site_ctx.caller_vars, budget_ms
    ):
        return None
    step_id = site_ctx.step_id
    sk_name = f"__sum_{step_id}_{re.sub(r'[^A-Za-z0-9_]', '_', summary.symbol)[:40]}"
    r_name = f"__sumr_{step_id}"
    extra: list[_ir.SymbolicVar] = [_ir.SymbolicVar(name=r_name, sort=_ir.SmtSort.BOOL)]
    stmts: list[_ir.SmtStmt] = [_ir.SmtAssume(cond=_ir.SmtVar(name=r_name, sort=_ir.SmtSort.BOOL))]
    sc_args: dict[str, _ir.SmtExpr] = {}
    for idx, (pname, psort) in enumerate(
        zip(summary.param_names, summary.param_sorts, strict=True)
    ):
        a_name = f"__suma_{step_id}_{idx}"
        extra.append(_ir.SymbolicVar(name=a_name, sort=psort))
        a_var = _ir.SmtVar(name=a_name, sort=psort)
        stmts.append(
            _ir.SmtAssume(
                cond=_ir.SmtBinary(op=_ir.SmtBinaryOp.EQ, left=a_var, right=raw_arg_exprs[pname])
            )
        )
        sc_args[pname] = a_var
    post_map, fact_map = dict(raw_arg_exprs), dict(eval_args)
    sk_expr, sk_fields, field_exprs = _bind_summary_skolem_outputs(
        summary, sk_name, extra, post_map, fact_map
    )
    facts = [
        qf for qe in ob_f.postconditions if (qf := _ir.subst_smt_vars(qe, fact_map)) is not None
    ]
    stmts.extend(
        _ir.SmtAssume(cond=qs)
        for qe in ob_f.postconditions
        if (qs := _ir.subst_smt_vars(qe, post_map)) is not None
    )
    spec = _ir.SummaryCallSpec(
        call_id=step_id,
        reach_var=r_name,
        skolem_var=sk_name,
        skolem_fields=sk_fields,
        arg_bindings=sc_args,
        callee_vars=ob_f.variables,
        callee_body_stmts=ob_f.body_stmts,
        callee_nested_calls=ob_f.summary_calls,
    )
    rmod = summary.return_model_name
    return LoweredSummaryCall(
        sk_expr, rmod, field_exprs, tuple(extra), tuple(stmts), tuple(facts), spec
    )


def _propagate_reexported_py_aliases(
    py_units: Sequence[SourceUnit], aliases: dict[str, str]
) -> None:
    for u in py_units:
        for local_nm, target in u.bindings.sym_aliases.items() if u.module_name else ():
            if target in aliases:
                aliases.setdefault(f"{u.module_name}.{local_nm}", aliases[target])


@_g.jezz_callable
def build_py_call_aliases(
    py_units: Annotated[Sequence[SourceUnit], Field(max_length=100_000)],
) -> dict[str, str]:
    """Map Python ``file::qualname`` and ``module.qualname`` lookup keys to ``obligation_id``."""
    aliases: dict[str, str] = {}
    for u in py_units:
        for ctx in u.callables:
            if not ctx.in_type_checking:
                ob_id = f"{u.file_path}::{ctx.qualname}"
                aliases[ob_id] = ob_id
                if u.module_name:
                    aliases[f"{u.module_name}.{ctx.qualname}"] = ob_id
    _propagate_reexported_py_aliases(py_units, aliases)
    _propagate_reexported_py_aliases(py_units, aliases)
    return aliases


@_g.jezz_callable
def build_unit_py_call_aliases(
    unit: Annotated[SourceUnit, _g.InstanceGuard(SourceUnit)],
    global_aliases: Annotated[Mapping[str, str], _g.InstanceGuard(Mapping)],
) -> dict[str, str]:
    """Build per-unit Python call alias table including intra-module callable names."""
    local_map = dict(global_aliases)
    for ctx in unit.callables:
        if not ctx.in_type_checking:
            local_map.setdefault(ctx.qualname, f"{unit.file_path}::{ctx.qualname}")
    return local_map


@_g.jezz_callable
def collect_py_call_targets(
    unit: Annotated[SourceUnit, _g.InstanceGuard(SourceUnit)],
    ctx: Annotated[CallableContext, _g.InstanceGuard(CallableContext)],
    unit_aliases: Annotated[Mapping[str, str], _g.InstanceGuard(Mapping)],
) -> frozenset[str]:
    """Extract outgoing candidate Python workspace ``obligation_id`` edges from ``ctx``."""
    targets: set[str] = set()
    for node in ctx.local_nodes:
        if isinstance(node, ast.Call):
            raw_fn = dotted_expr_name(node.func)
            res_fn = resolve_aliased_dotted_name(node.func, unit.bindings.sym_aliases)
            if (tgt := unit_aliases.get(res_fn) or unit_aliases.get(raw_fn)) is not None:
                targets.add(tgt)
    return frozenset(targets)


@_g.jezz_callable
def build_poly_call_aliases(
    units: Annotated[Sequence[_pir.PolyglotUnit], Field(max_length=100_000)],
) -> dict[str, str]:
    """Map polyglot call lookup keys ``(file::fn, lang:dir::fn, lang::unique_fn)`` to ``ob_id``."""
    by_key: dict[str, str] = {}
    counts: dict[tuple[_pir.SupportedLanguage, str], int] = {}
    unique_cand: dict[tuple[_pir.SupportedLanguage, str], str] = {}
    for u in units:
        if u.is_test_file:
            continue
        p_dir = PurePosixPath(u.file_path).parent.as_posix()
        for fn in u.callables:
            if not (fn.is_test_callable or fn.is_abstract_or_stub):
                ob_id = f"{u.file_path}::{fn.qualname}"
                by_key[ob_id] = by_key[f"{u.language}:{p_dir}::{fn.name}"] = ob_id
                lk = (u.language, fn.name)
                counts[lk], unique_cand[lk] = counts.get(lk, 0) + 1, ob_id
    for (lang, fn_name), cnt in counts.items():
        if cnt == 1:
            by_key[f"{lang}::{fn_name}"] = unique_cand[(lang, fn_name)]
    return by_key


@_g.jezz_callable
def build_unit_poly_call_aliases(
    unit: Annotated[_pir.PolyglotUnit, _g.InstanceGuard(_pir.PolyglotUnit)],
    poly_aliases: Annotated[Mapping[str, str], _g.InstanceGuard(Mapping)],
) -> dict[str, str]:
    """Build per-unit polyglot call alias lookup map from workspace ``poly_aliases``."""
    p_dir = PurePosixPath(unit.file_path).parent.as_posix()
    local_map: dict[str, str] = {}
    for key, ob_id in poly_aliases.items():
        if key.startswith(f"{unit.language}::"):
            local_map.setdefault(key.split("::", maxsplit=1)[1], ob_id)
    for key, ob_id in poly_aliases.items():
        if key.startswith(f"{unit.language}:{p_dir}::"):
            local_map[key.split("::", maxsplit=1)[1]] = ob_id
    for fn in unit.callables:
        ob_id = f"{unit.file_path}::{fn.qualname}"
        if ob_id in poly_aliases:
            local_map[fn.name] = ob_id
    return local_map


def _expand_needed_ids(roots: frozenset[str], full_graph: Mapping[str, frozenset[str]]) -> set[str]:
    seen = set(roots & full_graph.keys())
    stack = list(seen)
    budget = _g.LoopBudget(max_steps=max(32, len(full_graph) * 4 + 8))
    while stack:
        budget.tick()
        for nxt in full_graph.get(stack.pop(), frozenset()):
            if nxt in full_graph and nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def _can_relower_caller(
    level: int,
    ob: _ir.ContractObligation,
    callees: frozenset[str],
    avail: Mapping[str, CalleeContractSummary],
) -> bool:
    return (
        level > 0
        and not ob.is_schema_obligation
        and not ob.has_opaque_postcondition
        and ob.opaque_reason != "Precondition uses opaque helper; callable unproved."
        and bool(callees & avail.keys())
    )


@dataclass(frozen=True)
class ModularStrataPlan:
    """Initial obligation map, call-dependency graph, and re-lowering callbacks."""

    initial_obs: Mapping[str, _ir.ContractObligation]
    call_graph: Mapping[str, frozenset[str]]
    summary_builder: Callable[[_ir.ContractObligation], CalleeContractSummary | None]
    relower_caller: Callable[
        [str, _ir.ContractObligation, Mapping[str, CalleeContractSummary]], _ir.ContractObligation
    ]


def _discharge_stratum_item(
    ob_id: str,
    level: int,
    plan: ModularStrataPlan,
    callees: frozenset[str],
    avail: Mapping[str, CalleeContractSummary],
    args: tuple[frozenset[str], _ir.BoundedSolverTimeoutMs, Callable[[], float]],
) -> tuple[_ir.ObligationProofResult, CalleeContractSummary | None]:
    cyclic, timeout_ms, clock = args
    ob = plan.initial_obs[ob_id]
    if _can_relower_caller(level, ob, callees, avail):
        cand = plan.relower_caller(ob_id, ob, avail)
        ob = cand if cand.body_stmts is not None else ob
    res = discharge_obligation(ob, timeout_ms=timeout_ms, clock=clock)
    eligible = (
        res.status == _ir.ContractProofStatus.PROVED_DEDUCTIVE
        and ob_id not in cyclic
        and bool(ob.postconditions)
        and ob.body_stmts is not None
    )
    return res, (plan.summary_builder(ob) if eligible else None)


@_g.jezz_callable
def discharge_modular_strata(
    plan: Annotated[ModularStrataPlan, _g.InstanceGuard(ModularStrataPlan)],
    *,
    needed_ids: Annotated[frozenset[str], _g.InstanceGuard(frozenset)] | None = None,
    timeout_ms: _ir.BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> tuple[_ir.ObligationProofResult, ...]:
    """Discharge obligations in topological Tarjan DAG strata with verified callee summaries."""
    full_graph = {k: plan.call_graph.get(k, frozenset()) for k in plan.initial_obs}
    strata, cyclic = _compute_call_dag_strata(full_graph)
    active = _expand_needed_ids(needed_ids, full_graph) if needed_ids else set(plan.initial_obs)
    by_level: dict[int, list[str]] = {}
    for ob_id in active:
        by_level.setdefault(strata.get(ob_id, 0), []).append(ob_id)
    proved_summaries: dict[str, CalleeContractSummary] = {}
    results_by_id: dict[str, _ir.ObligationProofResult] = {}
    for level in sorted(by_level):
        avail = MappingProxyType(dict(proved_summaries))
        for ob_id in sorted(by_level[level]):
            res, summary = _discharge_stratum_item(
                ob_id, level, plan, full_graph[ob_id], avail, (cyclic, timeout_ms, clock)
            )
            results_by_id[ob_id] = res
            if summary is not None:
                proved_summaries[ob_id] = summary
    out_keys = (
        sorted(needed_ids & results_by_id.keys())
        if needed_ids is not None
        else sorted(results_by_id)
    )
    return tuple(results_by_id[k] for k in out_keys)
