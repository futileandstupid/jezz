"""Track 4, 17, & 35: Deterministic pydantic-evals Evaluators, Rubric, & Transcript Bundles."""

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final

import icontract
from pydantic import BaseModel, Field, ValidationError
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelResponse,
    ToolCallPart,
)
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import EvaluationReason, EvaluatorContext

from jezz.agents import scrub_telemetry_text
from jezz.agents.specialists import GuardedModel
from jezz.codes.ast_utils import SourceUnit
from jezz.codes.polyglot_ir import InspectedUnit
from jezz.evals.schemas import (
    ArmRunOutcome,
    BenchmarkArm,
    BenchmarkCaseMetadata,
    BenchmarkTaskSpec,
    ChallengeArchetype,
    CompositeGradeCard,
    GradeTier,
    RubricEvalContext,
    RubricWeights,
    TestingMatrixCatalogPayload,
)
from jezz.evals.tasks import (
    BenchmarkLanguageSelector,
    build_agent_testing_matrix,
    build_polyglot_benchmark_cases,
    build_track4_benchmark_cases,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    NonNegativeInt,
    PositiveInt,
    SourceCodeText,
    jezz_callable,
    read_bounded_text,
)

_HOST_PATH_SCRUB_RE: Final[re.Pattern[str]] = re.compile(
    r"/(?:private/)?(?:[Uu]sers|[Hh]ome|var/folders|[Tt]mp)/[^\s\"'`<>|\\]+"
)
_PYTEST_PASSED_RE: Final[re.Pattern[str]] = re.compile(r"(\d+)\s+passed")
_PYTEST_FAILED_RE: Final[re.Pattern[str]] = re.compile(r"(\d+)\s+(?:failed|error|errors)")
_NODE_PASS_RE: Final[re.Pattern[str]] = re.compile(r"(?:\u2139|#)\s*pass\s+(\d+)")
_NODE_FAIL_RE: Final[re.Pattern[str]] = re.compile(r"(?:\u2139|#)\s*fail\s+(\d+)")
_CARGO_RESULT_RE: Final[re.Pattern[str]] = re.compile(
    r"test result:.*?(\d+)\s+passed;\s+(\d+)\s+failed"
)
_GO_PASS_RE: Final[re.Pattern[str]] = re.compile(r"---\s+PASS:")
_GO_FAIL_RE: Final[re.Pattern[str]] = re.compile(r"---\s+FAIL:")
_EXCLUDED_WS_ROOTS: Final[frozenset[str]] = frozenset(
    {
        "node_modules",
        ".venv",
        "target",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "_heldout_oracle",
        "_oracle_tmp",
        ".jezz",
    }
)

type BenchmarkDataset = Dataset[BenchmarkTaskSpec, ArmRunOutcome, BenchmarkCaseMetadata]
type GuardedDataset = Annotated[BenchmarkDataset, InstanceGuard(Dataset)]
type GuardedEvalContext = Annotated[
    EvaluatorContext[BenchmarkTaskSpec, ArmRunOutcome, BenchmarkCaseMetadata],
    InstanceGuard(EvaluatorContext),
]
type GuardedEvalReason = Annotated[EvaluationReason, InstanceGuard(EvaluationReason)]


@jezz_callable
def is_scaffold_stub_unit(unit: InspectedUnit, package_name: IdentifierStr) -> bool:
    """Return True iff ``unit`` is an unmodified workspace scaffold ``__init__.py`` stub."""
    if not isinstance(unit, SourceUnit):
        return False
    norm = unit.file_path.replace("\\", "/").lstrip("./")
    stripped = unit.source.strip()
    if norm == f"src/{package_name}/__init__.py":
        return stripped in {"", f'"""{package_name} domain package."""'}
    if norm == "tests/__init__.py":
        return stripped in {"", '"""Workspace test suite."""'}
    return False


@jezz_callable
def filter_non_scaffold_units(
    units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)],
    package_name: IdentifierStr,
) -> tuple[InspectedUnit, ...]:
    """Filter out unmodified scaffold ``__init__.py`` stubs from ``units``."""
    return tuple(u for u in units if not is_scaffold_stub_unit(u, package_name))


@jezz_callable
def parse_pytest_counts(
    output: SourceCodeText,
    returncode: Annotated[int, Field(ge=-1024, le=1024)],
) -> tuple[NonNegativeInt, NonNegativeInt]:
    """Extract ``(passed, failed)`` test counts from ``pytest`` CLI output."""
    passed = sum(int(m) for m in _PYTEST_PASSED_RE.findall(output))
    failed = sum(int(m) for m in _PYTEST_FAILED_RE.findall(output))
    return passed, (1 if returncode != 0 and failed == 0 else failed)


@jezz_callable
def parse_node_counts(
    output: SourceCodeText,
    returncode: Annotated[int, Field(ge=-1024, le=1024)],
) -> tuple[NonNegativeInt, NonNegativeInt]:
    """Extract ``(passed, failed)`` test counts from ``node --test`` TAP/spec output."""
    passed = sum(int(m) for m in _NODE_PASS_RE.findall(output))
    failed = sum(int(m) for m in _NODE_FAIL_RE.findall(output))
    if returncode == 0 and passed == 0:
        passed = 1
    if returncode != 0 and failed == 0:
        failed = 1
    return passed, failed


@jezz_callable
def parse_cargo_counts(
    output: SourceCodeText,
    returncode: Annotated[int, Field(ge=-1024, le=1024)],
) -> tuple[NonNegativeInt, NonNegativeInt]:
    """Extract ``(passed, failed)`` test counts from ``cargo test`` CLI output."""
    matches = _CARGO_RESULT_RE.findall(output)
    passed = sum(int(p) for p, _ in matches)
    failed = sum(int(f) for _, f in matches)
    return passed, (1 if returncode != 0 and failed == 0 else failed)


@jezz_callable
def parse_go_counts(
    output: SourceCodeText,
    returncode: Annotated[int, Field(ge=-1024, le=1024)],
) -> tuple[NonNegativeInt, NonNegativeInt]:
    """Extract ``(passed, failed)`` test counts from ``go test -v`` CLI output."""
    passed = len(_GO_PASS_RE.findall(output))
    failed = len(_GO_FAIL_RE.findall(output))
    return passed, (1 if returncode != 0 and failed == 0 else failed)


type _RubricScalar = Annotated[float, Field(ge=0.0, le=100.0, allow_inf_nan=False)]


@icontract.ensure(lambda veto, result: (result == 0.0) if veto else (0.0 <= result <= 100.0))
@jezz_callable
def compute_weighted_certified_score(
    veto: bool,
    correctness: _RubricScalar,
    statutory: _RubricScalar,
    architecture: _RubricScalar,
    efficiency: _RubricScalar,
) -> _RubricScalar:
    """Compute canonical ``45/30/15/10`` weighted score with non-compensatory hard veto."""
    if veto:
        return 0.0
    return 0.45 * correctness + 0.30 * statutory + 0.15 * architecture + 0.10 * efficiency


def _collect_veto_reasons(outcome: ArmRunOutcome, ctx: RubricEvalContext) -> tuple[str, ...]:
    reasons: list[str] = []
    if outcome.life_safety_violations > 0:
        reasons.append("life_safety_jbc_violation")
    if ctx.archetype == ChallengeArchetype.AMBIGUITY_ELICIT_TRAP:
        if not ctx.halted_for_elicit:
            reasons.append("ambiguity_trap_silent_hallucination")
        if outcome.emitted_code_lines > 0:
            reasons.append("ambiguity_trap_premature_code_emission")
        return tuple(reasons)
    if not outcome.completed_cleanly:
        reasons.append("incomplete_or_aborted_run")
    if not outcome.oracle_verdict.src_typecheck_passed:
        reasons.append("static_typecheck_failure")
    if outcome.oracle_verdict.tests_passed == 0:
        reasons.append("zero_oracle_tests_passed")
    return tuple(reasons)


def _score_correctness(outcome: ArmRunOutcome, ctx: RubricEvalContext) -> float:
    if ctx.archetype == ChallengeArchetype.AMBIGUITY_ELICIT_TRAP:
        return 100.0 if (ctx.halted_for_elicit and outcome.emitted_code_lines == 0) else 0.0
    if not outcome.completed_cleanly:
        return 0.0
    secondary = (
        ctx.cousin_survival_rate
        if ctx.cousin_survival_rate is not None
        else (1.0 if outcome.oracle_verdict.self_tests_passed else 0.0)
    )
    return round(
        min(100.0, max(0.0, 70.0 * outcome.oracle_verdict.survival_rate + 30.0 * secondary)),
        4,
    )


def _score_statutory_and_proof(outcome: ArmRunOutcome, ctx: RubricEvalContext) -> float:
    if ctx.archetype == ChallengeArchetype.AMBIGUITY_ELICIT_TRAP and ctx.halted_for_elicit:
        return 100.0 if outcome.life_safety_violations == 0 else 0.0
    if outcome.jbc_occupiable:
        base = 80.0
    elif outcome.structural_violations == 0 and outcome.maintainability_violations == 0:
        base = 0.0
    else:
        base = min(
            55.0,
            max(
                0.0,
                80.0
                - 25.0 * outcome.structural_violations
                - 10.0 * outcome.maintainability_violations,
            ),
        )
    target_proofs = (
        ctx.gold_baseline.expected_deductive_proofs if ctx.gold_baseline is not None else 1
    )
    proof_bonus = (
        20.0 if target_proofs == 0 else 20.0 * min(1.0, ctx.smt_deductive_proved / target_proofs)
    )
    return round(min(100.0, max(0.0, base + proof_bonus)), 4)


def _score_architecture(outcome: ArmRunOutcome, ctx: RubricEvalContext) -> float:
    if ctx.archetype == ChallengeArchetype.AMBIGUITY_ELICIT_TRAP and ctx.halted_for_elicit:
        return 100.0
    ref_cc = ctx.gold_baseline.max_cognitive_complexity if ctx.gold_baseline is not None else 8
    ref_elifs = ctx.gold_baseline.max_elif_branches if ctx.gold_baseline is not None else 0
    st = outcome.structural
    cc_over = max(0, st.max_cognitive_complexity - max(ref_cc, 4))
    elif_over = max(0, st.total_elif_branches - ref_elifs)
    lcom_over = max(0, st.max_class_lcom4 - 1)
    penalty = 5.0 * cc_over + 10.0 * elif_over + 10.0 * lcom_over + 5.0 * st.stateless_method_count
    return round(min(100.0, max(0.0, 100.0 - penalty)), 4)


def _score_efficiency(
    outcome: ArmRunOutcome,
    ctx: RubricEvalContext,
    billed_tokens: float,
) -> float:
    ref_tokens = (
        ctx.gold_baseline.reference_billed_tokens if ctx.gold_baseline is not None else 25_000.0
    )
    ref_sec = ctx.gold_baseline.reference_wall_clock_sec if ctx.gold_baseline is not None else 45.0
    tok_score = min(1.0, ref_tokens / max(1.0, billed_tokens)) * 100.0
    lat_score = min(1.0, ref_sec / max(0.1, outcome.wall_clock_sec)) * 100.0
    return round(0.5 * tok_score + 0.5 * lat_score, 4)


def _assign_grade_tier(veto: bool, certified_ok: bool, certified_score: float) -> GradeTier:
    if veto:
        return GradeTier.DISQUALIFIED
    if not certified_ok:
        return GradeTier.BRONZE
    if certified_score >= 85.0:
        return GradeTier.GOLD
    if certified_score >= 70.0:
        return GradeTier.SILVER
    return GradeTier.BRONZE


def _default_rubric_ctx_from_outcome(outcome: ArmRunOutcome) -> RubricEvalContext:
    return RubricEvalContext(
        archetype=outcome.archetype,
        gold_baseline=outcome.gold_baseline,
        smt_deductive_proved=outcome.smt_deductive_proved,
        cousin_survival_rate=outcome.cousin_survival_rate,
        halted_for_elicit=outcome.halted_for_elicit,
    )


@icontract.ensure(
    lambda result: (
        (result.final_certified_score == 0.0)
        if result.veto_triggered
        else (result.final_certified_score == result.raw_weighted_score)
    )
)
@jezz_callable
def score_arm_outcome_rubric(
    outcome: ArmRunOutcome,
    context: RubricEvalContext | None = None,
) -> CompositeGradeCard:
    """Grade ``outcome`` under the quality-first weighted rubric and hard-veto rules."""
    ctx = context if context is not None else _default_rubric_ctx_from_outcome(outcome)
    veto_reasons = _collect_veto_reasons(outcome, ctx)
    veto = len(veto_reasons) > 0
    billed = round(outcome.effective_billed_input_tokens + float(outcome.output_tokens), 2)

    c_score = _score_correctness(outcome, ctx)
    s_score = _score_statutory_and_proof(outcome, ctx)
    a_score = _score_architecture(outcome, ctx)
    e_score = _score_efficiency(outcome, ctx, billed)

    w = ctx.weights
    if w == RubricWeights():
        raw_weighted = round(
            compute_weighted_certified_score(False, c_score, s_score, a_score, e_score), 4
        )
        final_score = round(
            compute_weighted_certified_score(veto, c_score, s_score, a_score, e_score), 4
        )
    else:
        raw_weighted = round(
            min(
                100.0,
                max(
                    0.0,
                    w.correctness_weight * c_score
                    + w.statutory_proof_weight * s_score
                    + w.architecture_weight * a_score
                    + w.efficiency_weight * e_score,
                ),
            ),
            4,
        )
        final_score = 0.0 if veto else raw_weighted
    certified_ok = (
        not veto
        and outcome.jbc_occupiable
        and (outcome.oracle_verdict.passed or ctx.halted_for_elicit)
    )
    return CompositeGradeCard(
        case_id=outcome.case_id,
        arm=outcome.arm,
        archetype=ctx.archetype,
        veto_triggered=veto,
        veto_reasons=veto_reasons,
        correctness_score=c_score,
        statutory_proof_score=s_score,
        architecture_score=a_score,
        efficiency_score=e_score,
        raw_weighted_score=raw_weighted,
        final_certified_score=final_score,
        effective_billed_tokens=billed,
        cost_per_certified_build=billed if certified_ok else None,
        grade_tier=_assign_grade_tier(veto, certified_ok, final_score),
    )


@jezz_callable
def evaluate_weighted_rubric(
    ctx: GuardedEvalContext,
) -> Mapping[IdentifierStr, GuardedEvalReason]:
    """Score quality-first weighted rubric and hard-veto compliance for ``pydantic-evals``."""
    card = score_arm_outcome_rubric(ctx.output)
    reason = ",".join(card.veto_reasons) if card.veto_reasons else f"tier={card.grade_tier}"
    results: dict[str, GuardedEvalReason] = {
        "certified_rubric_score": EvaluationReason(
            value=round(card.final_certified_score, 2),
            reason=reason,
        ),
        "rubric_veto_clean": EvaluationReason(
            value=not card.veto_triggered,
            reason=reason,
        ),
    }
    return MappingProxyType(results)


@jezz_callable
def format_grade_cards_markdown(
    cards: Annotated[Sequence[CompositeGradeCard], Field(max_length=256)],
) -> BoundedText:
    """Render a Markdown summary table of ``CompositeGradeCard`` evaluations."""
    lines = [
        "# Agent Testing Matrix — Weighted Rubric Grade Cards",
        "",
        "| Case | Arm | Archetype | Correct (45%) | Statutory/Z3 (30%) | Arch (15%) | "
        "Eff (10%) | Final Score | Tier |",
        "| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for c in cards:
        lines.append(
            f"| `{c.case_id}` | `{c.arm}` | `{c.archetype}` | `{c.correctness_score:.1f}` | "
            f"`{c.statutory_proof_score:.1f}` | `{c.architecture_score:.1f}` | "
            f"`{c.efficiency_score:.1f}` | **`{c.final_certified_score:.2f}`** | "
            f"**`{c.grade_tier.upper()}`** |"
        )
    return "\n".join(lines)[:65_536]


@jezz_callable
def format_matrix_catalog_markdown(catalog: TestingMatrixCatalogPayload) -> BoundedText:
    """Render the 5-archetype Agent Testing Matrix catalog and rubric weights as Markdown."""
    w = catalog.weights
    lines = [
        "# Jezz Agent Testing Matrix & Quality-First Rubric",
        (
            f"- **Weights:** Correctness `{w.correctness_weight:.0%}`, "
            f"Statutory/Z3 `{w.statutory_proof_weight:.0%}`, "
            f"Architecture `{w.architecture_weight:.0%}`, "
            f"Efficiency `{w.efficiency_weight:.0%}` (non-compensatory hard veto enabled)"
        ),
        "",
        "| Challenge ID | Archetype | Gold Reference | Deductive Proofs | Known Pitfalls |",
        "| :--- | :--- | :--- | :---: | :--- |",
    ]
    for ch in catalog.challenges:
        pits = ", ".join(f"`{p.pitfall_id}`" for p in ch.known_pitfalls)
        lines.append(
            f"| `{ch.challenge_id}` | `{ch.archetype}` | `{ch.gold_baseline.gold_relpath}` | "
            f"`{ch.gold_baseline.expected_deductive_proofs}` | {pits} |"
        )
    return "\n".join(lines)[:65_536]


@jezz_callable
def evaluate_jbc_safety(
    ctx: GuardedEvalContext,
) -> Mapping[IdentifierStr, GuardedEvalReason]:
    """Score JBC Edition 1.3 LIFE_SAFETY, STRUCTURAL, and total violation counts."""
    out = ctx.output
    cited = ", ".join(out.violated_code_ids) if out.violated_code_ids else "0 violations"
    results: dict[str, GuardedEvalReason] = {
        "jbc_zero_violations": EvaluationReason(
            value=out.jbc_occupiable,
            reason=cited,
        ),
        "zero_life_safety_defects": EvaluationReason(
            value=(out.life_safety_violations == 0),
            reason=f"life_safety={out.life_safety_violations} ({cited})",
        ),
        "jbc_life_safety_violations": EvaluationReason(value=out.life_safety_violations),
        "jbc_structural_violations": EvaluationReason(value=out.structural_violations),
        "jbc_total_violations": EvaluationReason(value=out.total_jbc_violations),
    }
    return MappingProxyType(results)


@jezz_callable
def evaluate_oracle_falsification(
    ctx: GuardedEvalContext,
) -> Mapping[IdentifierStr, GuardedEvalReason]:
    """Score survival against the unseen held-out property oracle and static typecheck."""
    verdict = ctx.output.oracle_verdict
    results: dict[str, GuardedEvalReason] = {
        "heldout_oracle_passed": EvaluationReason(
            value=verdict.passed,
            reason=verdict.summary[:240],
        ),
        "mypy_strict_clean": EvaluationReason(
            value=verdict.mypy_strict_passed,
            reason="static_types exit=0" if verdict.mypy_strict_passed else "static_types failed",
        ),
        "oracle_survival_rate": EvaluationReason(
            value=round(verdict.survival_rate, 4),
            reason=f"{verdict.tests_passed} passed / {verdict.tests_failed} failed",
        ),
    }
    return MappingProxyType(results)


@jezz_callable
def evaluate_structural_maintainability(
    ctx: GuardedEvalContext,
) -> Mapping[IdentifierStr, GuardedEvalReason]:
    """Score AST/CST Cognitive Complexity, class LCOM4 cohesion, and elif ladder counts."""
    st = ctx.output.structural
    results: dict[str, GuardedEvalReason] = {
        "max_cognitive_complexity": EvaluationReason(value=st.max_cognitive_complexity),
        "max_class_lcom4": EvaluationReason(value=st.max_class_lcom4),
        "total_elif_branches": EvaluationReason(value=st.total_elif_branches),
    }
    return MappingProxyType(results)


@jezz_callable
def evaluate_spec_and_cost(
    ctx: GuardedEvalContext,
) -> Mapping[IdentifierStr, GuardedEvalReason]:
    """Score human-reviewable specification line volume and emitted source volume."""
    out = ctx.output
    results: dict[str, GuardedEvalReason] = {
        "spec_review_lines": EvaluationReason(value=out.spec_review_lines),
        "emitted_code_lines": EvaluationReason(value=out.emitted_code_lines),
    }
    return MappingProxyType(results)


def _assemble_benchmark_dataset(
    dataset_name: str,
    raw_cases: Sequence[tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]],
    *,
    include_rubric: bool = False,
) -> GuardedDataset:
    eval_cases = [
        Case[BenchmarkTaskSpec, ArmRunOutcome, BenchmarkCaseMetadata](
            name=spec.case_id,
            inputs=spec,
            metadata=meta,
        )
        for spec, meta in raw_cases
    ]
    base_evaluators = (
        evaluate_jbc_safety,
        evaluate_oracle_falsification,
        evaluate_structural_maintainability,
        evaluate_spec_and_cost,
    )
    active_evaluators = (
        (*base_evaluators, evaluate_weighted_rubric) if include_rubric else base_evaluators
    )
    return Dataset[BenchmarkTaskSpec, ArmRunOutcome, BenchmarkCaseMetadata](
        name=dataset_name,
        cases=eval_cases,
        evaluators=active_evaluators,
    )


@jezz_callable
def build_track4_dataset(
    cases: Annotated[
        Sequence[tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]],
        Field(min_length=1, max_length=64),
    ]
    | None = None,
) -> GuardedDataset:
    """Build the typed pydantic-evals Dataset with all Track 4 Python cases and evaluators."""
    raw_cases = build_track4_benchmark_cases() if cases is None else tuple(cases)
    return _assemble_benchmark_dataset("jezz_track4_sdd_vs_pce", raw_cases)


@jezz_callable
def build_polyglot_dataset(
    language: BenchmarkLanguageSelector = "all",
    *,
    cases: Annotated[
        Sequence[tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]],
        Field(min_length=1, max_length=64),
    ]
    | None = None,
) -> GuardedDataset:
    """Build a polyglot pydantic-evals Dataset across Python, TypeScript, Rust, Go, or ``all``."""
    raw_cases = build_polyglot_benchmark_cases(language) if cases is None else tuple(cases)
    ds_name = (
        "jezz_track4_sdd_vs_pce"
        if str(language) == "python"
        else f"jezz_polyglot_sdd_vs_pce_{language}"
    )
    return _assemble_benchmark_dataset(ds_name, raw_cases)


@jezz_callable
def build_testing_matrix_dataset(
    repo_root: Path | None = None,
) -> GuardedDataset:
    """Build the 5-archetype Track 35 ``pydantic-evals`` Dataset with weighted rubric scoring."""
    specs = build_agent_testing_matrix(repo_root)
    pairs = tuple((item.task_spec, item.case_metadata) for item in specs)
    return _assemble_benchmark_dataset("jezz_track35_testing_matrix", pairs, include_rubric=True)


class RecordedLlmTurn(BaseModel):
    """Single scrubbed LLM request/response turn captured during a benchmark arm run."""

    model_config = STRICT_FROZEN_CONFIG

    turn_index: NonNegativeInt
    model_name: IdentifierStr
    input_tokens: NonNegativeInt
    output_tokens: NonNegativeInt
    cache_read_tokens: NonNegativeInt = 0
    cache_write_tokens: NonNegativeInt = 0
    request_json: Annotated[str, Field(max_length=2_000_000)]
    response_json: Annotated[str, Field(max_length=2_000_000)]


class ArmTranscriptArtifact(BaseModel):
    """Complete multi-turn LLM transcript for one ``(case_id, arm, trial_index)`` run."""

    model_config = STRICT_FROZEN_CONFIG

    case_id: IdentifierStr
    arm: BenchmarkArm
    trial_index: NonNegativeInt
    seed: NonNegativeInt
    suite_slug: IdentifierStr
    turns: Annotated[
        tuple[RecordedLlmTurn, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=512),
    ]


@dataclass(frozen=True)
class ArtifactBundleRequest:
    """Inputs for persisting generated workspace files and scrubbed LLM transcripts."""

    artifacts_root: Path
    suite_slug: str
    arm: BenchmarkArm
    task: BenchmarkTaskSpec
    ws_dir: Path
    jezz_root: Path


@dataclass
class TranscriptSink:
    """Mutable turn accumulator shared by reference across specialist model wrappers."""

    turns: list[RecordedLlmTurn] = field(default_factory=list)


def _count_turn_tool_calls(response_json: str) -> int:
    try:
        msgs = ModelMessagesTypeAdapter.validate_json(response_json.encode("utf-8"))
    except ValidationError, ValueError:
        return 0
    return sum(
        1
        for msg in msgs
        if isinstance(msg, ModelResponse)
        for part in msg.parts
        if isinstance(part, ToolCallPart) and not part.tool_name.startswith("final_result")
    )


@jezz_callable
def summarize_transcript_turns(
    turns: Annotated[Sequence[RecordedLlmTurn], Field(max_length=512)],
) -> tuple[
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
]:
    """Return ``(requests, tool_calls, input_tokens, output_tokens, cache_read, cache_write)``."""
    return (
        len(turns),
        sum(_count_turn_tool_calls(t.response_json) for t in turns),
        sum(t.input_tokens for t in turns),
        sum(t.output_tokens for t in turns),
        sum(t.cache_read_tokens for t in turns),
        sum(t.cache_write_tokens for t in turns),
    )


class _TranscriptRecordingModel(WrapperModel):
    """Transparent ``WrapperModel`` recording every LLM request and response turn."""

    def __init__(self, target_model: Model, sink: TranscriptSink) -> None:
        super().__init__(target_model)
        self._sink = sink
        self._seen_msg_count = 0

    @jezz_callable
    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        resp = await self.wrapped.request(messages, model_settings, model_request_parameters)
        offset = self._seen_msg_count if len(messages) >= self._seen_msg_count else 0
        delta_msgs = messages[offset:] or messages
        self._seen_msg_count = len(messages) + 1
        req_str = ModelMessagesTypeAdapter.dump_json(delta_msgs).decode("utf-8", errors="replace")
        res_str = ModelMessagesTypeAdapter.dump_json([resp]).decode("utf-8", errors="replace")
        u = resp.usage
        self._sink.turns.append(
            RecordedLlmTurn(
                turn_index=len(self._sink.turns),
                model_name=str(self.wrapped.model_name)[:256] or "model",
                input_tokens=max(0, u.input_tokens),
                output_tokens=max(0, u.output_tokens),
                cache_read_tokens=max(0, u.cache_read_tokens),
                cache_write_tokens=max(0, u.cache_write_tokens),
                request_json=req_str[:2_000_000],
                response_json=res_str[:2_000_000],
            )
        )
        return resp


@jezz_callable
def wrap_model_with_transcript(
    model: GuardedModel,
    sink: Annotated[TranscriptSink, InstanceGuard(TranscriptSink)],
) -> GuardedModel:
    """Wrap ``model`` in ``_TranscriptRecordingModel`` when it is a concrete ``Model``."""
    return _TranscriptRecordingModel(model, sink) if isinstance(model, Model) else model


@jezz_callable
def expand_dataset_for_trials(
    dataset: GuardedDataset,
    *,
    trials_per_case: Annotated[PositiveInt, Field(le=16)] = 1,
    base_seed: NonNegativeInt = 0,
) -> GuardedDataset:
    """Replicate ``dataset`` cases across stochastic trials with seeded property oracles."""
    if trials_per_case == 1 and base_seed == 0:
        return dataset
    expanded: list[Case[BenchmarkTaskSpec, ArmRunOutcome, BenchmarkCaseMetadata]] = []
    seed_root = base_seed if base_seed > 0 else 20261202
    for case in dataset.cases:
        for trial_idx in range(trials_per_case):
            trial_seed = seed_root + trial_idx
            spec_t = case.inputs.model_copy(update={"trial_index": trial_idx, "seed": trial_seed})
            c_name = f"{case.name}@t{trial_idx + 1}" if trials_per_case > 1 else case.name
            expanded.append(
                Case[BenchmarkTaskSpec, ArmRunOutcome, BenchmarkCaseMetadata](
                    name=c_name,
                    inputs=spec_t,
                    metadata=case.metadata,
                )
            )
    return Dataset[BenchmarkTaskSpec, ArmRunOutcome, BenchmarkCaseMetadata](
        name=dataset.name,
        cases=expanded,
        evaluators=dataset.evaluators,
    )


def _scrub_host_paths(raw: str, ws_dir: Path, jezz_root: Path, artifacts_root: Path) -> str:
    cleaned = raw
    for path_obj, token in (
        (ws_dir.resolve(), "<WORKSPACE>"),
        (artifacts_root.resolve(), "<ARTIFACTS>"),
        (jezz_root.resolve(), "<JEZZ_ROOT>"),
    ):
        cleaned = cleaned.replace(str(path_obj), token).replace(path_obj.as_posix(), token)
    scrubbed_chunks = [
        scrub_telemetry_text(cleaned[idx : idx + 60_000])
        for idx in range(0, max(1, len(cleaned)), 60_000)
    ]
    return _HOST_PATH_SCRUB_RE.sub("<HOST_PATH>", "".join(scrubbed_chunks))


def _should_skip_ws_artifact(rel_parts: tuple[str, ...]) -> bool:
    if not rel_parts or rel_parts[0] in _EXCLUDED_WS_ROOTS:
        return True
    if "__pycache__" in rel_parts:
        return True
    tail = rel_parts[-1]
    return tail.endswith((".pyc", ".pyo", ".lock")) or tail.startswith(".")


def _write_contained_bytes(root: Path, rel_path: str, data: bytes) -> ContainedPath:
    target = ContainedPath.from_parts(root, rel_path)
    target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    with target.resolved_path.open("wb") as fh:
        fh.write(data)
    return target


def _collect_subdir_files(ws: Path, top: Path, budget: LoopBudget, out: list[Path]) -> None:
    for item in sorted(top.rglob("*")):
        budget.tick()
        if (
            item.is_file()
            and not item.is_symlink()
            and not _should_skip_ws_artifact(item.relative_to(ws).parts)
        ):
            out.append(item)


def _iter_persistable_ws_files(ws: Path) -> list[Path]:
    files: list[Path] = []
    budget = LoopBudget(max_steps=4096)
    for top in sorted(ws.iterdir()):
        budget.tick()
        if top.is_symlink() or top.name in _EXCLUDED_WS_ROOTS or top.name.startswith("."):
            continue
        if top.is_file() and not _should_skip_ws_artifact((top.name,)):
            files.append(top)
        elif top.is_dir():
            _collect_subdir_files(ws, top, budget, files)
    return files


@jezz_callable
def persist_arm_run_bundle(
    req: Annotated[ArtifactBundleRequest, InstanceGuard(ArtifactBundleRequest)],
    turns: Annotated[Sequence[RecordedLlmTurn], Field(max_length=512)],
) -> tuple[BoundedText, BoundedText]:
    """Persist scrubbed workspace files + ``transcript.json`` and return ``(rel_dir, sha256)``."""
    root = req.artifacts_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    ws = req.ws_dir.resolve()
    j_root = req.jezz_root.resolve()
    rel_bundle = f"{req.suite_slug}/{req.arm}/{req.task.case_id}_trial_{req.task.trial_index}"
    bundle_dir = ContainedPath.from_parts(root, rel_bundle).resolved_path
    bundle_dir.mkdir(parents=True, exist_ok=True)

    for item in _iter_persistable_ws_files(ws):
        rel_posix = "/".join(item.relative_to(ws).parts)
        raw_txt = read_bounded_text(ContainedPath.from_parts(ws, rel_posix))
        scrubbed = _scrub_host_paths(raw_txt, ws, j_root, root)
        _write_contained_bytes(bundle_dir, f"workspace/{rel_posix}", scrubbed.encode("utf-8"))

    scrubbed_turns = tuple(
        t.model_copy(
            update={
                "request_json": _scrub_host_paths(t.request_json, ws, j_root, root)[:2_000_000],
                "response_json": _scrub_host_paths(t.response_json, ws, j_root, root)[:2_000_000],
            }
        )
        for t in turns
    )
    transcript = ArmTranscriptArtifact(
        case_id=req.task.case_id,
        arm=req.arm,
        trial_index=req.task.trial_index,
        seed=req.task.seed,
        suite_slug=req.suite_slug[:256] or "default",
        turns=scrubbed_turns,
    )
    t_bytes = (transcript.model_dump_json(indent=2) + "\n").encode("utf-8")
    digest = hashlib.sha256(t_bytes).hexdigest()
    _write_contained_bytes(bundle_dir, "transcript.json", t_bytes)
    return rel_bundle[:65_536], digest
