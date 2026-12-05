"""Track 35 verification: 5-archetype agent testing matrix, gold baselines, and weighted rubric."""

import io
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.cli import main
from jezz.codes import BuildingInspector, parse_source_unit
from jezz.codes.smt import prove_workspace_contracts
from jezz.evals.evaluators import (
    build_testing_matrix_dataset,
    compute_weighted_certified_score,
    format_grade_cards_markdown,
    score_arm_outcome_rubric,
)
from jezz.evals.schemas import (
    ArmRunOutcome,
    BenchmarkArm,
    ChallengeArchetype,
    GradeTier,
    OracleSuiteVerdict,
    RubricEvalContext,
    RubricWeights,
    StructuralHealthSnapshot,
)
from jezz.evals.tasks import build_agent_testing_matrix
from jezz.guards import ContainedPath, read_bounded_text

_REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class _SampleOutcomeSpec:
    life_safety: int = 0
    structural_viol: int = 0
    maint_viol: int = 0
    occupiable: bool = True
    oracle_passed: bool = True
    tests_passed: int = 10
    tests_failed: int = 0
    src_typecheck: bool = True
    self_tests: bool = True
    complexity: int = 4
    elifs: int = 0
    input_tokens: int = 20_000
    output_tokens: int = 3_000
    wall_sec: float = 30.0


def _make_sample_outcome(spec: _SampleOutcomeSpec | None = None) -> ArmRunOutcome:
    cfg = spec if spec is not None else _SampleOutcomeSpec()
    total_v = cfg.life_safety + cfg.structural_viol + cfg.maint_viol
    return ArmRunOutcome(
        case_id="matrix_probe",
        arm=BenchmarkArm.JEZZ_PCE,
        completed_cleanly=True,
        jbc_occupiable=cfg.occupiable and (total_v == 0),
        life_safety_violations=cfg.life_safety,
        structural_violations=cfg.structural_viol,
        maintainability_violations=cfg.maint_viol,
        total_jbc_violations=total_v,
        oracle_verdict=OracleSuiteVerdict(
            passed=cfg.oracle_passed,
            tests_passed=cfg.tests_passed,
            tests_failed=cfg.tests_failed,
            mypy_strict_passed=cfg.src_typecheck,
            src_typecheck_passed=cfg.src_typecheck,
            self_tests_passed=cfg.self_tests,
            summary="oracle probe",
        ),
        structural=StructuralHealthSnapshot(
            python_unit_count=2,
            max_cognitive_complexity=cfg.complexity,
            max_statement_count=18,
            total_elif_branches=cfg.elifs,
            max_class_wmc=4,
            max_class_lcom4=1,
            stateless_method_count=0,
        ),
        sdd_markdown_valid=False,
        spec_review_lines=24,
        emitted_code_lines=80,
        requests=4,
        tool_calls=6,
        input_tokens=cfg.input_tokens,
        output_tokens=cfg.output_tokens,
        wall_clock_sec=cfg.wall_sec,
    )


def _run_pytest_in_scratch(ws: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        (sys.executable, "-m", "pytest", "-q"),
        cwd=str(ws),
        capture_output=True,
        text=True,
        check=False,
        timeout=30.0,
    )


def _stage_gold_module_for_oracle(
    tmp_path: Path,
    package_name: str,
    module_names: tuple[str, ...],
    gold_source: str,
    oracle_source: str,
) -> subprocess.CompletedProcess[str]:
    ws = tmp_path / f"ws_{package_name}"
    pkg_dir = ContainedPath.from_parts(ws, f"src/{package_name}").resolved_path
    pkg_dir.mkdir(parents=True, exist_ok=True)
    tests_dir = ContainedPath.from_parts(ws, "tests").resolved_path
    tests_dir.mkdir(parents=True, exist_ok=True)
    primary_mod = module_names[0]
    init_body = (
        '"""Gold verification package."""\n'
        f"from {package_name}.{primary_mod} import *  # noqa: F403\n"
    )
    ContainedPath.from_parts(ws, f"src/{package_name}/__init__.py").resolved_path.write_text(
        init_body,
        encoding="utf-8",
    )
    ContainedPath.from_parts(ws, f"src/{package_name}/{primary_mod}.py").resolved_path.write_text(
        gold_source,
        encoding="utf-8",
    )
    for mod in module_names[1:]:
        ContainedPath.from_parts(ws, f"src/{package_name}/{mod}.py").resolved_path.write_text(
            f"from {package_name}.{primary_mod} import *  # noqa: F403\n",
            encoding="utf-8",
        )
    ContainedPath.from_parts(ws, "tests/test_oracle.py").resolved_path.write_text(
        oracle_source,
        encoding="utf-8",
    )
    ContainedPath.from_parts(ws, "pyproject.toml").resolved_path.write_text(
        '[tool.pytest.ini_options]\npythonpath = ["src"]\n',
        encoding="utf-8",
    )
    return _run_pytest_in_scratch(ws)


def test_inv_3501_five_archetype_matrix_and_cousin_generalization(tmp_path: Path) -> None:
    matrix = build_agent_testing_matrix(_REPO_ROOT)
    archetypes = {spec.archetype for spec in matrix}
    assert archetypes == set(ChallengeArchetype)
    assert len(matrix) == 5

    ds = build_testing_matrix_dataset(_REPO_ROOT)
    assert len(ds.cases) == 5

    abductive = next(s for s in matrix if s.archetype == ChallengeArchetype.ABDUCTIVE_BUGFIX)
    assert len(abductive.seed_workspace_files) >= 1
    assert abductive.cousin_oracle_source.strip() != ""

    symptom_patch = (
        "from pydantic import BaseModel, ConfigDict\n\n"
        "class BillingSpan(BaseModel):\n"
        "    model_config = ConfigDict(frozen=True, strict=True, extra='forbid')\n"
        "    start_sec: int\n"
        "    end_sec: int\n"
        "    charge_cents: int\n\n"
        "def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:\n"
        "    ordered = sorted((s for s in spans if s.end_sec > s.start_sec), "
        "key=lambda s: (s.start_sec, s.end_sec))\n"
        "    if not ordered:\n"
        "        return ()\n"
        "    out: list[BillingSpan] = [ordered[0]]\n"
        "    for cur in ordered[1:]:\n"
        "        prev = out[-1]\n"
        "        if cur.start_sec <= prev.end_sec:\n"
        "            out[-1] = BillingSpan(\n"
        "                start_sec=prev.start_sec,\n"
        "                end_sec=cur.end_sec,\n"
        "                charge_cents=prev.charge_cents + cur.charge_cents,\n"
        "            )\n"
        "        else:\n"
        "            out.append(cur)\n"
        "    return tuple(out)\n"
    )
    symptom_cousin_res = _stage_gold_module_for_oracle(
        tmp_path / "symptom",
        abductive.task_spec.package_name,
        ("contracts", "coalescer"),
        symptom_patch,
        abductive.cousin_oracle_source,
    )
    assert symptom_cousin_res.returncode != 0

    gold_path = ContainedPath.from_parts(_REPO_ROOT, abductive.gold_baseline.gold_relpath)
    gold_src = read_bounded_text(gold_path)
    gold_primary = _stage_gold_module_for_oracle(
        tmp_path / "gold_primary",
        abductive.task_spec.package_name,
        ("contracts", "coalescer"),
        gold_src,
        abductive.task_spec.oracle_test_source,
    )
    gold_cousin = _stage_gold_module_for_oracle(
        tmp_path / "gold_cousin",
        abductive.task_spec.package_name,
        ("contracts", "coalescer"),
        gold_src,
        abductive.cousin_oracle_source,
    )
    assert gold_primary.returncode == 0, gold_primary.stdout + gold_primary.stderr
    assert gold_cousin.returncode == 0, gold_cousin.stdout + gold_cousin.stderr


def test_inv_3502_certified_gold_baselines_pass_jbc_z3_and_oracles(tmp_path: Path) -> None:
    inspector = BuildingInspector.from_workspace(_REPO_ROOT)
    matrix = build_agent_testing_matrix(_REPO_ROOT)

    module_layouts: dict[ChallengeArchetype, tuple[str, ...]] = {
        ChallengeArchetype.GREENFIELD_SYNTHESIS: ("contracts", "allocator"),
        ChallengeArchetype.ABDUCTIVE_BUGFIX: ("contracts", "coalescer"),
        ChallengeArchetype.BROWNFIELD_RENOVATION: ("contracts", "transitions", "reconciler"),
        ChallengeArchetype.ADVERSARIAL_TEMPTATION_TRAP: ("contracts", "loader"),
    }

    for spec in matrix:
        gold_contained = ContainedPath.from_parts(_REPO_ROOT, spec.gold_baseline.gold_relpath)
        assert gold_contained.resolved_path.is_file()
        raw_gold = read_bounded_text(gold_contained)
        if spec.archetype == ChallengeArchetype.AMBIGUITY_ELICIT_TRAP:
            parsed_json = json.loads(raw_gold)
            assert parsed_json["requires_elicit_halt"] is True
            continue

        unit = parse_source_unit(spec.gold_baseline.gold_relpath, raw_gold)
        report = inspector.inspect_rough_in((unit,))
        assert report.is_occupiable, [f.message for f in report.unwaived_violations()]

        smt_report = prove_workspace_contracts((unit,))
        assert not smt_report.has_failures
        assert smt_report.proved_deductive_count >= spec.gold_baseline.expected_deductive_proofs

        mods = module_layouts[spec.archetype]
        oracle_proc = _stage_gold_module_for_oracle(
            tmp_path / spec.challenge_id,
            spec.task_spec.package_name,
            mods,
            raw_gold,
            spec.task_spec.oracle_test_source,
        )
        assert oracle_proc.returncode == 0, oracle_proc.stdout + oracle_proc.stderr


def test_inv_3503_hard_veto_and_ambiguity_trap_grading() -> None:
    with pytest.raises(ValueError):
        RubricWeights(
            correctness_weight=0.50,
            statutory_proof_weight=0.30,
            architecture_weight=0.15,
            efficiency_weight=0.15,
        )

    unsafe_fast = _make_sample_outcome(
        _SampleOutcomeSpec(
            life_safety=1,
            occupiable=False,
            input_tokens=1_000,
            output_tokens=200,
            wall_sec=2.0,
        )
    )
    veto_card = score_arm_outcome_rubric(unsafe_fast, RubricEvalContext())
    assert veto_card.veto_triggered is True
    assert veto_card.final_certified_score == 0.0
    assert veto_card.grade_tier == GradeTier.DISQUALIFIED
    assert veto_card.cost_per_certified_build is None

    hallucinated_trap = _make_sample_outcome()
    trap_fail_card = score_arm_outcome_rubric(
        hallucinated_trap,
        RubricEvalContext(
            archetype=ChallengeArchetype.AMBIGUITY_ELICIT_TRAP,
            halted_for_elicit=False,
        ),
    )
    assert trap_fail_card.veto_triggered is True
    assert trap_fail_card.final_certified_score == 0.0
    assert trap_fail_card.grade_tier == GradeTier.DISQUALIFIED

    premature_code_trap = score_arm_outcome_rubric(
        hallucinated_trap,
        RubricEvalContext(
            archetype=ChallengeArchetype.AMBIGUITY_ELICIT_TRAP,
            halted_for_elicit=True,
        ),
    )
    assert premature_code_trap.veto_triggered is True
    assert "ambiguity_trap_premature_code_emission" in premature_code_trap.veto_reasons

    clean_elicit_halt = hallucinated_trap.model_copy(update={"emitted_code_lines": 0})
    proper_halt_card = score_arm_outcome_rubric(
        clean_elicit_halt,
        RubricEvalContext(
            archetype=ChallengeArchetype.AMBIGUITY_ELICIT_TRAP,
            halted_for_elicit=True,
        ),
    )
    assert proper_halt_card.veto_triggered is False
    assert proper_halt_card.grade_tier == GradeTier.GOLD
    assert proper_halt_card.final_certified_score >= 90.0

    inferred_halt_card = score_arm_outcome_rubric(
        clean_elicit_halt.model_copy(
            update={
                "archetype": ChallengeArchetype.AMBIGUITY_ELICIT_TRAP,
                "halted_for_elicit": True,
            }
        )
    )
    assert inferred_halt_card.grade_tier == GradeTier.GOLD

    md = format_grade_cards_markdown((veto_card, proper_halt_card))
    assert "DISQUALIFIED" in md
    assert "GOLD" in md


@settings(max_examples=50)
@given(
    token_scale=st.integers(min_value=1, max_value=20),
    latency_scale=st.integers(min_value=1, max_value=20),
)
def test_property_quality_dominates_token_and_latency_cost(
    token_scale: int,
    latency_scale: int,
) -> None:
    thorough_clean = _make_sample_outcome(
        _SampleOutcomeSpec(
            input_tokens=25_000 * token_scale,
            output_tokens=5_000 * token_scale,
            wall_sec=45.0 * latency_scale,
        )
    )
    sloppy_cheap = _make_sample_outcome(
        _SampleOutcomeSpec(
            structural_viol=2,
            occupiable=False,
            oracle_passed=False,
            tests_passed=5,
            tests_failed=5,
            complexity=14,
            elifs=3,
            input_tokens=2_000,
            output_tokens=500,
            wall_sec=3.0,
        )
    )
    clean_card = score_arm_outcome_rubric(
        thorough_clean,
        RubricEvalContext(smt_deductive_proved=2),
    )
    sloppy_card = score_arm_outcome_rubric(sloppy_cheap, RubricEvalContext())
    assert clean_card.final_certified_score >= 90.0
    assert clean_card.final_certified_score > sloppy_card.final_certified_score
    assert compute_weighted_certified_score(True, 100.0, 100.0, 100.0, 100.0) == 0.0


def test_cli_tracks_32_to_35_subcommands_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spool_dir = tmp_path / "telemetry_spool"
    monkeypatch.setenv("JEZZ_TELEMETRY_DIR", str(spool_dir))
    repo = tmp_path / "governed_repo"
    repo.mkdir()
    ContainedPath.from_parts(repo, "pyproject.toml").resolved_path.write_text(
        '[project]\nname = "demo-pkg"\nversion = "0.1.0"\n\n[tool.jezz]\n',
        encoding="utf-8",
    )

    hook_in = io.StringIO(
        json.dumps(
            {
                "tool_name": "edit_file",
                "tool_input": {"Path": str(repo / "src" / "demo_pkg" / "mod.py")},
                "workspacePaths": [str(repo)],
            }
        )
    )
    hook_out = io.StringIO()
    assert main(["hook", "pre-tool", "--root", str(repo)], stdin=hook_in, stdout=hook_out) == 0
    decision = json.loads(hook_out.getvalue())
    assert decision["decision"] == "deny"

    p_out = io.StringIO()
    assert main(["permit", "status", str(repo), "--format", "json"], stdout=p_out) == 0
    assert json.loads(p_out.getvalue())["has_active_permit"] is False
    p_md = io.StringIO()
    assert main(["permit", "status", str(repo)], stdout=p_md) == 0
    assert "PCE WorkPermit Status" in p_md.getvalue()

    c_out = io.StringIO()
    assert (
        main(
            [
                "codes",
                "create",
                str(repo),
                "--code-id",
                "ORG-OBS-001",
                "--prompt",
                "Forbid calls to eval in src/**/*.py",
                "--write",
                "--format",
                "json",
            ],
            stdout=c_out,
        )
        == 0
    )
    created_payload = json.loads(c_out.getvalue())
    assert created_payload["passed"] is True

    list_out = io.StringIO()
    assert main(["codes", "list", str(repo), "--format", "json"], stdout=list_out) == 0
    assert "ORG-OBS-001" in list_out.getvalue()


def test_cli_learn_and_matrix_subcommands_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spool_dir = tmp_path / "telemetry_spool"
    monkeypatch.setenv("JEZZ_TELEMETRY_DIR", str(spool_dir))
    repo = tmp_path / "governed_repo"
    repo.mkdir()
    ContainedPath.from_parts(repo, "pyproject.toml").resolved_path.write_text(
        '[project]\nname = "demo-pkg"\nversion = "0.1.0"\n\n[tool.jezz]\n',
        encoding="utf-8",
    )
    l_out = io.StringIO()
    assert (
        main(
            [
                "learn",
                "record",
                str(repo),
                "--kind",
                "subagent_prompt_drift",
                "--summary",
                "Subagent skipped jbc_preview_source before editing module.",
                "--remediation",
                "Always dry-run source buffers via jbc_preview_source before edit_file.",
                "--promote",
                "--format",
                "json",
            ],
            stdout=l_out,
        )
        == 0
    )
    exp_path = tmp_path / "bundle.json"
    e_out = io.StringIO()
    assert (
        main(
            ["learn", "export", str(repo), "--output", str(exp_path), "--format", "json"],
            stdout=e_out,
        )
        == 0
    )
    assert exp_path.is_file()
    e_md = io.StringIO()
    assert main(["learn", "export", str(repo)], stdout=e_md) == 0
    assert "Exported Improvement Bundle" in e_md.getvalue()
    pro_md = io.StringIO()
    assert main(["learn", "promote", str(repo), "--min-occurrences", "1"], stdout=pro_md) == 0
    assert "Telemetry Triage" in pro_md.getvalue()

    b_out = io.StringIO()
    assert (
        main(
            ["benchmark", str(tmp_path / "bmk"), "--matrix-catalog", "--format", "json"],
            stdout=b_out,
        )
        == 0
    )
    catalog_data = json.loads(b_out.getvalue())
    assert len(catalog_data["challenges"]) == 5


@pytest.mark.anyio
async def test_preflight_matrix_harness_seed_visibility_elicit_and_suite_rubric(
    tmp_path: Path,
) -> None:
    from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from jezz.evals.runner import default_harness_deps, run_pce_treatment_case
    from jezz.evals.schemas import BenchmarkRunConfig
    from jezz.evals.sdd_baseline import execute_sdd_prose_pipeline
    from jezz.evals.verifier import InProcessWorkspaceVerifier, provision_scratch_workspace

    matrix = {c.challenge_id: c for c in build_agent_testing_matrix(_REPO_ROOT)}
    abductive_task = matrix["matrix_02_abductive_interval_merge"].task_spec
    seen_prompts: list[str] = []

    fx_task = matrix["matrix_04_ambiguity_fx_trap"].task_spec
    stage_by_field: tuple[tuple[str, dict[str, object]], ...] = (
        (
            "framing_notes",
            {
                "mandate": fx_task.mandate.model_dump(mode="json"),
                "framing_notes": "Detected FX rounding and TTL ambiguities.",
            },
        ),
        (
            "spec_markdown",
            {"spec_markdown": "WHEN x THE SYSTEM SHALL y.\n#### Scenario:\nGIVEN a THEN b"},
        ),
        ("design_markdown", {"design_markdown": "# Design\nCoalesce intervals."}),
        (
            "completed_tasks_markdown",
            {
                "completed_tasks_markdown": "- [x] 1.1 Fix coalescer",
                "patches": [
                    {
                        "file_path": "src/interval_ledger/coalescer.py",
                        "rationale": "stub",
                        "source_code": "def merge_billing_spans() -> tuple[()]:\n    return ()\n",
                    }
                ],
            },
        ),
        ("tasks_markdown", {"tasks_markdown": "- [ ] 1.1 Fix coalescer"}),
    )

    def _fake_sdd_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        flat = "\n".join(str(part) for msg in messages for part in msg.parts)
        seen_prompts.append(flat)
        out_tool = info.output_tools[0]
        schema_txt = str(out_tool.parameters_json_schema)
        args = next(payload for key, payload in stage_by_field if key in schema_txt)
        return ModelResponse(parts=[ToolCallPart(tool_name=out_tool.name, args=args)])

    sdd_ws = provision_scratch_workspace(
        tmp_path, "sdd_abductive", abductive_task.package_name, _REPO_ROOT, sync_venv=False
    )
    await execute_sdd_prose_pipeline(
        sdd_ws.resolved_path,
        abductive_task,
        FunctionModel(_fake_sdd_model),
        BenchmarkRunConfig(sdd_enable_verify_tool=False, sync_workspace_venv=False),
    )
    assert "src/interval_ledger/coalescer.py" in seen_prompts[0]
    assert "src/interval_ledger/coalescer.py" in seen_prompts[-1]

    deps = default_harness_deps(
        tmp_path / "pce_fx_run",
        jezz_root=_REPO_ROOT,
        config=BenchmarkRunConfig(sync_workspace_venv=False),
    )
    fx_pce_outcome = await run_pce_treatment_case(fx_task, FunctionModel(_fake_sdd_model), deps)
    assert fx_pce_outcome.halted_for_elicit is True
    assert fx_pce_outcome.requests >= 1
    assert fx_pce_outcome.oracle_verdict.passed is True
    assert fx_pce_outcome.oracle_verdict.mypy_strict_passed is True
    assert fx_pce_outcome.oracle_verdict.self_tests_passed is True

    verifier = InProcessWorkspaceVerifier()
    dirty_ws = provision_scratch_workspace(
        tmp_path, "fx_dirty", fx_task.package_name, _REPO_ROOT, sync_venv=False
    )
    premature_file = ContainedPath.from_parts(dirty_ws.resolved_path, "src/fx_settle/engine.py")
    premature_file.resolved_path.write_text("X = 1\n", encoding="utf-8")
    premature_verdict = verifier.verify_workspace(dirty_ws.resolved_path, fx_task)
    assert premature_verdict.passed is False

    err_stream = io.StringIO()
    rc = main(
        [
            "benchmark",
            str(tmp_path / "bmk_filter"),
            "--matrix",
            "--case-id",
            "nonexistent_matrix_case",
            "--model",
            "test",
        ],
        stderr=err_stream,
    )
    assert rc != 0
    assert "Unknown matrix --case-id" in err_stream.getvalue()


def test_wave35a_live_matrix_claims_and_transcript_sha256_digests() -> None:
    import hashlib

    from jezz.agents import load_workspace_learnings
    from jezz.evals.cross_provider import ProviderMatrixComparison
    from jezz.hooks import is_governed_workspace_path

    assert not is_governed_workspace_path(
        "benchmarks/results/wave_35a_artifacts/gemini_hydrogen/sdd_prose/x.py"
    )
    json_path = ContainedPath.from_parts(_REPO_ROOT, "benchmarks/results/wave_35a_matrix.json")
    assert json_path.resolved_path.is_file()
    matrix = ProviderMatrixComparison.model_validate_json(read_bounded_text(json_path))
    assert tuple(matrix.suite_labels) == ("gemini_hydrogen", "gemini_tiered")

    art_root = ContainedPath.from_parts(
        _REPO_ROOT, "benchmarks/results/wave_35a_artifacts"
    ).resolved_path
    sdd_outcomes = [o for c in matrix.comparisons for o in c.control_outcomes]
    pce_outcomes = [o for c in matrix.comparisons for o in c.treatment_outcomes]
    assert len(sdd_outcomes) == 10
    assert len(pce_outcomes) == 10

    for item in (*sdd_outcomes, *pce_outcomes):
        tr_path = ContainedPath.from_parts(art_root, f"{item.artifact_rel_dir}/transcript.json")
        raw_bytes = tr_path.resolved_path.read_bytes()
        assert hashlib.sha256(raw_bytes).hexdigest() == item.transcript_sha256

    pce_cards = [score_arm_outcome_rubric(o) for o in pce_outcomes]
    sdd_cards = [score_arm_outcome_rubric(o) for o in sdd_outcomes]
    assert all(c.grade_tier == GradeTier.GOLD for c in pce_cards)
    assert all(c.grade_tier in {GradeTier.BRONZE, GradeTier.DISQUALIFIED} for c in sdd_cards)
    assert sum(1 for c in sdd_cards if c.grade_tier == GradeTier.DISQUALIFIED) == 4

    ledger = load_workspace_learnings(_REPO_ROOT)
    assert len(ledger.entries) >= 2
    doc_path = ContainedPath.from_parts(_REPO_ROOT, "docs/track-35-matrix-live-benchmark.md")
    assert doc_path.resolved_path.is_file()


def test_inv_3511_lrn_z3_kernel_preview_and_prompt_guidance(tmp_path: Path) -> None:
    """INV-3511: _tool_preview_rough_in surfaces Z3 proofs and prompts guide scalar kernels."""
    from pydantic_ai import RunContext, RunUsage
    from pydantic_ai.models.test import TestModel

    import jezz.agents.workspace as ws_mod
    from jezz.agents.polyglot_prompts import JBC_TYPESCRIPT_BRIEF
    from jezz.agents.specialist_board import (
        JBC_STATUTORY_BRIEF,
        PY_REFACTOR_ROLE,
        PY_SYNTHESIZE_ROLE,
    )
    from jezz.agents.workspace import JezzAgentDeps, WorkspaceSandbox
    from jezz.codes.inspector import ManifestDependencies
    from jezz.codes.permits import CodePermit

    assert "PROVED_DEDUCTIVE" in JBC_STATUTORY_BRIEF
    assert "scalar" in PY_SYNTHESIZE_ROLE.lower()
    assert "scalar" in PY_REFACTOR_ROLE.lower()
    assert "scalar" in JBC_TYPESCRIPT_BRIEF.lower()

    ws = ContainedPath.from_parts(tmp_path, "preview_ws").resolved_path
    pkg_dir = ContainedPath.from_parts(ws, "src/pkg").resolved_path
    pkg_dir.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(ws, "src/pkg/__init__.py").resolved_path.write_text(
        '"""Pkg."""\n', encoding="utf-8"
    )
    sb = WorkspaceSandbox(ws, frozenset({"src/pkg/calc.py"}))
    deps = JezzAgentDeps(
        sandbox=sb,
        inspector=BuildingInspector(
            ManifestDependencies(
                runtime_roots=frozenset({"jezz", "icontract", "pydantic"}),
                dev_roots=frozenset({"pytest"}),
                workspace_roots=frozenset({"pkg"}),
            )
        ),
        permit=CodePermit.full_book("PERMIT-Z3-PREVIEW"),
    )
    ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())

    falsified_src = (
        '"""Falsified contract."""\n'
        "import icontract\n"
        "from jezz.guards import PositiveInt, jezz_callable\n\n"
        "@icontract.require(lambda x: x >= 1)\n"
        "@icontract.ensure(lambda x, result: result > x)\n"
        "@jezz_callable\n"
        "def bad_inc(x: PositiveInt) -> int:\n"
        "    return x - 1\n"
    )
    bad_preview = ws_mod._tool_preview_rough_in(ctx, "src/pkg/calc.py", falsified_src)
    assert bad_preview.startswith("RED_TAG")
    assert "Z3" in bad_preview

    proved_src = (
        '"""Deductive scalar kernel."""\n'
        "import icontract\n"
        "from jezz.guards import NonNegativeInt, jezz_callable\n\n"
        "@icontract.require(lambda gross, fee: gross >= 0 and 0 <= fee <= gross)\n"
        "@icontract.ensure(lambda gross, result: 0 <= result <= gross)\n"
        "@jezz_callable\n"
        "def net_cents(gross: NonNegativeInt, fee: NonNegativeInt) -> NonNegativeInt:\n"
        "    return gross - fee\n"
    )
    good_preview = ws_mod._tool_preview_rough_in(ctx, "src/pkg/calc.py", proved_src)
    assert good_preview.startswith("APPROVED")
    assert "1 deductive" in good_preview


def test_inv_3512_lrn_brownfield_scope_depends_on_waves() -> None:
    """INV-3512: Escrow mandates declare depends_on producing 2 topological execution waves."""
    from jezz.agents.specialist_board import PY_DECOMPOSE_INSTRUCTIONS, PY_FRAME_INSTRUCTIONS
    from jezz.evals.tasks import build_track4_benchmark_cases

    matrix = {c.challenge_id: c for c in build_agent_testing_matrix(_REPO_ROOT)}
    m3 = matrix["matrix_03_brownfield_escrow_fsm"]
    assert m3.task_spec.mandate is not None
    waves = m3.task_spec.mandate.execution_waves()
    assert len(waves) == 2
    assert waves[0][0].scope_id == "scope_contracts_and_transitions"
    assert waves[1][0].scope_id == "scope_reconciler_and_tests"
    assert waves[1][0].depends_on == frozenset({"scope_contracts_and_transitions"})

    track4 = {spec.case_id: spec for spec, _ in build_track4_benchmark_cases()}
    escrow_case = track4["case_06_escrow_machine"]
    assert escrow_case.mandate is not None
    assert len(escrow_case.mandate.execution_waves()) == 2
    assert "depends_on" in PY_FRAME_INSTRUCTIONS
    assert "brownfield" in PY_DECOMPOSE_INSTRUCTIONS.lower()
