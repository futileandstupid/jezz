"""Post-v0.7.0 third-party audit reproduction and regression suite (2026-12-02 findings)."""

import io
import json
import shutil
import textwrap
from pathlib import Path

import icontract
import pytest

from jezz.cli import main as run_cli
from jezz.codes import (
    ContractProofStatus,
    InspectionReport,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_workspace_contracts,
)
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.codes.rules.flt import check_flt_003
from jezz.codes.rules_sec_obs import check_sec_001
from jezz.evals.polyglot_tasks import build_non_python_benchmark_cases
from jezz.evals.verifier import UvWorkspaceVerifier, provision_scratch_workspace
from jezz.guards import ContainedPath

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_rel(root: Path, rel_path: str, content: str) -> Path:
    target = ContainedPath.from_parts(root, rel_path).resolved_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def test_smt_regex_dollar_anchor_rejects_trailing_newline_false_contract() -> None:
    """Finding 1a (High): re.match('^...$') allows trailing '\\n' in Python."""
    import re

    alpha_dollar = re.compile(r"^[a-z]+$")

    @icontract.ensure(lambda result: "\n" not in result)
    def runtime_probe(s: str) -> str:
        if not alpha_dollar.match(s):
            raise ValueError("invalid")
        return s

    with pytest.raises(icontract.ViolationError):
        runtime_probe("abc\n")

    false_unit = parse_source_unit(
        "src/pkg/regex_dollar.py",
        textwrap.dedent(
            """\
            import re
            import icontract
            from jezz.guards import ShortText, jezz_callable

            _ALPHA_RE = re.compile(r"^[a-z]+$")

            @icontract.ensure(lambda result: "\\n" not in result)
            @jezz_callable
            def validate_alpha_dollar(s: ShortText) -> ShortText:
                if not _ALPHA_RE.match(s):
                    raise ValueError("not alpha")
                return s

            _STRICT_RE = re.compile(r"^[a-z]+\\Z")

            @icontract.ensure(lambda result: "\\n" not in result)
            @jezz_callable
            def validate_alpha_strict_z(s: ShortText) -> ShortText:
                if not _STRICT_RE.match(s):
                    raise ValueError("not alpha")
                return s

            @icontract.ensure(lambda result: "\\n" not in result)
            @jezz_callable
            def validate_alpha_fullmatch(s: ShortText) -> ShortText:
                if not _ALPHA_RE.fullmatch(s):
                    raise ValueError("not alpha")
                return s
            """
        ),
    )
    report = prove_workspace_contracts((false_unit,))
    by_sym = {r.symbol: r for r in report.results}
    assert by_sym["validate_alpha_dollar"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["validate_alpha_strict_z"].status == ContractProofStatus.PROVED_DEDUCTIVE
    assert by_sym["validate_alpha_fullmatch"].status == ContractProofStatus.PROVED_DEDUCTIVE


def test_smt_strip_models_all_unicode_whitespace_and_rejects_nbsp_false_contract() -> None:
    """Finding 1b (High): str.strip() strips Unicode whitespace (e.g. U+00A0), not just ASCII."""

    @icontract.ensure(lambda result: result == result.strip())
    def runtime_nbsp_probe() -> str:
        return "\u00a0"

    with pytest.raises(icontract.ViolationError):
        runtime_nbsp_probe()

    unit = parse_source_unit(
        "src/pkg/unicode_strip.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import BoundedText, ShortText, jezz_callable

            @icontract.ensure(lambda result: result == result.strip())
            @jezz_callable
            def bad_nbsp_literal() -> ShortText:
                return "\\u00a0"

            @icontract.ensure(lambda result: result == result.strip())
            @jezz_callable
            def bad_ascii_only_guard(s: ShortText) -> ShortText:
                if s.startswith((" ", "\\t", "\\n", "\\r", "\\x0b", "\\x0c")):
                    raise ValueError("leading ascii ws")
                if s.endswith((" ", "\\t", "\\n", "\\r", "\\x0b", "\\x0c")):
                    raise ValueError("trailing ascii ws")
                return s

            @icontract.ensure(lambda result: len(result) >= 1)
            @jezz_callable
            def bad_strip_nbsp_len(s: ShortText) -> BoundedText:
                if s in {" ", "\\t", "\\n", "\\r", "\\x0b", "\\x0c"}:
                    raise ValueError("ascii ws")
                return s.strip()

            @icontract.ensure(lambda result: len(result) >= 1 and result == result.strip())
            @jezz_callable
            def sound_strip_nonempty(s: ShortText) -> BoundedText:
                cleaned = s.strip()
                if not cleaned:
                    raise ValueError("blank")
                return cleaned
            """
        ),
    )
    report = prove_workspace_contracts((unit,))
    by_sym = {r.symbol: r for r in report.results}
    assert by_sym["bad_nbsp_literal"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["bad_ascii_only_guard"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["bad_strip_nbsp_len"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["sound_strip_nonempty"].status == ContractProofStatus.PROVED_DEDUCTIVE


def test_smt_negative_floordiv_mod_and_negative_slice_soundness() -> None:
    """Additional SMT soundness: negative divisor // and % and s[-k:] match Python semantics."""
    unit = parse_source_unit(
        "src/pkg/arith_slice_soundness.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import BoundedInt, BoundedText, ShortText, jezz_callable

            @icontract.ensure(lambda result: result == -3)
            @jezz_callable
            def bad_euclid_div() -> BoundedInt:
                return 7 // -2

            @icontract.ensure(lambda result: result == 1)
            @jezz_callable
            def bad_euclid_mod() -> BoundedInt:
                return 7 % -2

            @icontract.ensure(lambda result: result == "hello")
            @jezz_callable
            def bad_neg_slice() -> BoundedText:
                s = "hello"
                return s[-2:]

            @icontract.ensure(lambda a, result: (a // -3) * -3 + result == a and -3 < result <= 0)
            @jezz_callable
            def sound_divmod_identity(a: BoundedInt) -> BoundedInt:
                return a % -3
            """
        ),
    )
    report = prove_workspace_contracts((unit,))
    by_sym = {r.symbol: r for r in report.results}
    assert by_sym["bad_euclid_div"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["bad_euclid_mod"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["bad_neg_slice"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["sound_divmod_identity"].status == ContractProofStatus.PROVED_DEDUCTIVE


def test_smt_alternate_icontract_imports_aliases_and_condition_kwarg_not_skipped(
    tmp_path: Path,
) -> None:
    """Finding 2 (High): ic.ensure, ensure as post, condition= must emit obligations and fail."""
    _write_rel(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "alias-contracts"\nversion = "0.1.0"\n'
        'dependencies = ["icontract>=2.7.3", "jezz>=0.7.0", "pydantic>=2.14.4"]\n',
    )
    _write_rel(
        tmp_path,
        "src/alias_contracts/false_contracts.py",
        textwrap.dedent(
            """\
            import icontract as ic
            from icontract import ensure as post, require as pre
            from jezz.guards import PositiveInt, jezz_callable

            @ic.ensure(lambda result: result < 0)
            @jezz_callable
            def false_via_module_alias(x: PositiveInt) -> PositiveInt:
                return x

            @pre(lambda x: x > 0)
            @post(lambda x, result: result > x)
            @jezz_callable
            def false_via_from_alias(x: PositiveInt) -> PositiveInt:
                return x

            @ic.ensure(condition=lambda x, result: result == x + 10)
            @jezz_callable
            def false_via_condition_kwarg(x: PositiveInt) -> PositiveInt:
                return x
            """
        ),
    )
    out = io.StringIO()
    rc = run_cli(
        ("prove", str(tmp_path), "--require-deductive", "--format", "json"),
        stdout=out,
        stderr=io.StringIO(),
    )
    assert rc == 1
    payload = json.loads(out.getvalue())
    assert payload["total_obligations"] == 3
    assert payload["has_failures"] is True

    opaque_fn_unit = parse_source_unit(
        "src/pkg/opaque_pred.py",
        textwrap.dedent(
            """\
            import icontract as ic

            def _non_lambda_pred(result: int) -> bool:
                return result > 100

            @ic.ensure(_non_lambda_pred)
            def guarded_by_fn_ref(x: int) -> int:
                return x
            """
        ),
    )
    opaque_rep = prove_workspace_contracts((opaque_fn_unit,))
    assert opaque_rep.total_obligations == 1
    assert opaque_rep.unproved_opaque_count == 1
    assert not opaque_rep.all_callables_proved_deductively

    rs_opaque_assert = parse_rust_unit(
        "src/opaque_assert.rs",
        textwrap.dedent(
            """\
            fn check_opaque(v: i64) -> bool { v > 10 }
            pub fn run_checked(x: i64) -> i64 {
                assert!(check_opaque(x));
                x
            }
            """
        ),
    )
    rs_rep = prove_workspace_contracts((rs_opaque_assert,))
    assert rs_rep.total_obligations == 1
    assert rs_rep.unproved_opaque_count == 1


def test_sec_001_catches_getattr_importlib_kwarg_unpack_shell_int_ts_and_go() -> None:
    """Prior Finding 2: SEC-001 catches getattr, importlib, **kwargs, shell=1, and aliases."""
    py_unit = parse_source_unit(
        "src/pkg/sec_evasions.py",
        textwrap.dedent(
            """\
            import importlib
            import subprocess

            def run_evasions(cmd: str) -> None:
                getattr(subprocess, "run")(cmd, shell=True, timeout=5)
                subprocess.run(cmd, **{"shell": True}, timeout=5)
                opts = {"shell": 1, "timeout": 5}
                subprocess.run(cmd, **opts)
                subprocess.run(cmd, shell=1, timeout=5)
                sp = importlib.import_module("subprocess")
                sp.Popen(cmd, shell=True)
                sh_bin = "/bin/sh"
                subprocess.run([sh_bin, "-c", cmd], timeout=5)
            """
        ),
    )
    py_hits = check_sec_001(py_unit)
    assert len(py_hits) == 6

    ts_unit = parse_typescript_unit(
        "src/sec_evasions.ts",
        textwrap.dedent(
            """\
            import * as cp from "node:child_process";
            const { exec } = require("child_process");
            const { execSync: runSync, spawn: sp } = require('node:child_process');

            export function runTsEvasions(cmd: string): void {
              exec(cmd);
              runSync(cmd);
              cp["exec"](cmd);
              sp("ls", [cmd], { ["shell"]: true });
            }
            """
        ),
    )
    ts_hits = [h for h in ts_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(ts_hits) == 4

    go_unit = parse_go_unit(
        "internal/runner/evasions.go",
        textwrap.dedent(
            """\
            package runner

            import (
                "context"
                "os/exec"
            )

            const defaultShell = "/bin/bash"

            func RunGoEvasions(ctx context.Context, cmd string) error {
                sh := "sh"
                flag := "-c"
                c1 := exec.Command(sh, flag, cmd)
                c2 := exec.CommandContext(ctx, defaultShell, "-c", cmd)
                if c1 == nil || c2 == nil {
                    return nil
                }
                return nil
            }
            """
        ),
    )
    go_hits = [h for h in go_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(go_hits) == 2

    rs_unit = parse_rust_unit(
        "src/sec_evasions.rs",
        textwrap.dedent(
            """\
            use std::process::Command;

            pub fn run_rs_evasion(cmd: &str) {
                let sh = "sh";
                let flag = "-c";
                let _ = Command::new(sh).arg(flag).arg(cmd).status();
            }
            """
        ),
    )
    rs_hits = [h for h in rs_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(rs_hits) == 1


def test_flt_003_resolves_aliases_rebinds_getattr_and_polyglot_imports() -> None:
    """Prior Finding 2b: JBC-FLT-003 resolves import aliases, rebinds, getattr, and timeout=None."""
    py_unit = parse_source_unit(
        "src/pkg/flt_evasions.py",
        textwrap.dedent(
            """\
            import importlib
            import requests as req
            import subprocess as sp
            from urllib.request import urlopen as open_url

            def missing_timeouts(url: str) -> None:
                sp.run(["echo", "ok"])
                req.get(url)
                open_url(url)
                getattr(sp, "check_output")(["echo", "ok"])
                imp_sp = importlib.import_module("subprocess")
                imp_sp.call(["echo", "ok"])
                sp.run(["echo", "ok"], timeout=None)
            """
        ),
    )
    py_hits = check_flt_003(py_unit)
    assert len(py_hits) == 6

    ts_unit = parse_typescript_unit(
        "src/flt_evasions.ts",
        textwrap.dedent(
            """\
            const doFetch = globalThis["fetch"];
            export async function loadRemote(u: URL): Promise<Response> {
              return await doFetch(u);
            }
            """
        ),
    )
    ts_flt = [h for h in ts_unit.hazards if h.code_id == "JBC-FLT-003"]
    assert len(ts_flt) == 1

    go_unit = parse_go_unit(
        "internal/net/flt_evasions.go",
        textwrap.dedent(
            """\
            package netprobe

            import nh "net/http"

            func FetchUntimed(url string) error {
                getFn := nh.Get
                resp, err := getFn(url)
                if err != nil {
                    return err
                }
                defer resp.Body.Close()
                return nil
            }
            """
        ),
    )
    go_flt = [h for h in go_unit.hazards if h.code_id == "JBC-FLT-003"]
    assert len(go_flt) == 1

    rs_unit = parse_rust_unit(
        "src/flt_evasions.rs",
        textwrap.dedent(
            """\
            use reqwest::get as http_get;
            use std::net::TcpStream as RawSock;

            pub async fn probe_untimed(addr: &str) -> Result<(), Box<dyn std::error::Error>> {
                let _r = http_get("https://example.com").await?;
                let _s = RawSock::connect(addr)?;
                Ok(())
            }
            """
        ),
    )
    rs_flt = [h for h in rs_unit.hazards if h.code_id == "JBC-FLT-003"]
    assert len(rs_flt) == 2


def test_inspect_final_typescript_fails_closed_without_tsc_and_catches_type_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding 3 (Medium): inspect --final fails closed without tsc and catches TS errors."""
    bad_ts_src = (
        'export function badTyped(): number {\n  const wrong: number = "not_a_number";\n'
        "  return wrong;\n}\n"
    )
    bad_ts_test = (
        'import test from "node:test";\nimport assert from "node:assert/strict";\n'
        'import { badTyped } from "../src/bps_split.ts";\n'
        'test("runs if stripped", () => { assert.equal(typeof badTyped(), "string"); });\n'
    )
    ws = provision_scratch_workspace(
        tmp_path,
        "ts_strict_final",
        "bps_split_ts",
        REPO_ROOT,
        sync_venv=False,
        language=SupportedLanguage.TYPESCRIPT,
    ).resolved_path
    _write_rel(ws, "src/bps_split.ts", bad_ts_src)
    _write_rel(ws, "tests/bps_split.test.ts", bad_ts_test)

    orig_which = shutil.which
    monkeypatch.setattr(
        shutil,
        "which",
        lambda cmd: None if cmd == "tsc" else orig_which(cmd),
    )
    # Ensure no symlinked local tsc exists during the missing-tsc probe
    local_nm = ContainedPath.from_parts(ws, "node_modules").resolved_path
    if local_nm.exists() or local_nm.is_symlink():
        local_nm.unlink() if local_nm.is_symlink() else shutil.rmtree(local_nm)

    out_missing = io.StringIO()
    rc_missing = run_cli(
        ("inspect", str(ws), "--final", "--format", "json"),
        stdout=out_missing,
        stderr=io.StringIO(),
    )
    assert rc_missing == 1
    rep_missing = InspectionReport.model_validate_json(out_missing.getvalue())
    assert "JBC-VRF-005" in {f.code_id for f in rep_missing.unwaived_violations()}

    ts_task = build_non_python_benchmark_cases()[0][0]
    verdict_missing = UvWorkspaceVerifier(timeout_sec=30.0).verify_workspace(ws, ts_task)
    assert verdict_missing.mypy_strict_passed is False

    # Provision with sync_venv=True (contained tsc + @types/node) and verify JBC-VRF-005 fails
    ws_with_tsc = provision_scratch_workspace(
        tmp_path,
        "ts_strict_with_tsc",
        "bps_split_ts",
        REPO_ROOT,
        sync_venv=True,
        language=SupportedLanguage.TYPESCRIPT,
    ).resolved_path
    _write_rel(ws_with_tsc, "src/bps_split.ts", bad_ts_src)
    _write_rel(ws_with_tsc, "tests/bps_split.test.ts", bad_ts_test)

    out_type_err = io.StringIO()
    rc_type_err = run_cli(
        ("inspect", str(ws_with_tsc), "--final", "--format", "json"),
        stdout=out_type_err,
        stderr=io.StringIO(),
    )
    assert rc_type_err == 1
    rep_type_err = InspectionReport.model_validate_json(out_type_err.getvalue())
    assert "JBC-VRF-005" in {f.code_id for f in rep_type_err.unwaived_violations()}


@pytest.mark.asyncio
async def test_ab_harness_sdd_verify_tool_multi_trial_seeds_and_scrubbed_artifacts(
    tmp_path: Path,
) -> None:
    """Prior Finding 3: SDD Stage 4 verify tool, multi-trial seeds, and scrubbed transcripts."""
    from pydantic_ai.models.test import TestModel

    from jezz.agents.schemas import FilePatchArtifact
    from jezz.agents.workspace import InProcessGateRunner
    from jezz.evals.cross_provider import ProviderMatrixComparison
    from jezz.evals.evaluators import (
        ArmTranscriptArtifact,
        ArtifactBundleRequest,
        TranscriptSink,
        build_track4_dataset,
        expand_dataset_for_trials,
        persist_arm_run_bundle,
        wrap_model_with_transcript,
    )
    from jezz.evals.schemas import BenchmarkArm, SddImplementationBundle
    from jezz.evals.sdd_baseline import build_sdd_implement_agent
    from jezz.guards import read_bounded_text

    # 1. Backward compatibility with committed Wave 21B JSON records
    w21b_raw = read_bounded_text(
        ContainedPath.from_parts(REPO_ROOT, "benchmarks/results/wave_21b_python.json")
    )
    w21b = ProviderMatrixComparison.model_validate_json(w21b_raw)
    assert len(w21b.comparisons) == 2

    from jezz.evals.tasks import build_track4_benchmark_cases

    # 2. Multi-trial dataset expansion with deterministic per-trial seeds
    single_ds = build_track4_dataset(build_track4_benchmark_cases()[:1])
    expanded = expand_dataset_for_trials(single_ds, trials_per_case=3, base_seed=20261202)
    assert len(expanded.cases) == 3
    assert [c.inputs.trial_index for c in expanded.cases] == [0, 1, 2]
    assert [c.inputs.seed for c in expanded.cases] == [20261202, 20261203, 20261204]

    # 3. Stage 4 SDD agent exposes verify_workspace_draft and records scrubbed transcript
    ws = provision_scratch_workspace(
        tmp_path,
        "sdd_tool_probe",
        "bps_split",
        REPO_ROOT,
        sync_venv=False,
        language=SupportedLanguage.PYTHON,
    ).resolved_path
    sink = TranscriptSink()
    canned = SddImplementationBundle(
        patches=(
            FilePatchArtifact(
                file_path="src/bps_split/mod.py",
                source_code="def add_cents(a: int, b: int) -> int:\n    return a + b\n",
                rationale="Implement exact integer addition.",
            ),
            FilePatchArtifact(
                file_path="tests/test_mod.py",
                source_code=(
                    "from bps_split.mod import add_cents\n\n"
                    "def test_add() -> None:\n    assert add_cents(2, 3) == 5\n"
                ),
                rationale="Verify integer addition.",
            ),
        ),
        completed_tasks_markdown="- [x] 1.1 Implement and test add_cents\n",
    )
    test_model = wrap_model_with_transcript(
        TestModel(call_tools=["verify_workspace_draft"], custom_output_args=canned.model_dump()),
        sink,
    )
    agent = build_sdd_implement_agent(
        test_model,
        language=SupportedLanguage.PYTHON,
        ws_dir=ws,
        gate_runner=InProcessGateRunner(),
    )
    res = await agent.run("# spec.md\nTHE SYSTEM SHALL add cents.")
    assert res.usage.tool_calls >= 1
    assert len(sink.turns) >= 2

    art_root = ContainedPath.from_parts(tmp_path, "artifacts").resolved_path
    rel_dir, sha = persist_arm_run_bundle(
        ArtifactBundleRequest(
            artifacts_root=art_root,
            suite_slug="test_suite",
            arm=BenchmarkArm.SDD_PROSE,
            task=expanded.cases[0].inputs,
            ws_dir=ws,
            jezz_root=REPO_ROOT,
        ),
        tuple(sink.turns),
    )
    assert len(sha) == 64
    t_path = ContainedPath.from_parts(art_root, f"{rel_dir}/transcript.json")
    t_raw = read_bounded_text(t_path)
    assert str(tmp_path) not in t_raw
    assert str(REPO_ROOT) not in t_raw
    parsed_t = ArmTranscriptArtifact.model_validate_json(t_raw)
    assert len(parsed_t.turns) == len(sink.turns)


def test_brownfield_lock_pins_all_twelve_repos_with_exact_shas_and_monorepo_tier() -> None:
    """Finding 4 (Medium): All 12 brownfield repos (incl. KiroCrew) pinned at 40-char SHAs."""
    from jezz.guards import read_bounded_text

    lock_raw = read_bounded_text(
        ContainedPath.from_parts(REPO_ROOT, "benchmarks/brownfield_corpus.lock.json")
    )
    lock = json.loads(lock_raw)
    repos = lock["repositories"]
    assert len(repos) == 12
    repo_ids = {r["id"] for r in repos}
    assert {"kiro_crew", "pydantic", "pydantic_deepagents", "pydantic_graph"} <= repo_ids
    tiers = {r["tier"] for r in repos}
    assert tiers == {"smoke", "core", "full", "monorepo"}
    for entry in repos:
        sha = str(entry["commit_or_tag"])
        assert len(sha) == 40
        assert all(ch in "0123456789abcdef" for ch in sha)
    total_loc = sum(int(r["recorded_loc"]) for r in repos)
    assert total_loc >= 7_710_000


def test_published_claims_audits_unfavorable_costs_and_wave_21c_transcripts() -> None:
    """Prior Finding 3b: Auditor checks unfavorable Wave 21B/21C costs and 144 SHA-256 bundles."""
    import os
    import subprocess
    import sys

    from jezz.guards import read_bounded_text

    metrics_raw = read_bounded_text(
        ContainedPath.from_parts(REPO_ROOT, "benchmarks/published_metrics.json")
    )
    metrics = json.loads(metrics_raw)
    claims = metrics["headline_claims"]
    assert claims["wave_21b_4lang_billed_input_delta_pct"] > 29.0
    assert claims["wave_21b_4lang_uniform_billed_input_delta_pct"] > 100.0
    assert claims["wave_21b_4lang_tiered_billed_input_delta_pct"] < -9.0
    assert claims["wave_21c_4lang_billed_input_delta_pct"] > 50.0
    assert claims["wave_21c_4lang_pce_tiered_occupancy_pct"] == 100.0

    script = ContainedPath.from_parts(
        REPO_ROOT, "benchmarks/verify_published_claims.py"
    ).resolved_path
    src_dir = ContainedPath.from_parts(REPO_ROOT, "src").resolved_path
    proc = subprocess.run(
        (sys.executable, str(script), "--format", "json"),
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(src_dir)},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    rep = json.loads(proc.stdout)
    assert rep["raw_wave_21b_consistent"] is True
    assert rep["raw_wave_21c_consistent"] is True
    assert rep["wave_21c_transcripts_verified"] == 144
