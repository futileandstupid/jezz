"""Zero-variance CLI harness exposing JBC inspection, PCE dossier audit, and workflow execution."""

import argparse
import asyncio
import contextlib
import io
import sys
from collections.abc import Callable, Coroutine, Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import Field, ValidationError
from pydantic_ai.exceptions import AgentRunError, ModelAPIError, UserError

from jezz.agents import (
    CliModelOverrides,
    DynamicGatePort,
    ElicitationCallback,
    ElicitationTicket,
    InProcessProvisionRunner,
    PceRunStatus,
    PceRuntimeBudget,
    PceWorkflowMode,
    PceWorkflowOrchestrator,
    PceWorkflowResult,
    PolyglotSubprocessGateRunner,
    PolyglotSubprocessProvisionRunner,
    PromptCacheMode,
    ProvisionPort,
    ResolvedModelRouting,
    TlsResilientModel,
    WorkspaceSandbox,
    discover_gates_config,
    discover_models_config,
    resolve_gate_timeout_sec,
    resolve_specialist_routing,
)
from jezz.agents.specialists import GuardedModel
from jezz.cli_blueprint import (
    handle_blueprint_command,
    handle_learn_command,
    handle_prove_command,
)
from jezz.cli_interactive import (
    CliIoStreams,
    handle_charter_command,
    handle_codes_command,
    handle_hook_command,
    handle_init_command,
    handle_permit_command,
    persist_mandate_json,
    resolve_workflow_interaction_hooks,
)
from jezz.cli_parsers import build_cli_parser
from jezz.codes.complexity import PermitProfile
from jezz.codes.discovery import (
    build_workspace_inspector,
    discover_workspace_units,
    parse_optional_iso_date,
    require_workspace_units,
)
from jezz.codes.inspector import BuildingInspector
from jezz.codes.permits import CodePermit, GateAttestation
from jezz.codes.polyglot_ir import InspectedUnit, SupportedLanguage
from jezz.codes.ratchet import (
    DiffBaseMode,
    DifferentialScope,
    GitDiffError,
    inspect_differential_final,
    inspect_differential_rough_in,
    resolve_git_changed_paths,
)
from jezz.evals.cross_provider import (
    ProviderMatrixComparison,
    ProviderSuiteSpec,
    format_provider_matrix_markdown,
    parse_provider_suite_spec,
    run_provider_matrix_benchmark,
)
from jezz.evals.evaluators import (
    GuardedDataset,
    build_polyglot_dataset,
    build_testing_matrix_dataset,
    build_track4_dataset,
    format_grade_cards_markdown,
    format_matrix_catalog_markdown,
    score_arm_outcome_rubric,
)
from jezz.evals.runner import (
    default_harness_deps,
    format_ab_benchmark_markdown,
    run_ab_benchmark,
)
from jezz.evals.schemas import (
    AbBenchmarkComparison,
    BenchmarkRunConfig,
    RubricWeights,
    TestingMatrixCatalogPayload,
)
from jezz.evals.tasks import (
    BenchmarkLanguageSelector,
    build_agent_testing_matrix,
    build_polyglot_benchmark_cases,
)
from jezz.guards import (
    BoundedText,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    jezz_callable,
    read_bounded_text,
)
from jezz.mcp_server import run_stdio_mcp_server
from jezz.methodology.dossier import EngineeringDossier, audit_pce_dossier
from jezz.methodology.mandate import EngineeringMandate
from jezz.secrets import (
    GuardedSecretStr,
    SecretResolutionError,
    canonical_provider_family,
    resolve_model_api_key,
)

type CliExitCode = Annotated[int, Field(ge=0, le=2)]
type GuardedTextStream = Annotated[io.TextIOBase, InstanceGuard(io.TextIOBase)]
type _CommandHandler = Callable[[argparse.Namespace, CliIoStreams], CliExitCode]


class OutputFormat(StrEnum):
    """Structured output format supported by ``jezz`` CLI subcommands."""

    MARKDOWN = "markdown"
    JSON = "json"


class GateRunnerChoice(StrEnum):
    """Dynamic verification gate runner selectable during ``jezz run``."""

    SUBPROCESS = "subprocess"
    IN_PROCESS = "in-process"


def _append_plan_approval_lines(lines: list[str], mandate: EngineeringMandate) -> None:
    lines.extend(["", "## Framed Mandate & Write Scopes", f"- **Objective:** {mandate.objective}"])
    for inv in mandate.invariants:
        lines.append(f"- `{inv.invariant_id}` (`{inv.verification_symbol}`): {inv.statement}")
    for scope in mandate.write_scopes:
        owned = ", ".join(f"`{p}`" for p in sorted(scope.owned_files))
        lines.append(f"- **Scope `{scope.scope_id}`:** {owned}")


@jezz_callable
def format_workflow_markdown(result: PceWorkflowResult) -> BoundedText:
    """Render a structured Markdown summary of a ``PceWorkflowResult``."""
    lines = [
        f"# PCE Workflow Execution — `{result.mandate.mandate_id}`",
        f"- **Mode:** `{result.workflow_mode.upper()}`",
        f"- **Status:** `{result.status.upper()}`",
        f"- **Behavior Graph Valid:** `{result.graph_verification.is_valid}` "
        f"(`{len(result.induced_graph.nodes)}` nodes)",
        f"- **Agent Invocations:** `{len(result.telemetry)}`",
    ]
    if result.telemetry:
        exercised = list(dict.fromkeys(t.model_id for t in result.telemetry))
        models_str = ", ".join(f"`{m}`" for m in exercised)
        lines.append(f"- **Models Exercised:** {models_str}")
    if result.total_input_tokens > 0:
        lines.append(
            f"- **Tokens (In / Out / Cache Read):** `{result.total_input_tokens:,}` / "
            f"`{result.total_output_tokens:,}` / `{result.total_cache_read_tokens:,}` "
            f"(`{result.cache_hit_ratio:.1%}` hit, "
            f"`{result.effective_billed_input_tokens:,.0f}` billed-eq)"
        )
    if result.certificate is not None:
        lines.append(f"- **Occupancy Seal:** `{result.certificate.inspector_seal}`")
    if result.status == PceRunStatus.HALTED_FOR_PLAN_APPROVAL:
        _append_plan_approval_lines(lines, result.mandate)
    if result.mandate.open_ambiguities:
        lines.extend(["", "## Open Ambiguities (Elicitation Required)"])
        for item in result.mandate.open_ambiguities:
            lines.append(f"- {item}")
    if result.falsified_paths:
        lines.extend(["", "## Falsified Paths Recorded"])
        for entry in result.falsified_paths:
            lines.append(f"- {entry}")
    return "\n".join(lines)


def _resolve_repo_or_cwd_file(repo_root: Path | None, candidate: Path) -> Path:
    if candidate.is_absolute():
        return candidate.resolve()
    if repo_root is not None:
        with contextlib.suppress(ValueError):
            in_repo = ContainedPath.from_parts(repo_root.resolve(), candidate.as_posix())
            if in_repo.resolved_path.is_file():
                return in_repo.resolved_path
    with contextlib.suppress(ValueError):
        in_cwd = ContainedPath.from_parts(Path.cwd().resolve(), candidate.as_posix())
        if in_cwd.resolved_path.is_file():
            return in_cwd.resolved_path
    return candidate.resolve()


def _read_json_file(file_path: Path) -> str:
    resolved = file_path.resolve()
    if not resolved.is_file():
        msg = f"File does not exist: '{file_path}'."
        raise FileNotFoundError(msg)
    contained = ContainedPath.from_parts(resolved.parent, resolved.name)
    return read_bounded_text(contained)


def _write_line(stream: io.TextIOBase, text: str) -> None:
    payload = text if text.endswith("\n") else f"{text}\n"
    stream.write(payload)
    stream.flush()


def _resolve_cli_permit(
    permit_path: Path | None,
    raw_profile: str | None,
    *,
    default_id: str,
    repo_root: Path | None = None,
) -> CodePermit | None:
    if permit_path is None and raw_profile is None:
        return None
    if permit_path is not None:
        resolved_permit = _resolve_repo_or_cwd_file(repo_root, permit_path)
        loaded = CodePermit.model_validate_json(_read_json_file(resolved_permit))
        if raw_profile is None:
            return loaded
        return loaded.model_copy(update={"profile": PermitProfile(raw_profile)})
    return CodePermit.full_book(permit_id=default_id, profile=PermitProfile(str(raw_profile)))


def _require_units(
    repo_path: Path,
    raw_dirs: Sequence[str] | None,
    raw_languages: Sequence[str] | None = None,
) -> tuple[Path, tuple[InspectedUnit, ...]]:
    lang_set = frozenset(SupportedLanguage(raw) for raw in raw_languages) if raw_languages else None
    return require_workspace_units(repo_path, tuple(raw_dirs or ()), languages=lang_set)


def _run_cli_final_gates(
    ns: argparse.Namespace,
    resolved_repo: Path,
    units: Sequence[InspectedUnit],
    *,
    scoped_paths: frozenset[str] | None = None,
) -> tuple[GateAttestation, ...]:
    gates_cfg = discover_gates_config((resolved_repo, Path.cwd()))
    gate_timeout = resolve_gate_timeout_sec(
        getattr(ns, "gate_timeout", None), project_config=gates_cfg
    )
    authorized = scoped_paths if scoped_paths is not None else frozenset(u.file_path for u in units)
    sandbox = WorkspaceSandbox(resolved_repo, authorized)
    runner = PolyglotSubprocessGateRunner(
        timeout_sec=gate_timeout,
        ratchet_to_scope=(scoped_paths is not None),
        max_memory_kb=gates_cfg.max_memory_kb if gates_cfg is not None else 524_288,
    )
    return runner.run_gates(sandbox, units)


def _handle_differential_inspect(
    ns: argparse.Namespace,
    resolved_repo: Path,
    units: Sequence[InspectedUnit],
    inspector: BuildingInspector,
    permit: CodePermit | None,
) -> tuple[str, bool]:
    reference_date = parse_optional_iso_date(ns.as_of)
    staged_only = bool(ns.staged)
    base_ref = str(ns.changed_since) if ns.changed_since is not None else None
    changed_paths = resolve_git_changed_paths(
        resolved_repo,
        base_ref=base_ref,
        staged_only=staged_only,
    )
    scope = DifferentialScope(
        changed_paths=changed_paths,
        diff_mode=DiffBaseMode.STAGED_INDEX if staged_only else DiffBaseMode.GIT_REF,
        base_ref=base_ref,
        reference_date=reference_date,
    )
    if bool(getattr(ns, "final", False)):
        atts = _run_cli_final_gates(ns, resolved_repo, units, scoped_paths=frozenset(changed_paths))
        diff_report = inspect_differential_final(
            inspector, units, scope, attestations=atts, permit=permit
        )
    else:
        diff_report = inspect_differential_rough_in(inspector, units, scope, permit=permit)
    rendered = (
        diff_report.model_dump_json(indent=2)
        if ns.output_format == OutputFormat.JSON
        else diff_report.to_markdown()
    )
    return rendered, diff_report.is_occupiable


def _default_inspect_permit_id(*, is_diff: bool, final_mode: bool) -> str:
    if is_diff:
        return "PERMIT-RATCHET"
    return "PERMIT-FINAL" if final_mode else "PERMIT-ROUGH-IN"


def _handle_inspect(ns: argparse.Namespace, streams: CliIoStreams) -> CliExitCode:
    resolved_repo, units = _require_units(ns.repo_path, ns.target_dirs, ns.languages)
    is_diff = ns.changed_since is not None or bool(ns.staged)
    final_mode = bool(getattr(ns, "final", False))
    default_id = _default_inspect_permit_id(is_diff=is_diff, final_mode=final_mode)
    permit = _resolve_cli_permit(
        ns.permit,
        getattr(ns, "profile", None),
        default_id=default_id,
        repo_root=resolved_repo,
    )
    allow_plugins = True if bool(getattr(ns, "allow_custom_plugins", False)) else None
    inspector = build_workspace_inspector(
        resolved_repo,
        units,
        allow_custom_plugins=allow_plugins,
    )
    if is_diff:
        rendered_diff, ok_diff = _handle_differential_inspect(
            ns, resolved_repo, units, inspector, permit
        )
        _write_line(streams.stdout, rendered_diff)
        return 0 if ok_diff else 1
    reference_date = parse_optional_iso_date(ns.as_of)
    if final_mode:
        atts = _run_cli_final_gates(ns, resolved_repo, units)
        report = inspector.inspect_final(
            units, attestations=atts, permit=permit, reference_date=reference_date
        )
    else:
        report = inspector.inspect_rough_in(units, permit=permit, reference_date=reference_date)
    rendered = (
        report.model_dump_json(indent=2)
        if ns.output_format == OutputFormat.JSON
        else report.to_markdown()
    )
    _write_line(streams.stdout, rendered)
    return 0 if report.is_occupiable else 1


def _handle_audit(ns: argparse.Namespace, streams: CliIoStreams) -> CliExitCode:
    explicit_repo: Path | None = ns.repo.resolve() if ns.repo is not None else None
    resolved_dossier = _resolve_repo_or_cwd_file(explicit_repo, ns.dossier_json)
    dossier = EngineeringDossier.model_validate_json(_read_json_file(resolved_dossier))
    repo_dir: Path = explicit_repo if explicit_repo is not None else resolved_dossier.parent
    _, units = _require_units(repo_dir, ns.target_dirs)
    audit_report = audit_pce_dossier(dossier, units)
    rendered = (
        audit_report.model_dump_json(indent=2)
        if ns.output_format == OutputFormat.JSON
        else audit_report.to_markdown()
    )
    _write_line(streams.stdout, rendered)
    return 0 if audit_report.is_occupancy_sealed else 1


async def _await_with_deadline[ResultT](
    coro: Coroutine[object, object, ResultT],
    timeout_sec: float,
) -> ResultT:
    async with asyncio.timeout(timeout_sec):
        return await coro


@jezz_callable
def resolve_cli_model(
    model_name: IdentifierStr,
    *,
    api_key: GuardedSecretStr | None = None,
) -> GuardedModel:
    """Resolve a Pydantic AI ``provider:model`` string into a TLS-resilient ``Model``."""
    return TlsResilientModel(model_name, api_key=api_key)


def _instantiate_cli_model(model_name: str, api_key: GuardedSecretStr | None) -> GuardedModel:
    if api_key is None:
        return resolve_cli_model(model_name)
    return resolve_cli_model(model_name, api_key=api_key)


def _one_shot_clarification_callback(
    clarifications: Sequence[str] | None,
) -> ElicitationCallback | None:
    if not clarifications:
        return None
    pending: list[tuple[str, ...]] = [tuple(clarifications)]

    def _supply(_mandate: EngineeringMandate) -> Sequence[str] | None:
        return pending.pop(0) if pending else None

    return _supply


type _LoadedWorkflowInputs = tuple[
    ElicitationTicket | None,
    EngineeringMandate | None,
    str,
    tuple[str, ...],
]


def _load_workflow_inputs(ns: argparse.Namespace, repo_root: Path) -> _LoadedWorkflowInputs:
    answers = tuple(str(c) for c in (ns.clarifications or ()))
    if ns.resume_elicitation is not None:
        if not answers:
            msg = "--resume-elicitation requires at least one --clarification answer."
            raise ValueError(msg)
        resolved_ticket = _resolve_repo_or_cwd_file(repo_root, ns.resume_elicitation)
        ticket = ElicitationTicket.model_validate_json(_read_json_file(resolved_ticket))
        return ticket, None, "", answers
    if ns.mandate is not None:
        resolved_mandate = _resolve_repo_or_cwd_file(repo_root, ns.mandate)
        mandate = EngineeringMandate.model_validate_json(_read_json_file(resolved_mandate))
        return None, mandate, "", answers
    return None, None, str(ns.prompt), answers


def _dispatch_orchestrator_coro(
    orchestrator: PceWorkflowOrchestrator,
    resolved_repo: Path,
    permit: CodePermit | None,
    mode: PceWorkflowMode,
    loaded: _LoadedWorkflowInputs,
) -> Coroutine[object, object, PceWorkflowResult]:
    ticket, mandate, prompt_text, answers = loaded
    if ticket is not None:
        return orchestrator.resume_elicitation(resolved_repo, ticket, answers, permit=permit)
    if mandate is not None:
        if mode == PceWorkflowMode.RENOVATE:
            return orchestrator.renovate_mandate(resolved_repo, mandate, permit=permit)
        return orchestrator.execute_mandate(resolved_repo, mandate, permit=permit)
    if mode == PceWorkflowMode.RENOVATE:
        return orchestrator.renovate_prompt(resolved_repo, prompt_text, permit=permit)
    return orchestrator.execute_prompt(resolved_repo, prompt_text, permit=permit)


def _resolve_credentials_for_models(
    model_names: Sequence[str],
    ns: argparse.Namespace,
    search_roots: Sequence[Path],
) -> dict[str, GuardedSecretStr | None]:
    families = {fam for m in model_names if (fam := canonical_provider_family(m))}
    explicit_uri: str | None = getattr(ns, "secret_uri", None)
    if explicit_uri is not None and len(families) > 1:
        msg = (
            f"Single --secret-uri / --api-key-uri cannot be shared across multiple model "
            f"providers {sorted(families)}; configure per-provider URIs under "
            "[tool.jezz.secrets.providers] in pyproject.toml or user config.toml."
        )
        raise SecretResolutionError(msg)

    family_cache: dict[str, GuardedSecretStr | None] = {}
    by_model: dict[str, GuardedSecretStr | None] = {}
    for model_name in model_names:
        cache_slot = canonical_provider_family(model_name) or f"raw:{model_name}"
        if cache_slot not in family_cache:
            family_cache[cache_slot] = resolve_model_api_key(
                model_name,
                explicit_secret_uri=explicit_uri,
                search_roots=tuple(search_roots),
                reason_override=ns.agent_reason,
            )
        by_model[model_name] = family_cache[cache_slot]
    return by_model


def _resolve_cli_routing(
    ns: argparse.Namespace,
    search_roots: Sequence[Path],
) -> tuple[ResolvedModelRouting, dict[str, GuardedSecretStr | None]]:
    cache_override = PromptCacheMode(str(ns.prompt_cache)) if ns.prompt_cache is not None else None
    overrides = CliModelOverrides(
        model=str(ns.model) if ns.model is not None else None,
        architect_model=str(ns.architect_model) if ns.architect_model is not None else None,
        builder_model=str(ns.builder_model) if ns.builder_model is not None else None,
        inspector_model=str(ns.inspector_model) if ns.inspector_model is not None else None,
        prompt_cache=cache_override,
    )
    project_cfg = discover_models_config(tuple(search_roots))
    routing = resolve_specialist_routing(overrides, project_config=project_cfg)
    by_model = _resolve_credentials_for_models(routing.unique_model_names(), ns, search_roots)
    return routing, by_model


def _build_cli_gate_and_provision_runners(
    ns: argparse.Namespace,
    search_roots: Sequence[Path],
    ratchet_flag: bool,
) -> tuple[DynamicGatePort, ProvisionPort]:
    raw_gate_timeout = getattr(ns, "gate_timeout", None)
    gates_cfg = discover_gates_config(tuple(search_roots))
    gate_timeout = resolve_gate_timeout_sec(raw_gate_timeout, project_config=gates_cfg)
    gate_runner = PolyglotSubprocessGateRunner(
        timeout_sec=gate_timeout,
        ratchet_to_scope=ratchet_flag,
        max_memory_kb=gates_cfg.max_memory_kb if gates_cfg is not None else 524_288,
    )
    if ns.gate_runner != GateRunnerChoice.SUBPROCESS:
        return gate_runner, InProcessProvisionRunner()
    return gate_runner, PolyglotSubprocessProvisionRunner()


def _execute_pce_run(
    ns: argparse.Namespace,
    resolved_repo: Path,
    permit: CodePermit | None,
    streams: CliIoStreams,
    *,
    mode: PceWorkflowMode = PceWorkflowMode.GREENFIELD,
) -> PceWorkflowResult:
    timeout_sec = float(ns.timeout_sec)
    if timeout_sec <= 0.0 or timeout_sec > 3600.0:
        msg = f"Invalid --timeout-sec={timeout_sec}; expected (0, 3600]."
        raise ValueError(msg)
    loaded = _load_workflow_inputs(ns, resolved_repo)
    ratchet_flag = bool(getattr(ns, "ratchet", False))
    roots = (resolved_repo, Path.cwd())
    runner, provisioner = _build_cli_gate_and_provision_runners(ns, roots, ratchet_flag)
    routing, creds_by_model = _resolve_cli_routing(ns, roots)
    suite = routing.build_suite(lambda m: _instantiate_cli_model(m, creds_by_model[m]))
    budget = PceRuntimeBudget.production_defaults(
        agent_timeout_sec=min(600.0, timeout_sec),
        prompt_cache_mode=routing.prompt_cache,
        ratchet_to_scope=ratchet_flag,
    )
    pre_supplied = (
        _one_shot_clarification_callback(ns.clarifications)
        if ns.resume_elicitation is None
        else None
    )
    hooks = resolve_workflow_interaction_hooks(ns, streams, pre_supplied)
    orchestrator = PceWorkflowOrchestrator(
        suite,
        gate_runner=runner,
        provision_runner=provisioner,
        budget=budget,
        elicitation_callback=hooks,
    )
    coro = _dispatch_orchestrator_coro(orchestrator, resolved_repo, permit, mode, loaded)
    return asyncio.run(_await_with_deadline(coro, timeout_sec))


def _persist_run_dossier(
    resolved_repo: Path,
    rel_target: str,
    result: PceWorkflowResult,
    *,
    ratchet_scoped: bool = False,
) -> None:
    if result.inspection_report is None:
        msg = "Cannot persist EngineeringDossier: workflow halted prior to inspection."
        raise ValueError(msg)
    target = ContainedPath.from_parts(resolved_repo, rel_target)
    allowed = result.mandate.authorized_files() | result.mandate.authorized_manifest_files()
    present_mutated = frozenset(
        rel_file
        for rel_file in allowed
        if ContainedPath.from_parts(resolved_repo, rel_file).resolved_path.is_file()
    )
    dossier = EngineeringDossier(
        mandate=result.mandate,
        permit=result.permit,
        behavior_graph=result.induced_graph,
        mutated_files=present_mutated,
        ratchet_scoped=ratchet_scoped,
        inspection_report=result.inspection_report,
        certificate=result.certificate,
    )
    target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    with target.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(dossier.model_dump_json(indent=2) + "\n")


def _persist_elicitation_ticket(target_path: Path, result: PceWorkflowResult) -> None:
    if result.elicitation_ticket is None:
        return
    resolved_parent = target_path.resolve().parent
    resolved_parent.mkdir(parents=True, exist_ok=True)
    contained = ContainedPath.from_parts(resolved_parent, target_path.name)
    with contained.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(result.elicitation_ticket.model_dump_json(indent=2) + "\n")


def _is_successful_workflow_exit(result: PceWorkflowResult, *, plan_only: bool) -> bool:
    if result.status == PceRunStatus.OCCUPANCY_CERTIFIED:
        return True
    return plan_only and result.status == PceRunStatus.HALTED_FOR_PLAN_APPROVAL


def _run_workflow_command(
    ns: argparse.Namespace,
    streams: CliIoStreams,
    mode: PceWorkflowMode,
) -> CliExitCode:
    resolved_repo = ns.repo_path.resolve()
    if not resolved_repo.is_dir():
        msg = f"Workspace directory does not exist: '{ns.repo_path}'."
        raise FileNotFoundError(msg)
    permit = _resolve_cli_permit(
        ns.permit,
        getattr(ns, "profile", None),
        default_id="PERMIT-CLI-PROFILE",
        repo_root=resolved_repo,
    )
    result = (
        _execute_pce_run(ns, resolved_repo, permit, streams)
        if mode == PceWorkflowMode.GREENFIELD
        else _execute_pce_run(ns, resolved_repo, permit, streams, mode=mode)
    )
    if ns.write_mandate is not None:
        persist_mandate_json(resolved_repo, ns.write_mandate, result.mandate)
    if ns.write_elicitation is not None:
        _persist_elicitation_ticket(ns.write_elicitation, result)
    if ns.write_dossier is not None and result.inspection_report is not None:
        _persist_run_dossier(
            resolved_repo,
            str(ns.write_dossier),
            result,
            ratchet_scoped=bool(getattr(ns, "ratchet", False)),
        )
    rendered = (
        result.model_dump_json(indent=2)
        if ns.output_format == OutputFormat.JSON
        else format_workflow_markdown(result)
    )
    _write_line(streams.stdout, rendered)
    return 0 if _is_successful_workflow_exit(result, plan_only=bool(ns.plan_only)) else 1


def _handle_run(ns: argparse.Namespace, streams: CliIoStreams) -> CliExitCode:
    return _run_workflow_command(ns, streams, PceWorkflowMode.GREENFIELD)


def _handle_renovate(ns: argparse.Namespace, streams: CliIoStreams) -> CliExitCode:
    return _run_workflow_command(ns, streams, PceWorkflowMode.RENOVATE)


def _normalize_benchmark_language(raw_language: str | None) -> BenchmarkLanguageSelector:
    if raw_language is None or raw_language == "python":
        return SupportedLanguage.PYTHON
    if raw_language == "all":
        return "all"
    return SupportedLanguage(raw_language)


def _filter_matrix_dataset(case_ids: Sequence[str] | None) -> GuardedDataset:
    ds = build_testing_matrix_dataset()
    if not case_ids:
        return ds
    wanted = set(case_ids)
    kept = [c for c in ds.cases if c.name in wanted]
    if len(kept) != len(wanted):
        missing = sorted(wanted - {c.name for c in kept})
        msg = f"Unknown matrix --case-id value(s): {missing}."
        raise ValueError(msg)
    return type(ds)(name=ds.name, cases=kept, evaluators=ds.evaluators)


def _select_benchmark_dataset(
    case_ids: Sequence[str] | None,
    raw_language: str | None = None,
    *,
    use_matrix: bool = False,
) -> GuardedDataset:
    if use_matrix:
        return _filter_matrix_dataset(case_ids)
    if not case_ids:
        lang = _normalize_benchmark_language(raw_language)
        if lang == SupportedLanguage.PYTHON:
            return build_track4_dataset()
        return build_polyglot_dataset(lang)
    pool_lang = _normalize_benchmark_language(raw_language) if raw_language is not None else "all"
    wanted = set(case_ids)
    filtered = tuple(
        pair for pair in build_polyglot_benchmark_cases(pool_lang) if pair[0].case_id in wanted
    )
    if len(filtered) != len(wanted):
        found = {pair[0].case_id for pair in filtered}
        missing = sorted(wanted - found)
        msg = f"Unknown benchmark --case-id value(s): {missing}."
        raise ValueError(msg)
    if raw_language is None and all(p[0].language == SupportedLanguage.PYTHON for p in filtered):
        return build_track4_dataset(filtered)
    ds_lang = _normalize_benchmark_language(raw_language) if raw_language is not None else "all"
    return build_polyglot_dataset(ds_lang, cases=filtered)


def _validate_benchmark_timeout(raw_timeout: float) -> float:
    timeout_sec = float(raw_timeout)
    if timeout_sec <= 0.0 or timeout_sec > 14_400.0:
        msg = f"Invalid --timeout-sec={timeout_sec}; expected (0, 14400]."
        raise ValueError(msg)
    return timeout_sec


def _resolve_benchmark_artifacts_dir(ns: argparse.Namespace, work_dir: Path) -> Path | None:
    raw_art: str | Path | None = getattr(ns, "write_artifacts_dir", None)
    if raw_art is None or not str(raw_art).strip():
        return None
    cand = Path(raw_art)
    if cand.is_absolute():
        return cand.resolve()
    return ContainedPath.from_parts(work_dir, str(raw_art).strip()).resolved_path


def _execute_cli_benchmark(ns: argparse.Namespace, work_dir: Path) -> AbBenchmarkComparison:
    timeout_sec = _validate_benchmark_timeout(ns.timeout_sec)
    routing, creds_by_model = _resolve_cli_routing(ns, (work_dir, Path.cwd()))
    ctrl_name = routing.synthesize
    ctrl_model = _instantiate_cli_model(ctrl_name, creds_by_model[ctrl_name])
    cfg = BenchmarkRunConfig(
        max_concurrency=int(ns.max_concurrency),
        prompt_cache_mode=routing.prompt_cache,
        agent_timeout_sec=min(600.0, timeout_sec),
        sync_workspace_venv=(ns.gate_runner == GateRunnerChoice.SUBPROCESS),
        trials_per_case=int(getattr(ns, "trials", 1)),
        base_seed=int(getattr(ns, "seed", 0)),
        sdd_enable_verify_tool=not bool(getattr(ns, "no_sdd_verify_tool", False)),
        sdd_require_verify_tool=bool(getattr(ns, "sdd_require_verify", False)),
    )
    deps = default_harness_deps(
        work_dir,
        config=cfg,
        model_factory=lambda: _instantiate_cli_model(ctrl_name, creds_by_model[ctrl_name]),
        suite_factory=lambda: routing.build_suite(
            lambda m: _instantiate_cli_model(m, creds_by_model[m])
        ),
        artifacts_dir=_resolve_benchmark_artifacts_dir(ns, work_dir),
    )
    ds = _select_benchmark_dataset(
        ns.case_ids,
        getattr(ns, "benchmark_language", None),
        use_matrix=bool(getattr(ns, "use_testing_matrix", False)),
    )
    coro = run_ab_benchmark(ctrl_model, deps, model_label=routing.summary_label(), dataset=ds)
    return asyncio.run(_await_with_deadline(coro, timeout_sec))


def _execute_cli_matrix_benchmark(
    ns: argparse.Namespace,
    work_dir: Path,
    raw_suites: Sequence[str],
) -> ProviderMatrixComparison:
    timeout_sec = _validate_benchmark_timeout(ns.timeout_sec)
    default_cache = (
        PromptCacheMode(str(ns.prompt_cache))
        if ns.prompt_cache is not None
        else PromptCacheMode.AUTO
    )
    suites: tuple[ProviderSuiteSpec, ...] = tuple(
        parse_provider_suite_spec(str(s), default_cache=default_cache) for s in raw_suites
    )
    all_models = list(
        dict.fromkeys(m for suite in suites for m in suite.routing.unique_model_names())
    )
    creds_by_model = _resolve_credentials_for_models(all_models, ns, (work_dir, Path.cwd()))
    art_dir = _resolve_benchmark_artifacts_dir(ns, work_dir)
    cfg = BenchmarkRunConfig(
        max_concurrency=int(ns.max_concurrency),
        prompt_cache_mode=default_cache,
        agent_timeout_sec=min(600.0, timeout_sec),
        sync_workspace_venv=(ns.gate_runner == GateRunnerChoice.SUBPROCESS),
        trials_per_case=int(getattr(ns, "trials", 1)),
        base_seed=int(getattr(ns, "seed", 0)),
        sdd_enable_verify_tool=not bool(getattr(ns, "no_sdd_verify_tool", False)),
        sdd_require_verify_tool=bool(getattr(ns, "sdd_require_verify", False)),
        artifacts_rel_dir=str(art_dir) if art_dir is not None else "",
    )
    ds = _select_benchmark_dataset(
        ns.case_ids,
        getattr(ns, "benchmark_language", None),
        use_matrix=bool(getattr(ns, "use_testing_matrix", False)),
    )
    coro = run_provider_matrix_benchmark(
        suites,
        work_dir,
        lambda m: _instantiate_cli_model(m, creds_by_model[m]),
        base_config=cfg,
        dataset=ds,
    )
    return asyncio.run(_await_with_deadline(coro, timeout_sec))


def _persist_benchmark_json(work_dir: Path, rel_json: str, payload: str) -> None:
    out_target = ContainedPath.from_parts(work_dir, rel_json)
    out_target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    with out_target.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(payload + "\n")


def _comparison_passed(comparison: AbBenchmarkComparison) -> bool:
    t = comparison.treatment_summary
    return t.cases_jbc_occupiable == t.cases_total and t.cases_oracle_passed == t.cases_total


def _emit_benchmark_catalog(ns: argparse.Namespace, streams: CliIoStreams, work_dir: Path) -> None:
    catalog = TestingMatrixCatalogPayload(
        weights=RubricWeights(),
        challenges=build_agent_testing_matrix(),
    )
    if ns.write_json is not None:
        _persist_benchmark_json(work_dir, str(ns.write_json), catalog.model_dump_json(indent=2))
    rendered = (
        catalog.model_dump_json(indent=2)
        if ns.output_format == OutputFormat.JSON
        else format_matrix_catalog_markdown(catalog)
    )
    _write_line(streams.stdout, rendered)


def _append_matrix_rubric(
    rendered: str,
    comparisons: Sequence[AbBenchmarkComparison],
) -> str:
    sections = [rendered]
    for comp in comparisons:
        all_outcomes = (*comp.control_outcomes, *comp.treatment_outcomes)
        cards = tuple(score_arm_outcome_rubric(o) for o in all_outcomes)
        sections.append(f"## Suite `{comp.model_label}`\n\n{format_grade_cards_markdown(cards)}")
    return "\n\n".join(sections)


def _handle_benchmark(ns: argparse.Namespace, streams: CliIoStreams) -> CliExitCode:
    resolved_work = ns.work_dir.resolve()
    resolved_work.mkdir(parents=True, exist_ok=True)
    if bool(getattr(ns, "matrix_catalog", False)):
        _emit_benchmark_catalog(ns, streams, resolved_work)
        return 0
    emit_rubric = ns.output_format != OutputFormat.JSON and bool(getattr(ns, "emit_rubric", False))
    if ns.suites:
        matrix = _execute_cli_matrix_benchmark(ns, resolved_work, tuple(ns.suites))
        if ns.write_json is not None:
            _persist_benchmark_json(
                resolved_work, str(ns.write_json), matrix.model_dump_json(indent=2)
            )
        rendered_mat = (
            matrix.model_dump_json(indent=2)
            if ns.output_format == OutputFormat.JSON
            else format_provider_matrix_markdown(matrix)
        )
        if emit_rubric:
            rendered_mat = _append_matrix_rubric(rendered_mat, matrix.comparisons)
        _write_line(streams.stdout, rendered_mat)
        return 0 if all(_comparison_passed(c) for c in matrix.comparisons) else 1

    comparison = _execute_cli_benchmark(ns, resolved_work)
    if ns.write_json is not None:
        _persist_benchmark_json(
            resolved_work, str(ns.write_json), comparison.model_dump_json(indent=2)
        )
    rendered = (
        comparison.model_dump_json(indent=2)
        if ns.output_format == OutputFormat.JSON
        else format_ab_benchmark_markdown(comparison)
    )
    if emit_rubric:
        all_outcomes = (*comparison.control_outcomes, *comparison.treatment_outcomes)
        cards = tuple(score_arm_outcome_rubric(o) for o in all_outcomes)
        rendered = f"{rendered}\n\n{format_grade_cards_markdown(cards)}"
    _write_line(streams.stdout, rendered)
    return 0 if _comparison_passed(comparison) else 1


def _handle_mcp(ns: argparse.Namespace, streams: CliIoStreams) -> CliExitCode:
    _ = streams
    workspace_root: Path | None = ns.workspace_root
    run_stdio_mcp_server(workspace_root=workspace_root)
    return 0


_COMMAND_HANDLERS: Final[Mapping[str, _CommandHandler]] = MappingProxyType(
    {
        "inspect": _handle_inspect,
        "audit": _handle_audit,
        "run": _handle_run,
        "renovate": _handle_renovate,
        "benchmark": _handle_benchmark,
        "mcp": _handle_mcp,
        "init": handle_init_command,
        "hook": handle_hook_command,
        "charter": handle_charter_command,
        "blueprint": handle_blueprint_command,
        "prove": handle_prove_command,
        "permit": handle_permit_command,
        "codes": handle_codes_command,
        "learn": handle_learn_command,
    }
)


def _parse_cli_args(
    raw_args: Sequence[str],
    out_stream: io.TextIOBase,
    err_stream: io.TextIOBase,
) -> tuple[argparse.Namespace | None, CliExitCode]:
    parser = build_cli_parser()
    with contextlib.redirect_stdout(out_stream), contextlib.redirect_stderr(err_stream):
        try:
            return parser.parse_args(list(raw_args)), 0
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) and 0 <= exc.code <= 2 else 2
            return None, code


def _format_cli_exception(exc: BaseException) -> str:
    if isinstance(exc, ValidationError):
        items = [
            f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg', '')}"
            for err in exc.errors(include_input=False, include_context=False)[:5]
        ]
        joined = "; ".join(items)
        return f"{exc.error_count()} validation error(s) ({joined})"[:1024]
    return str(exc) or type(exc).__name__


def _resolve_default_stdin(explicit_stdin: GuardedTextStream | None) -> io.TextIOBase:
    if explicit_stdin is not None:
        return explicit_stdin
    if isinstance(sys.stdin, io.TextIOBase):
        return sys.stdin
    return io.StringIO("")


@jezz_callable
def main(
    argv: Annotated[Sequence[BoundedText], Field(max_length=256)] | None = None,
    *,
    stdout: GuardedTextStream | None = None,
    stderr: GuardedTextStream | None = None,
    stdin: GuardedTextStream | None = None,
) -> CliExitCode:
    """Execute the ``jezz`` CLI and return POSIX exit code ``0``, ``1``, or ``2``."""
    raw_args = tuple(sys.argv[1:]) if argv is None else tuple(argv)
    out_stream = stdout if stdout is not None else sys.stdout
    err_stream = stderr if stderr is not None else sys.stderr
    in_stream = _resolve_default_stdin(stdin)
    if not isinstance(out_stream, io.TextIOBase) or not isinstance(err_stream, io.TextIOBase):
        msg = "Active standard streams must inherit from io.TextIOBase."
        raise TypeError(msg)

    namespace, parse_exit = _parse_cli_args(raw_args, out_stream, err_stream)
    if namespace is None:
        return parse_exit

    handler = _COMMAND_HANDLERS.get(str(namespace.command))
    if handler is None:
        _write_line(err_stream, f"jezz error: unknown subcommand '{namespace.command}'.")
        return 2

    streams = CliIoStreams(stdin=in_stream, stdout=out_stream, stderr=err_stream)
    try:
        return handler(namespace, streams)
    except (
        FileNotFoundError,
        SyntaxError,
        UnicodeDecodeError,
        ValidationError,
        ValueError,
        UserError,
        AgentRunError,
        ModelAPIError,
        BudgetExceededError,
        GitDiffError,
        SecretResolutionError,
        TimeoutError,
        OSError,
    ) as exc:
        detail = _format_cli_exception(exc)
        _write_line(err_stream, f"jezz error: {detail}")
        return 2


__all__ = [
    "CliExitCode",
    "GateRunnerChoice",
    "GuardedTextStream",
    "OutputFormat",
    "TlsResilientModel",
    "discover_workspace_units",
    "format_workflow_markdown",
    "main",
    "resolve_cli_model",
]
