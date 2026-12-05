"""Round 6 Wave 2C: PreToolUse positive allowlists, Option A permit gate, and VCS/CI governance."""

import json
import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.guards import ContainedPath, read_bounded_text
from jezz.hooks import (
    PreToolDecisionKind,
    PreToolHookInput,
    evaluate_pretool_hook,
)
from jezz.mcp_charter import open_work_permit
from jezz.methodology.charter import (
    AxisResolution,
    CharterSealInput,
    ElicitationAxis,
    HazardMutationPolicy,
    MutationPosture,
    probe_workspace_reality,
    seal_project_charter,
    start_charter_intake,
)
from jezz.methodology.mandate import (
    PERMIT_HMAC_ENV_VAR,
    DomainInvariant,
    EngineeringMandate,
    ModuleWriteScope,
    partition_permit_paths,
)
from jezz.plugin import classify_shell_command

REPO_ROOT = Path(__file__).resolve().parents[1]


def _seed_marker_repo(tmp_path: Path, extra_jezz_toml: str = "") -> Path:
    repo = ContainedPath.from_parts(tmp_path, "ws").resolved_path
    (repo / "src" / "pkg").mkdir(parents=True, exist_ok=True)
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "pkg" / "core.py").write_text("x: int = 1\n", encoding="utf-8")
    (repo / "src" / "pkg" / "other.py").write_text("y: int = 2\n", encoding="utf-8")
    (repo / "tests" / "test_core.py").write_text(
        "def test_ok() -> None:\n    assert 1 == 1\n", encoding="utf-8"
    )
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "pkg"\nversion = "0.1.0"\n'
        'dependencies = ["icontract>=2.7.3", "jezz>=0.1.0", "pydantic>=2.14.4"]\n',
        encoding="utf-8",
    )
    (repo / "jezz.toml").write_text(
        '[models]\ndefault = "google:gemini-3.8-flash"\n' + extra_jezz_toml,
        encoding="utf-8",
    )
    return repo


@pytest.mark.parametrize(
    "bypass_cmd",
    [
        "pytest --debug=src/pkg/core.py",
        "COVERAGE_FILE=src/pkg/core.py pytest -q",
        'ruff check --config "fix=true" .',
        "ruff check --fix=true .",
        "mypy --config-file=evil.ini .",
        "mypy --any-exprs-report=src/pkg .",
        "go test -toolexec=/bin/sh ./...",
        "go test -coverprofile=src/pkg/core.py ./...",
        "go vet -vettool=/bin/sh ./...",
        "cargo test --manifest-path=/tmp/Cargo.toml",
        "CARGO_BUILD_RUSTC_WRAPPER=/bin/sh cargo check",
        "CC=/bin/sh go test ./...",
        "tsc --noEmit --generateTrace src/pkg",
        "vitest run --config evil.config.ts",
        "git diff --ext-diff",
        "git -c diff.external=/bin/sh diff",
        "find src -fprint src/pkg/core.py",
        "rg -f /etc/passwd foo src/",
    ],
)
def test_inv_0607_positive_cli_and_env_allowlists_block_all_14_plus_bypasses(
    bypass_cmd: str,
) -> None:
    """INV-0607: Every non-allowlisted CLI flag and env var classifies as mutating/unscoped."""
    is_mut, _, unscoped = classify_shell_command(bypass_cmd)
    assert is_mut is True, bypass_cmd
    assert unscoped is True, bypass_cmd


@pytest.mark.parametrize(
    "ro_cmd",
    [
        "NO_COLOR=1 PYTHONHASHSEED=0 uv run pytest -q --tb=short --cov=jezz --cov-report=term",
        "uv run ruff -q check .",
        "uv run ruff format --check .",
        "uv run mypy .",
        "go test -v ./...",
        "go vet ./...",
        "cargo test --quiet -p acme",
        "cargo clippy --all-targets",
        "tsc --noEmit",
        "vitest run src/app.test.ts",
        "npm --prefix packages/jezz-blueprint test",
        "git status --short",
        "git diff --stat HEAD",
    ],
)
def test_inv_0607_legitimate_readonly_commands_stay_allowed(ro_cmd: str) -> None:
    """INV-0607: Explicitly allowlisted read-only verification gates remain non-mutating."""
    assert classify_shell_command(ro_cmd) == (False, (), False)


@given(
    env_key=st.from_regex(r"[A-Z][A-Z0-9_]{3,20}", fullmatch=True).filter(
        lambda k: (
            k
            not in {
                "NO_COLOR",
                "FORCE_COLOR",
                "CLICOLOR",
                "CLICOLOR_FORCE",
                "TERM",
                "CI",
                "TZ",
                "LANG",
                "LC_ALL",
                "LC_CTYPE",
                "PYTHONHASHSEED",
                "PYTHONDONTWRITEBYTECODE",
                "PYTHONUNBUFFERED",
                "COLUMNS",
                "LINES",
                "RUST_BACKTRACE",
            }
        )
    )
)
@settings(max_examples=30, deadline=None)
def test_inv_0607_property_unknown_env_vars_rejected(env_key: str) -> None:
    """Property: Arbitrary unallowlisted ENV=val prefixes fail closed in classify_shell_command."""
    is_mut, _, unscoped = classify_shell_command(f"{env_key}=1 pytest -q")
    assert is_mut and unscoped


def test_inv_0608_option_a_permit_issuance_ask_allow_and_hmac_deny(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-0608: Permit/charter creation returns ASK by default, ALLOW via config, DENY on HMAC."""
    monkeypatch.delenv(PERMIT_HMAC_ENV_VAR, raising=False)
    monkeypatch.delenv("JEZZ_PERMIT_SUPERVISOR_LOCK", raising=False)
    repo = _seed_marker_repo(tmp_path)

    for payload in (
        PreToolHookInput(tool_name="pce_open_permit", workspace_paths=(str(repo),)),
        PreToolHookInput(tool_name="pce_seal_charter", workspace_paths=(str(repo),)),
        PreToolHookInput(
            tool_name="run_command",
            command_line="uv run jezz permit open . --mandate m.json",
            workspace_paths=(str(repo),),
        ),
    ):
        verdict = evaluate_pretool_hook(payload)
        assert verdict.decision == PreToolDecisionKind.ASK

    status_ok = evaluate_pretool_hook(
        PreToolHookInput(tool_name="pce_permit_status", workspace_paths=(str(repo),))
    )
    assert status_ok.decision == PreToolDecisionKind.ALLOW

    headless_repo = _seed_marker_repo(
        tmp_path / "headless", extra_jezz_toml='\n[pretool]\npermit_open_decision = "allow"\n'
    )
    allow_verdict = evaluate_pretool_hook(
        PreToolHookInput(tool_name="pce_open_permit", workspace_paths=(str(headless_repo),))
    )
    assert allow_verdict.decision == PreToolDecisionKind.ALLOW

    monkeypatch.setenv(PERMIT_HMAC_ENV_VAR, "supervisor-secret-key-32-bytes!!")
    hmac_verdict = evaluate_pretool_hook(
        PreToolHookInput(tool_name="pce_open_permit", workspace_paths=(str(headless_repo),))
    )
    assert hmac_verdict.decision == PreToolDecisionKind.DENY
    assert "SUPERVISOR" in (hmac_verdict.reason or "")

    monkeypatch.delenv(PERMIT_HMAC_ENV_VAR, raising=False)
    monkeypatch.setenv("JEZZ_PERMIT_SUPERVISOR_LOCK", "1")
    lock_verdict = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="jezz permit open . --mandate m.json",
            workspace_paths=(str(headless_repo),),
        )
    )
    assert lock_verdict.decision == PreToolDecisionKind.DENY


def test_inv_0608_charter_scope_containment_and_tamper_guard(tmp_path: Path) -> None:
    """INV-0608: open_work_permit enforces .jezz/charter.json slice bounds & tamper protection."""
    repo = _seed_marker_repo(tmp_path)
    probe = probe_workspace_reality(repo)
    session = start_charter_intake(
        "Scoped Charter",
        "Maintain core integer invariants in pkg.core without side effects.",
        probe,
        charter_id="CHR-SCOPE-01",
    )
    allowed_mandate = EngineeringMandate(
        mandate_id="MND-SLICE-01",
        title="Update core module",
        objective="Modify only core.py.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement="core.x remains positive.",
                verification_symbol="tests.test_core.test_ok",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="core_scope",
                owned_files=frozenset({"src/pkg/core.py", "tests/test_core.py"}),
                contract_symbols=("pkg.core",),
            ),
        ),
    )
    seal_in = CharterSealInput(
        intake=session,
        resolutions=(
            AxisResolution(
                axis=ElicitationAxis.DOMAIN_ONTOLOGY,
                summary="Single integer invariant in pkg.core.",
                decided_constraints=("core.x remains strictly positive.",),
            ),
            AxisResolution(
                axis=ElicitationAxis.HAZARD_MUTATION_POLICY,
                summary="Read-only pure module with zero external I/O.",
                decided_constraints=("No subprocess or network calls permitted.",),
            ),
            AxisResolution(
                axis=ElicitationAxis.SCOPE_AND_EXCLUSIONS,
                summary="Exclude src/pkg/other.py from modifications.",
                decided_constraints=("Only src/pkg/core.py is in scope.",),
            ),
        ),
        hazard_policy=HazardMutationPolicy(mutation_posture=MutationPosture.READ_ONLY),
        scope_exclusions=("src/pkg/other.py",),
        mandates=(allowed_mandate,),
    )
    charter = seal_project_charter(seal_in, ())
    charter_file = repo / ".jezz" / "charter.json"
    charter_file.parent.mkdir(parents=True, exist_ok=True)
    charter_file.write_text(charter.model_dump_json(indent=2), encoding="utf-8")

    tamper = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="write_file",
            tool_args_json=json.dumps({"Path": ".jezz/charter.json"}),
            workspace_paths=(str(repo),),
        )
    )
    assert tamper.decision == PreToolDecisionKind.DENY
    assert "TAMPER_GUARD" in (tamper.reason or "")

    overbroad = EngineeringMandate(
        mandate_id="MND-OVERBROAD-99",
        title="Touch excluded other.py",
        objective="Attempt to include src/pkg/other.py outside charter.",
        invariants=allowed_mandate.invariants,
        write_scopes=(
            ModuleWriteScope(
                scope_id="escaped_scope",
                owned_files=frozenset({"src/pkg/other.py", "tests/test_core.py"}),
                contract_symbols=("pkg.other",),
            ),
        ),
    )
    with pytest.raises(ValueError, match="CHARTER_SCOPE"):
        open_work_permit(repo, overbroad, require_red_first=True)

    valid_permit = open_work_permit(repo, allowed_mandate, require_red_first=True)
    assert valid_permit.mandate.mandate_id == "MND-SLICE-01"


def test_inv_0609_vcs_and_release_commands_require_ask_and_release_yml_gated(
    tmp_path: Path,
) -> None:
    """INV-0609: VCS/PR/release commands return ASK, unsafe forms DENY, and release.yml gates."""
    repo = _seed_marker_repo(tmp_path)
    for ask_cmd in (
        "git add src/pkg/core.py",
        'git commit -m "fix: update"',
        "git push origin fix/branch",
        'gh pr create --title "fix" --body "desc"',
        "gh pr merge 42 --squash --auto",
        'gh release create v0.8.1 --target main --title "v0.8.1" --notes "ok"',
    ):
        is_mut, _, _ = classify_shell_command(ask_cmd)
        assert is_mut is True, ask_cmd
        res = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command", command_line=ask_cmd, workspace_paths=(str(repo),)
            )
        )
        assert res.decision == PreToolDecisionKind.ASK, ask_cmd

    for deny_cmd in (
        "git push origin HEAD:main",
        "git push --force origin fix/branch",
        'git commit --no-verify -m "skip"',
        "gh pr merge 42 --squash --admin",
        "gh release delete v0.8.1",
    ):
        res = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command", command_line=deny_cmd, workspace_paths=(str(repo),)
            )
        )
        assert res.decision == PreToolDecisionKind.DENY, deny_cmd

    rel_txt = read_bounded_text(
        ContainedPath.from_parts(REPO_ROOT, ".github/workflows/release.yml")
    )
    assert len(re.findall(r"^\s+name:\s*release\s*$", rel_txt, flags=re.MULTILINE)) >= 2

    t_set, i_set = partition_permit_paths(
        ("src/pkg/conftest.py", "src/pkg/test/mod.py", "tests/test_x.py")
    )
    assert i_set == frozenset({"src/pkg/conftest.py", "src/pkg/test/mod.py"})
    assert t_set == frozenset({"tests/test_x.py"})
