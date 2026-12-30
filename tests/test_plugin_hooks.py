"""Fail-closed shell wrapper invariants (INV-HOOK-001 & INV-HOOK-002) for generated plugin hooks."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from jezz.guards import ContainedPath, read_bounded_text
from jezz.plugin import PluginInstallScope, PluginInstallSpec, initialize_jezz_workspace

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _resolve_posix_sh() -> str:
    found = shutil.which("sh")
    assert found is not None
    return found


def _extract_workspace_wrappers(plugin_dir: Path) -> tuple[str, str, str]:
    hooks_doc = json.loads(read_bounded_text(ContainedPath.from_parts(plugin_dir, "hooks.json")))
    mcp_doc = json.loads(read_bounded_text(ContainedPath.from_parts(plugin_dir, "mcp_config.json")))
    pretool_cmd = str(hooks_doc["jezz-pce-pretool-gate"]["PreToolUse"][0]["hooks"][0]["command"])
    stop_cmd = str(hooks_doc["jezz-jbc-stop-gate"]["Stop"][0]["command"])
    mcp_entry = mcp_doc["mcpServers"]["jezz"]
    assert mcp_entry["command"] == "sh"
    assert mcp_entry["args"][0] == "-c"
    return pretool_cmd, stop_cmd, str(mcp_entry["args"][1])


def _write_exec_script(target: Path, body: str, *, mode: int = 0o755) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    target.chmod(mode)
    return target


def _run_sh_wrapper(
    cmd: str,
    *,
    cwd: Path,
    env: dict[str, str],
    stdin_text: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        (_resolve_posix_sh(), "-c", cmd),
        cwd=cwd,
        env=env,
        input=stdin_text,
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )


def _plant_ancestor_decoy(decoy_ancestor: Path) -> None:
    sh_bin = _resolve_posix_sh()
    _write_exec_script(
        ContainedPath.from_parts(decoy_ancestor, ".venv/bin/python").resolved_path,
        f"#!{sh_bin}\nexit 99\n",
    )
    _write_exec_script(
        ContainedPath.from_parts(decoy_ancestor, ".venv/bin/jezz").resolved_path,
        f"#!{sh_bin}\nexit 99\n",
    )
    decoy_marker = ContainedPath.from_parts(
        decoy_ancestor, ".agents/plugins/jezz/plugin.json"
    ).resolved_path
    decoy_marker.parent.mkdir(parents=True, exist_ok=True)
    decoy_marker.write_text('{"name": "decoy"}\n', encoding="utf-8")


def _install_recording_python_and_jezz_shims(repo: Path, log_file: Path) -> None:
    sh_bin = _resolve_posix_sh()
    py_script = (
        f"#!{sh_bin}\n"
        f'printf "py:%s\\n" "$*" >> "{log_file}"\n'
        'printf \'{"decision": "allow"}\\n\'\n'
    )
    jezz_script = (
        f"#!{sh_bin}\n"
        f'printf "jezz:%s\\n" "$*" >> "{log_file}"\n'
        'case "$1" in\n'
        '  mcp) printf \'{"mcp_root": "%s"}\\n\' "$3" ;;\n'
        '  *) printf \'{"decision": "allow"}\\n\' ;;\n'
        "esac\n"
    )
    _write_exec_script(ContainedPath.from_parts(repo, ".venv/bin/python").resolved_path, py_script)
    _write_exec_script(ContainedPath.from_parts(repo, ".venv/bin/jezz").resolved_path, jezz_script)


def _assert_all_three_wrappers_succeed(
    wrappers: tuple[str, str, str],
    *,
    cwd: Path,
    env: dict[str, str],
    expected_root: Path,
) -> None:
    pretool_cmd, stop_cmd, mcp_cmd = wrappers
    for hook_cmd in (pretool_cmd, stop_cmd):
        res = _run_sh_wrapper(hook_cmd, cwd=cwd, env=env, stdin_text="{}")
        assert res.returncode == 0, f"{res.returncode}: {res.stderr}"
        assert json.loads(res.stdout.strip()) == {"decision": "allow"}
    mcp_res = _run_sh_wrapper(mcp_cmd, cwd=cwd, env=env)
    assert mcp_res.returncode == 0, f"{mcp_res.returncode}: {mcp_res.stderr}"
    assert json.loads(mcp_res.stdout.strip()) == {"mcp_root": str(expected_root.resolve())}


def _assert_all_wrappers_exit_two(
    cmds: tuple[str, ...],
    *,
    cwd: Path,
    env: dict[str, str],
) -> None:
    for cmd in cmds:
        res = _run_sh_wrapper(cmd, cwd=cwd, env=env, stdin_text="{}")
        assert res.returncode == 2, (cmd, cwd, res.returncode, res.stderr)


def test_generated_plugin_wrappers_resolve_repo_root_and_verify_marker(tmp_path: Path) -> None:
    """INV-HOOK-001: Resolve REPO_ROOT from PLUGIN_ROOT/../../.. or pwd and verify plugin.json."""
    sh_bin = _resolve_posix_sh()
    decoy_ancestor = ContainedPath.from_parts(tmp_path, "decoy_root").resolved_path
    repo = ContainedPath.from_parts(decoy_ancestor, "lvl1/lvl2/repo").resolved_path
    elsewhere = ContainedPath.from_parts(tmp_path, "elsewhere").resolved_path
    repo.mkdir(parents=True, exist_ok=True)
    elsewhere.mkdir(parents=True, exist_ok=True)
    _plant_ancestor_decoy(decoy_ancestor)

    report = initialize_jezz_workspace(PluginInstallSpec(repo_root=repo, bootstrap_pyproject=False))
    assert report.plugin_dir is not None
    wrappers = _extract_workspace_wrappers(report.plugin_dir)

    invocations_log = ContainedPath.from_parts(tmp_path, "invocations.log").resolved_path
    _install_recording_python_and_jezz_shims(repo, invocations_log)
    empty_path_dir = ContainedPath.from_parts(tmp_path, "empty_bin").resolved_path
    empty_path_dir.mkdir(parents=True, exist_ok=True)
    base_env = {"PATH": f"{empty_path_dir}{os.pathsep}{Path(sh_bin).parent}"}

    _assert_all_three_wrappers_succeed(wrappers, cwd=repo, env=base_env, expected_root=repo)
    _assert_all_three_wrappers_succeed(
        wrappers, cwd=repo, env={**base_env, "PLUGIN_ROOT": ""}, expected_root=repo
    )
    env_with_plugin = {**base_env, "PLUGIN_ROOT": str(report.plugin_dir)}
    _assert_all_three_wrappers_succeed(
        wrappers, cwd=elsewhere, env=env_with_plugin, expected_root=repo
    )
    assert f"--root {repo.resolve()}" in invocations_log.read_text(encoding="utf-8")

    ContainedPath.from_parts(repo, ".agents/plugins/jezz/plugin.json").resolved_path.unlink()
    invocations_before = invocations_log.read_text(encoding="utf-8")
    bogus_plugin = ContainedPath.from_parts(tmp_path, "missing/a/b/c").resolved_path
    for bad_cwd, bad_env in (
        (repo, base_env),
        (repo, {**base_env, "PLUGIN_ROOT": ""}),
        (elsewhere, base_env),
        (elsewhere, env_with_plugin),
        (elsewhere, {**base_env, "PLUGIN_ROOT": str(bogus_plugin)}),
    ):
        _assert_all_wrappers_exit_two(wrappers, cwd=bad_cwd, env=bad_env)
    assert invocations_log.read_text(encoding="utf-8") == invocations_before


def _verify_path_jezz_fallback_and_crash_handling(
    repo: Path,
    isolated_bin: Path,
    wrappers: tuple[str, str, str],
) -> None:
    sh_bin = _resolve_posix_sh()
    pretool_cmd, stop_cmd, mcp_cmd = wrappers
    hermetic_env = {"PATH": str(isolated_bin)}
    py_path = ContainedPath.from_parts(repo, ".venv/bin/python").resolved_path
    path_jezz = ContainedPath.from_parts(isolated_bin, "jezz").resolved_path

    _write_exec_script(
        path_jezz,
        (
            f"#!{sh_bin}\n"
            'if [ "$1" = "mcp" ]; then printf \'{"via": "path_jezz"}\\n\'; '
            'else printf \'{"decision": "allow"}\\n\'; fi\n'
        ),
    )
    for hook_cmd in (pretool_cmd, stop_cmd):
        ok_path = _run_sh_wrapper(hook_cmd, cwd=repo, env=hermetic_env, stdin_text="{}")
        assert ok_path.returncode == 0
        assert json.loads(ok_path.stdout.strip()) == {"decision": "allow"}
    ok_mcp = _run_sh_wrapper(mcp_cmd, cwd=repo, env=hermetic_env)
    assert ok_mcp.returncode == 0 and json.loads(ok_mcp.stdout.strip()) == {"via": "path_jezz"}

    path_jezz.unlink()
    for broken_body in (
        f"#!{sh_bin}\nexit 1\n",
        f"#!{sh_bin}\nprintf 'not-json\\n'\nexit 0\n",
        f"#!{sh_bin}\nexit 0\n",
    ):
        _write_exec_script(py_path, broken_body)
        _assert_all_wrappers_exit_two((pretool_cmd, stop_cmd), cwd=repo, env=hermetic_env)


def _verify_global_hooks_and_real_pretool_deny(
    tmp_path: Path,
    repo: Path,
    hermetic_env: dict[str, str],
    pretool_cmd: str,
) -> None:
    sh_bin = _resolve_posix_sh()
    global_cfg = ContainedPath.from_parts(tmp_path, "global_cfg").resolved_path
    g_rep = initialize_jezz_workspace(
        PluginInstallSpec(
            repo_root=repo,
            scope=PluginInstallScope.GLOBAL,
            global_config_dir=global_cfg,
            bootstrap_pyproject=False,
        )
    )
    assert g_rep.plugin_dir is not None
    g_hooks = json.loads(
        read_bounded_text(ContainedPath.from_parts(g_rep.plugin_dir, "hooks.json"))
    )
    g_pre = str(g_hooks["jezz-pce-pretool-gate"]["PreToolUse"][0]["hooks"][0]["command"])
    g_stop = str(g_hooks["jezz-jbc-stop-gate"]["Stop"][0]["command"])
    _assert_all_wrappers_exit_two((g_pre, g_stop), cwd=repo, env=hermetic_env)

    src_dir = ContainedPath.from_parts(_REPO_ROOT, "src").resolved_path
    py_path = ContainedPath.from_parts(repo, ".venv/bin/python").resolved_path
    _write_exec_script(
        py_path, f'#!{sh_bin}\nPYTHONPATH="{src_dir}" exec "{sys.executable}" "$@"\n'
    )
    payload = json.dumps(
        {
            "toolCall": {"id": "call-1", "name": "edit_file", "args": {"Path": "src/app.py"}},
            "workspacePaths": [str(repo)],
        }
    )
    real_pre = _run_sh_wrapper(pretool_cmd, cwd=repo, env=hermetic_env, stdin_text=payload)
    assert real_pre.returncode == 0, real_pre.stderr
    decision = json.loads(real_pre.stdout.strip())
    assert decision["decision"] == "deny" and "UNPERMITTED_MUTATION" in decision["reason"]


def test_generated_plugin_wrappers_fail_closed_exit_2_on_missing_or_failing_binaries(
    tmp_path: Path,
) -> None:
    """INV-HOOK-002: Missing/non-executable python & jezz or nonzero hook crash exits 2."""
    sh_bin = _resolve_posix_sh()
    repo = ContainedPath.from_parts(tmp_path, "repo").resolved_path
    repo.mkdir(parents=True, exist_ok=True)
    report = initialize_jezz_workspace(PluginInstallSpec(repo_root=repo, bootstrap_pyproject=False))
    assert report.plugin_dir is not None
    wrappers = _extract_workspace_wrappers(report.plugin_dir)

    isolated_bin = ContainedPath.from_parts(tmp_path, "isolated_bin").resolved_path
    isolated_bin.mkdir(parents=True, exist_ok=True)
    hermetic_env = {"PATH": str(isolated_bin)}

    _assert_all_wrappers_exit_two(wrappers, cwd=repo, env=hermetic_env)

    py_path = ContainedPath.from_parts(repo, ".venv/bin/python").resolved_path
    venv_jezz = ContainedPath.from_parts(repo, ".venv/bin/jezz").resolved_path
    path_jezz = ContainedPath.from_parts(isolated_bin, "jezz").resolved_path
    for target in (py_path, venv_jezz, path_jezz):
        _write_exec_script(target, f"#!{sh_bin}\nexit 0\n", mode=0o644)
    _assert_all_wrappers_exit_two(wrappers, cwd=repo, env=hermetic_env)

    py_path.unlink()
    venv_jezz.unlink()
    path_jezz.unlink()
    _verify_path_jezz_fallback_and_crash_handling(repo, isolated_bin, wrappers)
    _verify_global_hooks_and_real_pretool_deny(tmp_path, repo, hermetic_env, wrappers[0])
