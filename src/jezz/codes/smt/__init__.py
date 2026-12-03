"""Polyglot AST/CST -> Z3 symbolic contract verification compartment (Track 27)."""

import ast
import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Self

import icontract
from pydantic import BaseModel, Field, model_validator

from jezz.codes.ast_utils import GuardedSourceUnit, SourceUnit
from jezz.codes.permits import SealDigestStr
from jezz.codes.polyglot_ir import (
    InspectedUnit,
    SharedContractSpec,
    SupportedLanguage,
    build_workspace_shared_contracts,
    class_has_self_mutator,
    classify_py_decorators,
    collect_unit_shared_contracts,
    extract_init_self_assigns,
)
from jezz.codes.smt.ir import (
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
    infer_smt_expr_sort,
    to_bool_smt_expr,
)
from jezz.codes.smt.solver import clamp_solver_timeout_ms, discharge_obligation
from jezz.codes.smt.vcgen import extract_polyglot_unit_obligations
from jezz.codes.smt.vcgen_py import (
    build_py_module_smt_context,
    extract_py_unit_body_obligations,
    lower_py_expr_with_fields,
    parse_contract_directive_expr,
)
from jezz.codes.smt.vcgen_py_ext import (
    ModuleSmtContext,
    collect_py_callable_params,
    extract_comment_directives,
    extract_leading_raise_preconditions,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    IdentifierStr,
    NonNegativeInt,
    SourceCodeText,
    jezz_callable,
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
    cls_specs: Sequence[SharedContractSpec],
    fields: Mapping[str, SmtExpr],
    var_sorts: Mapping[str, SmtSort],
    mod_ctx: ModuleSmtContext,
    unit: SourceUnit,
) -> tuple[list[SmtExpr], bool]:
    posts: list[SmtExpr] = []
    opaque = False
    for kind, lam in cls_specs:
        if kind != "invariant" or lam is None or len(lam.args.args) != 1:
            opaque = True
            continue
        inst = lam.args.args[0].arg
        fmap = {
            f"{inst}.{k}": SmtVar(name=f"result__{k}", sort=infer_smt_expr_sort(v))
            for k, v in fields.items()
        }
        le = lower_py_expr_with_fields(
            lam.body, var_sorts, fmap, mod_ctx.constants, unit.bindings.sym_aliases
        )
        if le is None:
            opaque = True
        else:
            posts.append(to_bool_smt_expr(le, infer_smt_expr_sort(le)))
    return posts, opaque


def _extract_single_py_class_invariant_ob(
    unit: SourceUnit,
    cls_node: ast.ClassDef,
    mod_ctx: ModuleSmtContext,
    cls_specs: Sequence[SharedContractSpec],
) -> ContractObligation:
    init_ctx = next(
        (c for c in unit.callables if c.enclosing_class is cls_node and c.node.name == "__init__"),
        None,
    )
    assigns = extract_init_self_assigns(init_ctx.node) if init_ctx is not None else None
    if init_ctx is None or assigns is None or init_ctx.node.args.vararg or init_ctx.node.args.kwarg:
        return _opaque_py_cls_ob(unit, cls_node, "Class invariant requires decidable __init__.")
    params = collect_py_callable_params(init_ctx, mod_ctx)
    if params.unmodeled:
        return _opaque_py_cls_ob(unit, cls_node, f"Constructor arg '{params.unmodeled}' unmodeled.")
    fields: dict[str, SmtExpr] = {}
    for attr, rhs in assigns:
        low = lower_py_expr_with_fields(
            rhs, params.var_sorts, {}, mod_ctx.constants, unit.bindings.sym_aliases
        )
        if low is None:
            return _opaque_py_cls_ob(unit, cls_node, f"Constructor field 'self.{attr}' opaque.")
        fields[attr] = low
    posts, inv_opaque = _lower_py_cls_invariants(cls_specs, fields, params.var_sorts, mod_ctx, unit)
    if not posts:
        return _opaque_py_cls_ob(unit, cls_node, "Class invariant predicate outside SMT fragment.")
    g_pres = extract_leading_raise_preconditions(
        init_ctx.node.body,
        lambda n: lower_py_expr_with_fields(
            n, params.var_sorts, {}, mod_ctx.constants, unit.bindings.sym_aliases
        ),
    )
    opaque = inv_opaque or class_has_self_mutator(cls_node)
    rvars = [
        SymbolicVar(name=f"result__{k}", sort=infer_smt_expr_sort(v)) for k, v in fields.items()
    ]
    return ContractObligation(
        obligation_id=f"{unit.file_path}::{cls_node.name}",
        file_path=unit.file_path,
        line=max(1, cls_node.lineno),
        language=SupportedLanguage.PYTHON,
        symbol=cls_node.name,
        variables=tuple([*params.variables, *rvars]),
        preconditions=tuple([*params.type_pres, *g_pres]),
        postconditions=tuple(posts),
        body_stmts=(SmtReturn(value=SmtConstBool(value=True), fields=fields),),
        has_opaque_postcondition=opaque,
        opaque_reason="Class methods mutate self; invariant preservation unproved."
        if opaque
        else "",
    )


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
    mod_ctx = build_py_module_smt_context(unit)
    cls_obs = [
        _extract_single_py_class_invariant_ob(unit, cls_n, mod_ctx, specs)
        for cls_n in unit.classes
        if (specs := classify_py_decorators(cls_n.decorator_list, unit, eff))
    ]
    return (*cls_obs, *extract_py_unit_body_obligations(unit, mod_ctx, eff))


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
    collected: list[ContractObligation] = []
    for unit in sorted(units, key=lambda item: item.file_path):
        for ob in extract_unit_obligations(unit, shared_contracts=shared_contracts):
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
