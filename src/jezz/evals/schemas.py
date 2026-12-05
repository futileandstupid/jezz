"""Track 4, 7, 17, & 35: Strict frozen schemas for polyglot evaluation, matrix, & rubric."""

import ast
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from jezz.agents.caching import (
    CoercedPromptCacheMode,
    PromptCacheMode,
    compute_cache_hit_ratio,
    compute_effective_billed_input_tokens,
    compute_input_cost_savings_ratio,
)
from jezz.agents.schemas import FilePatchArtifact
from jezz.codes.adapters import parse_any_source_unit
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    IdentifierStr,
    NonEmptyStr,
    NonNegativeInt,
    PositiveInt,
    SourceCodeText,
)
from jezz.methodology.mandate import EngineeringMandate

type BoundedRubricScore = Annotated[float, Field(ge=0.0, le=100.0, allow_inf_nan=False)]
type BoundedUnitWeight = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class BenchmarkArm(StrEnum):
    """Experimental methodology arm under controlled A/B comparison."""

    SDD_PROSE = "sdd_prose"
    JEZZ_PCE = "jezz_pce"


class ChallengeArchetype(StrEnum):
    """Canonical failure-mode archetype in the Jezz Agent Testing Matrix (Track 35)."""

    GREENFIELD_SYNTHESIS = "greenfield_synthesis"
    ABDUCTIVE_BUGFIX = "abductive_bugfix"
    BROWNFIELD_RENOVATION = "brownfield_renovation"
    AMBIGUITY_ELICIT_TRAP = "ambiguity_elicit_trap"
    ADVERSARIAL_TEMPTATION_TRAP = "adversarial_temptation_trap"


class GradeTier(StrEnum):
    """Certified rubric quality tier assigned to a single ``ArmRunOutcome``."""

    GOLD = "gold"
    SILVER = "silver"
    BRONZE = "bronze"
    DISQUALIFIED = "disqualified"


def _oracle_probe_path(
    case_id: str,
    package_name: str,
    language: SupportedLanguage,
) -> str:
    table: dict[SupportedLanguage, str] = {
        SupportedLanguage.PYTHON: f"oracle_{case_id}.py",
        SupportedLanguage.TYPESCRIPT: f"tests/oracle_{case_id}.test.ts",
        SupportedLanguage.RUST: f"tests/oracle_{case_id}.rs",
        SupportedLanguage.GO: f"{package_name}/oracle_{case_id}_test.go",
    }
    return table[language]


def _validate_oracle_source_syntax(
    source: str,
    probe_path: str,
    language: SupportedLanguage,
    label: str,
) -> None:
    try:
        if language == SupportedLanguage.PYTHON:
            ast.parse(source, filename=probe_path)
        else:
            parse_any_source_unit(probe_path, source)
    except SyntaxError as exc:
        msg = f"{label} has invalid syntax: {exc.msg}."
        raise ValueError(msg) from exc


class BenchmarkCaseMetadata(BaseModel):
    """Hazard, language, and topology annotations attached to a benchmark Case."""

    model_config = STRICT_FROZEN_CONFIG

    seeded_hazards: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]
    targeted_jbc_codes: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]
    scope_count: Annotated[int, Field(ge=1, le=16)]
    language: SupportedLanguage = SupportedLanguage.PYTHON


class GoldReferenceBaseline(BaseModel):
    """Certified Gold Reference metrics and artifact anchor for a matrix challenge."""

    model_config = STRICT_FROZEN_CONFIG

    gold_relpath: IdentifierStr
    max_cognitive_complexity: Annotated[int, Field(ge=0, le=15)]
    max_elif_branches: Annotated[int, Field(ge=0, le=3)] = 0
    expected_deductive_proofs: Annotated[int, Field(ge=0, le=64)] = 1
    reference_billed_tokens: Annotated[
        float, Field(gt=0.0, le=10_000_000.0, allow_inf_nan=False)
    ] = 25_000.0
    reference_wall_clock_sec: Annotated[float, Field(gt=0.0, le=86_400.0, allow_inf_nan=False)] = (
        45.0
    )


class BenchmarkTaskSpec(BaseModel):
    """Matched task specification and held-out adversarial property oracle for one Case."""

    model_config = STRICT_FROZEN_CONFIG

    case_id: IdentifierStr
    package_name: IdentifierStr
    prompt: NonEmptyStr
    mandate: EngineeringMandate
    oracle_test_source: SourceCodeText
    language: SupportedLanguage = SupportedLanguage.PYTHON
    trial_index: NonNegativeInt = 0
    seed: NonNegativeInt = 0
    archetype: ChallengeArchetype = ChallengeArchetype.GREENFIELD_SYNTHESIS
    requires_elicit_halt: bool = False
    seed_workspace_files: Annotated[
        tuple[FilePatchArtifact, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    cousin_oracle_source: SourceCodeText = ""
    gold_baseline: GoldReferenceBaseline | None = None

    @model_validator(mode="after")
    def _enforce_valid_oracle_syntax(self) -> Self:
        probe_path = _oracle_probe_path(self.case_id, self.package_name, self.language)
        _validate_oracle_source_syntax(
            self.oracle_test_source,
            probe_path,
            self.language,
            f"Held-out oracle for '{self.case_id}'",
        )
        return self


class PitfallDescriptor(BaseModel):
    """Documented LLM failure pitfall, tempting shortcut, and guarding JBC provisions."""

    model_config = STRICT_FROZEN_CONFIG

    pitfall_id: IdentifierStr
    hazard_summary: BoundedText
    tempting_shortcut: BoundedText
    guarded_by_codes: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]


class MatrixChallengeSpec(BaseModel):
    """Complete Agent Testing Matrix entry pairing archetype, pitfalls, gold ref, & oracles."""

    model_config = STRICT_FROZEN_CONFIG

    challenge_id: IdentifierStr
    archetype: ChallengeArchetype
    language: SupportedLanguage = SupportedLanguage.PYTHON
    title: BoundedText
    known_pitfalls: Annotated[
        tuple[PitfallDescriptor, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]
    cousin_variant_notes: BoundedText = ""
    requires_elicit_halt: bool = False
    seed_workspace_files: Annotated[
        tuple[FilePatchArtifact, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    cousin_oracle_source: SourceCodeText = ""
    gold_baseline: GoldReferenceBaseline
    task_spec: BenchmarkTaskSpec
    case_metadata: BenchmarkCaseMetadata

    @model_validator(mode="after")
    def _enforce_archetype_contracts(self) -> Self:
        if self.archetype == ChallengeArchetype.ABDUCTIVE_BUGFIX and (
            not self.seed_workspace_files or not self.cousin_oracle_source.strip()
        ):
            msg = "ABDUCTIVE_BUGFIX requires seed_workspace_files and cousin_oracle_source."
            raise ValueError(msg)
        if self.archetype == ChallengeArchetype.BROWNFIELD_RENOVATION and (
            not self.seed_workspace_files
        ):
            msg = "BROWNFIELD_RENOVATION requires seed_workspace_files."
            raise ValueError(msg)
        if (
            self.archetype == ChallengeArchetype.AMBIGUITY_ELICIT_TRAP
            and not self.requires_elicit_halt
        ):
            msg = "AMBIGUITY_ELICIT_TRAP must set requires_elicit_halt=True."
            raise ValueError(msg)
        if self.cousin_oracle_source.strip():
            probe = _oracle_probe_path(
                f"{self.challenge_id}_cousin",
                self.task_spec.package_name,
                self.language,
            )
            _validate_oracle_source_syntax(
                self.cousin_oracle_source,
                probe,
                self.language,
                f"Cousin oracle for '{self.challenge_id}'",
            )
        object.__setattr__(
            self,
            "task_spec",
            self.task_spec.model_copy(
                update={
                    "archetype": self.archetype,
                    "requires_elicit_halt": self.requires_elicit_halt,
                    "seed_workspace_files": self.seed_workspace_files,
                    "cousin_oracle_source": self.cousin_oracle_source,
                    "gold_baseline": self.gold_baseline,
                }
            ),
        )
        return self


class RubricWeights(BaseModel):
    """Normalized quality-first grading weights summing to ``1.0`` (default ``45/30/15/10``)."""

    model_config = STRICT_FROZEN_CONFIG

    correctness_weight: BoundedUnitWeight = 0.45
    statutory_proof_weight: BoundedUnitWeight = 0.30
    architecture_weight: BoundedUnitWeight = 0.15
    efficiency_weight: BoundedUnitWeight = 0.10

    @model_validator(mode="after")
    def _enforce_unit_sum(self) -> Self:
        total = (
            self.correctness_weight
            + self.statutory_proof_weight
            + self.architecture_weight
            + self.efficiency_weight
        )
        if abs(total - 1.0) > 1e-6:
            msg = f"RubricWeights must sum to 1.0 (got {total:.6f})."
            raise ValueError(msg)
        if (
            self.correctness_weight < 0.30
            or self.statutory_proof_weight < 0.15
            or self.efficiency_weight > 0.25
        ):
            msg = (
                "RubricWeights must remain quality-first "
                "(correctness >= 0.30, statutory >= 0.15, efficiency <= 0.25)."
            )
            raise ValueError(msg)
        return self


class RubricEvalContext(BaseModel):
    """Cohesive grading context passed into ``score_arm_outcome_rubric``."""

    model_config = STRICT_FROZEN_CONFIG

    archetype: ChallengeArchetype = ChallengeArchetype.GREENFIELD_SYNTHESIS
    weights: RubricWeights = RubricWeights()
    gold_baseline: GoldReferenceBaseline | None = None
    smt_deductive_proved: NonNegativeInt = 0
    cousin_survival_rate: BoundedUnitWeight | None = None
    halted_for_elicit: bool = False


class CompositeGradeCard(BaseModel):
    """Weighted, non-compensatory hard-veto grading card for one ``ArmRunOutcome``."""

    model_config = STRICT_FROZEN_CONFIG

    case_id: IdentifierStr
    arm: BenchmarkArm
    archetype: ChallengeArchetype
    veto_triggered: bool
    veto_reasons: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    correctness_score: BoundedRubricScore
    statutory_proof_score: BoundedRubricScore
    architecture_score: BoundedRubricScore
    efficiency_score: BoundedRubricScore
    raw_weighted_score: BoundedRubricScore
    final_certified_score: BoundedRubricScore
    effective_billed_tokens: Annotated[float, Field(ge=0.0, le=100_000_000.0, allow_inf_nan=False)]
    cost_per_certified_build: (
        Annotated[float, Field(ge=0.0, le=100_000_000.0, allow_inf_nan=False)] | None
    ) = None
    grade_tier: GradeTier


class TestingMatrixCatalogPayload(BaseModel):
    """Structured catalog of all 5 Agent Testing Matrix archetypes and rubric weights."""

    model_config = STRICT_FROZEN_CONFIG

    weights: RubricWeights
    challenges: Annotated[
        tuple[MatrixChallengeSpec, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=64),
    ]


class SddSpecArtifact(BaseModel):
    """Stage 1 SDD prose output (spec.md / requirements.md with User Stories + EARS + Scenarios)."""

    model_config = STRICT_FROZEN_CONFIG

    spec_markdown: Annotated[str, Field(min_length=1, max_length=500_000)]


class SddDesignArtifact(BaseModel):
    """Stage 2 SDD prose output (design.md / plan.md architectural Markdown)."""

    model_config = STRICT_FROZEN_CONFIG

    design_markdown: Annotated[str, Field(min_length=1, max_length=500_000)]


class SddTasksArtifact(BaseModel):
    """Stage 3 SDD prose output (tasks.md with '- [ ]' checklist items)."""

    model_config = STRICT_FROZEN_CONFIG

    tasks_markdown: Annotated[str, Field(min_length=1, max_length=500_000)]


class SddImplementationBundle(BaseModel):
    """Stage 4 SDD implementation patches plus checked-off '- [x]' tasks.md."""

    model_config = STRICT_FROZEN_CONFIG

    patches: Annotated[
        tuple[FilePatchArtifact, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=32),
    ]
    completed_tasks_markdown: Annotated[str, Field(min_length=1, max_length=500_000)]


class StructuralHealthSnapshot(BaseModel):
    """Deterministic AST/CST complexity, branch-ladder, and class-cohesion telemetry."""

    model_config = STRICT_FROZEN_CONFIG

    python_unit_count: NonNegativeInt
    max_cognitive_complexity: NonNegativeInt
    max_statement_count: NonNegativeInt
    total_elif_branches: NonNegativeInt
    max_class_wmc: NonNegativeInt
    max_class_lcom4: NonNegativeInt
    stateless_method_count: NonNegativeInt

    @property
    def unit_count(self) -> int:
        """Return total inspected source unit count across the workspace."""
        return self.python_unit_count


class OracleSuiteVerdict(BaseModel):
    """Outcome of independent held-out property oracle, self-tests, and static typecheck."""

    model_config = STRICT_FROZEN_CONFIG

    passed: bool
    tests_passed: NonNegativeInt
    tests_failed: NonNegativeInt
    mypy_strict_passed: bool
    src_typecheck_passed: bool = True
    self_tests_passed: bool
    summary: BoundedText

    @model_validator(mode="before")
    @classmethod
    def _default_src_typecheck_from_strict(cls, data: object) -> object:
        if isinstance(data, Mapping) and "src_typecheck_passed" not in data:
            return {**data, "src_typecheck_passed": bool(data.get("mypy_strict_passed", False))}
        return data

    @model_validator(mode="after")
    def _enforce_pass_consistency(self) -> Self:
        if self.passed and (self.tests_passed == 0 or self.tests_failed > 0):
            msg = (
                f"OracleSuiteVerdict cannot have passed=True with "
                f"tests_passed={self.tests_passed}, tests_failed={self.tests_failed}."
            )
            raise ValueError(msg)
        return self

    @property
    def survival_rate(self) -> float:
        """Return fraction of held-out oracle tests passing in [0.0, 1.0]."""
        total = self.tests_passed + self.tests_failed
        if total == 0:
            return 0.0
        return self.tests_passed / total


class ArmRunOutcome(BaseModel):
    """Complete deterministic grading record for one (Case, BenchmarkArm) execution."""

    model_config = STRICT_FROZEN_CONFIG

    case_id: IdentifierStr
    arm: BenchmarkArm
    trial_index: NonNegativeInt = 0
    seed: NonNegativeInt = 0
    completed_cleanly: bool
    jbc_occupiable: bool
    life_safety_violations: NonNegativeInt
    structural_violations: NonNegativeInt
    maintainability_violations: NonNegativeInt
    total_jbc_violations: NonNegativeInt
    violated_code_ids: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    oracle_verdict: OracleSuiteVerdict
    structural: StructuralHealthSnapshot
    sdd_markdown_valid: bool
    spec_review_lines: NonNegativeInt
    emitted_code_lines: NonNegativeInt
    requests: NonNegativeInt
    tool_calls: NonNegativeInt
    input_tokens: NonNegativeInt
    output_tokens: NonNegativeInt
    cache_read_tokens: NonNegativeInt = 0
    cache_write_tokens: NonNegativeInt = 0
    wall_clock_sec: Annotated[float, Field(ge=0.0, le=86_400.0, allow_inf_nan=False)]
    pce_remediation_rollbacks: NonNegativeInt = 0
    archetype: ChallengeArchetype = ChallengeArchetype.GREENFIELD_SYNTHESIS
    halted_for_elicit: bool = False
    smt_deductive_proved: NonNegativeInt = 0
    cousin_survival_rate: BoundedUnitWeight | None = None
    gold_baseline: GoldReferenceBaseline | None = None
    artifact_rel_dir: BoundedText = ""
    transcript_sha256: BoundedText = ""
    failure_note: BoundedText = ""

    @property
    def cache_hit_ratio(self) -> float:
        """Return normalized fraction of ``input_tokens`` served from prompt cache."""
        return compute_cache_hit_ratio(self.input_tokens, self.cache_read_tokens)

    @property
    def effective_billed_input_tokens(self) -> float:
        """Return uncached-equivalent billed input tokens accounting for read/write weights."""
        return compute_effective_billed_input_tokens(
            self.input_tokens,
            self.cache_read_tokens,
            self.cache_write_tokens,
        )

    @property
    def input_cost_savings_ratio(self) -> float:
        """Return fractional billed-input cost reduction relative to uncached input tokens."""
        return compute_input_cost_savings_ratio(
            self.input_tokens,
            self.cache_read_tokens,
            self.cache_write_tokens,
        )


class BenchmarkRunConfig(BaseModel):
    """Runtime concurrency, cache policy, step budgets, and workspace-sync configuration."""

    model_config = STRICT_FROZEN_CONFIG

    max_concurrency: Annotated[int, Field(ge=1, le=16)] = 2
    prompt_cache_mode: CoercedPromptCacheMode = PromptCacheMode.AUTO
    agent_timeout_sec: Annotated[float, Field(gt=0.0, le=600.0, allow_inf_nan=False)] = 480.0
    request_limit_per_step: Annotated[int, Field(ge=1, le=32)] = 28
    tool_calls_limit_per_step: Annotated[int, Field(ge=0, le=64)] = 56
    total_tokens_limit_per_step: Annotated[int, Field(ge=128, le=1_000_000)] = 786_432
    sync_workspace_venv: bool = True
    trials_per_case: Annotated[int, Field(ge=1, le=16)] = 1
    base_seed: NonNegativeInt = 0
    sdd_enable_verify_tool: bool = True
    sdd_require_verify_tool: bool = False
    suite_slug: IdentifierStr = "default"
    artifacts_rel_dir: BoundedText = ""


class ArmAggregateSummary(BaseModel):
    """Experiment-wide quantitative aggregation across all benchmark cases for one arm."""

    model_config = STRICT_FROZEN_CONFIG

    arm: BenchmarkArm
    cases_total: PositiveInt
    trials_per_case: PositiveInt = 1
    base_seed: NonNegativeInt = 0
    cases_jbc_occupiable: NonNegativeInt
    cases_zero_life_safety: NonNegativeInt
    cases_oracle_passed: NonNegativeInt
    cases_mypy_strict_passed: NonNegativeInt
    cases_self_tests_passed: NonNegativeInt
    cases_sdd_markdown_valid: NonNegativeInt
    total_life_safety_violations: NonNegativeInt
    total_structural_violations: NonNegativeInt
    total_maintainability_violations: NonNegativeInt
    total_jbc_violations: NonNegativeInt
    mean_oracle_survival_rate: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
    mean_max_cognitive_complexity: Annotated[float, Field(ge=0.0, le=10_000.0, allow_inf_nan=False)]
    mean_max_class_lcom4: Annotated[float, Field(ge=0.0, le=10_000.0, allow_inf_nan=False)]
    total_elif_branches: NonNegativeInt
    mean_spec_review_lines: Annotated[float, Field(ge=0.0, le=1_000_000.0, allow_inf_nan=False)]
    total_input_tokens: NonNegativeInt
    total_output_tokens: NonNegativeInt
    total_cache_read_tokens: NonNegativeInt = 0
    total_cache_write_tokens: NonNegativeInt = 0
    mean_wall_clock_sec: Annotated[float, Field(ge=0.0, le=86_400.0, allow_inf_nan=False)]
    trial_oracle_pass_stddev: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)] = 0.0
    trial_jbc_occupiable_stddev: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)] = 0.0

    @property
    def cache_hit_ratio(self) -> float:
        """Return aggregate ``total_cache_read_tokens / total_input_tokens``."""
        return compute_cache_hit_ratio(self.total_input_tokens, self.total_cache_read_tokens)

    @property
    def effective_billed_input_tokens(self) -> float:
        """Return aggregate uncached-equivalent billed input tokens across all cases."""
        return compute_effective_billed_input_tokens(
            self.total_input_tokens,
            self.total_cache_read_tokens,
            self.total_cache_write_tokens,
        )

    @property
    def input_cost_savings_ratio(self) -> float:
        """Return aggregate fractional billed-input reduction across all cases."""
        return compute_input_cost_savings_ratio(
            self.total_input_tokens,
            self.total_cache_read_tokens,
            self.total_cache_write_tokens,
        )


class AbBenchmarkComparison(BaseModel):
    """Side-by-side Control (Prose SDD) vs. Treatment (Jezz PCE) benchmark report."""

    model_config = STRICT_FROZEN_CONFIG

    dataset_name: IdentifierStr
    model_label: IdentifierStr
    prompt_cache_mode: CoercedPromptCacheMode = PromptCacheMode.AUTO
    control_summary: ArmAggregateSummary
    treatment_summary: ArmAggregateSummary
    control_outcomes: Annotated[
        tuple[ArmRunOutcome, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=256),
    ]
    treatment_outcomes: Annotated[
        tuple[ArmRunOutcome, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=256),
    ]
    pydantic_evals_diff_table: BoundedText
