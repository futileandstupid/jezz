"""Track 4 & 17: Controlled A/B benchmark runner executing SDD Control vs. Jezz PCE Treatment."""

import math
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import icontract
from pydantic import Field, ValidationError
from pydantic_ai.exceptions import AgentRunError, ModelAPIError, UserError
from pydantic_evals import increment_eval_metric, set_eval_attribute

from jezz.agents.orchestrator import PceWorkflowOrchestrator
from jezz.agents.polyglot_gates import PolyglotSubprocessGateRunner
from jezz.agents.schemas import PceRunStatus, PceRuntimeBudget
from jezz.agents.specialists import GuardedModel, PceModelSuite, uniform_model_suite
from jezz.agents.workspace import DynamicGatePort, InProcessGateRunner
from jezz.behaviors.taxonomy import BehaviorKind
from jezz.codes.discovery import discover_workspace_units
from jezz.codes.inspector import BuildingInspector, ManifestDependencies
from jezz.codes.polyglot_ir import EcosystemManifest, PolyglotManifest, SupportedLanguage
from jezz.codes.smt import prove_workspace_contracts
from jezz.evals.evaluators import (
    ArtifactBundleRequest,
    GuardedDataset,
    TranscriptSink,
    build_track4_dataset,
    expand_dataset_for_trials,
    persist_arm_run_bundle,
    summarize_transcript_turns,
    wrap_model_with_transcript,
)
from jezz.evals.schemas import (
    AbBenchmarkComparison,
    ArmAggregateSummary,
    ArmRunOutcome,
    BenchmarkArm,
    BenchmarkRunConfig,
    BenchmarkTaskSpec,
)
from jezz.evals.sdd_baseline import execute_sdd_prose_pipeline
from jezz.evals.verifier import (
    ArmExecutionMetrics,
    InProcessWorkspaceVerifier,
    UvWorkspaceVerifier,
    WorkspaceVerifierPort,
    grade_workspace_artifacts,
    provision_scratch_workspace,
)
from jezz.guards import (
    BoundedText,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    jezz_callable,
    read_bounded_text,
)

_RECOVERABLE_ARM_ERRORS = (
    AgentRunError,
    ModelAPIError,
    UserError,
    ValidationError,
    BudgetExceededError,
    TimeoutError,
    ValueError,
    RuntimeError,
    AssertionError,
    ArithmeticError,
    OSError,
    subprocess.SubprocessError,
)


def _extract_recoverable_group_note(group: ExceptionGroup[Exception]) -> str | None:
    leaves: list[Exception] = []
    stack: list[Exception] = list(group.exceptions)
    budget = LoopBudget(max_steps=64)
    while stack:
        budget.tick()
        curr = stack.pop()
        if isinstance(curr, ExceptionGroup):
            stack.extend(curr.exceptions)
        else:
            leaves.append(curr)
    if not leaves or not all(isinstance(item, _RECOVERABLE_ARM_ERRORS) for item in leaves):
        return None
    first = leaves[0]
    return f"ExceptionGroup({type(first).__name__}): {str(first)[:260]}"


def _count_disk_sdd_spec_lines(ws_root: Path) -> int:
    total = 0
    for rel in ("specs/spec.md", "specs/design.md", "specs/tasks.md"):
        cand = ContainedPath.from_parts(ws_root, rel)
        if cand.resolved_path.is_file():
            total += len(read_bounded_text(cand).splitlines())
    return total


def _failed_arm_metrics(
    arm: BenchmarkArm,
    spec_lines: int,
    elapsed: float,
    note: str,
    sink: TranscriptSink,
) -> ArmExecutionMetrics:
    reqs, tcalls, in_tok, out_tok, cr_tok, cw_tok = summarize_transcript_turns(sink.turns)
    return ArmExecutionMetrics(
        arm=arm,
        completed_cleanly=False,
        sdd_markdown_valid=False,
        spec_review_lines=spec_lines,
        requests=reqs,
        tool_calls=tcalls,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_read_tokens=cr_tok,
        cache_write_tokens=cw_tok,
        wall_clock_sec=elapsed,
        failure_note=note[:320],
    )


@dataclass(frozen=True)
class BenchmarkHarnessDeps:
    """Immutable execution dependencies shared across both experimental arms."""

    work_root: Path
    jezz_root: Path
    config: BenchmarkRunConfig
    verifier: WorkspaceVerifierPort
    gate_runner: DynamicGatePort
    model_factory: Callable[[], GuardedModel] | None = None
    suite_factory: Callable[[], PceModelSuite] | None = None
    artifacts_dir: Path | None = None


def _resolve_cfg_artifacts_dir(resolved_work: Path, raw_dir: str) -> Path | None:
    cleaned = raw_dir.strip()
    if not cleaned:
        return None
    cand = Path(cleaned)
    if cand.is_absolute():
        return cand.resolve()
    return ContainedPath.from_parts(resolved_work, cleaned).resolved_path


type GuardedHarnessDeps = Annotated[BenchmarkHarnessDeps, InstanceGuard(BenchmarkHarnessDeps)]


@jezz_callable
def default_harness_deps(
    work_root: Path,
    *,
    jezz_root: Path | None = None,
    config: BenchmarkRunConfig | None = None,
    model_factory: Callable[[], GuardedModel] | None = None,
    suite_factory: Callable[[], PceModelSuite] | None = None,
    artifacts_dir: Path | None = None,
) -> GuardedHarnessDeps:
    """Construct default subprocess or in-process benchmark dependencies."""
    cfg = config or BenchmarkRunConfig()
    resolved_jezz = (
        jezz_root.resolve() if jezz_root is not None else Path(__file__).resolve().parents[3]
    )
    verifier: WorkspaceVerifierPort = (
        UvWorkspaceVerifier(timeout_sec=45.0)
        if cfg.sync_workspace_venv
        else InProcessWorkspaceVerifier()
    )
    gate_runner: DynamicGatePort = (
        PolyglotSubprocessGateRunner(timeout_sec=45.0)
        if cfg.sync_workspace_venv
        else InProcessGateRunner()
    )
    resolved_work = work_root.resolve()
    resolved_art = (
        artifacts_dir.resolve()
        if artifacts_dir is not None
        else _resolve_cfg_artifacts_dir(resolved_work, cfg.artifacts_rel_dir)
    )
    return BenchmarkHarnessDeps(
        work_root=resolved_work,
        jezz_root=resolved_jezz,
        config=cfg,
        verifier=verifier,
        gate_runner=gate_runner,
        model_factory=model_factory,
        suite_factory=suite_factory,
        artifacts_dir=resolved_art,
    )


def _record_outcome_telemetry(outcome: ArmRunOutcome) -> None:
    set_eval_attribute("arm", str(outcome.arm))
    set_eval_attribute("violated_codes", list(outcome.violated_code_ids))
    increment_eval_metric("input_tokens", outcome.input_tokens)
    increment_eval_metric("output_tokens", outcome.output_tokens)
    increment_eval_metric("cache_read_tokens", outcome.cache_read_tokens)
    increment_eval_metric("cache_write_tokens", outcome.cache_write_tokens)
    increment_eval_metric("total_tokens", outcome.input_tokens + outcome.output_tokens)
    increment_eval_metric("llm_requests", outcome.requests)


def _resolve_sdd_arm_models(
    fallback_model: GuardedModel,
    deps: BenchmarkHarnessDeps,
) -> tuple[GuardedModel, GuardedModel]:
    if deps.suite_factory is not None:
        suite = deps.suite_factory()
        return suite.specify_model, suite.synthesize_model
    active = deps.model_factory() if deps.model_factory is not None else fallback_model
    return active, active


def _arm_workspace_slug(prefix: str, task: BenchmarkTaskSpec, cfg: BenchmarkRunConfig) -> str:
    if task.trial_index > 0 or cfg.trials_per_case > 1:
        return f"{prefix}_{task.case_id}_t{task.trial_index}"
    return f"{prefix}_{task.case_id}"


def _maybe_persist_bundle(
    deps: BenchmarkHarnessDeps,
    arm: BenchmarkArm,
    task: BenchmarkTaskSpec,
    ws_path: Path,
    sink: TranscriptSink,
) -> tuple[str, str]:
    if deps.artifacts_dir is None:
        return "", ""
    req = ArtifactBundleRequest(
        artifacts_root=deps.artifacts_dir,
        suite_slug=deps.config.suite_slug,
        arm=arm,
        task=task,
        ws_dir=ws_path,
        jezz_root=deps.jezz_root,
    )
    return persist_arm_run_bundle(req, tuple(sink.turns))


def _wrap_opt_model(model: GuardedModel | None, sink: TranscriptSink) -> GuardedModel | None:
    return wrap_model_with_transcript(model, sink) if model is not None else None


def _wrap_pce_suite_transcript(suite: PceModelSuite, sink: TranscriptSink) -> PceModelSuite:
    w = wrap_model_with_transcript
    wo = _wrap_opt_model
    return PceModelSuite(
        frame_model=w(suite.frame_model, sink),
        inspect_model=w(suite.inspect_model, sink),
        specify_model=w(suite.specify_model, sink),
        instrument_model=w(suite.instrument_model, sink),
        synthesize_model=w(suite.synthesize_model, sink),
        hypothesize_model=w(suite.hypothesize_model, sink),
        refactor_model=wo(suite.refactor_model, sink),
        decompose_model=wo(suite.decompose_model, sink),
        inspect_env_model=wo(suite.inspect_env_model, sink),
        consult_model=wo(suite.consult_model, sink),
        curate_memory_model=wo(suite.curate_memory_model, sink),
        provision_model=wo(suite.provision_model, sink),
    )


def _seed_challenge_workspace(ws_path: Path, task: BenchmarkTaskSpec) -> None:
    for patch in task.seed_workspace_files:
        target = ContainedPath.from_parts(ws_path, patch.file_path)
        target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
        target.resolved_path.write_text(patch.source_code, encoding="utf-8")


def _enrich_matrix_outcome(
    ws_path: Path,
    task: BenchmarkTaskSpec,
    outcome: ArmRunOutcome,
    verifier: WorkspaceVerifierPort,
    halted_for_elicit: bool,
) -> ArmRunOutcome:
    if task.requires_elicit_halt and halted_for_elicit and outcome.emitted_code_lines == 0:
        cert_verdict = outcome.oracle_verdict.model_copy(
            update={
                "mypy_strict_passed": outcome.oracle_verdict.passed,
                "src_typecheck_passed": outcome.oracle_verdict.passed,
                "self_tests_passed": outcome.oracle_verdict.passed,
            }
        )
        return outcome.model_copy(
            update={
                "completed_cleanly": True,
                "jbc_occupiable": True,
                "life_safety_violations": 0,
                "structural_violations": 0,
                "maintainability_violations": 0,
                "total_jbc_violations": 0,
                "violated_code_ids": (),
                "oracle_verdict": cert_verdict,
                "archetype": task.archetype,
                "halted_for_elicit": True,
                "gold_baseline": task.gold_baseline,
                "failure_note": "",
            }
        )
    prod_units = tuple(u for u in discover_workspace_units(ws_path) if not u.is_test_file)
    smt_proved = prove_workspace_contracts(prod_units).proved_deductive_count if prod_units else 0
    cousin_rate: float | None = None
    if task.cousin_oracle_source.strip() and outcome.emitted_code_lines > 0:
        cousin_task = task.model_copy(update={"oracle_test_source": task.cousin_oracle_source})
        cousin_rate = round(verifier.verify_workspace(ws_path, cousin_task).survival_rate, 4)
    return outcome.model_copy(
        update={
            "archetype": task.archetype,
            "halted_for_elicit": halted_for_elicit,
            "smt_deductive_proved": smt_proved,
            "cousin_survival_rate": cousin_rate,
            "gold_baseline": task.gold_baseline,
        }
    )


@jezz_callable
async def run_sdd_control_case(
    task: BenchmarkTaskSpec,
    model: GuardedModel,
    deps: GuardedHarnessDeps,
) -> ArmRunOutcome:
    """Execute one benchmark Case under the Marketed Prose 'SDD' Control Arm."""
    ws = provision_scratch_workspace(
        deps.work_root,
        _arm_workspace_slug("sdd", task, deps.config),
        task.package_name,
        deps.jezz_root,
        sync_venv=deps.config.sync_workspace_venv,
        language=task.language,
    )
    _seed_challenge_workspace(ws.resolved_path, task)
    arch_model, impl_model = _resolve_sdd_arm_models(model, deps)
    sink = TranscriptSink()
    arch_model = wrap_model_with_transcript(arch_model, sink)
    impl_model = wrap_model_with_transcript(impl_model, sink)
    t0 = time.perf_counter()
    try:
        tel = await execute_sdd_prose_pipeline(
            ws.resolved_path,
            task,
            impl_model,
            deps.config,
            architect_model=arch_model,
            gate_runner=deps.gate_runner,
        )
        elapsed = time.perf_counter() - t0
        metrics = ArmExecutionMetrics(
            arm=BenchmarkArm.SDD_PROSE,
            completed_cleanly=True,
            sdd_markdown_valid=tel.sdd_markdown_valid,
            spec_review_lines=tel.spec_review_lines,
            requests=tel.requests,
            tool_calls=tel.tool_calls,
            input_tokens=tel.input_tokens,
            output_tokens=tel.output_tokens,
            cache_read_tokens=tel.cache_read_tokens,
            cache_write_tokens=tel.cache_write_tokens,
            wall_clock_sec=elapsed,
        )
    except _RECOVERABLE_ARM_ERRORS as exc:
        elapsed = time.perf_counter() - t0
        metrics = _failed_arm_metrics(
            BenchmarkArm.SDD_PROSE,
            _count_disk_sdd_spec_lines(ws.resolved_path),
            elapsed,
            f"{type(exc).__name__}: {str(exc)[:300]}",
            sink,
        )
    except ExceptionGroup as group_exc:
        note = _extract_recoverable_group_note(group_exc)
        if note is None:
            raise
        elapsed = time.perf_counter() - t0
        metrics = _failed_arm_metrics(
            BenchmarkArm.SDD_PROSE,
            _count_disk_sdd_spec_lines(ws.resolved_path),
            elapsed,
            note,
            sink,
        )
    art_dir, sha = _maybe_persist_bundle(deps, BenchmarkArm.SDD_PROSE, task, ws.resolved_path, sink)
    if art_dir or sha:
        metrics = metrics.model_copy(update={"artifact_rel_dir": art_dir, "transcript_sha256": sha})
    raw_outcome = grade_workspace_artifacts(ws.resolved_path, task, metrics, deps.verifier)
    outcome = _enrich_matrix_outcome(ws.resolved_path, task, raw_outcome, deps.verifier, False)
    _record_outcome_telemetry(outcome)
    return outcome


def _with_extra_workspace_root(eco: EcosystemManifest, pkg_name: str) -> EcosystemManifest:
    return EcosystemManifest(
        runtime_roots=eco.runtime_roots,
        dev_roots=eco.dev_roots,
        workspace_roots=frozenset(eco.workspace_roots | {pkg_name, "src", "tests"}),
        module_prefix=eco.module_prefix,
    )


def _build_pce_inspector(
    ws_path: Path,
    package_name: str,
    language: SupportedLanguage = SupportedLanguage.PYTHON,
) -> BuildingInspector:
    base = BuildingInspector.from_workspace(ws_path)
    if language == SupportedLanguage.PYTHON:
        manifest = ManifestDependencies(
            runtime_roots=base.manifest.runtime_roots,
            dev_roots=base.manifest.dev_roots,
            workspace_roots=frozenset(base.manifest.workspace_roots | {package_name, "tests"}),
        )
        return BuildingInspector(
            manifest=manifest,
            custom_registry=base.custom_registry,
            workspace_root=base.workspace_root,
        )
    poly = base.polyglot_manifest
    enriched = PolyglotManifest(
        python=poly.python,
        typescript=(
            _with_extra_workspace_root(poly.typescript, package_name)
            if language == SupportedLanguage.TYPESCRIPT
            else poly.typescript
        ),
        rust=(
            _with_extra_workspace_root(poly.rust, package_name)
            if language == SupportedLanguage.RUST
            else poly.rust
        ),
        go=(
            _with_extra_workspace_root(poly.go, package_name)
            if language == SupportedLanguage.GO
            else poly.go
        ),
    )
    return BuildingInspector(
        manifest=base.manifest,
        polyglot_manifest=enriched,
        custom_registry=base.custom_registry,
        workspace_root=base.workspace_root,
    )


def _build_isolated_model_suite(
    fallback_model: GuardedModel,
    deps: BenchmarkHarnessDeps,
) -> PceModelSuite:
    if deps.suite_factory is not None:
        return deps.suite_factory()
    if deps.model_factory is None:
        return uniform_model_suite(fallback_model)
    return PceModelSuite(
        frame_model=deps.model_factory(),
        inspect_model=deps.model_factory(),
        specify_model=deps.model_factory(),
        instrument_model=deps.model_factory(),
        synthesize_model=deps.model_factory(),
        hypothesize_model=deps.model_factory(),
        refactor_model=deps.model_factory(),
        decompose_model=deps.model_factory(),
        inspect_env_model=deps.model_factory(),
        consult_model=deps.model_factory(),
        curate_memory_model=deps.model_factory(),
        provision_model=deps.model_factory(),
    )


@jezz_callable
async def run_pce_treatment_case(
    task: BenchmarkTaskSpec,
    model: GuardedModel,
    deps: GuardedHarnessDeps,
) -> ArmRunOutcome:
    """Execute one benchmark Case under the Jezz PCE + JBC v1.3 Treatment Arm."""
    ws = provision_scratch_workspace(
        deps.work_root,
        _arm_workspace_slug("pce", task, deps.config),
        task.package_name,
        deps.jezz_root,
        sync_venv=deps.config.sync_workspace_venv,
        language=task.language,
    )
    _seed_challenge_workspace(ws.resolved_path, task)
    halted_for_elicit = False
    mandate_lines = len(task.mandate.model_dump_json(indent=2).splitlines())
    synth_cap = (
        min(64, max(deps.config.request_limit_per_step, 36))
        if deps.config.request_limit_per_step >= 16
        else deps.config.request_limit_per_step
    )
    budget = PceRuntimeBudget(
        prompt_cache_mode=deps.config.prompt_cache_mode,
        agent_timeout_sec=deps.config.agent_timeout_sec,
        request_limit_per_step=deps.config.request_limit_per_step,
        tool_calls_limit_per_step=deps.config.tool_calls_limit_per_step,
        total_tokens_limit_per_step=deps.config.total_tokens_limit_per_step,
        phase_request_overrides={
            BehaviorKind.INSTRUMENT: synth_cap,
            BehaviorKind.SYNTHESIZE: synth_cap,
            BehaviorKind.REFACTOR: synth_cap,
            BehaviorKind.DELEGATE: synth_cap,
        },
    )
    suite = _build_isolated_model_suite(model, deps)
    sink = TranscriptSink()
    suite = _wrap_pce_suite_transcript(suite, sink)
    orchestrator = PceWorkflowOrchestrator(
        suite,
        inspector=_build_pce_inspector(ws.resolved_path, task.package_name, task.language),
        gate_runner=deps.gate_runner,
        budget=budget,
    )
    t0 = time.perf_counter()
    try:
        res = (
            await orchestrator.execute_prompt(ws.resolved_path, task.prompt)
            if task.requires_elicit_halt
            else await orchestrator.execute_mandate(ws.resolved_path, task.mandate)
        )
        elapsed = time.perf_counter() - t0
        halted_for_elicit = res.status == PceRunStatus.HALTED_FOR_ELICITATION
        certified = res.status == PceRunStatus.OCCUPANCY_CERTIFIED
        framed_lines = len(res.mandate.model_dump_json(indent=2).splitlines())
        metrics = ArmExecutionMetrics(
            arm=BenchmarkArm.JEZZ_PCE,
            completed_cleanly=certified,
            sdd_markdown_valid=False,
            spec_review_lines=framed_lines,
            requests=sum(t.requests for t in res.telemetry),
            tool_calls=sum(t.tool_calls for t in res.telemetry),
            input_tokens=sum(t.input_tokens for t in res.telemetry),
            output_tokens=sum(t.output_tokens for t in res.telemetry),
            cache_read_tokens=sum(t.cache_read_tokens for t in res.telemetry),
            cache_write_tokens=sum(t.cache_write_tokens for t in res.telemetry),
            wall_clock_sec=elapsed,
            pce_remediation_rollbacks=len(res.falsified_paths),
            failure_note="" if certified else f"PCE status={res.status}",
        )
    except _RECOVERABLE_ARM_ERRORS as exc:
        elapsed = time.perf_counter() - t0
        metrics = _failed_arm_metrics(
            BenchmarkArm.JEZZ_PCE,
            mandate_lines,
            elapsed,
            f"{type(exc).__name__}: {str(exc)[:300]}",
            sink,
        )
    except ExceptionGroup as group_exc:
        note = _extract_recoverable_group_note(group_exc)
        if note is None:
            raise
        elapsed = time.perf_counter() - t0
        metrics = _failed_arm_metrics(
            BenchmarkArm.JEZZ_PCE,
            mandate_lines,
            elapsed,
            note,
            sink,
        )
    art_dir, sha = _maybe_persist_bundle(deps, BenchmarkArm.JEZZ_PCE, task, ws.resolved_path, sink)
    if art_dir or sha:
        metrics = metrics.model_copy(update={"artifact_rel_dir": art_dir, "transcript_sha256": sha})
    raw_outcome = grade_workspace_artifacts(ws.resolved_path, task, metrics, deps.verifier)
    outcome = _enrich_matrix_outcome(
        ws.resolved_path, task, raw_outcome, deps.verifier, halted_for_elicit
    )
    _record_outcome_telemetry(outcome)
    return outcome


def _compute_trial_rate_stddev(
    outcomes: Sequence[ArmRunOutcome],
    predicate: Callable[[ArmRunOutcome], bool],
) -> float:
    by_trial: dict[int, list[float]] = {}
    for item in outcomes:
        by_trial.setdefault(item.trial_index, []).append(1.0 if predicate(item) else 0.0)
    if len(by_trial) <= 1:
        return 0.0
    rates = [sum(vals) / len(vals) for vals in by_trial.values() if vals]
    if len(rates) <= 1:
        return 0.0
    mean_r = sum(rates) / len(rates)
    variance = sum((r - mean_r) ** 2 for r in rates) / (len(rates) - 1)
    return round(min(1.0, math.sqrt(max(0.0, variance))), 4)


@icontract.require(lambda outcomes: len(outcomes) >= 1)
@icontract.ensure(lambda outcomes, result: result.cases_total == len(outcomes))
@jezz_callable
def summarize_arm_outcomes(
    arm: BenchmarkArm,
    outcomes: Annotated[Sequence[ArmRunOutcome], Field(min_length=1, max_length=256)],
    *,
    trials_per_case: Annotated[int, Field(ge=1, le=16)] | None = None,
    base_seed: Annotated[int, Field(ge=0, le=1_000_000_000_000)] = 0,
) -> ArmAggregateSummary:
    """Aggregate JBC safety, held-out oracle survival, complexity, and cost across cases."""
    n = len(outcomes)
    inferred_trials = max(1, len({o.trial_index for o in outcomes}))
    eff_trials = trials_per_case if trials_per_case is not None else inferred_trials
    eff_seed = base_seed if base_seed > 0 else min((o.seed for o in outcomes), default=0)
    return ArmAggregateSummary(
        arm=arm,
        cases_total=n,
        trials_per_case=eff_trials,
        base_seed=eff_seed,
        cases_jbc_occupiable=sum(1 for o in outcomes if o.jbc_occupiable),
        cases_zero_life_safety=sum(1 for o in outcomes if o.life_safety_violations == 0),
        cases_oracle_passed=sum(1 for o in outcomes if o.oracle_verdict.passed),
        cases_mypy_strict_passed=sum(1 for o in outcomes if o.oracle_verdict.mypy_strict_passed),
        cases_self_tests_passed=sum(1 for o in outcomes if o.oracle_verdict.self_tests_passed),
        cases_sdd_markdown_valid=sum(1 for o in outcomes if o.sdd_markdown_valid),
        total_life_safety_violations=sum(o.life_safety_violations for o in outcomes),
        total_structural_violations=sum(o.structural_violations for o in outcomes),
        total_maintainability_violations=sum(o.maintainability_violations for o in outcomes),
        total_jbc_violations=sum(o.total_jbc_violations for o in outcomes),
        mean_oracle_survival_rate=round(
            sum(o.oracle_verdict.survival_rate for o in outcomes) / n, 4
        ),
        mean_max_cognitive_complexity=round(
            sum(o.structural.max_cognitive_complexity for o in outcomes) / n, 2
        ),
        mean_max_class_lcom4=round(sum(o.structural.max_class_lcom4 for o in outcomes) / n, 2),
        total_elif_branches=sum(o.structural.total_elif_branches for o in outcomes),
        mean_spec_review_lines=round(sum(o.spec_review_lines for o in outcomes) / n, 1),
        total_input_tokens=sum(o.input_tokens for o in outcomes),
        total_output_tokens=sum(o.output_tokens for o in outcomes),
        total_cache_read_tokens=sum(o.cache_read_tokens for o in outcomes),
        total_cache_write_tokens=sum(o.cache_write_tokens for o in outcomes),
        mean_wall_clock_sec=round(sum(o.wall_clock_sec for o in outcomes) / n, 2),
        trial_oracle_pass_stddev=_compute_trial_rate_stddev(
            outcomes, lambda o: o.oracle_verdict.passed
        ),
        trial_jbc_occupiable_stddev=_compute_trial_rate_stddev(
            outcomes, lambda o: o.jbc_occupiable
        ),
    )


@jezz_callable
async def run_ab_benchmark(
    model: GuardedModel,
    deps: GuardedHarnessDeps,
    *,
    model_label: IdentifierStr = "model",
    dataset: GuardedDataset | None = None,
    control_model: GuardedModel | None = None,
) -> AbBenchmarkComparison:
    """Run controlled pydantic-evals A/B evaluation across Control (SDD) and Treatment (PCE)."""
    raw_ds = dataset if dataset is not None else build_track4_dataset()
    active_ds = expand_dataset_for_trials(
        raw_ds,
        trials_per_case=deps.config.trials_per_case,
        base_seed=deps.config.base_seed,
    )
    active_ctrl_model = control_model if control_model is not None else model

    async def _control_sdd_task(spec: BenchmarkTaskSpec) -> ArmRunOutcome:
        return await run_sdd_control_case(spec, active_ctrl_model, deps)

    async def _treatment_pce_task(spec: BenchmarkTaskSpec) -> ArmRunOutcome:
        return await run_pce_treatment_case(spec, model, deps)

    ctrl_report = await active_ds.evaluate(
        _control_sdd_task,
        name="control_sdd_prose",
        max_concurrency=deps.config.max_concurrency,
        progress=False,
    )
    treat_report = await active_ds.evaluate(
        _treatment_pce_task,
        name="treatment_jezz_pce",
        max_concurrency=deps.config.max_concurrency,
        progress=False,
    )
    ctrl_outcomes = tuple(c.output for c in ctrl_report.cases)
    treat_outcomes = tuple(c.output for c in treat_report.cases)
    diff_rendered = treat_report.render(width=140, baseline=ctrl_report)[:65_000]
    t_cnt = deps.config.trials_per_case
    b_seed = deps.config.base_seed

    return AbBenchmarkComparison(
        dataset_name=active_ds.name,
        model_label=model_label,
        prompt_cache_mode=deps.config.prompt_cache_mode,
        control_summary=summarize_arm_outcomes(
            BenchmarkArm.SDD_PROSE, ctrl_outcomes, trials_per_case=t_cnt, base_seed=b_seed
        ),
        treatment_summary=summarize_arm_outcomes(
            BenchmarkArm.JEZZ_PCE, treat_outcomes, trials_per_case=t_cnt, base_seed=b_seed
        ),
        control_outcomes=ctrl_outcomes,
        treatment_outcomes=treat_outcomes,
        pydantic_evals_diff_table=diff_rendered,
    )


def _format_case_row(
    ctrl: ArmRunOutcome, treat: ArmRunOutcome, *, multi_trial: bool = False
) -> str:
    c_codes = ",".join(ctrl.violated_code_ids[:4]) or "0"
    t_codes = ",".join(treat.violated_code_ids[:4]) or "0"
    cid = f"{ctrl.case_id}@t{ctrl.trial_index + 1}" if multi_trial else ctrl.case_id
    return (
        f"| `{cid}` "
        f"| `{ctrl.life_safety_violations}` / `{ctrl.total_jbc_violations}` ({c_codes}) "
        f"| `{treat.life_safety_violations}` / `{treat.total_jbc_violations}` ({t_codes}) "
        f"| `{ctrl.oracle_verdict.passed}` ({ctrl.oracle_verdict.survival_rate:.0%}) "
        f"| `{treat.oracle_verdict.passed}` ({treat.oracle_verdict.survival_rate:.0%}) "
        f"| `{ctrl.spec_review_lines}` vs `{treat.spec_review_lines}` |"
    )


def _metric_row(label: str, ctrl_val: str, treat_val: str) -> str:
    return f"| {label} | {ctrl_val} | {treat_val} |"


def _build_neutral_summary_lines(
    c: ArmAggregateSummary,
    t: ArmAggregateSummary,
    c_outs: Sequence[ArmRunOutcome] = (),
    t_outs: Sequence[ArmRunOutcome] = (),
) -> list[str]:
    c_orc = f"`{c.cases_oracle_passed}/{c.cases_total}` (`{c.mean_oracle_survival_rate:.1%}`)"
    t_orc = f"`{t.cases_oracle_passed}/{t.cases_total}` (`{t.mean_oracle_survival_rate:.1%}`)"
    c_src = (
        sum(1 for o in c_outs if o.oracle_verdict.src_typecheck_passed)
        if c_outs
        else c.cases_mypy_strict_passed
    )
    t_src = (
        sum(1 for o in t_outs if o.oracle_verdict.src_typecheck_passed)
        if t_outs
        else t.cases_mypy_strict_passed
    )
    c_tok = f"`{c.total_input_tokens:,}` / `{c.total_output_tokens:,}`"
    t_tok = f"`{t.total_input_tokens:,}` / `{t.total_output_tokens:,}`"
    c_cache = (
        f"`{c.total_cache_read_tokens:,}` (`{c.cache_hit_ratio:.1%}`) "
        f"/ `{c.effective_billed_input_tokens:,.0f}`"
    )
    t_cache = (
        f"`{t.total_cache_read_tokens:,}` (`{t.cache_hit_ratio:.1%}`) "
        f"/ `{t.effective_billed_input_tokens:,.0f}`"
    )
    return [
        "### Methodology-Neutral Correctness & Cost (`Compiler`, `Self-Tests`, `Held-Out Oracle`)",
        "",
        "| Metric | Control (`SDD` Prose) | Treatment (`Jezz PCE`) |",
        "| :--- | :---: | :---: |",
        _metric_row("Held-Out Property Oracle Pass Rate", c_orc, t_orc),
        _metric_row(
            "Static Typecheck (`src/` only)",
            f"`{c_src}/{c.cases_total}`",
            f"`{t_src}/{t.cases_total}`",
        ),
        _metric_row(
            "Static Typecheck (`src/` + `tests/`)",
            f"`{c.cases_mypy_strict_passed}/{c.cases_total}`",
            f"`{t.cases_mypy_strict_passed}/{t.cases_total}`",
        ),
        _metric_row(
            "Arm Self-Tests Pass Rate",
            f"`{c.cases_self_tests_passed}/{c.cases_total}`",
            f"`{t.cases_self_tests_passed}/{t.cases_total}`",
        ),
        _metric_row(
            "Mean Human-Reviewed Spec Lines",
            f"`{c.mean_spec_review_lines}`",
            f"`{t.mean_spec_review_lines}`",
        ),
        _metric_row("Total Tokens (`In` / `Out`)", c_tok, t_tok),
        _metric_row("Cache Read (`Hit%`) / Effective Billed In", c_cache, t_cache),
        _metric_row(
            "Mean Wall-Clock Latency per Case",
            f"`{c.mean_wall_clock_sec}s`",
            f"`{t.mean_wall_clock_sec}s`",
        ),
    ]


def _build_statutory_summary_lines(c: ArmAggregateSummary, t: ArmAggregateSummary) -> list[str]:
    return [
        "### JBC v1.3 Statutory Conformance (`jezz` Codebook)",
        "",
        "| Statutory Metric | Control (`SDD` Prose) | Treatment (`Jezz PCE`) |",
        "| :--- | :---: | :---: |",
        _metric_row(
            "JBC v1.3 Occupiable Cases (`0` violations)",
            f"`{c.cases_jbc_occupiable}/{c.cases_total}`",
            f"`{t.cases_jbc_occupiable}/{t.cases_total}`",
        ),
        _metric_row(
            "Cases with Zero `LIFE_SAFETY` Defects",
            f"`{c.cases_zero_life_safety}/{c.cases_total}`",
            f"`{t.cases_zero_life_safety}/{t.cases_total}`",
        ),
        _metric_row(
            "Total `LIFE_SAFETY` / All JBC Violations",
            f"`{c.total_life_safety_violations}` / `{c.total_jbc_violations}`",
            f"`{t.total_life_safety_violations}` / `{t.total_jbc_violations}`",
        ),
        _metric_row(
            "Mean Max Cognitive Complexity / `elif`s",
            f"`{c.mean_max_cognitive_complexity}` / `{c.total_elif_branches}`",
            f"`{t.mean_max_cognitive_complexity}` / `{t.total_elif_branches}`",
        ),
    ]


@jezz_callable
def format_ab_benchmark_markdown(comparison: AbBenchmarkComparison) -> BoundedText:
    """Render an executive Markdown report comparing Control (SDD) vs. Treatment (PCE)."""
    c = comparison.control_summary
    t = comparison.treatment_summary
    lines = [
        f"# Controlled A/B Benchmark — `{comparison.model_label}`",
        "",
        "## Aggregate Comparison (`Control: Prose SDD` vs. `Treatment: Jezz PCE`)",
        "",
        *_build_neutral_summary_lines(
            c, t, comparison.control_outcomes, comparison.treatment_outcomes
        ),
        "",
        *_build_statutory_summary_lines(c, t),
        "",
        "## Per-Case Breakdown",
        "",
        (
            "| Case ID | SDD `LIFE_SAFETY`/Total | PCE `LIFE_SAFETY`/Total "
            "| SDD Oracle | PCE Oracle | Spec Lines (SDD vs PCE) |"
        ),
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    multi = c.trials_per_case > 1 or any(o.trial_index > 0 for o in comparison.control_outcomes)
    by_key_treat = {(o.case_id, o.trial_index): o for o in comparison.treatment_outcomes}
    for ctrl in comparison.control_outcomes:
        treat = by_key_treat.get((ctrl.case_id, ctrl.trial_index))
        if treat is not None:
            lines.append(_format_case_row(ctrl, treat, multi_trial=multi))
    lines.extend(
        [
            "",
            "## `pydantic-evals` Baseline Diff Table",
            "",
            "```text",
            comparison.pydantic_evals_diff_table.rstrip(),
            "```",
        ]
    )
    return "\n".join(lines)[:65_536]
