"""Whole-workspace polyglot inter-procedural call-flow & taint propagation engine (JBC v1.3)."""

import re
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.codes.ast_utils import RawDiscrepancy, SourceSpan, SourceUnit
from jezz.codes.call_flow_extract import (
    ArgFlowFact,
    CallSiteFlowFact,
    ExtractedCallableFlow,
    extract_polyglot_unit_flows,
)
from jezz.codes.call_flow_py import extract_python_unit_flows
from jezz.codes.polyglot_ir import InspectedUnit, SupportedLanguage
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_FROZENSET_VALIDATOR,
    WIRE_TUPLE_VALIDATOR,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    NonNegativeInt,
    jezz_callable,
)

type CallableKey = tuple[str, str]

_DIVISOR_MSG_RE: Final[re.Pattern[str]] = re.compile(r"^Divisor parameter '([^']+)' in '")
_UNBOUNDED_PARAM_MSG_RE: Final[re.Pattern[str]] = re.compile(r"^Public parameter '([^']+)' in '")
_EMPTY_STR_MAP: Final[Mapping[str, str]] = MappingProxyType({})


class CallableFlowSummary(BaseModel):
    """Fixed-point inter-procedural summary for a single workspace callable."""

    model_config = STRICT_FROZEN_CONFIG

    file_path: IdentifierStr
    qualname: IdentifierStr
    language: SupportedLanguage
    guarded_param_indices: Annotated[
        frozenset[NonNegativeInt],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=64),
    ] = frozenset()
    sql_sink_param_indices: Annotated[
        frozenset[NonNegativeInt],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=64),
    ] = frozenset()
    path_sink_param_indices: Annotated[
        frozenset[NonNegativeInt],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=64),
    ] = frozenset()
    returns_dynamic_sql: bool = False
    returns_uncontained_path: bool = False


class WorkspaceCallFlow(BaseModel):
    """Deterministic inter-procedural call-flow summary table across all inspected units."""

    model_config = STRICT_FROZEN_CONFIG

    summaries: Annotated[
        tuple[CallableFlowSummary, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=2_000_000),
    ] = ()


@dataclass
class _MutableSummary:
    """Mutable monotone lattice element updated during fixed-point iteration."""

    guarded_params: set[int]
    sql_sink_params: set[int]
    path_sink_params: set[int]
    returns_dynamic_sql: bool
    returns_uncontained_path: bool


@dataclass(frozen=True)
class _WorkspaceFlowIndex:
    """Lookup tables mapping intra- and cross-module call names to ``CallableKey``s."""

    nodes: Mapping[CallableKey, ExtractedCallableFlow]
    by_file_name: Mapping[tuple[str, str], CallableKey]
    by_lang_mod_name: Mapping[tuple[SupportedLanguage, str, str], CallableKey]
    known_mods_by_lang: Mapping[SupportedLanguage, frozenset[str]]
    mod_suffix_by_lang: Mapping[SupportedLanguage, Mapping[str, str]]


@dataclass(frozen=True)
class _SolvedCallFlow:
    """Paired workspace callable index and fixed-point summary table."""

    index: _WorkspaceFlowIndex
    summaries: Mapping[CallableKey, CallableFlowSummary]
    bundles_by_key: Mapping[CallableKey, _CallerEdgeBundle] = MappingProxyType({})


@dataclass(frozen=True)
class _CallerEdgeBundle:
    """Pre-resolved workspace call-site and return-call targets for one caller."""

    key: CallableKey
    caller: ExtractedCallableFlow
    call_edges: tuple[tuple[CallSiteFlowFact, CallableKey], ...]
    return_targets: tuple[CallableKey, ...]


def _extract_all_nodes(units: Sequence[InspectedUnit]) -> tuple[ExtractedCallableFlow, ...]:
    nodes: list[ExtractedCallableFlow] = []
    for unit in units:
        if isinstance(unit, SourceUnit):
            nodes.extend(extract_python_unit_flows(unit))
        else:
            nodes.extend(extract_polyglot_unit_flows(unit))
    return tuple(nodes)


def _build_mod_suffix_map(mods: AbstractSet[str]) -> Mapping[str, str]:
    suffix_map: dict[str, str] = {}
    for cand in sorted(mods, key=lambda s: (len(s), s), reverse=True):
        for idx, ch in enumerate(cand):
            if ch in (".", "/"):
                sfx = cand[idx + 1 :]
                if sfx:
                    suffix_map.setdefault(sfx, cand)
    return MappingProxyType(suffix_map)


def _build_flow_index(nodes: Sequence[ExtractedCallableFlow]) -> _WorkspaceFlowIndex:
    by_key: dict[CallableKey, ExtractedCallableFlow] = {}
    by_file_name: dict[tuple[str, str], CallableKey] = {}
    by_lang_mod_name: dict[tuple[SupportedLanguage, str, str], CallableKey] = {}
    mods_by_lang: dict[SupportedLanguage, set[str]] = {}

    for node in nodes:
        key: CallableKey = (node.file_path, node.qualname)
        by_key[key] = node
        if "." not in node.qualname:
            by_file_name[(node.file_path, node.name)] = key
        if node.module_name and "." not in node.qualname:
            by_lang_mod_name[(node.language, node.module_name, node.name)] = key
            mods_by_lang.setdefault(node.language, set()).add(node.module_name)

    frozen_mods = {lang: frozenset(mods) for lang, mods in mods_by_lang.items()}
    return _WorkspaceFlowIndex(
        nodes=MappingProxyType(by_key),
        by_file_name=MappingProxyType(by_file_name),
        by_lang_mod_name=MappingProxyType(by_lang_mod_name),
        known_mods_by_lang=MappingProxyType(frozen_mods),
        mod_suffix_by_lang=MappingProxyType(
            {lang: _build_mod_suffix_map(mods) for lang, mods in frozen_mods.items()}
        ),
    )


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


def _match_module_hint(
    mod_hint: str,
    known_mods: frozenset[str],
    suffix_map: Mapping[str, str],
) -> str:
    if not mod_hint or not known_mods:
        return ""
    exact = _match_prefix_fast(mod_hint, known_mods)
    if exact:
        return exact
    sfx_hit = suffix_map.get(mod_hint, "")
    if sfx_hit:
        return sfx_hit
    if "/" not in mod_hint:
        return ""
    for idx, ch in enumerate(mod_hint):
        if ch == "/":
            cand = mod_hint[idx + 1 :]
            if cand in known_mods:
                return cand
    return ""


def _resolve_imported_callee(
    caller: ExtractedCallableFlow,
    raw_callee: str,
    index: _WorkspaceFlowIndex,
) -> CallableKey | None:
    known_mods = index.known_mods_by_lang.get(caller.language, frozenset())
    suffix_map = index.mod_suffix_by_lang.get(caller.language, _EMPTY_STR_MAP)
    if raw_callee in caller.import_aliases:
        mod_hint, sym = caller.import_aliases[raw_callee]
        resolved_mod = _match_module_hint(mod_hint, known_mods, suffix_map)
        if resolved_mod:
            return index.by_lang_mod_name.get((caller.language, resolved_mod, sym or raw_callee))
    if "." in raw_callee:
        head, tail = raw_callee.split(".", maxsplit=1)
        if head in caller.import_aliases:
            mod_hint, _ = caller.import_aliases[head]
            resolved_mod = _match_module_hint(mod_hint, known_mods, suffix_map)
            if resolved_mod:
                return index.by_lang_mod_name.get((caller.language, resolved_mod, tail))
    return None


def _resolve_rust_path_callee(
    caller: ExtractedCallableFlow,
    raw_callee: str,
    index: _WorkspaceFlowIndex,
) -> CallableKey | None:
    if caller.language != SupportedLanguage.RUST or "::" not in raw_callee:
        return None
    segs = [s for s in raw_callee.split("::") if s and s not in {"crate", "self", "super"}]
    if len(segs) < 2:
        return None
    known_mods = index.known_mods_by_lang.get(SupportedLanguage.RUST, frozenset())
    suffix_map = index.mod_suffix_by_lang.get(SupportedLanguage.RUST, _EMPTY_STR_MAP)
    resolved_mod = _match_module_hint(".".join(segs[:-1]), known_mods, suffix_map)
    if not resolved_mod:
        return None
    return index.by_lang_mod_name.get((SupportedLanguage.RUST, resolved_mod, segs[-1]))


def _resolve_callee(
    caller: ExtractedCallableFlow,
    raw_callee: str,
    index: _WorkspaceFlowIndex,
) -> CallableKey | None:
    if caller.enclosing_type and raw_callee.startswith(("self.", "cls.", "this.")):
        tail = raw_callee.split(".", maxsplit=1)[1]
        method_key = (caller.file_path, f"{caller.enclosing_type}.{tail}")
        if method_key in index.nodes:
            return method_key
    same_qual = (caller.file_path, raw_callee)
    if same_qual in index.nodes:
        return same_qual
    if (caller.file_path, raw_callee) in index.by_file_name:
        return index.by_file_name[(caller.file_path, raw_callee)]
    if caller.language == SupportedLanguage.GO and "." not in raw_callee and caller.module_name:
        go_hit = index.by_lang_mod_name.get((SupportedLanguage.GO, caller.module_name, raw_callee))
        if go_hit is not None:
            return go_hit
    imp_hit = _resolve_imported_callee(caller, raw_callee, index)
    if imp_hit is not None:
        return imp_hit
    return _resolve_rust_path_callee(caller, raw_callee, index)


def _propagate_call_site_to_caller(
    caller: ExtractedCallableFlow,
    cs: CallSiteFlowFact,
    caller_sum: _MutableSummary,
    callee_sum: _MutableSummary,
) -> bool:
    changed = False
    for arg_idx, arg in enumerate(cs.args):
        if (
            cs.is_entry_level
            and arg.direct_param_index is not None
            and arg_idx in callee_sum.guarded_params
            and arg.direct_param_index not in caller_sum.guarded_params
        ):
            caller_sum.guarded_params.add(arg.direct_param_index)
            changed = True
        if arg_idx in callee_sum.sql_sink_params:
            new_sql = arg.referenced_params - caller_sum.sql_sink_params
            if new_sql:
                caller_sum.sql_sink_params.update(new_sql)
                changed = True
        if not caller.has_containment_guard and arg_idx in callee_sum.path_sink_params:
            new_path = arg.referenced_params - caller_sum.path_sink_params
            if new_path:
                caller_sum.path_sink_params.update(new_path)
                changed = True
    return changed


def _propagate_return_targets(
    caller: ExtractedCallableFlow,
    caller_sum: _MutableSummary,
    return_targets: Sequence[CallableKey],
    summaries: Mapping[CallableKey, _MutableSummary],
) -> bool:
    changed = False
    for target in return_targets:
        t_sum = summaries[target]
        if t_sum.returns_dynamic_sql and not caller_sum.returns_dynamic_sql:
            caller_sum.returns_dynamic_sql = True
            changed = True
        if (
            not caller.has_containment_guard
            and t_sum.returns_uncontained_path
            and not caller_sum.returns_uncontained_path
        ):
            caller_sum.returns_uncontained_path = True
            changed = True
    return changed


def _pre_resolve_active_edges(index: _WorkspaceFlowIndex) -> tuple[_CallerEdgeBundle, ...]:
    bundles: list[_CallerEdgeBundle] = []
    for key in sorted(index.nodes):
        caller = index.nodes[key]
        cs_edges = tuple(
            (cs, target)
            for cs in caller.call_sites
            if (target := _resolve_callee(caller, cs.callee, index)) is not None
        )
        ret_targets = tuple(
            target
            for ret_callee in caller.return_calls
            if (target := _resolve_callee(caller, ret_callee, index)) is not None
        )
        if cs_edges or ret_targets:
            bundles.append(
                _CallerEdgeBundle(
                    key=key,
                    caller=caller,
                    call_edges=cs_edges,
                    return_targets=ret_targets,
                )
            )
    return tuple(bundles)


def _solve_summaries(index: _WorkspaceFlowIndex) -> _SolvedCallFlow:
    mutable: dict[CallableKey, _MutableSummary] = {
        key: _MutableSummary(
            guarded_params=set(node.direct_guarded_params),
            sql_sink_params=set(node.direct_sql_sink_params),
            path_sink_params=set(node.direct_path_sink_params),
            returns_dynamic_sql=node.direct_returns_dynamic_sql,
            returns_uncontained_path=node.direct_returns_uncontained_path,
        )
        for key, node in index.nodes.items()
    }
    active_bundles = _pre_resolve_active_edges(index)
    budget = LoopBudget(max_steps=max(64, len(index.nodes) * 32 + 16))
    changed = True
    while changed:
        budget.tick()
        changed = False
        for bundle in active_bundles:
            caller_sum = mutable[bundle.key]
            for cs, target in bundle.call_edges:
                if _propagate_call_site_to_caller(bundle.caller, cs, caller_sum, mutable[target]):
                    changed = True
            if _propagate_return_targets(bundle.caller, caller_sum, bundle.return_targets, mutable):
                changed = True

    frozen = MappingProxyType(
        {
            key: CallableFlowSummary.model_construct(
                file_path=index.nodes[key].file_path,
                qualname=index.nodes[key].qualname,
                language=index.nodes[key].language,
                guarded_param_indices=frozenset(m.guarded_params),
                sql_sink_param_indices=frozenset(m.sql_sink_params),
                path_sink_param_indices=frozenset(m.path_sink_params),
                returns_dynamic_sql=m.returns_dynamic_sql,
                returns_uncontained_path=m.returns_uncontained_path,
            )
            for key, m in mutable.items()
        }
    )
    bundles_map = MappingProxyType({b.key: b for b in active_bundles})
    return _SolvedCallFlow(index=index, summaries=frozen, bundles_by_key=bundles_map)


def _effective_tainted_vars(
    caller: ExtractedCallableFlow,
    solved: _SolvedCallFlow,
) -> tuple[frozenset[str], frozenset[str]]:
    if not caller.call_assigns:
        return (
            caller.local_sql_vars,
            frozenset() if caller.has_containment_guard else caller.local_uncontained_vars,
        )
    sql_vars = set(caller.local_sql_vars)
    path_vars = set() if caller.has_containment_guard else set(caller.local_uncontained_vars)
    for lhs, cs in caller.call_assigns:
        target = _resolve_callee(caller, cs.callee, solved.index)
        if target is None:
            continue
        t_sum = solved.summaries[target]
        if t_sum.returns_dynamic_sql:
            sql_vars.add(lhs)
        if not caller.has_containment_guard and t_sum.returns_uncontained_path:
            path_vars.add(lhs)
    return frozenset(sql_vars), frozenset(path_vars)


def _arg_carries_dynamic_sql(
    caller: ExtractedCallableFlow,
    arg: ArgFlowFact,
    eff_sql_vars: frozenset[str],
    solved: _SolvedCallFlow,
) -> bool:
    if arg.is_inline_dynamic_sql or bool(arg.referenced_vars & eff_sql_vars):
        return True
    return any(
        (t := _resolve_callee(caller, nc, solved.index)) is not None
        and solved.summaries[t].returns_dynamic_sql
        for nc in arg.nested_callees
    )


def _arg_carries_helper_uncontained_path(
    caller: ExtractedCallableFlow,
    arg: ArgFlowFact,
    eff_path_vars: frozenset[str],
    solved: _SolvedCallFlow,
    *,
    include_inline_param: bool,
) -> bool:
    if caller.has_containment_guard or caller.is_test_file:
        return False
    if include_inline_param and arg.is_inline_uncontained_path:
        return True
    if bool(arg.referenced_vars & eff_path_vars):
        return True
    return any(
        (t := _resolve_callee(caller, nc, solved.index)) is not None
        and solved.summaries[t].returns_uncontained_path
        for nc in arg.nested_callees
    )


def _make_call_span(caller: ExtractedCallableFlow, cs: CallSiteFlowFact) -> SourceSpan:
    return SourceSpan(
        file_path=caller.file_path,
        line=cs.line,
        column=cs.column,
        symbol=caller.qualname,
    )


def _emit_forwarded_sink_findings(
    caller: ExtractedCallableFlow,
    cs: CallSiteFlowFact,
    t_sum: CallableFlowSummary,
    eff_sql_vars: frozenset[str],
    eff_path_vars: frozenset[str],
    solved: _SolvedCallFlow,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    for arg_idx, arg in enumerate(cs.args):
        if arg_idx in t_sum.sql_sink_param_indices and _arg_carries_dynamic_sql(
            caller, arg, eff_sql_vars, solved
        ):
            out.append(
                RawDiscrepancy(
                    code_id="JBC-SEC-001",
                    location=_make_call_span(caller, cs),
                    message=(
                        f"Call to '{cs.callee}()' forwards dynamically interpolated SQL to sink "
                        f"'{t_sum.qualname}'."
                    ),
                    remediation="Pass parameterized query strings and bound parameter tuples.",
                )
            )
        if arg_idx in t_sum.path_sink_param_indices and _arg_carries_helper_uncontained_path(
            caller, arg, eff_path_vars, solved, include_inline_param=True
        ):
            out.append(
                RawDiscrepancy(
                    code_id="JBC-SEC-005",
                    location=_make_call_span(caller, cs),
                    message=(
                        f"Call to '{cs.callee}()' forwards uncontained path to filesystem sink "
                        f"'{t_sum.qualname}'."
                    ),
                    remediation="Anchor relative paths via ContainedPath/canonical root check.",
                )
            )
    return out


def _emit_call_site_taint_findings(
    caller: ExtractedCallableFlow,
    cs: CallSiteFlowFact,
    target: CallableKey | None,
    eff_sql_vars: frozenset[str],
    eff_path_vars: frozenset[str],
    solved: _SolvedCallFlow,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if (
        cs.is_sql_sink
        and len(cs.args) > cs.sql_query_arg_index
        and _arg_carries_dynamic_sql(caller, cs.args[cs.sql_query_arg_index], eff_sql_vars, solved)
    ):
        out.append(
            RawDiscrepancy(
                code_id="JBC-SEC-001",
                location=_make_call_span(caller, cs),
                message=f"SQL sink '{cs.callee}()' receives inter-procedurally interpolated query.",
                remediation="Return static SQL templates and bind parameters separately.",
            )
        )
    if (
        cs.is_path_sink
        and cs.args
        and _arg_carries_helper_uncontained_path(
            caller, cs.args[0], eff_path_vars, solved, include_inline_param=False
        )
    ):
        out.append(
            RawDiscrepancy(
                code_id="JBC-SEC-005",
                location=_make_call_span(caller, cs),
                message=f"Sink '{cs.callee}()' receives uncontained path returned by helper call.",
                remediation="Verify canonical root containment inside path helper before sink.",
            )
        )
    if target is not None:
        t_sum = solved.summaries[target]
        if t_sum.sql_sink_param_indices or t_sum.path_sink_param_indices:
            out.extend(
                _emit_forwarded_sink_findings(
                    caller, cs, t_sum, eff_sql_vars, eff_path_vars, solved
                )
            )
    return out


def _is_satisfied_by_interprocedural_guard(
    disc: RawDiscrepancy,
    index: _WorkspaceFlowIndex,
    guarded_names_by_key: Mapping[CallableKey, frozenset[str]],
) -> bool:
    key: CallableKey = (disc.location.file_path, disc.location.symbol or "")
    node = index.nodes.get(key)
    inter_guarded = guarded_names_by_key.get(key, frozenset())
    if node is None or not inter_guarded:
        return False
    if disc.code_id == "JBC-DBC-001":
        m = _DIVISOR_MSG_RE.match(disc.message)
        return m is not None and m.group(1) in inter_guarded
    if node.language == SupportedLanguage.PYTHON:
        return False
    if disc.code_id == "JBC-DBC-005":
        m = _UNBOUNDED_PARAM_MSG_RE.match(disc.message)
        return m is not None and m.group(1) in inter_guarded
    if disc.code_id == "JBC-DBC-004":
        all_guarded = node.intra_guarded_param_names | inter_guarded
        return (
            node.all_params_typed
            and node.unbounded_param_names <= all_guarded
            and node.erased_or_bag_param_names <= all_guarded
        )
    return False


def _iter_caller_taint_findings(
    key: CallableKey, caller: ExtractedCallableFlow, solved: _SolvedCallFlow
) -> list[RawDiscrepancy]:
    bundle = solved.bundles_by_key.get(key)
    tgt_by_cs = {id(c): t for c, t in bundle.call_edges} if bundle is not None else {}
    eff_sql, eff_path = _effective_tainted_vars(caller, solved)
    hits: list[RawDiscrepancy] = []
    for cs in caller.call_sites:
        tgt = tgt_by_cs.get(id(cs))
        if cs.is_sql_sink or cs.is_path_sink or tgt is not None:
            hits.extend(_emit_call_site_taint_findings(caller, cs, tgt, eff_sql, eff_path, solved))
    return hits


def _append_interprocedural_taint_findings(
    solved: _SolvedCallFlow,
    refined: list[RawDiscrepancy],
    active_code_ids: AbstractSet[str],
    target_paths: AbstractSet[str] | None,
) -> None:
    seen_sites = {(d.code_id, d.location.file_path, d.location.line) for d in refined}
    for key in sorted(solved.index.nodes):
        caller = solved.index.nodes[key]
        in_scope = target_paths is None or caller.file_path in target_paths
        if not caller.call_sites or not in_scope:
            continue
        for item in _iter_caller_taint_findings(key, caller, solved):
            site_key = (item.code_id, item.location.file_path, item.location.line)
            if item.code_id in active_code_ids and site_key not in seen_sites:
                seen_sites.add(site_key)
                refined.append(item)


@jezz_callable
def build_workspace_call_flow(
    units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)],
) -> WorkspaceCallFlow:
    """Compute fixed-point inter-procedural call-flow summaries over ``units``."""
    if not units:
        return WorkspaceCallFlow()
    solved = _solve_summaries(_build_flow_index(_extract_all_nodes(units)))
    ordered = tuple(solved.summaries[k] for k in sorted(solved.summaries))
    return WorkspaceCallFlow(summaries=ordered)


type _GOptStrSet = Annotated[
    AbstractSet[IdentifierStr] | None, InstanceGuard((AbstractSet, type(None)))
]


@jezz_callable
def refine_discrepancies_with_call_flow(
    all_units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
    discrepancies: Annotated[Sequence[RawDiscrepancy], InstanceGuard(Sequence)],
    active_code_ids: Annotated[AbstractSet[IdentifierStr], InstanceGuard(AbstractSet)],
    *,
    target_paths: _GOptStrSet = None,
) -> Annotated[list[RawDiscrepancy], InstanceGuard(list)]:
    """Propagate inter-procedural SEC-001/005 taint and DBC-001/004/005 validator guards."""
    relevant = {"JBC-SEC-001", "JBC-SEC-005", "JBC-DBC-001", "JBC-DBC-004", "JBC-DBC-005"}
    if not all_units or not (active_code_ids & relevant):
        return list(discrepancies)

    solved = _solve_summaries(_build_flow_index(_extract_all_nodes(all_units)))
    guarded_names_by_key = {
        key: frozenset(
            solved.index.nodes[key].param_names[i]
            for i in summary.guarded_param_indices
            if i < len(solved.index.nodes[key].param_names)
        )
        for key, summary in solved.summaries.items()
    }
    refined = [
        d
        for d in discrepancies
        if not _is_satisfied_by_interprocedural_guard(d, solved.index, guarded_names_by_key)
    ]
    if active_code_ids & {"JBC-SEC-001", "JBC-SEC-005"}:
        _append_interprocedural_taint_findings(solved, refined, active_code_ids, target_paths)
    return refined
