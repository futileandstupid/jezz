"""Statutory regression and property tests closing Assayer Lens 1 findings (FND-GATE-001..003)."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.cli_parsers import build_cli_parser
from jezz.guards import ContainedPath, LoopBudget
from jezz.hooks import (
    PreToolDecisionKind,
    PreToolEnforcementMode,
    PreToolHookConfig,
    evaluate_pretool_hook,
    is_governed_workspace_path,
    parse_pretool_hook_json,
)
from jezz.plugin import classify_shell_command

_PYPROJECT_MARKER = (
    '[project]\nname = "demo"\n[tool.jezz.models]\ndefault = "google:gemini-3.8-flash"\n'
)


def _seed_marker_workspace(tmp_path: Path, name: str) -> Path:
    ws = ContainedPath.from_parts(tmp_path, name).resolved_path
    ws.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(ws, "pyproject.toml").resolved_path.write_text(
        _PYPROJECT_MARKER,
        encoding="utf-8",
    )
    return ws


def _eval_wire(
    payload: dict[str, object],
    mode: PreToolEnforcementMode = PreToolEnforcementMode.DENY,
) -> PreToolDecisionKind:
    parsed = parse_pretool_hook_json(json.dumps(payload))
    return evaluate_pretool_hook(parsed, PreToolHookConfig(mode=mode)).decision


def _collect_cli_write_flag_cases(
    root_parser: argparse.ArgumentParser,
) -> list[tuple[tuple[str, ...], str, bool]]:
    found: list[tuple[tuple[str, ...], str, bool]] = []
    stack: list[tuple[tuple[str, ...], argparse.ArgumentParser]] = [((), root_parser)]
    budget = LoopBudget(max_steps=256)
    while stack:
        budget.tick()
        prefix, cur_parser = stack.pop()
        for action in cur_parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for sub_name, sub_p in sorted(action.choices.items(), reverse=True):
                    stack.append(((*prefix, sub_name), sub_p))
            else:
                found.extend(
                    (prefix, opt, action.nargs != 0)
                    for opt in action.option_strings
                    if opt.startswith("--write") or opt == "--output"
                )
    return found


def test_pretool_blocks_exempt_dir_code_write_and_ungoverned_test_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-101 (FND-GATE-001): Govern code/config in build dirs and bound test-runner paths."""
    ws = _seed_marker_workspace(tmp_path, "ws_gate_001")
    monkeypatch.setenv("JEZZ_PERMIT_SUPERVISOR_LOCK", "1")
    monkeypatch.setenv("JEZZ_PERMIT_HMAC_KEY", "supervisor-hmac-lock")

    for governed_rel in (
        "build/test_escape.py",
        "dist/escape.js",
        "target/debug/deps/foo.rs",
        "coverage/hook.mjs",
        "htmlcov/inject.cjs",
        "packages/jezz-blueprint/dist/index.js",
        "packages/jezz-blueprint/build/helper.ts",
        ".cargo/config.toml",
        "crates/core/.cargo/config.toml",
        "tests/escape.test.mjs",
        "src/runner.cjs",
    ):
        assert is_governed_workspace_path(governed_rel) is True, governed_rel
        dec = _eval_wire(
            {
                "toolName": "write_file",
                "toolArgs": {"Path": governed_rel, "Content": "x = 1\n"},
                "workspacePaths": [str(ws)],
            }
        )
        assert dec == PreToolDecisionKind.DENY, governed_rel

    assert is_governed_workspace_path("src/jezz/__pycache__/mod.cpython-314.pyc") is False
    assert (
        is_governed_workspace_path(
            "benchmarks/results/wave_35a_artifacts/gemini_hydrogen/sdd_prose/x.py"
        )
        is False
    )

    for blocked_cmd in (
        "uv run pytest build/test_escape.py",
        "uv run pytest dist/test_escape.py",
        "uv run pytest node_modules/pkg/test_escape.py",
        "uv run pytest packages/app/dist/test_escape.py",
        "uv run pytest benchmarks/results/wave_35a_artifacts/x.py",
        "uv run pytest ../outside/test_escape.py",
        "vitest run build/escape.test.mjs",
        "vitest run node_modules/pkg/escape.test.mjs",
        "vitest run packages/app/dist/escape.test.ts",
    ):
        is_mut, _, unscoped = classify_shell_command(blocked_cmd)
        assert is_mut is True and unscoped is True, blocked_cmd
        cmd_dec = _eval_wire(
            {
                "toolName": "run_command",
                "toolArgs": {"CommandLine": blocked_cmd},
                "workspacePaths": [str(ws)],
            }
        )
        assert cmd_dec == PreToolDecisionKind.DENY, blocked_cmd

    for allowed_cmd in (
        "uv run pytest -q",
        "uv run pytest tests/test_cli.py::test_help",
        "vitest run src/app.test.ts",
        "vitest run packages/jezz-blueprint/tests/lvs.test.ts",
        "gh run view 48859481500 --log-failed",
    ):
        assert classify_shell_command(allowed_cmd) == (False, (), False), allowed_cmd


@given(
    exempt_dir=st.sampled_from(["build", "dist", "target", "coverage", "htmlcov", "__pycache__"]),
    stem=st.from_regex(r"test_[a-z]{3,8}", fullmatch=True),
    ext=st.sampled_from([".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".rs", ".go"]),
)
@settings(max_examples=40, deadline=None)
def test_property_exempt_dir_executable_extensions_always_governed(
    exempt_dir: str,
    stem: str,
    ext: str,
) -> None:
    """Property companion for INV-101: executable source extensions never escape governance."""
    rel = f"{exempt_dir}/{stem}{ext}"
    assert is_governed_workspace_path(rel) is True
    is_mut, _, unscoped = classify_shell_command(f"uv run pytest {rel}")
    assert is_mut is True and unscoped is True


def test_pretool_cli_parser_write_flags_parity(tmp_path: Path) -> None:
    """INV-102 (FND-GATE-002): Every --write* and --output CLI flag is classified as mutating."""
    ws = _seed_marker_workspace(tmp_path, "ws_gate_002")
    parser = build_cli_parser()
    discovered = _collect_cli_write_flag_cases(parser)
    assert len(discovered) >= 12

    for sub_chain, flag, takes_value in discovered:
        sub_str = " ".join(sub_chain)
        if not takes_value:
            cmd = f"uv run jezz {sub_str} . {flag}"
            is_mut, _, _ = classify_shell_command(cmd)
            assert is_mut is True, cmd
            continue
        for sep in (" ", "="):
            cmd_src = f"uv run jezz {sub_str} . {flag}{sep}src/jezz/clobber.py"
            is_mut, targets, _ = classify_shell_command(cmd_src)
            assert is_mut is True, cmd_src
            assert "src/jezz/clobber.py" in targets, (cmd_src, targets)

            tamper_cmd = f"uv run jezz {sub_str} . {flag}{sep}.jezz/active_permit.json"
            dec = _eval_wire(
                {
                    "toolName": "run_command",
                    "toolArgs": {"CommandLine": tamper_cmd},
                    "workspacePaths": [str(ws)],
                },
                mode=PreToolEnforcementMode.ASK,
            )
            assert dec == PreToolDecisionKind.DENY, tamper_cmd

    for ro_jezz_cmd in (
        "uv run jezz inspect .",
        "uv run jezz prove . --require-deductive",
        "uv run jezz blueprint . --verify-target blueprint.json",
        "uv run jezz audit dossier.json --repo .",
        "uv run jezz benchmark . --matrix-catalog",
    ):
        assert classify_shell_command(ro_jezz_cmd) == (False, (), False), ro_jezz_cmd

    is_cat_mut, cat_targets, _ = classify_shell_command(
        "uv run jezz benchmark . --matrix-catalog --write-json src/jezz/clobber.py"
    )
    assert is_cat_mut is True and "src/jezz/clobber.py" in cat_targets


def test_pretool_namespaced_call_mcp_tool_and_onboard_write_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-103 (FND-GATE-003): Unwrap namespaced call_mcp_tool and gate write_to_workspace."""
    ws = _seed_marker_workspace(tmp_path, "ws_gate_003")

    ro_dec = _eval_wire(
        {
            "toolName": "default_api:call_mcp_tool",
            "toolArgs": {"ServerName": "jezz", "ToolName": "jbc_list_codes", "Arguments": {}},
            "workspacePaths": [str(ws)],
        },
        mode=PreToolEnforcementMode.DENY,
    )
    assert ro_dec == PreToolDecisionKind.ALLOW

    monkeypatch.setenv("JEZZ_PERMIT_SUPERVISOR_LOCK", "1")
    sup_dec = _eval_wire(
        {
            "toolName": "default_api:call_mcp_tool",
            "toolArgs": {
                "ServerName": "jezz",
                "ToolName": "pce_open_permit",
                "Arguments": {"mandate_path": "m.json"},
            },
            "workspacePaths": [str(ws)],
        },
        mode=PreToolEnforcementMode.ASK,
    )
    assert sup_dec == PreToolDecisionKind.DENY

    tamper_dec = _eval_wire(
        {
            "toolName": "default_api:call_mcp_tool",
            "toolArgs": {
                "ServerName": "jetbrains",
                "ToolName": "write_file",
                "Arguments": {"Path": ".jezz/active_permit.json"},
            },
            "workspacePaths": [str(ws)],
        },
        mode=PreToolEnforcementMode.ASK,
    )
    assert tamper_dec == PreToolDecisionKind.DENY

    dry_onboard = _eval_wire(
        {
            "toolName": "default_api:call_mcp_tool",
            "toolArgs": {
                "ServerName": "jezz",
                "ToolName": "jbc_onboard_custom_code",
                "Arguments": {"prose_text": "- Never import pickle.", "write_to_workspace": False},
            },
            "workspacePaths": [str(ws)],
        },
        mode=PreToolEnforcementMode.DENY,
    )
    assert dry_onboard == PreToolDecisionKind.ALLOW

    for write_args in (
        {"prose_text": "- Never import pickle.", "write_to_workspace": True},
        {"prose_text": "- Never import pickle.", "persist": True},
    ):
        for tool_id in ("jbc_onboard_custom_code", "default_api:call_mcp_tool"):
            wire_args = (
                {
                    "ServerName": "jezz",
                    "ToolName": "jbc_onboard_custom_code",
                    "Arguments": write_args,
                }
                if tool_id.endswith("call_mcp_tool")
                else write_args
            )
            mut_dec = _eval_wire(
                {
                    "toolName": tool_id,
                    "toolArgs": wire_args,
                    "workspacePaths": [str(ws)],
                },
                mode=PreToolEnforcementMode.DENY,
            )
            assert mut_dec == PreToolDecisionKind.DENY, (tool_id, write_args)


def test_gate_modules_pass_mypy_strict() -> None:
    """Ensure governed gate modules pass strict static type checking."""
    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        (sys.executable, "-m", "mypy", "--", "src/jezz/plugin.py", "src/jezz/hooks.py"),
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
        timeout=30.0,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
