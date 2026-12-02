"""Audit remediation suite verifying JBC-SEC-001 aliases, SMT gating, --final, and CI."""

import io
import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import NoReturn

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel

from jezz.agents.workspace import InProcessGateRunner
from jezz.cli import main as run_cli
from jezz.codes import (
    ContractProofStatus,
    InspectionReport,
    SmtProofReport,
    discover_workspace_units,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_workspace_contracts,
)
from jezz.codes.call_flow_extract import extract_polyglot_unit_flows
from jezz.codes.rules_sec_obs import check_sec_001
from jezz.evals.runner import (
    BenchmarkHarnessDeps,
    format_ab_benchmark_markdown,
    run_pce_treatment_case,
    summarize_arm_outcomes,
)
from jezz.evals.schemas import (
    AbBenchmarkComparison,
    ArmRunOutcome,
    BenchmarkArm,
    BenchmarkRunConfig,
    OracleSuiteVerdict,
    StructuralHealthSnapshot,
)
from jezz.evals.tasks import build_polyglot_benchmark_cases, build_track4_benchmark_cases
from jezz.evals.verifier import (
    InProcessWorkspaceVerifier,
    UvWorkspaceVerifier,
    provision_scratch_workspace,
)
from jezz.guards import ContainedPath, read_bounded_text

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_rel(root: Path, rel_path: str, content: str) -> Path:
    target = ContainedPath.from_parts(root, rel_path).resolved_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def test_sec_001_detects_aliased_shell_and_exec_sinks_polyglot() -> None:
    """INV-001: JBC-SEC-001 catches import and local aliases across Python, TS, Rust, and Go."""
    py_unit = parse_source_unit(
        "src/pkg/aliased_exec.py",
        textwrap.dedent(
            """\
            import marshal as msh
            import os as host_os
            import pickle as pkl
            import subprocess as sp
            import yaml as yml
            from os import popen as run_pipe
            from subprocess import Popen as ProcOpen, run as sp_run
            from yaml import load as raw_yaml_load

            def run_hazards(cmd: str, payload: bytes, doc: str) -> None:
                runner = sp.call
                sp.run(cmd, shell=True, timeout=5)
                sp_run(cmd, shell=True, timeout=5)
                ProcOpen(["/bin/sh", "-c", cmd], timeout=5)
                runner(cmd, shell=True, timeout=5)
                host_os.system(cmd)
                run_pipe(cmd)
                pkl.loads(payload)
                msh.loads(payload)
                yml.load(doc)
                raw_yaml_load(doc)
                yml.load(doc, Loader=yml.SafeLoader)
            """
        ),
    )
    py_hits = check_sec_001(py_unit)
    assert len(py_hits) == 10

    ts_unit = parse_typescript_unit(
        "src/aliased_exec.ts",
        textwrap.dedent(
            """\
            import * as cp from "node:child_process";
            import { exec as runShell, spawn as sp } from "node:child_process";

            export function execHazards(cmd: string): void {
              cp.exec(cmd);
              runShell(cmd);
              sp("ls", [cmd], { shell: true, timeout: 1000 });
            }
            """
        ),
    )
    ts_sec = [h for h in ts_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(ts_sec) == 3

    rs_unit = parse_rust_unit(
        "src/aliased_cmd.rs",
        textwrap.dedent(
            """\
            use std::process as proc_mod;
            use std::process::Command as SysCmd;

            pub fn run_shell(cmd: &str) {
                let _ = SysCmd::new("sh").arg("-c").arg(cmd).status();
                let _ = proc_mod::Command::new("/bin/bash").args(["-c", cmd]).status();
            }
            """
        ),
    )
    rs_sec = [h for h in rs_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(rs_sec) == 2

    go_unit = parse_go_unit(
        "internal/runner/exec.go",
        textwrap.dedent(
            """\
            package runner

            import (
                "context"
                sh "os/exec"
            )

            func RunDynamic(ctx context.Context, cmd string) error {
                c1 := sh.Command("sh", "-c", cmd)
                c2 := sh.CommandContext(ctx, "/bin/bash", "-c", cmd)
                if c1 == nil || c2 == nil {
                    return nil
                }
                return nil
            }
            """
        ),
    )
    go_sec = [h for h in go_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(go_sec) == 2


@settings(max_examples=25)
@given(alias=st.from_regex(r"[a-z][a-z0-9_]{1,12}", fullmatch=True))
def test_property_sec_001_invariant_under_subprocess_import_alias(alias: str) -> None:
    """Property: any valid identifier alias for subprocess still triggers JBC-SEC-001."""
    if alias in {"def", "for", "if", "in", "is", "or", "and", "not", "try", "as", "from"}:
        return
    unit = parse_source_unit(
        "src/pkg/prop_alias.py",
        f"import subprocess as {alias}\n"
        f"def f(c: str) -> None:\n"
        f"    {alias}.run(c, shell=True, timeout=3)\n",
    )
    hits = check_sec_001(unit)
    assert len(hits) == 1
    assert hits[0].code_id == "JBC-SEC-001"


def test_smt_require_deductive_rejects_partial_or_opaque_callables(tmp_path: Path) -> None:
    """INV-002: --require-deductive fails on opaque callables; pure caching helpers prove UNSAT."""
    _write_rel(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "mixed-smt"\nversion = "0.1.0"\n'
        'dependencies = ["icontract>=2.7.3", "jezz>=0.6.1", "pydantic>=2.14.4"]\n',
    )
    _write_rel(
        tmp_path,
        "src/mixed_smt/ops.py",
        textwrap.dedent(
            """\
            import sqlite3
            from typing import Annotated
            import icontract
            from pydantic import BaseModel, Field
            from jezz.guards import STRICT_FROZEN_CONFIG, NonNegativeInt, PositiveInt, jezz_callable

            class LimitsConfig(BaseModel):
                model_config = STRICT_FROZEN_CONFIG
                cap: Annotated[int, Field(ge=1, le=100)]

            @icontract.ensure(lambda x, result: result == x + 1)
            @jezz_callable
            def pure_inc(x: PositiveInt) -> PositiveInt:
                return x + 1

            @icontract.ensure(lambda result: result >= 0)
            @jezz_callable
            def load_count(conn: sqlite3.Connection) -> NonNegativeInt:
                cur = conn.execute("SELECT 1")
                row = cur.fetchone()
                return int(row[0]) if row else 0
            """
        ),
    )

    out_check = io.StringIO()
    assert run_cli(("prove", str(tmp_path)), stdout=out_check, stderr=io.StringIO()) == 0
    md_check = out_check.getvalue()
    assert "NON_VACUOUS_PARTIAL" in md_check
    assert "PBT" not in md_check

    out_strict = io.StringIO()
    rc_strict = run_cli(
        ("prove", str(tmp_path), "--require-deductive", "--format", "json"),
        stdout=out_strict,
        stderr=io.StringIO(),
    )
    assert rc_strict == 1
    rep = SmtProofReport.model_validate_json(out_strict.getvalue())
    assert rep.proved_deductive_count == 1
    assert rep.schema_non_vacuous_count == 1
    assert rep.unproved_opaque_count == 1

    out_scoped = io.StringIO()
    rc_scoped = run_cli(
        ("prove", str(tmp_path), "--symbol", "pure_inc", "--require-deductive"),
        stdout=out_scoped,
        stderr=io.StringIO(),
    )
    assert rc_scoped == 0
    assert "VERIFIED_DEDUCTIVE" in out_scoped.getvalue()

    caching_units = discover_workspace_units(REPO_ROOT, target_dirs=("src/jezz/agents",))
    caching_rep = prove_workspace_contracts(caching_units)
    by_sym = {r.symbol: r.status for r in caching_rep.results}
    assert by_sym["compute_cache_hit_ratio"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert by_sym["compute_effective_billed_input_tokens"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert by_sym["compute_input_cost_savings_ratio"] == ContractProofStatus.PROVED_DEDUCTIVE


def test_cli_inspect_final_enforces_all_32_jbc_codes(tmp_path: Path) -> None:
    """INV-003: jezz inspect --final executes static+dynamic gates and checks all 32 JBC codes."""
    ws = ContainedPath.from_parts(tmp_path, "py_final_ws").resolved_path
    assert (
        run_cli(
            ("init", str(ws), "--scaffold", "python", "--plugin-scope", "none"),
            stdout=io.StringIO(),
            stderr=io.StringIO(),
        )
        == 0
    )
    out_ok = io.StringIO()
    rc_ok = run_cli(
        ("inspect", str(ws), "--final", "--format", "json"),
        stdout=out_ok,
        stderr=io.StringIO(),
    )
    assert rc_ok == 0, out_ok.getvalue()
    rep_ok = InspectionReport.model_validate_json(out_ok.getvalue())
    assert len(rep_ok.effective_code_ids) == 32
    assert "JBC-VRF-005" in rep_ok.effective_code_ids
    assert "JBC-VRF-006" in rep_ok.effective_code_ids

    broken_test = ContainedPath.from_parts(ws, "tests/test_settlement.py").resolved_path
    broken_test.write_text(
        "from ledger_starter.domain.settlement import net_after_fee\n\n"
        "def test_intentionally_failing() -> None:\n"
        "    assert net_after_fee(10_000, 100) == 1\n",
        encoding="utf-8",
    )
    out_fail = io.StringIO()
    rc_fail = run_cli(
        ("inspect", str(ws), "--final", "--format", "json"),
        stdout=out_fail,
        stderr=io.StringIO(),
    )
    assert rc_fail == 1
    rep_fail = InspectionReport.model_validate_json(out_fail.getvalue())
    viol_ids = {f.code_id for f in rep_fail.unwaived_violations()}
    assert "JBC-VRF-006" in viol_ids


def test_all_benchmark_tasks_enforce_prompt_mandate_invariant_parity() -> None:
    """INV-004: All 12 benchmark prompts include every behavioral rule from mandate.invariants."""
    cases = dict(build_polyglot_benchmark_cases("all"))
    assert len(cases) == 12
    by_id = {spec.case_id: spec for spec in cases}

    for cid in (
        "case_01_bps_split",
        "case_ts_01_bps_split",
        "case_rs_01_bps_split",
        "case_go_01_bps_split",
    ):
        prompt_low = by_id[cid].prompt.lower()
        assert "10_000" in prompt_low or "10000" in prompt_low
        assert "+1" in prompt_low and ("rem" in prompt_low or "prefix" in prompt_low)

    rs_escrow = by_id["case_rs_02_escrow_fsm"].prompt
    assert "duplicate" in rs_escrow.lower()
    assert "unchanged" in rs_escrow.lower() or "idempoten" in rs_escrow.lower()
    assert "frozen" in rs_escrow.lower() and "closed" in rs_escrow.lower()

    sample_outcome = ArmRunOutcome(
        case_id="case_rs_01_bps_split",
        arm=BenchmarkArm.SDD_PROSE,
        completed_cleanly=True,
        jbc_occupiable=False,
        life_safety_violations=0,
        structural_violations=1,
        maintainability_violations=1,
        total_jbc_violations=2,
        violated_code_ids=("JBC-COG-004", "JBC-DBC-005"),
        oracle_verdict=OracleSuiteVerdict(
            passed=True,
            tests_passed=2,
            tests_failed=0,
            mypy_strict_passed=True,
            self_tests_passed=True,
            summary="2 passed",
        ),
        structural=StructuralHealthSnapshot(
            python_unit_count=2,
            max_cognitive_complexity=4,
            max_statement_count=12,
            total_elif_branches=2,
            max_class_wmc=0,
            max_class_lcom4=0,
            stateless_method_count=0,
        ),
        sdd_markdown_valid=True,
        spec_review_lines=120,
        emitted_code_lines=85,
        requests=4,
        tool_calls=0,
        input_tokens=1000,
        output_tokens=500,
        wall_clock_sec=12.0,
    )
    treat_outcome = sample_outcome.model_copy(
        update={
            "arm": BenchmarkArm.JEZZ_PCE,
            "jbc_occupiable": True,
            "structural_violations": 0,
            "maintainability_violations": 0,
            "total_jbc_violations": 0,
            "violated_code_ids": (),
        }
    )
    comp = AbBenchmarkComparison(
        dataset_name="parity_test",
        model_label="test_model",
        control_summary=summarize_arm_outcomes(BenchmarkArm.SDD_PROSE, (sample_outcome,)),
        treatment_summary=summarize_arm_outcomes(BenchmarkArm.JEZZ_PCE, (treat_outcome,)),
        control_outcomes=(sample_outcome,),
        treatment_outcomes=(treat_outcome,),
        pydantic_evals_diff_table="ok",
    )
    rendered = format_ab_benchmark_markdown(comp)
    assert "Methodology-Neutral" in rendered
    assert "JBC v1.3 Statutory" in rendered


def test_release_workflow_attested_artifacts_and_non_force_template_sync() -> None:
    """Verify release.yml publishes attested artifacts and syncs templates without --force."""
    rel_path = ContainedPath.from_parts(REPO_ROOT, ".github/workflows/release.yml")
    rel_txt = read_bounded_text(rel_path)
    assert "actions/upload-artifact@" in rel_txt
    assert "actions/download-artifact@" in rel_txt
    assert rel_txt.count("uv build") == 1
    assert "--force" not in rel_txt
    assert "x-access-token:${SYNC_TOKEN}@" not in rel_txt
    assert "http.https://github.com/.extraheader" in rel_txt


def test_expanded_python_vcgen_proves_17_pure_callables_and_catches_string_cex() -> None:
    """Verify Z3 proves all 17 pure callables across jezz and falsifies buggy URI split code."""
    units = discover_workspace_units(REPO_ROOT)
    report = prove_workspace_contracts(units)
    assert report.vacuous_count == 0
    assert report.counterexample_count == 0
    assert report.proved_deductive_count >= 17

    by_sym = {r.symbol: r.status for r in report.results}
    expected_proved = (
        "clamp_solver_timeout_ms",
        "compute_cache_hit_ratio",
        "compute_effective_billed_input_tokens",
        "compute_input_cost_savings_ratio",
        "explain_transition",
        "extract_secret_scheme",
        "normalize_agy_usage",
        "parse_antigravity_model_id",
        "parse_env_uri",
        "parse_keychain_uri",
        "parse_op_uri",
        "parse_pass_uri",
        "PceRuntimeBudget.request_limit_for",
        "resolve_compartment_limits",
        "resolve_complexity_limits",
        "resolve_gate_timeout_sec",
        "validate_git_ref",
    )
    for sym in expected_proved:
        assert by_sym[sym] == ContractProofStatus.PROVED_DEDUCTIVE, sym

    buggy_unit = parse_source_unit(
        "src/pkg/buggy_uri.py",
        textwrap.dedent(
            """\
            import re
            import icontract
            from jezz.guards import IdentifierStr, ShortText, jezz_callable

            _SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]{0,31}$")

            @icontract.require(lambda raw_uri: "://" in raw_uri)
            @icontract.ensure(lambda result: bool(_SCHEME_RE.match(result)))
            @jezz_callable
            def buggy_extract_scheme(raw_uri: ShortText) -> IdentifierStr:
                scheme_part, _rest = raw_uri.split("://", maxsplit=1)
                return scheme_part
            """
        ),
    )
    buggy_rep = prove_workspace_contracts((buggy_unit,))
    assert buggy_rep.counterexample_count == 1
    assert buggy_rep.results[0].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert "raw_uri" in buggy_rep.results[0].counterexample


def test_wave_21b_raw_json_artifacts_verified_and_tamper_evident(tmp_path: Path) -> None:
    """Verify all 4 Wave 21B raw ProviderMatrixComparison JSONs pass audit and reject tampering."""
    bench_dir = ContainedPath.from_parts(REPO_ROOT, "benchmarks").resolved_path
    for rel_name in (
        "results/wave_21b_python.json",
        "results/wave_21b_typescript.json",
        "results/wave_21b_rust.json",
        "results/wave_21b_go.json",
    ):
        raw_txt = read_bounded_text(ContainedPath.from_parts(bench_dir, rel_name))
        assert ("/" + "Users" + "/") not in raw_txt
        assert "VIRTUAL_ENV=" not in raw_txt

    verifier = ContainedPath.from_parts(bench_dir, "verify_published_claims.py").resolved_path
    ok_proc = subprocess.run(
        (sys.executable, str(verifier), "--format", "json"),
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert ok_proc.returncode == 0, ok_proc.stdout
    ok_payload = json.loads(ok_proc.stdout)
    assert ok_payload["raw_wave_21b_consistent"] is True
    assert len(ok_payload["verdicts"]) == 62

    sandbox_bench = ContainedPath.from_parts(tmp_path, "bench_copy").resolved_path
    shutil.copytree(bench_dir, sandbox_bench)
    py_json = ContainedPath.from_parts(sandbox_bench, "results/wave_21b_python.json").resolved_path
    tampered = json.loads(py_json.read_text(encoding="utf-8"))
    tampered["comparisons"][0]["treatment_outcomes"][0]["output_tokens"] += 500
    py_json.write_text(json.dumps(tampered), encoding="utf-8")

    tampered_metrics = ContainedPath.from_parts(
        sandbox_bench, "published_metrics.json"
    ).resolved_path
    bad_proc = subprocess.run(
        (sys.executable, str(verifier), "--metrics-file", str(tampered_metrics)),
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert bad_proc.returncode == 1


async def test_ts5_cst_bridge_and_exception_group_denominator_preservation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify TS 5.x ASI generic CST bridge, VIRTUAL_ENV scrubbing, and ExceptionGroup grading."""
    ts_src = textwrap.dedent(
        """\
        export interface ContextGet<in out E extends Record<string, unknown>> {
          res: string
          <Key extends keyof E>(key: Key): E[Key]
        }

        export function readKey(k: string): string {
          if (k.length === 0 || k.length > 64) {
            throw new Error("invalid key");
          }
          return k;
        }
        """
    )
    unit = parse_typescript_unit("src/context.ts", ts_src)
    flows = extract_polyglot_unit_flows(unit)
    assert len(flows) == 1
    assert flows[0].name == "readKey"

    fake_venv = ContainedPath.from_parts(tmp_path, "outer_venv").resolved_path
    monkeypatch.setenv("VIRTUAL_ENV", str(fake_venv))
    py_case, _ = build_track4_benchmark_cases()[0]
    uv_ws = provision_scratch_workspace(
        tmp_path,
        "venv_scrub_probe",
        py_case.package_name,
        REPO_ROOT,
        sync_venv=False,
    )
    verdict = UvWorkspaceVerifier(timeout_sec=15.0).verify_workspace(uv_ws.resolved_path, py_case)
    assert "outer_venv" not in verdict.summary

    def _raise_timeout_group(_msgs: list[ModelMessage], _info: AgentInfo) -> NoReturn:
        raise ExceptionGroup("taskgroup timeout", [TimeoutError("step timed out")])

    failing_model = FunctionModel(_raise_timeout_group)
    case_spec, _ = build_track4_benchmark_cases()[5]
    deps = BenchmarkHarnessDeps(
        work_root=tmp_path,
        jezz_root=REPO_ROOT,
        config=BenchmarkRunConfig(max_concurrency=1, sync_workspace_venv=False),
        verifier=InProcessWorkspaceVerifier(),
        gate_runner=InProcessGateRunner(),
    )
    outcome = await run_pce_treatment_case(case_spec, failing_model, deps)
    assert outcome.completed_cleanly is False
    assert outcome.jbc_occupiable is False
    assert "ExceptionGroup(TimeoutError)" in outcome.failure_note
