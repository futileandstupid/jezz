"""Polyglot AST/CST -> Z3 symbolic contract verification compartment (Track 27)."""

import ast
import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Final, Self

import icontract
from pydantic import BaseModel, Field, model_validator

from jezz.codes.ast_utils import (
    CallableContext,
    CommentToken,
    GuardedSourceUnit,
    SourceUnit,
    dotted_expr_name,
    resolve_aliased_dotted_name,
)
from jezz.codes.permits import SealDigestStr
from jezz.codes.polyglot_ir import (
    ExternalAttrMutations,
    InspectedUnit,
    SharedContractSpec,
    SupportedLanguage,
    build_workspace_shared_contracts,
    class_has_self_mutator,
    classify_py_decorators,
    collect_external_attr_mutations,
    collect_unit_shared_contracts,
    extract_init_self_assigns,
)
from jezz.codes.smt.ir import (
    SMT_SCHEMA_VERSION,
    BoundedSolverTimeoutMs,
    ContractObligation,
    ContractProofStatus,
    ObligationProofResult,
    PureHelperSpec,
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
    infer_smt_expr_sort,
    to_bool_smt_expr,
)
from jezz.codes.smt.solver import clamp_solver_timeout_ms, discharge_obligation
from jezz.codes.smt.vcgen import extract_polyglot_unit_obligations
from jezz.codes.smt.vcgen_py import (
    LoweredPyCallableFrame,
    build_py_module_smt_context,
    lower_py_callable_frame,
    lower_py_contract_lambda,
    lower_py_expr_with_fields,
    parse_contract_directive_expr,
)
from jezz.codes.smt.vcgen_py_ext import (
    ModuleSmtContext,
    collect_py_callable_params,
    extract_comment_directives,
    extract_leading_raise_preconditions,
    extract_pydantic_schema_obligation,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    IdentifierStr,
    LoopBudget,
    NonNegativeInt,
    SourceCodeText,
    jezz_callable,
)


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


_DBC_ROOT_MARKERS: Final[frozenset[str]] = _words("DBC icontract.DBC DBCMeta icontract.DBCMeta")
_KNOWN_NON_DBC_BASES: Final[frozenset[str]] = _words(
    "object builtins.object BaseModel pydantic.BaseModel Enum enum.Enum StrEnum enum.StrEnum "
    "IntEnum enum.IntEnum Flag enum.Flag IntFlag enum.IntFlag Protocol typing.Protocol "
    "typing_extensions.Protocol ABC abc.ABC Generic typing.Generic Exception BaseException "
    "RuntimeError ValueError TypeError LookupError KeyError IndexError OSError ArithmeticError "
    "NodeVisitor ast.NodeVisitor NodeTransformer ast.NodeTransformer MetaPathFinder "
    "importlib.abc.MetaPathFinder Model pydantic_ai.models.Model WrapperModel "
    "pydantic_ai.models.wrapper.WrapperModel BaseNode pydantic_graph.BaseNode "
    "pydantic_graph.nodes.BaseNode"
)


@icontract.ensure(lambda result: result.startswith("sha256:") and len(result) == 71)
@jezz_callable
def compute_smt_proof_digest(
    results: Annotated[Sequence[ObligationProofResult], Field(max_length=50_000)],
) -> SealDigestStr:
    """Compute canonical SHA-256 commitment over sorted ``(obligation_id, status)`` pairs."""
    ordered = sorted(results, key=lambda item: item.obligation_id)
    payload = "\x00".join(f"{item.obligation_id}:{item.status.value}" for item in ordered)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SmtProofReport(BaseModel):
    """Whole-workspace or scoped polyglot Z3 contract verification ledger."""

    model_config = STRICT_FROZEN_CONFIG

    schema_version: IdentifierStr = SMT_SCHEMA_VERSION
    total_obligations: NonNegativeInt
    proved_deductive_count: NonNegativeInt
    schema_non_vacuous_count: NonNegativeInt = 0
    unproved_opaque_count: NonNegativeInt = 0
    vacuous_count: NonNegativeInt
    counterexample_count: NonNegativeInt
    has_failures: bool
    proof_digest: SealDigestStr
    results: Annotated[
        tuple[ObligationProofResult, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=50_000),
    ] = ()

    @model_validator(mode="after")
    def _validate_counts_and_digest(self) -> Self:
        expected_total = (
            self.proved_deductive_count
            + self.schema_non_vacuous_count
            + self.unproved_opaque_count
            + self.vacuous_count
            + self.counterexample_count
        )
        if self.total_obligations != len(self.results) or self.total_obligations != expected_total:
            msg = "SmtProofReport summary counts do not match results tuple cardinality."
            raise ValueError(msg)
        if self.has_failures != ((self.vacuous_count + self.counterexample_count) > 0):
            msg = "SmtProofReport.has_failures contradicts vacuous/counterexample counts."
            raise ValueError(msg)
        if self.proof_digest != compute_smt_proof_digest(self.results):
            msg = "SmtProofReport.proof_digest mismatches canonical SHA-256 obligation digest."
            raise ValueError(msg)
        return self

    @property
    def all_callables_proved_deductively(self) -> bool:
        """Return True iff >= 1 callable proved deductively, 0 failures, and 0 opaque callables."""
        return (
            not self.has_failures
            and self.unproved_opaque_count == 0
            and self.proved_deductive_count >= 1
        )

    @jezz_callable
    def to_markdown(self) -> SourceCodeText:
        """Render a structured Markdown summary of polyglot SMT contract obligations."""
        verdict = (
            "FAILED"
            if self.has_failures
            else (
                "VERIFIED_DEDUCTIVE"
                if self.all_callables_proved_deductively
                else "NON_VACUOUS_PARTIAL"
            )
        )
        lines = [
            f"# Polyglot SMT Contract Proof Report (`{verdict}`)",
            f"- **Total Obligations:** `{self.total_obligations}`",
            f"- **Proved Deductive (`UNSAT`):** `{self.proved_deductive_count}`",
            f"- **Schema Domains Non-Vacuous (`SAT`):** `{self.schema_non_vacuous_count}`",
            (
                f"- **Unproved Opaque Callables (`SAT` contract, body unproved):** "
                f"`{self.unproved_opaque_count}`"
            ),
            f"- **Vacuous Contracts (`UNSAT(P)` / `UNSAT(P ∧ Q)`):** `{self.vacuous_count}`",
            f"- **Counterexamples Found (`SAT` witness):** `{self.counterexample_count}`",
            f"- **Proof Digest:** `{self.proof_digest}`",
        ]
        if self.results:
            lines.extend(
                [
                    "",
                    "## Obligation Ledger",
                    "| Symbol | Language | Status | Pre / Post | Detail |",
                    "| :--- | :---: | :---: | :---: | :--- |",
                ]
            )
            for item in self.results[:300]:
                witness = f" Counterexample: `{item.counterexample}`" if item.counterexample else ""
                lines.append(
                    f"| `{item.symbol}` (`{item.file_path}:{item.line}`) | `{item.language}` | "
                    f"**`{item.status.upper()}`** | {item.precondition_count}/"
                    f"{item.postcondition_count} | {item.detail}{witness} |"
                )
        return "\n".join(lines)


@jezz_callable
def prove_obligations(
    obligations: Annotated[Sequence[ContractObligation], Field(max_length=50_000)],
    *,
    timeout_ms: BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> SmtProofReport:
    """Discharge all ``obligations`` deterministically and seal an ``SmtProofReport``."""
    ordered = sorted(obligations, key=lambda item: item.obligation_id)
    results = tuple(discharge_obligation(ob, timeout_ms=timeout_ms, clock=clock) for ob in ordered)
    proved = sum(1 for r in results if r.status == ContractProofStatus.PROVED_DEDUCTIVE)
    schemas = sum(1 for r in results if r.status == ContractProofStatus.SCHEMA_NON_VACUOUS)
    unproved = sum(1 for r in results if r.status == ContractProofStatus.UNPROVED_OPAQUE)
    vacuous = sum(1 for r in results if r.status == ContractProofStatus.VACUOUS_CONTRACT)
    cex = sum(1 for r in results if r.status == ContractProofStatus.COUNTEREXAMPLE_FOUND)
    return SmtProofReport(
        total_obligations=len(results),
        proved_deductive_count=proved,
        schema_non_vacuous_count=schemas,
        unproved_opaque_count=unproved,
        vacuous_count=vacuous,
        counterexample_count=cex,
        has_failures=(vacuous + cex) > 0,
        proof_digest=compute_smt_proof_digest(results),
        results=results,
    )


@dataclass(frozen=True)
class _ClsRecord:
    key: str
    unit: SourceUnit
    cls_node: ast.ClassDef
    mod_ctx: ModuleSmtContext
    methods: Mapping[str, CallableContext]


@dataclass(frozen=True)
class _ResolvedHierarchy:
    lineage: tuple[_ClsRecord, ...]
    is_dbc: bool
    has_unresolved_base: bool


@dataclass(frozen=True)
class _PyWorkspaceRegistry:
    mod_ctxs: Mapping[str, ModuleSmtContext]
    by_key: Mapping[str, _ClsRecord]
    by_cls_id: Mapping[int, _ResolvedHierarchy]
    ext_muts: ExternalAttrMutations


def _lookup_parent_record(
    raw: str,
    resolved: str,
    current: _ClsRecord,
    by_key: Mapping[str, _ClsRecord],
) -> _ClsRecord | None:
    same_file_key = f"{current.unit.file_path}::{raw}"
    is_imported = raw in current.unit.bindings.sym_aliases
    candidates = (
        (resolved,)
        if is_imported
        else (same_file_key, resolved, f"{current.unit.module_name}.{raw}")
    )
    for cand in candidates:
        rec = by_key.get(cand)
        if rec is not None and rec.cls_node is not current.cls_node:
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
    rec: _ClsRecord,
    by_key: Mapping[str, _ClsRecord],
) -> tuple[list[_ClsRecord], bool, bool]:
    parents: list[_ClsRecord] = []
    direct_dbc, unresolved = _inspect_cls_metaclass(rec)
    for base_expr in rec.cls_node.bases:
        tgt = base_expr.value if isinstance(base_expr, ast.Subscript) else base_expr
        raw = dotted_expr_name(tgt)
        resolved = resolve_aliased_dotted_name(tgt, rec.unit.bindings.sym_aliases)
        if resolved in _DBC_ROOT_MARKERS or raw in _DBC_ROOT_MARKERS:
            direct_dbc = True
            continue
        parent = _lookup_parent_record(raw, resolved, rec, by_key)
        if parent is not None:
            parents.append(parent)
            continue
        is_known = resolved in _KNOWN_NON_DBC_BASES or (
            raw in _KNOWN_NON_DBC_BASES and "." not in resolved
        )
        unresolved = unresolved or (not is_known)
    return parents, direct_dbc, unresolved


def _resolve_cls_hierarchy(
    rec: _ClsRecord,
    by_key: Mapping[str, _ClsRecord],
) -> _ResolvedHierarchy:
    lineage: list[_ClsRecord] = []
    visited: set[str] = set()
    stack: list[tuple[_ClsRecord, bool]] = [(rec, False)]
    is_dbc = False
    unresolved = False
    budget = LoopBudget(max_steps=128)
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
        is_dbc = is_dbc or d_dbc
        unresolved = unresolved or d_unres
        stack.append((cur, True))
        for p_rec in reversed(parents):
            if p_rec.key not in visited:
                stack.append((p_rec, False))
    return _ResolvedHierarchy(
        lineage=tuple(lineage),
        is_dbc=is_dbc,
        has_unresolved_base=unresolved,
    )


def _bind_unique_cls_key(
    by_key: dict[str, _ClsRecord],
    seen_keys: set[str],
    key: str,
    target: _ClsRecord | None,
) -> None:
    if key in seen_keys:
        by_key.pop(key, None)
        return
    seen_keys.add(key)
    if target is not None:
        by_key[key] = target


def _extract_import_cls_specs(
    unit: SourceUnit, stmt: ast.ImportFrom
) -> list[tuple[str, tuple[str, ...]]]:
    out: list[tuple[str, tuple[str, ...]]] = []
    for it in stmt.names:
        if it.name != "*":
            nm = it.asname or it.name
            res = unit.bindings.sym_aliases.get(nm, "")
            out.append((nm, (res,) if res else ()))
    return out


def _extract_stmt_cls_alias_specs(
    unit: SourceUnit, stmt: ast.stmt
) -> list[tuple[str, tuple[str, ...]]]:
    if isinstance(stmt, ast.ImportFrom):
        return _extract_import_cls_specs(unit, stmt)
    val: ast.expr | None = None
    if isinstance(stmt, ast.Assign):
        lhs_names, val = [t.id for t in stmt.targets if isinstance(t, ast.Name)], stmt.value
    elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        lhs_names, val = [stmt.target.id], stmt.value
    else:
        return []
    if not lhs_names or val is None:
        return []
    cands: tuple[str, ...] = ()
    if isinstance(val, ast.Name | ast.Attribute):
        r_res = resolve_aliased_dotted_name(val, unit.bindings.sym_aliases)
        r_raw = dotted_expr_name(val)
        cands = (f"{unit.file_path}::{r_raw}", r_res, f"{unit.module_name}.{r_raw}")
    return [(nm, cands) for nm in lhs_names]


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
    py_units: Sequence[SourceUnit], by_key: dict[str, _ClsRecord], seen_keys: set[str]
) -> tuple[list[tuple[str, tuple[str, ...]]], set[str]]:
    entries: list[tuple[str, tuple[str, ...]]] = []
    ambig: set[str] = set()
    for unit in py_units:
        for stmt in unit.tree.body:
            for nm, cands in _extract_stmt_cls_alias_specs(unit, stmt):
                fk = f"{unit.file_path}::{nm}"
                _record_cls_alias_entry(fk, cands, by_key, seen_keys, ambig, entries)
                if unit.module_name:
                    mk = f"{unit.module_name}.{nm}"
                    _record_cls_alias_entry(mk, cands, by_key, seen_keys, ambig, entries)
    return entries, ambig


def _register_module_cls_aliases(
    py_units: Sequence[SourceUnit], by_key: dict[str, _ClsRecord], seen_keys: set[str]
) -> None:
    entries, ambig = _collect_cls_alias_entries(py_units, by_key, seen_keys)
    for _ in range(3):
        for lk, cands in entries:
            if lk not in ambig and (tgt := next((by_key[c] for c in cands if c in by_key), None)):
                by_key[lk] = tgt


def _index_unit_classes(
    unit: SourceUnit,
    m_ctx: ModuleSmtContext,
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


def _build_py_workspace_registry(py_units: Sequence[SourceUnit]) -> _PyWorkspaceRegistry:
    non_test = [u for u in py_units if not u.is_test_file]
    mod_ctxs = {u.file_path: build_py_module_smt_context(u) for u in non_test}
    by_key: dict[str, _ClsRecord] = {}
    seen_keys: set[str] = set()
    all_recs: list[_ClsRecord] = []
    nested_ids: set[int] = set()
    for unit in non_test:
        _index_unit_classes(unit, mod_ctxs[unit.file_path], by_key, seen_keys, all_recs, nested_ids)
    _register_module_cls_aliases(non_test, by_key, seen_keys)
    by_cls_id = {
        id(rec.cls_node): (
            _ResolvedHierarchy(h.lineage, h.is_dbc, True)
            if (id(rec.cls_node) in nested_ids and rec.cls_node.bases)
            else h
        )
        for rec in all_recs
        if (h := _resolve_cls_hierarchy(rec, by_key)) is not None
    }
    return _PyWorkspaceRegistry(
        mod_ctxs=mod_ctxs,
        by_key=by_key,
        by_cls_id=by_cls_id,
        ext_muts=collect_external_attr_mutations(py_units),
    )


def _opaque_py_cls_ob(unit: SourceUnit, cls_node: ast.ClassDef, reason: str) -> ContractObligation:
    return ContractObligation(
        obligation_id=f"{unit.file_path}::{cls_node.name}",
        file_path=unit.file_path,
        line=max(1, cls_node.lineno),
        language=SupportedLanguage.PYTHON,
        symbol=cls_node.name,
        body_stmts=None,
        has_opaque_postcondition=True,
        opaque_reason=reason,
    )


def _lower_py_cls_invariants(
    owned_specs: Sequence[tuple[_ClsRecord, SharedContractSpec]],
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
        le = lower_py_expr_with_fields(
            lam.body,
            var_sorts,
            fmap,
            owner.mod_ctx.constants,
            owner.unit.bindings.sym_aliases,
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
        or class_has_self_mutator(c, allowed_fields)
        for c in related_cls
    )


def _extract_invariant_cls_ob(
    rec: _ClsRecord,
    hier: _ResolvedHierarchy,
    owned_specs: Sequence[tuple[_ClsRecord, SharedContractSpec]],
    reg: _PyWorkspaceRegistry,
) -> ContractObligation:
    init_owner = next((r for r in reversed(hier.lineage) if "__init__" in r.methods), None)
    init_ctx = init_owner.methods["__init__"] if init_owner is not None else None
    assigns = extract_init_self_assigns(init_ctx.node) if init_ctx is not None else None
    if not (init_owner and init_ctx and assigns is not None) or (
        init_ctx.node.args.vararg or init_ctx.node.args.kwarg
    ):
        return _opaque_py_cls_ob(rec.unit, rec.cls_node, "Class invariant needs decidable __init__")
    params = collect_py_callable_params(init_ctx, init_owner.mod_ctx)
    if params.unmodeled:
        msg = f"Constructor arg '{params.unmodeled}' unmodeled."
        return _opaque_py_cls_ob(rec.unit, rec.cls_node, msg)
    c_map, s_al = init_owner.mod_ctx.constants, init_owner.unit.bindings.sym_aliases
    fields: dict[str, SmtExpr] = {}
    for attr, rhs in assigns:
        low = lower_py_expr_with_fields(rhs, params.var_sorts, {}, c_map, s_al)
        if low is None:
            return _opaque_py_cls_ob(rec.unit, rec.cls_node, f"Field 'self.{attr}' opaque.")
        fields[attr] = low
    posts, inv_opaque = _lower_py_cls_invariants(owned_specs, fields, {})
    if not posts:
        return _opaque_py_cls_ob(rec.unit, rec.cls_node, "Invariant outside SMT fragment.")
    g_pres = extract_leading_raise_preconditions(
        init_ctx.node.body,
        lambda n: lower_py_expr_with_fields(n, params.var_sorts, {}, c_map, s_al),
    )
    allowed_fields = frozenset(fields)
    opaque = inv_opaque or _has_lineage_or_ext_mutator(rec, hier, allowed_fields, reg)
    rvars = [
        SymbolicVar(name=f"result__{k}", sort=infer_smt_expr_sort(v)) for k, v in fields.items()
    ]
    return ContractObligation(
        obligation_id=f"{rec.unit.file_path}::{rec.cls_node.name}",
        file_path=rec.unit.file_path,
        line=max(1, rec.cls_node.lineno),
        language=SupportedLanguage.PYTHON,
        symbol=rec.cls_node.name,
        variables=tuple([*params.variables, *rvars]),
        preconditions=tuple([*params.type_pres, *g_pres]),
        postconditions=tuple(posts),
        body_stmts=(SmtReturn(value=SmtConstBool(value=True), fields=fields),),
        has_opaque_postcondition=opaque,
        opaque_reason=(
            "Class fields mutated or escaped internally or externally; "
            "invariant preservation unproved."
            if opaque
            else ""
        ),
    )


@dataclass
class _ContractAcc:
    pres: list[SmtExpr]
    posts: list[SmtExpr]
    has_contract: bool = False
    opaque_pre: bool = False
    opaque_post: bool = False


def _record_contract_expr(acc: _ContractAcc, expr: SmtExpr | None, *, is_req: bool) -> None:
    if expr is None:
        if is_req:
            acc.opaque_pre = True
        else:
            acc.opaque_post = True
        return
    (acc.pres if is_req else acc.posts).append(to_bool_smt_expr(expr, infer_smt_expr_sort(expr)))


def _fold_binary_chain(op: SmtBinaryOp, items: Sequence[SmtExpr]) -> SmtExpr:
    acc = items[0]
    for nxt in items[1:]:
        acc = SmtBinary(op=op, left=acc, right=nxt)
    return acc


def _collect_single_method_specs(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_unit: SourceUnit,
    owner_mod_ctx: ModuleSmtContext,
    frame: LoweredPyCallableFrame,
    helpers: Mapping[str, PureHelperSpec],
    shared_contracts: Mapping[str, SharedContractSpec],
) -> tuple[bool, list[SmtExpr], list[SmtExpr], bool, bool]:
    reqs: list[SmtExpr] = []
    posts: list[SmtExpr] = []
    had_req = False
    op_pre = False
    op_post = False
    specs = classify_py_decorators(fn_node.decorator_list, owner_unit, shared_contracts)
    for kind, lam in specs:
        if kind not in {"require", "ensure"}:
            op_post = True
            continue
        is_req = kind == "require"
        s_al = owner_unit.bindings.sym_aliases
        expr = (
            lower_py_contract_lambda(
                lam.body, frame, owner_mod_ctx, s_al, helpers, is_post=not is_req
            )
            if lam
            else None
        )
        if is_req:
            had_req = True
            if expr is None:
                op_pre = True
            else:
                reqs.append(to_bool_smt_expr(expr, infer_smt_expr_sort(expr)))
        elif expr is None:
            op_post = True
        else:
            posts.append(to_bool_smt_expr(expr, infer_smt_expr_sort(expr)))
    return bool(specs), (reqs if had_req else []), posts, op_pre, op_post


def _extract_method_chain_contracts(
    chain: Sequence[tuple[SourceUnit, ModuleSmtContext, ast.FunctionDef | ast.AsyncFunctionDef]],
    frame: LoweredPyCallableFrame,
    helpers: Mapping[str, PureHelperSpec],
    shared_contracts: Mapping[str, SharedContractSpec],
) -> _ContractAcc:
    acc = _ContractAcc(pres=[], posts=[])
    req_groups: list[list[SmtExpr]] = []
    unguarded_anc = False
    for idx, (o_unit, o_ctx, fn_n) in enumerate(chain):
        has_any, reqs, posts, op_pre, op_post = _collect_single_method_specs(
            fn_n, o_unit, o_ctx, frame, helpers, shared_contracts
        )
        acc.has_contract = acc.has_contract or has_any
        acc.opaque_pre = acc.opaque_pre or op_pre
        acc.opaque_post = acc.opaque_post or op_post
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
        conjs = [_fold_binary_chain(SmtBinaryOp.AND, grp) for grp in req_groups]
        acc.pres.append(_fold_binary_chain(SmtBinaryOp.OR, conjs))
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
    mod_ctx: ModuleSmtContext,
    ctx: CallableContext,
    reg: _PyWorkspaceRegistry,
) -> tuple[list[tuple[SourceUnit, ModuleSmtContext, ast.FunctionDef | ast.AsyncFunctionDef]], bool]:
    if ctx.enclosing_class is None:
        return [(unit, mod_ctx, ctx.node)], False
    hier = reg.by_cls_id.get(id(ctx.enclosing_class))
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
    chain: Sequence[tuple[SourceUnit, ModuleSmtContext, ast.FunctionDef | ast.AsyncFunctionDef]],
    frame: LoweredPyCallableFrame,
) -> bool:
    if len(chain) < 2 or frame.strict_int_guard or not frame.params.type_pres:
        return False
    sub_pres = set(frame.params.type_pres)
    for anc_unit, anc_ctx, anc_fn in chain[:-1]:
        anc_c = next((c for c in anc_unit.callables if c.node is anc_fn), None)
        if anc_c is None:
            return True
        anc_params = collect_py_callable_params(anc_c, anc_ctx)
        if sub_pres - set(anc_params.type_pres):
            return True
    return False


def _build_py_callable_obligation(
    unit: SourceUnit,
    ctx: CallableContext,
    mod_ctx: ModuleSmtContext,
    reg: _PyWorkspaceRegistry,
    helpers: dict[str, PureHelperSpec],
    shared_contracts: Mapping[str, SharedContractSpec],
) -> ContractObligation | None:
    fn = ctx.node
    frame = lower_py_callable_frame(unit, ctx, mod_ctx, helpers)
    chain, unres_base = _method_inheritance_chain(unit, mod_ctx, ctx, reg)
    acc = _extract_method_chain_contracts(chain, frame, helpers, shared_contracts)
    if _has_unguarded_dbc_param_narrowing(chain, frame):
        acc.opaque_post = True
    _apply_comment_directives(
        acc,
        unit.comments,
        fn.lineno,
        getattr(fn, "end_lineno", fn.lineno) or fn.lineno,
        frame.params.var_sorts,
    )
    ret_spec = frame.ret_spec
    has_ret_bound = (
        ret_spec is not None and ret_spec.has_explicit_bound and ret_spec.sort != SmtSort.STRING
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
    seen = {v.name for v in frame.params.variables}
    extra = [sv for name, sv in sorted(frame.extra_vars.items()) if name not in seen]
    return ContractObligation(
        obligation_id=f"{unit.file_path}::{ctx.qualname}",
        file_path=unit.file_path,
        line=max(1, fn.lineno),
        language=SupportedLanguage.PYTHON,
        symbol=ctx.qualname,
        variables=tuple([*frame.params.variables, *extra]),
        preconditions=tuple([*frame.params.type_pres, *frame.guard_pres, *acc.pres]),
        postconditions=tuple([*ret_posts, *acc.posts]),
        body_stmts=body_stmts,
        has_opaque_postcondition=acc.opaque_post,
        opaque_reason=opaque_reason[:2048],
    )


def _extract_py_unit_with_registry(
    unit: SourceUnit,
    reg: _PyWorkspaceRegistry,
    shared_contracts: Mapping[str, SharedContractSpec],
) -> tuple[ContractObligation, ...]:
    if unit.is_test_file:
        return ()
    mod_ctx = reg.mod_ctxs[unit.file_path]
    cls_obs: list[ContractObligation] = []
    schemas: list[ContractObligation] = []
    for cls_n in unit.classes:
        hier = reg.by_cls_id[id(cls_n)]
        rec = hier.lineage[-1]
        owned_specs = [
            (r, spec)
            for r in hier.lineage
            for spec in classify_py_decorators(r.cls_node.decorator_list, r.unit, shared_contracts)
        ]
        if owned_specs:
            cls_obs.append(_extract_invariant_cls_ob(rec, hier, owned_specs, reg))
            continue
        sc = extract_pydantic_schema_obligation(unit.file_path, cls_n, mod_ctx.type_aliases)
        if sc is not None:
            schemas.append(sc)
            continue
        if hier.has_unresolved_base and rec.methods:
            cls_obs.append(
                _opaque_py_cls_ob(
                    unit,
                    cls_n,
                    "Base class outside workspace; inherited contracts unverified.",
                )
            )
    helpers: dict[str, PureHelperSpec] = {}
    fns = [
        ob
        for ctx in unit.callables
        if not ctx.in_type_checking
        and (
            ob := _build_py_callable_obligation(unit, ctx, mod_ctx, reg, helpers, shared_contracts)
        )
    ]
    return (*cls_obs, *schemas, *fns)


@jezz_callable
def extract_python_unit_obligations(
    unit: GuardedSourceUnit,
    *,
    shared_contracts: Annotated[Mapping[BoundedText, SharedContractSpec], Field(max_length=100_000)]
    | None = None,
) -> tuple[ContractObligation, ...]:
    """Extract class invariant, schema, and callable ``ContractObligation`` items from ``unit``."""
    if unit.is_test_file:
        return ()
    eff = collect_unit_shared_contracts(unit) if shared_contracts is None else shared_contracts
    reg = _build_py_workspace_registry((unit,))
    return _extract_py_unit_with_registry(unit, reg, eff)


@jezz_callable
def extract_unit_obligations(
    unit: InspectedUnit,
    *,
    shared_contracts: Annotated[Mapping[BoundedText, SharedContractSpec], Field(max_length=100_000)]
    | None = None,
) -> tuple[ContractObligation, ...]:
    """Extract all decidable/partially-decidable ``ContractObligation`` items from ``unit``."""
    if isinstance(unit, SourceUnit):
        return extract_python_unit_obligations(unit, shared_contracts=shared_contracts)
    return extract_polyglot_unit_obligations(unit)


@jezz_callable
def extract_workspace_obligations(
    units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)],
    *,
    symbol_filter: BoundedText | None = None,
) -> tuple[ContractObligation, ...]:
    """Extract sorted ``ContractObligation`` items across all production ``units``."""
    wanted = (
        {part.strip() for part in symbol_filter.split(",") if part.strip()}
        if symbol_filter is not None
        else None
    )
    py_units = [u for u in units if isinstance(u, SourceUnit)]
    shared_contracts = build_workspace_shared_contracts(py_units)
    py_reg = _build_py_workspace_registry(py_units)
    collected: list[ContractObligation] = []
    for unit in sorted(units, key=lambda item: item.file_path):
        unit_obs = (
            _extract_py_unit_with_registry(unit, py_reg, shared_contracts)
            if isinstance(unit, SourceUnit)
            else extract_polyglot_unit_obligations(unit)
        )
        for ob in unit_obs:
            if wanted is not None and not (wanted & {ob.symbol, ob.obligation_id}):
                continue
            collected.append(ob)
    collected.sort(key=lambda item: item.obligation_id)
    return tuple(collected)


@jezz_callable
def prove_workspace_contracts(
    units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)],
    *,
    symbol_filter: BoundedText | None = None,
    timeout_ms: BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> SmtProofReport:
    """Extract and prove all polyglot ``ContractObligation`` items across ``units`` via Z3."""
    obligations = extract_workspace_obligations(units, symbol_filter=symbol_filter)
    return prove_obligations(obligations, timeout_ms=timeout_ms, clock=clock)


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
