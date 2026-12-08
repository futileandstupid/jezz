"""Statutory tests for HEAD-anchored test deletion, total-child dir removal, and assayer PreTool."""

import json
import subprocess
from collections.abc import Iterable
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.guards import READONLY_TOOL_ALLOWLIST, ContainedPath
from jezz.hooks import (
    PreToolDecisionKind,
    PreToolHookInput,
    WorkPermitPhase,
    clear_active_work_permit,
    evaluate_pretool_hook,
    parse_pretool_hook_json,
)
from jezz.mcp_charter import (
    open_work_permit,
    seal_active_work_permit,
    verify_permit_red_baseline,
)
from jezz.methodology.mandate import (
    DomainInvariant,
    EngineeringMandate,
    ModuleWriteScope,
)
from jezz.plugin import classify_shell_command, is_human_gated_vcs_command

_ASSAYER_RO_MCP_TOOLS = (
    "assayer_compute_digest",
    "assayer_validate_routing",
    "assayer_run_probe",
    "assayer_review_workspace",
)

_CLEAN_CALC_V1 = """\
from typing import Annotated
from pydantic import Field
from jezz.guards import jezz_callable

type SmallInt = Annotated[int, Field(ge=-1_000, le=1_000)]
type SumInt = Annotated[int, Field(ge=-10_000, le=10_000)]


@jezz_callable
def add_values(left: SmallInt, right: SmallInt) -> SumInt:
    \"\"\"Return baseline sum before increment fix.\"\"\"
    return left + right
"""

_CLEAN_CALC_V2 = """\
from typing import Annotated
from pydantic import Field
from jezz.guards import jezz_callable

type SmallInt = Annotated[int, Field(ge=-1_000, le=1_000)]
type SumInt = Annotated[int, Field(ge=-10_000, le=10_000)]


@jezz_callable
def add_values(left: SmallInt, right: SmallInt) -> SumInt:
    \"\"\"Return incremented sum satisfying updated invariant.\"\"\"
    return left + right + 1
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ("git", "-C", str(repo), *args),
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _write_rel(repo: Path, rel_posix: str, content: str) -> Path:
    target = ContainedPath.from_parts(repo, rel_posix).resolved_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _build_mandate(
    mandate_id: str,
    owned_files: Iterable[str],
    symbol: str = "test_keep_sum",
) -> EngineeringMandate:
    return EngineeringMandate(
        mandate_id=mandate_id,
        title="Prune obsolete modules and verify PreToolUse scope containment",
        objective="Enforce HEAD-anchored test pruning and total-child directory deletion rules.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement="Authorized test and directory deletions preserve JBC occupancy.",
                verification_symbol=symbol,
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="scope_primary",
                owned_files=frozenset(owned_files),
                contract_symbols=("add_values",),
            ),
        ),
    )


def _seed_git_permit_repo(base_dir: Path) -> Path:
    repo = ContainedPath.from_parts(base_dir, "permit_ws").resolved_path
    _write_rel(
        repo,
        "pyproject.toml",
        '[project]\nname = "demo-pkg"\nversion = "0.1.0"\n'
        'dependencies = ["icontract>=2.7.3", "jezz>=0.1.0", "pydantic>=2.14.4"]\n',
    )
    _write_rel(repo, "jezz.toml", '[models]\ndefault = "google:gemini-3.8-flash"\n')
    _write_rel(repo, "src/demo_pkg/__init__.py", '"""Demo package."""\n')
    _write_rel(repo, "src/demo_pkg/calc.py", _CLEAN_CALC_V1)
    _write_rel(
        repo,
        "tests/test_keep.py",
        "from demo_pkg.calc import add_values\n\n\n"
        "def test_keep_sum() -> None:\n    assert add_values(2, 3) == 5\n",
    )
    _write_rel(
        repo,
        "tests/test_obsolete.py",
        "from demo_pkg.calc import add_values\n\n\n"
        "def test_legacy_sum() -> None:\n    assert add_values(1, 1) == 2\n",
    )
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "ci@jezz.local")
    _git(repo, "config", "user.name", "Jezz CI")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: seed baseline repo")
    return repo


def _eval_cmd(repo: Path, cmd: str) -> PreToolDecisionKind:
    out = evaluate_pretool_hook(
        PreToolHookInput(tool_name="run_command", command_line=cmd, workspace_paths=(str(repo),))
    )
    return out.decision


def _eval_file_tool(repo: Path, tool_name: str, rel_path: str) -> PreToolDecisionKind:
    out = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name=tool_name,
            tool_args_json=json.dumps({"Path": rel_path}),
            workspace_paths=(str(repo),),
        )
    )
    return out.decision


def _assert_unborn_and_vacuous_deletions_rejected(repo: Path) -> None:
    unborn_mnd = _build_mandate(
        "MND-UNBORN-01",
        ("src/demo_pkg/calc.py", "tests/test_keep.py", "tests/test_never_existed.py"),
    )
    open_work_permit(repo, unborn_mnd, require_red_first=True)
    with pytest.raises(ValueError, match=r"Declared test_files .* do not exist on disk yet"):
        verify_permit_red_baseline(repo)
    clear_active_work_permit(repo)

    all_del_mnd = _build_mandate(
        "MND-VACUOUS-DEL-01",
        ("src/demo_pkg/calc.py", "tests/test_obsolete.py"),
    )
    open_work_permit(repo, all_del_mnd, require_red_first=True)
    obsolete_path = ContainedPath.from_parts(repo, "tests/test_obsolete.py").resolved_path
    _write_rel(
        repo,
        "tests/test_obsolete.py",
        "from demo_pkg.calc import add_values\n\n\n"
        "def test_legacy_sum() -> None:\n    assert add_values(1, 1) == 99\n",
    )
    verify_permit_red_baseline(repo)
    obsolete_path.unlink()
    with pytest.raises(ValueError, match="surviving"):
        seal_active_work_permit(repo)
    clear_active_work_permit(repo)

    open_work_permit(repo, all_del_mnd, require_red_first=True)
    with pytest.raises(ValueError, match="surviving"):
        verify_permit_red_baseline(repo)
    clear_active_work_permit(repo)
    _git(repo, "checkout", "--", "tests/test_obsolete.py")


def _assert_pure_dead_test_pruning(base_dir: Path) -> None:
    repo = _seed_git_permit_repo(ContainedPath.from_parts(base_dir, "prune_only").resolved_path)
    _write_rel(repo, "tests/__init__.py", '"""Test package marker."""\n')
    _write_rel(repo, "tests/conftest.py", '"""Shared pytest fixtures."""\n')
    _git(repo, "add", "tests/__init__.py", "tests/conftest.py")
    _git(repo, "commit", "-m", "chore: add test package markers")

    _write_rel(
        repo,
        "tests/test_keep.py",
        "from demo_pkg.calc import add_values\n\n\n"
        "def test_keep_sum() -> None:\n    assert add_values(2, 3) == 999\n",
    )
    _git(repo, "add", "tests/test_keep.py")
    _git(repo, "commit", "-m", "test: seed broken remaining test")

    prune_mnd = _build_mandate("MND-PRUNE-DEAD-01", ("tests/test_obsolete.py",))
    open_work_permit(repo, prune_mnd, require_red_first=False)
    ContainedPath.from_parts(repo, "tests/test_obsolete.py").resolved_path.unlink()
    with pytest.raises(ValueError, match="tests failed"):
        seal_active_work_permit(repo)
    clear_active_work_permit(repo)

    _write_rel(
        repo,
        "tests/test_keep.py",
        "from demo_pkg.calc import add_values\n\n\n"
        "def test_keep_sum() -> None:\n    assert add_values(2, 3) == 5\n",
    )
    _git(repo, "checkout", "--", "tests/test_obsolete.py")
    _git(repo, "add", "tests/test_keep.py")
    _git(repo, "commit", "-m", "fix: restore passing remaining test")

    open_work_permit(repo, prune_mnd, require_red_first=False)
    ContainedPath.from_parts(repo, "tests/test_obsolete.py").resolved_path.unlink()
    receipt = seal_active_work_permit(repo)
    assert receipt.mandate_id == "MND-PRUNE-DEAD-01"


def test_head_anchored_deleted_test_resolution(tmp_path: Path) -> None:
    """INV-001: Deleted HEAD test_files pass RED/seal while unborn or all-deleted tests fail."""
    repo = _seed_git_permit_repo(tmp_path)
    _assert_unborn_and_vacuous_deletions_rejected(repo)

    valid_mnd = _build_mandate(
        "MND-DEL-TEST-01",
        ("src/demo_pkg/calc.py", "tests/test_keep.py", "tests/test_obsolete.py"),
    )
    open_work_permit(repo, valid_mnd, require_red_first=True)
    ContainedPath.from_parts(repo, "tests/test_obsolete.py").resolved_path.unlink()
    _write_rel(
        repo,
        "tests/test_keep.py",
        "from demo_pkg.calc import add_values\n\n\n"
        "def test_keep_sum() -> None:\n    assert add_values(2, 3) == 6\n",
    )
    unlocked = verify_permit_red_baseline(repo)
    assert unlocked.phase == WorkPermitPhase.SYNTHESIZE_GREEN

    _write_rel(repo, "src/demo_pkg/calc.py", _CLEAN_CALC_V2)
    receipt = seal_active_work_permit(repo)
    assert receipt.mandate_id == "MND-DEL-TEST-01"
    _assert_pure_dead_test_pruning(tmp_path)


def _seed_directory_deletion_repo(base_dir: Path) -> tuple[Path, tuple[str, ...]]:
    repo = _seed_git_permit_repo(ContainedPath.from_parts(base_dir, "dir_del").resolved_path)
    starter_files = (
        "src/ledger_starter/__init__.py",
        "src/ledger_starter/core.py",
        "src/ledger_starter/domain/__init__.py",
        "src/ledger_starter/domain/models.py",
        "src/ledger_starter/domain/rules.py",
    )
    for rel in starter_files:
        _write_rel(repo, rel, '"""Obsolete starter module."""\n')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: seed ledger_starter tree")
    _write_rel(
        repo,
        "src/ledger_starter/domain/__pycache__/models.cpython-314.pyc",
        "bytecode-cache",
    )
    return repo, starter_files


def _assert_rmdir_and_git_rm_classification() -> None:
    assert classify_shell_command("rmdir src/ledger_starter/domain src/ledger_starter") == (
        True,
        ("src/ledger_starter/domain", "src/ledger_starter"),
        False,
    )
    assert classify_shell_command("rmdir")[2] is True
    assert classify_shell_command("git rm -rf src/ledger_starter") == (
        True,
        ("src/ledger_starter",),
        False,
    )
    assert classify_shell_command(
        "git rm --force --quiet --ignore-unmatch -r src/ledger_starter tests/test_obsolete.py"
    ) == (
        True,
        ("src/ledger_starter", "tests/test_obsolete.py"),
        False,
    )
    for unscoped_cmd in (
        "git rm",
        "git rm --cached src/ledger_starter",
        "git -C src rm -rf ledger_starter",
    ):
        assert classify_shell_command(unscoped_cmd)[2] is True, unscoped_cmd


def _assert_partial_and_smuggled_dir_ops_denied(
    repo: Path,
    starter_files: tuple[str, ...],
) -> None:
    for smuggle_cmd in (
        "cp pyproject.toml src/ledger_starter",
        "mv pyproject.toml src/ledger_starter",
    ):
        assert _eval_cmd(repo, smuggle_cmd) == PreToolDecisionKind.DENY, smuggle_cmd
    assert _eval_file_tool(repo, "write_file", "src/ledger_starter") == PreToolDecisionKind.DENY

    for unowned_rel in (
        "src/ledger_starter/untracked.py",
        "src/ledger_starter/domain/__pycache__/sneaky.py",
    ):
        unowned_path = _write_rel(repo, unowned_rel, "x = 1\n")
        assert _eval_cmd(repo, "rm -rf src/ledger_starter") == PreToolDecisionKind.DENY
        unowned_path.unlink()
    clear_active_work_permit(repo)

    partial_mnd = _build_mandate(
        "MND-PARTIAL-DIR-01",
        (*starter_files[:-1], "tests/test_keep.py"),
    )
    open_work_permit(repo, partial_mnd, require_red_first=True)
    verify_permit_red_baseline(repo)
    ContainedPath.from_parts(repo, starter_files[-1]).resolved_path.unlink()
    assert _eval_cmd(repo, "rm -rf src/ledger_starter") == PreToolDecisionKind.DENY
    assert _eval_cmd(repo, "git rm -rf src/ledger_starter") == PreToolDecisionKind.DENY
    assert _eval_file_tool(repo, "delete_file", "src/ledger_starter") == PreToolDecisionKind.DENY
    clear_active_work_permit(repo)


def test_total_child_coverage_directory_deletion(tmp_path: Path) -> None:
    """INV-002: Directory removal succeeds iff 100% of disk and HEAD children are in phase scope."""
    _assert_rmdir_and_git_rm_classification()
    repo, starter_files = _seed_directory_deletion_repo(tmp_path)

    full_mnd = _build_mandate(
        "MND-FULL-DIR-01",
        (*starter_files, "src/demo_pkg/calc.py", "tests/test_keep.py", "tests/test_obsolete.py"),
    )
    open_work_permit(repo, full_mnd, require_red_first=True)
    red_block = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="rm -rf src/ledger_starter",
            workspace_paths=(str(repo),),
        )
    )
    assert red_block.decision == PreToolDecisionKind.DENY
    assert "PHASE_LOCK_VIOLATION" in (red_block.reason or "")
    assert _eval_cmd(repo, "git rm -f tests/test_obsolete.py") == PreToolDecisionKind.ALLOW

    _write_rel(
        repo,
        "tests/test_keep.py",
        "from demo_pkg.calc import add_values\n\n\n"
        "def test_keep_sum() -> None:\n    assert add_values(2, 3) == 6\n",
    )
    verify_permit_red_baseline(repo)

    for ok_cmd in (
        "rm -rf src/ledger_starter",
        "rmdir src/ledger_starter/domain src/ledger_starter",
        "git rm -rf --ignore-unmatch src/ledger_starter",
    ):
        assert _eval_cmd(repo, ok_cmd) == PreToolDecisionKind.ALLOW, ok_cmd
    assert _eval_file_tool(repo, "delete_file", "src/ledger_starter") == PreToolDecisionKind.ALLOW

    for root_cmd in ("rm -rf src", "rm -rf tests", "rm -rf .agents", "git rm -rf src"):
        assert _eval_cmd(repo, root_cmd) == PreToolDecisionKind.DENY, root_cmd

    _assert_partial_and_smuggled_dir_ops_denied(repo, starter_files)


def _assert_assayer_mcp_allowlist(repo: Path) -> None:
    for tool_name in _ASSAYER_RO_MCP_TOOLS:
        assert tool_name in READONLY_TOOL_ALLOWLIST
        direct = evaluate_pretool_hook(
            PreToolHookInput(tool_name=tool_name, workspace_paths=(str(repo),))
        )
        assert direct.decision == PreToolDecisionKind.ALLOW, tool_name
        nested_json = json.dumps(
            {
                "toolName": "call_mcp_tool",
                "toolArgs": {
                    "ServerName": "assayer_assayer",
                    "ToolName": tool_name,
                    "Arguments": {"workspace_subpath": "."},
                },
                "workspacePaths": [str(repo)],
            }
        )
        nested = evaluate_pretool_hook(parse_pretool_hook_json(nested_json))
        assert nested.decision == PreToolDecisionKind.ALLOW, tool_name

    unlisted = evaluate_pretool_hook(
        PreToolHookInput(tool_name="assayer_unknown_mutator", workspace_paths=(str(repo),))
    )
    assert unlisted.decision == PreToolDecisionKind.DENY


def test_assayer_cli_and_mcp_pretool_policy(tmp_path: Path) -> None:
    """INV-003: Read-only assayer CLI/MCP ALLOW, pr --apply ASK, init-plugin scoped, bad DENY."""
    repo = _seed_git_permit_repo(tmp_path)
    _assert_assayer_mcp_allowlist(repo)

    for ro_cmd in (
        "assayer -h",
        "uv run assayer --help",
        "uv run assayer seal --root . --blueprint blueprint.json --dossier dossier.json",
        "uv run assayer seal -h",
        "uv run assayer digest --root .",
        "uv run assayer review --root . --label r1 --author-model google:gemini-3.8-pro "
        "--reviewer-model anthropic:claude-opus-4-6 --format json",
        "uv run assayer pr --report rep.json --repo futileandstupid/assayer --pr 1 "
        "--sha abc1234 --author cam --bot steward --token-uri env://GH_TOKEN",
        "uv run assayer init-plugin --help",
    ):
        assert classify_shell_command(ro_cmd) == (False, (), False), ro_cmd
        assert is_human_gated_vcs_command(ro_cmd) is False, ro_cmd
        assert _eval_cmd(repo, ro_cmd) == PreToolDecisionKind.ALLOW, ro_cmd

    ask_cmd = (
        "uv run assayer pr --report rep.json --repo futileandstupid/assayer "
        "--pr 1 --sha abc1234 --apply"
    )
    assert is_human_gated_vcs_command(ask_cmd) is True
    assert _eval_cmd(repo, ask_cmd) == PreToolDecisionKind.ASK

    assert classify_shell_command("uv run assayer init-plugin --root . --overwrite") == (
        True,
        (".agents/plugins/assayer",),
        False,
    )
    assert _eval_cmd(repo, "uv run assayer init-plugin --root .") == PreToolDecisionKind.DENY
    assert _eval_cmd(repo, "uv run assayer init-plugin --root ../other") == (
        PreToolDecisionKind.ALLOW
    )

    for deny_cmd in (
        "uv run assayer",
        "uv run assayer unknown --root .",
        "uv run assayer seal positional_arg",
        "uv run assayer digest --unknown-flag",
        "uv run assayer pr --apply --exec /bin/sh",
        "uv run assayer init-plugin --root . --root ../other",
    ):
        assert _eval_cmd(repo, deny_cmd) == PreToolDecisionKind.DENY, deny_cmd


@given(
    bad_flag=st.from_regex(r"--x-[a-z0-9]{3,10}", fullmatch=True),
    sub=st.sampled_from(("seal", "digest", "review", "pr", "init-plugin")),
)
@settings(max_examples=25, deadline=None)
def test_property_assayer_and_git_rm_unknown_flags_fail_closed(bad_flag: str, sub: str) -> None:
    """Property: Arbitrary unallowlisted flags on assayer or git rm fail closed to unscoped."""
    is_mut, _, unscoped = classify_shell_command(f"uv run assayer {sub} {bad_flag}")
    assert is_mut and unscoped
    assert is_human_gated_vcs_command(f"uv run assayer pr --apply {bad_flag}") is False
    rm_mut, _, rm_unscoped = classify_shell_command(f"git rm {bad_flag} src/pkg/a.py")
    assert rm_mut and rm_unscoped
