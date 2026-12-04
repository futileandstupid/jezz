"""Track 32: Mechanical PreToolUse WorkPermit gate and RED-before-GREEN phase lock."""

import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.guards import ContainedPath, read_bounded_text
from jezz.hooks import (
    ACTIVE_WORK_PERMIT_RELPATH,
    PreToolDecisionKind,
    PreToolEnforcementMode,
    PreToolHookConfig,
    PreToolHookInput,
    WorkPermitPhase,
    evaluate_pretool_hook,
    run_pretool_hook_stdio,
)
from jezz.mcp_charter import (
    get_work_permit_status,
    open_work_permit,
    seal_active_work_permit,
    verify_permit_red_baseline,
)
from jezz.methodology.mandate import DomainInvariant, EngineeringMandate, ModuleWriteScope
from jezz.plugin import PRETOOL_HOOK_MATCHER, PluginInstallSpec, initialize_jezz_workspace


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ("git", "-C", str(repo), *args),
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )


def _seed_governed_git_repo(tmp_path: Path) -> Path:
    repo = ContainedPath.from_parts(tmp_path, "governed_repo").resolved_path
    repo.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "pyproject.toml").resolved_path.write_text(
        textwrap.dedent(
            """\
            [project]
            name = "demo-pkg"
            version = "0.1.0"
            dependencies = ["icontract>=2.7.3", "jezz>=0.1.0", "pydantic>=2.14.4"]

            [tool.jezz.models]
            default = "google:gemini-3.8-flash"
            """
        ),
        encoding="utf-8",
    )
    src_pkg = ContainedPath.from_parts(repo, "src/demo_pkg").resolved_path
    src_pkg.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "src/demo_pkg/__init__.py").resolved_path.write_text(
        '"""Demo package."""\n', encoding="utf-8"
    )
    ContainedPath.from_parts(repo, "src/demo_pkg/calc.py").resolved_path.write_text(
        textwrap.dedent(
            """\
            from jezz.guards import NonNegativeInt, jezz_callable

            @jezz_callable
            def fee_cents(amount: NonNegativeInt) -> NonNegativeInt:
                return amount // 20
            """
        ),
        encoding="utf-8",
    )
    tests_dir = ContainedPath.from_parts(repo, "tests").resolved_path
    tests_dir.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "tests/test_calc.py").resolved_path.write_text(
        textwrap.dedent(
            """\
            from demo_pkg.calc import fee_cents

            def test_fee_cents_baseline() -> None:
                assert fee_cents(100) == 5
            """
        ),
        encoding="utf-8",
    )
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@jezz.local")
    _git(repo, "config", "user.name", "Jezz Test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "chore: seed governed baseline")
    return repo


def _sample_bugfix_mandate() -> EngineeringMandate:
    return EngineeringMandate(
        mandate_id="MND-DEMO-ROUND-UP",
        title="Enforce ceiling fee calculation on odd cent amounts",
        objective="Ensure fee_cents rounds fractional basis points upward rather than floor.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-3201",
                statement="fee_cents(21) returns 2 rather than truncating downward to 1.",
                verification_symbol="tests.test_calc.test_fee_cents_rounds_up",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="calc_bugfix_scope",
                owned_files=frozenset({"src/demo_pkg/calc.py", "tests/test_calc.py"}),
                contract_symbols=("demo_pkg.calc.fee_cents",),
            ),
        ),
    )


@settings(max_examples=12)
@given(
    tool_name=st.sampled_from(
        ("edit_file", "write_file", "apply_patch", "jetbrains:rename_refactoring")
    ),
    rel_target=st.sampled_from(
        (
            "src/demo_pkg/calc.py",
            "tests/test_calc.py",
            "pyproject.toml",
            ".agents/plugins/jezz/hooks.json",
        )
    ),
)
def test_pretool_hard_denies_unpermitted_and_out_of_scope_mutations(
    tool_name: str,
    rel_target: str,
) -> None:
    """INV-3201: PreToolUse denies unpermitted edits, out-of-scope paths, and tampering."""
    with tempfile.TemporaryDirectory() as raw_tmp:
        repo = _seed_governed_git_repo(Path(raw_tmp))
        args = (
            {"patch": f"--- a/{rel_target}\n+++ b/{rel_target}\n@@ -1 +1 @@\n"}
            if tool_name == "apply_patch"
            else {"Path": str(ContainedPath.from_parts(repo, rel_target).resolved_path)}
        )
        unpermitted = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name=tool_name,
                tool_args_json=json.dumps(args),
                workspace_paths=(str(repo),),
            )
        )
        assert unpermitted.decision == PreToolDecisionKind.DENY
        assert "UNPERMITTED_MUTATION" in (unpermitted.reason or "")

        ask_override = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name=tool_name,
                tool_args_json=json.dumps(args),
                workspace_paths=(str(repo),),
            ),
            config=PreToolHookConfig(mode=PreToolEnforcementMode.ASK),
        )
        assert ask_override.decision == PreToolDecisionKind.ASK

        tamper = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="write_file",
                tool_args_json=json.dumps({"Path": ACTIVE_WORK_PERMIT_RELPATH}),
                workspace_paths=(str(repo),),
            ),
            config=PreToolHookConfig(mode=PreToolEnforcementMode.ASK),
        )
        assert tamper.decision == PreToolDecisionKind.DENY
        assert "TAMPER_GUARD" in (tamper.reason or "")

        shell_tamper = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command",
                tool_args_json=json.dumps({"CommandLine": "echo '{}' > .jezz/active_permit.json"}),
                workspace_paths=(str(repo),),
            )
        )
        assert shell_tamper.decision == PreToolDecisionKind.DENY

        readonly_cmd = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command",
                tool_args_json=json.dumps({"CommandLine": "pytest -q"}),
                workspace_paths=(str(repo),),
            )
        )
        assert readonly_cmd.decision == PreToolDecisionKind.ALLOW


def test_red_phase_locks_impl_until_failing_test_attested(tmp_path: Path) -> None:
    """INV-3202: INSTRUMENT_RED permits test_files while blocking impl_files until RED fails."""
    repo = _seed_governed_git_repo(tmp_path)
    permit = open_work_permit(repo, _sample_bugfix_mandate(), require_red_first=True)
    assert permit.phase == WorkPermitPhase.INSTRUMENT_RED

    test_edit = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            tool_args_json=json.dumps({"Path": "tests/test_calc.py"}),
            workspace_paths=(str(repo),),
        )
    )
    assert test_edit.decision == PreToolDecisionKind.ALLOW

    impl_blocked = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            tool_args_json=json.dumps({"Path": "src/demo_pkg/calc.py"}),
            workspace_paths=(str(repo),),
        )
    )
    assert impl_blocked.decision == PreToolDecisionKind.DENY
    assert "PHASE_LOCK_VIOLATION" in (impl_blocked.reason or "")

    out_of_scope = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            tool_args_json=json.dumps({"Path": "src/demo_pkg/__init__.py"}),
            workspace_paths=(str(repo),),
        )
    )
    assert out_of_scope.decision == PreToolDecisionKind.DENY
    assert "OUT_OF_SCOPE_MUTATION" in (out_of_scope.reason or "")

    with pytest.raises(ValueError, match="PASSED"):
        verify_permit_red_baseline(repo, timeout_sec=30)

    ContainedPath.from_parts(repo, "tests/test_calc.py").resolved_path.write_text(
        textwrap.dedent(
            """\
            from demo_pkg.calc import fee_cents

            def test_fee_cents_rounds_up() -> None:
                assert fee_cents(21) == 2
            """
        ),
        encoding="utf-8",
    )
    unlocked = verify_permit_red_baseline(repo, timeout_sec=30)
    assert unlocked.phase == WorkPermitPhase.SYNTHESIZE_GREEN
    assert unlocked.red_attestation_digest.startswith("sha256:")

    impl_allowed = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            tool_args_json=json.dumps({"Path": "src/demo_pkg/calc.py"}),
            workspace_paths=(str(repo),),
        )
    )
    assert impl_allowed.decision == PreToolDecisionKind.ALLOW


def test_mcp_and_cli_permit_lifecycle_open_red_synthesize_seal(tmp_path: Path) -> None:
    """INV-3203: Full open -> RED -> SYNTHESIZE -> SEAL archives dossier and clears lease."""
    repo = _seed_governed_git_repo(tmp_path)
    init_rep = initialize_jezz_workspace(PluginInstallSpec(repo_root=repo, overwrite=True))
    hooks_json = json.loads(
        read_bounded_text(ContainedPath.from_parts(repo, ".agents/plugins/jezz/hooks.json"))
    )
    assert "jezz-pce-pretool-gate" in hooks_json
    assert "jezz-jbc-stop-gate" in hooks_json
    assert init_rep.plugin_dir is not None
    assert "edit_file" in PRETOOL_HOOK_MATCHER

    open_work_permit(repo, _sample_bugfix_mandate(), require_red_first=True)
    raw_in = io.StringIO(
        json.dumps(
            {
                "toolCall": {
                    "id": "t1",
                    "name": "edit_file",
                    "args": {"Path": "src/demo_pkg/calc.py"},
                },
                "workspacePaths": [str(repo)],
            }
        )
    )
    raw_out = io.StringIO()
    stdio_res = run_pretool_hook_stdio(raw_in, raw_out)
    assert stdio_res.decision == PreToolDecisionKind.DENY
    assert '"decision": "deny"' in raw_out.getvalue()

    ContainedPath.from_parts(repo, "tests/test_calc.py").resolved_path.write_text(
        textwrap.dedent(
            """\
            from demo_pkg.calc import fee_cents

            def test_fee_cents_rounds_up() -> None:
                assert fee_cents(21) == 2
                assert fee_cents(100) == 5
            """
        ),
        encoding="utf-8",
    )
    verify_permit_red_baseline(
        repo,
        timeout_sec=30,
        runner_cmd=(sys.executable, "-m", "pytest", "tests/test_calc.py", "-q"),
    )
    with pytest.raises(ValueError, match="tests failed"):
        seal_active_work_permit(repo, timeout_sec=30)

    ContainedPath.from_parts(repo, "src/demo_pkg/calc.py").resolved_path.write_text(
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import NonNegativeInt, jezz_callable

            @icontract.ensure(lambda amount, result: result * 20 >= amount)
            @jezz_callable
            def fee_cents(amount: NonNegativeInt) -> NonNegativeInt:
                return (amount + 19) // 20
            """
        ),
        encoding="utf-8",
    )
    receipt = seal_active_work_permit(repo, timeout_sec=30)
    assert receipt.receipt_seal.startswith("sha256:")
    assert receipt.artifact_digest.startswith("sha256:")
    assert ContainedPath.from_parts(repo, receipt.dossier_relpath).resolved_path.is_file()
    status = get_work_permit_status(repo)
    assert status.has_active_permit is False


def test_redteam_pretool_64kb_truncation_tamper_and_vacuous_red(tmp_path: Path) -> None:
    """Red-team regressions: >64KB payloads, JSON permit tampering, shell mutators, empty RED."""
    repo = _seed_governed_git_repo(tmp_path)
    big_payload = json.dumps(
        {
            "toolCall": {
                "name": "write_file",
                "args": {
                    "Content": "x" * 90_000,
                    "Path": str(
                        ContainedPath.from_parts(repo, "src/demo_pkg/calc.py").resolved_path
                    ),
                },
            },
            "workspacePaths": [str(repo)],
        }
    )
    out_stream = io.StringIO()
    res_big = run_pretool_hook_stdio(io.StringIO(big_payload), out_stream)
    assert res_big.decision == PreToolDecisionKind.DENY

    for sneaky_cmd in (
        "cp /tmp/evil.py src/demo_pkg/calc.py",
        'echo 1 > "src/demo_pkg/calc.py"',
        "echo '{}' > .jezz/active_permit.json # jezz permit",
        "jezz permit status && rm src/demo_pkg/calc.py",
    ):
        sneaky_res = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command",
                command_line=sneaky_cmd,
                workspace_paths=(str(repo),),
            )
        )
        assert sneaky_res.decision == PreToolDecisionKind.DENY, sneaky_cmd

    open_work_permit(repo, _sample_bugfix_mandate(), require_red_first=True)
    permit_file = ContainedPath.from_parts(repo, ACTIVE_WORK_PERMIT_RELPATH)
    raw_permit = json.loads(read_bounded_text(permit_file))
    raw_permit["test_files"] = ["tests/test_calc.py", "src/demo_pkg/calc.py"]
    permit_file.resolved_path.write_text(json.dumps(raw_permit), encoding="utf-8")
    tampered_res = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            extracted_targets=("src/demo_pkg/calc.py",),
            workspace_paths=(str(repo),),
        )
    )
    assert tampered_res.decision == PreToolDecisionKind.DENY
    assert "CORRUPT_WORK_PERMIT" in (tampered_res.reason or "")

    open_work_permit(repo, _sample_bugfix_mandate(), require_red_first=True)
    unscoped_fmt = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="ruff format .",
            workspace_paths=(str(repo),),
        )
    )
    assert unscoped_fmt.decision == PreToolDecisionKind.DENY

    ungoverned_cp = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="cp /tmp/out.json benchmarks/results/wave_35a_matrix.json",
            workspace_paths=(str(repo),),
        )
    )
    assert ungoverned_cp.decision == PreToolDecisionKind.ALLOW

    ContainedPath.from_parts(repo, "tests/test_calc.py").resolved_path.write_text(
        '"""Empty suite."""\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="zero test_\\* functions"):
        verify_permit_red_baseline(repo, timeout_sec=30)


def test_cross_process_pythonhashseed_permit_seal_stability(tmp_path: Path) -> None:
    """INV-3299: Multi-file frozenset write_scopes verify identically across PYTHONHASHSEEDs."""
    repo = _seed_governed_git_repo(tmp_path)
    open_work_permit(repo, _sample_bugfix_mandate(), require_red_first=True)
    cross_proc = subprocess.run(
        (
            sys.executable,
            "-c",
            f"from pathlib import Path; from jezz.hooks import load_active_work_permit; "
            f"assert load_active_work_permit(Path({str(repo)!r})) is not None",
        ),
        env={**dict(os.environ), "PYTHONHASHSEED": "424242"},
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert cross_proc.returncode == 0, cross_proc.stderr
