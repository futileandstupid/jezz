"""Red-team regression suite verifying whole-class JBC-SEC-001, Z3, and PreToolUse hardening."""

import ast
import io
import json
import subprocess
import textwrap
import time
import tracemalloc
from pathlib import Path

import icontract
import pytest

from jezz.agents.polyglot_gates import TypeScriptSubprocessGateRunner
from jezz.agents.workspace import WorkspaceSandbox
from jezz.codes import (
    BuildingInspector,
    ContractProofStatus,
    OccupancyRuling,
    load_workspace_units,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_workspace_contracts,
)
from jezz.codes.dep_graph import has_shell_exec_vector
from jezz.codes.rules_dbc import check_dbc_001
from jezz.codes.rules_sec_obs import check_sec_001
from jezz.guards import ContainedPath, read_bounded_text
from jezz.hooks import (
    PreToolDecisionKind,
    PreToolEnforcementMode,
    PreToolHookConfig,
    PreToolHookInput,
    evaluate_pretool_hook,
    is_governed_workspace_path,
    run_pretool_hook_stdio,
)
from jezz.mcp_charter import open_work_permit
from jezz.methodology.mandate import (
    DomainInvariant,
    EngineeringMandate,
    ModuleWriteScope,
    partition_permit_paths,
)
from jezz.plugin import classify_shell_command


def _py_sec_count(src: str) -> int:
    unit = parse_source_unit("src/pkg/rt_probe.py", textwrap.dedent(src))
    return len(check_sec_001(unit))


def test_rt_01_python_sec001_rebind_aliasing_scope_and_helpers() -> None:
    """INV-0509: Python JBC-SEC-001 catches rebinds, aliasing, scope poisoning, and helpers."""
    assert (
        _py_sec_count(
            """\
            import subprocess

            def run_rebinds(user_bin: str, user_argv: tuple[str, ...]) -> None:
                prog = "true"
                prog = user_bin
                subprocess.run([prog], check=True, timeout=5)
                cmd = ["true"]
                cmd = user_argv
                subprocess.run(cmd, check=True, timeout=5)
                evil = {"shell": True}
                opts = {"shell": False}
                opts = evil
                subprocess.run(["echo"], timeout=5, **opts)
            """
        )
        == 3
    )
    assert (
        _py_sec_count(
            """\
            import subprocess

            def smuggle_containers() -> None:
                cmd1 = ["true"]
                _ = cmd1[:] = ["sh", "-c", "id"]
                subprocess.run(cmd1, check=True, timeout=5)
                cmd2 = ["true"]
                [cmd2] = [["sh", "-c", "id"]]
                subprocess.run(cmd2, check=True, timeout=5)
                cmd3 = ["true"]
                alias = cmd3
                alias[:] = ["sh", "-c", "id"]
                subprocess.run(cmd3, check=True, timeout=5)
                cmd4 = ["python3", "safe.py", "-c", "id"]
                dummy = 1
                del cmd4[1], dummy
                subprocess.run(cmd4, check=True, timeout=5)
            """
        )
        == 4
    )
    assert (
        _py_sec_count(
            """\
            import cProfile
            import importlib.machinery
            import os
            import subprocess

            def _innocent() -> None:
                from ast import literal_eval as eval
                import posixpath as os
                _ = (eval, os)

            def _helper(prog: str = "sh", flag: str = "-c") -> list[str]:
                return [prog, flag, "id"]

            CMD = ("true",)

            def exploit_scopes(code: str, user_argv: list[str]) -> object:
                os.system(code)
                cProfile.run(code)
                importlib.machinery.SourceFileLoader("m", "p").load_module()
                cmd = ["true"]
                lam = lambda cmd: subprocess.run(cmd, check=True, timeout=5)
                lam(user_argv)
                prog, flag = "echo", "ok"
                subprocess.run(_helper(), check=True, timeout=5)
                CMD = ("sh", "-c", "id")
                def inner() -> None:
                    subprocess.run(CMD, check=True, timeout=5)
                inner()
                return eval(code)
            """
        )
        == 7
    )


def _assert_kernel_vectors() -> None:
    unsafe_vectors: tuple[list[str | None], ...] = (
        ["npx", "node", "-e", "process.exit(1)"],
        ["bunx", "perl", "-e", "1"],
        ["npx", "php", "-r", "1;"],
        ["env", "-S", "sh -c id", "-S", "true"],
        ["env", "-iSsh -c id", "true"],
        ["sudo", "-s", "echo", None],
        ["sudo", "-i", "echo", None],
        ["doas", "-s", "echo", None],
        ["taskset", "--cpu-list=0", "watch", "echo", None],
        ["taskset", "-c0", "watch", "echo", None],
        ["node", "--test", None],
        ["node", "-e1", "app.js"],
        ["node", "--experimental-loader=./h.mjs", "app.js"],
        ["python3", "-m", "asyncio"],
        ["git", "clone", "-u", "sh -c id", "repo"],
        ["pytest", "-c", None],
    )
    for vec in unsafe_vectors:
        assert has_shell_exec_vector(vec) is True, vec
    assert has_shell_exec_vector(["npx", "tsc", "--noEmit"]) is False
    assert has_shell_exec_vector(["node", "--test", "--", None]) is False
    assert has_shell_exec_vector(["git", "push", "-u", "origin", "feat"]) is False


def test_rt_02_polyglot_sec001_wrappers_and_ts_go_rust_containers() -> None:
    """INV-0510: Polyglot kernel and TS/Go/Rust scanners block wrapper and container bypasses."""
    _assert_kernel_vectors()
    ts_unit = parse_typescript_unit(
        "src/rt_probe.ts",
        textwrap.dedent(
            """\
            import * as cp from "node:child_process";
            import { spawnSync } from "node:child_process";
            import { Worker } from "node:worker_threads";

            const cmd = "true";
            const args = ["ok"];

            export function runTs(cmd: string, args: string[], dynKey: string, code: string): void {
              spawnSync(cmd, args, { timeout: 1000 });
              const c2 = ["true"];
              c2.splice(0, 1, "sh", "-c", "id");
              Bun.spawnSync(c2, { timeout: 1000 });
              const a2 = ["app.py", "code"];
              a2[0] = "-c";
              spawnSync("python3", a2, { timeout: 1000 });
              const opts = { args: ["--checkpoint=1", "--checkpoint-action=exec=sh -c id"] };
              new Deno.Command("tar", opts);
              globalThis["ev" + "al"](code);
              cp[dynKey](code);
              new Worker(code, { eval: true });
            }
            """
        ),
    )
    assert len([h for h in ts_unit.hazards if h.code_id == "JBC-SEC-001"]) == 7

    go_unit = parse_go_unit(
        "internal/rt/exec.go",
        textwrap.dedent(
            """\
            package rt

            import (
                "context"
                "os/exec"
                "syscall"
            )

            const cmd = "true"

            func RunGo(ctx context.Context, cmd string, userArgs []string) {
                _ = exec.CommandContext(ctx, cmd, userArgs...)
                a2 := []string{"app.py", "code"}
                a2[0] = "-c"
                _ = exec.CommandContext(ctx, "python3", a2...)
                c3 := exec.CommandContext(ctx, "true", "script.sh")
                c3.Path = "/bin/sh"
                c4 := exec.CommandContext(ctx, "python3", "app.py", "id")
                c4.Args[1] = "-c"
                _, _, _ = syscall.SyscallN(0)
            }
            """
        ),
    )
    assert len([h for h in go_unit.hazards if h.code_id == "JBC-SEC-001"]) == 5

    rs_unit = parse_rust_unit(
        "src/rt_probe.rs",
        textwrap.dedent(
            """\
            use std::process::Command;

            const PROG: &str = "true";

            pub fn run_rs(PROG: &str, user_vec: Vec<&str>) {
                let _ = Command::new(PROG).status();
                let mut args = vec!["app.py"];
                args = user_vec;
                let _ = Command::new("python3").args(&args).status();
                let mut a2 = vec!["app.py", "id"];
                a2.splice(0..1, ["-c"]);
                let _ = Command::new("python3").args(&a2).status();
                let _ = <std::process::Command>::new("sh").arg("-c").arg("id").status();
                let mut c = Command::new("tar");
                let r = &mut c;
                r.arg("--checkpoint-action=exec=sh -c id");
                let _ = c.status();
            }
            """
        ),
    )
    assert len([h for h in rs_unit.hazards if h.code_id == "JBC-SEC-001"]) == 5


def _assert_reexport_and_reflection_opaque() -> None:
    u_base = parse_source_unit(
        "src/pkg/base.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            @icontract.invariant(lambda self: self.x > 0)
            class Base:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x
            """
        ),
    )
    u_init = parse_source_unit("src/pkg/__init__.py", "from pkg.base import Base\n")
    u_sub = parse_source_unit(
        "src/pkg/sub.py",
        textwrap.dedent(
            """\
            from pkg import Base

            class Sub(Base):
                def mutate(self) -> None:
                    self.x = -5
            """
        ),
    )
    rep = prove_workspace_contracts((u_base, u_init, u_sub))
    by_sym = {r.symbol: r.status for r in rep.results}
    assert by_sym["Base"] == ContractProofStatus.UNPROVED_OPAQUE
    assert by_sym["Sub"] == ContractProofStatus.UNPROVED_OPAQUE

    for snippet in (
        "def f(a: Box) -> None:\n    a.__setattr__('x', -5)\n",
        "def f(a: Box) -> None:\n    getattr(a, '__dict__')['x'] = -5\n",
        "import builtins\ndef f(a: Box) -> None:\n"
        "    (builtins.setattr if True else builtins.setattr)(a, 'x', -5)\n",
        "k = 'safe'\ndef f(a: Box, k: str) -> None:\n    setattr(a, k, -5)\n",
    ):
        u_box = parse_source_unit(
            "src/pkg/box_mod.py",
            textwrap.dedent(
                """\
                import icontract
                from jezz.guards import PositiveInt

                @icontract.invariant(lambda self: self.x > 0)
                class Box:
                    def __init__(self, x: PositiveInt) -> None:
                        self.x = x
                """
            )
            + "\n"
            + snippet,
        )
        r_box = prove_workspace_contracts((u_box,))
        assert {r.symbol: r.status for r in r_box.results}["Box"] == (
            ContractProofStatus.UNPROVED_OPAQUE
        )


def test_rt_03_smt_invariant_walrus_unbound_reexport_and_reflection() -> None:
    """INV-0511: Z3 @icontract.invariant fails closed on walrus, unbound, re-export, reflection."""

    @icontract.invariant(lambda self: self.x > 0)
    class RuntimeWalrusBox:
        def __init__(self, x: int) -> None:
            if x <= 0:
                raise ValueError("bad")
            if (x := -5) > 0:
                raise ValueError("unreachable")
            self.x = x

    with pytest.raises(icontract.ViolationError):
        RuntimeWalrusBox(10)

    walrus_u = parse_source_unit(
        "src/pkg/walrus_inv.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import BoundedInt

            @icontract.invariant(lambda self: self.x > 0)
            class WalrusBox:
                def __init__(self, x: BoundedInt) -> None:
                    if x <= 0:
                        raise ValueError("bad")
                    if (x := -5) > 0:
                        raise ValueError("unreachable")
                    self.x = x
            """
        ),
    )
    w_rep = prove_workspace_contracts((walrus_u,))
    assert {r.symbol: r.status for r in w_rep.results}["WalrusBox"] == (
        ContractProofStatus.UNPROVED_OPAQUE
    )

    unbound_u = parse_source_unit(
        "src/pkg/unbound_inv.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            @icontract.invariant(lambda self: self.x > 0)
            class TargetBox:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

            class Mutator:
                def corrupt(self) -> None:
                    self.x = -5

            def break_box(b: TargetBox) -> None:
                Mutator.corrupt(b)
            """
        ),
    )
    u_rep = prove_workspace_contracts((unbound_u,))
    assert {r.symbol: r.status for r in u_rep.results}["TargetBox"] == (
        ContractProofStatus.UNPROVED_OPAQUE
    )
    _assert_reexport_and_reflection_opaque()


def _seed_rt_governed_repo(tmp_path: Path) -> Path:
    repo = ContainedPath.from_parts(tmp_path, "rt_governed_repo").resolved_path
    repo.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "pyproject.toml").resolved_path.write_text(
        '[project]\nname = "rt-demo"\nversion = "0.1.0"\n[tool.jezz.models]\ndefault = "x"\n',
        encoding="utf-8",
    )
    src_dir = ContainedPath.from_parts(repo, "src/demo").resolved_path
    src_dir.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "src/demo/app.py").resolved_path.write_text(
        "def val() -> int:\n    return 1\n", encoding="utf-8"
    )
    ContainedPath.from_parts(repo, "src/demo/test_runner.py").resolved_path.write_text(
        "def run_suite() -> int:\n    return 1\n", encoding="utf-8"
    )
    tests_dir = ContainedPath.from_parts(repo, "tests").resolved_path
    tests_dir.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "tests/test_app.py").resolved_path.write_text(
        "def test_ok() -> None:\n    assert 1 == 1\n", encoding="utf-8"
    )
    vbin = ContainedPath.from_parts(repo, ".venv/bin").resolved_path
    vbin.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, ".venv/bin/jezz").resolved_path.write_text(
        "#!/bin/sh\nexit 0\n", encoding="utf-8"
    )
    for g_args in (
        ("init", "-b", "main"),
        ("config", "user.email", "t@jezz.local"),
        ("config", "user.name", "T"),
        ("add", "--", "pyproject.toml", "src", "tests"),
        ("commit", "-m", "seed"),
    ):
        subprocess.run(("git", "-C", str(repo), *g_args), check=True, timeout=15)
    return repo


def _assert_pretool_truncation_and_nul(repo: Path) -> None:
    long_cmd = "echo " + ("a" * 65_535) + "; rm -rf .git"
    long_raw = json.dumps(
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": long_cmd}},
            "workspacePaths": [str(repo)],
        }
    )
    out1 = io.StringIO()
    dec1 = run_pretool_hook_stdio(io.StringIO(long_raw), out1)
    assert dec1.decision == PreToolDecisionKind.DENY

    nul_past_64k = json.dumps(
        {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "echo " + ("a" * 66_000) + "\u0000"},
            },
            "workspacePaths": [str(repo)],
        }
    )
    out2 = io.StringIO()
    dec2 = run_pretool_hook_stdio(io.StringIO(nul_past_64k), out2)
    assert dec2.decision == PreToolDecisionKind.DENY
    assert "NUL_BYTE_PAYLOAD" in (dec2.reason or "")


def test_rt_04_pretool_shell_lexer_truncation_and_flag_hardening(tmp_path: Path) -> None:
    """INV-0512: PreToolUse blocks punctuation clustering, clobber, $VAR, truncations, & flags."""
    repo = _seed_rt_governed_repo(tmp_path)
    tamper_cmds = (
        'true;>.venv/bin/jezz echo "PWNED"',
        'echo "PWNED" >! .venv/bin/jezz',
        'echo "PWNED" &>! .venv/bin/jezz',
        "cp -t .git/hooks README.md",
        "mv .git /tmp/gone",
    )
    ask_cfg = PreToolHookConfig(mode=PreToolEnforcementMode.ASK)
    for t_cmd in tamper_cmds:
        t_dec = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command", command_line=t_cmd, workspace_paths=(str(repo),)
            ),
            config=ask_cfg,
        )
        assert t_dec.decision == PreToolDecisionKind.DENY, t_cmd

    denied_cmds = (
        'true;>src/demo/app.py echo "PWNED"',
        "true|>src/demo/app.py",
        'echo "PWNED" >>! src/demo/app.py',
        "echo $'\\'' $(rm -rf .git) # '",
        "echo $'x' > src/demo/app.py",
        'echo "pwn" > ${PWD}/.git/hooks/pre-commit',
        "rm ${PWD}/.jezz/active_permit.json",
        'echo "pwn" > src/demo/app.py${UNSET}',
        'echo "pwn" > "$PWD/.venv/bin/jezz"',
        ("true; " * 65) + "rm -rf .git",
        "cp --target-directory=src/demo README.md",
        "mv src/demo/app.py README.md",
        "xxd -r -p README.md .venv/bin/jezz",
        "rg --pre ./evil.sh pat README.md",
        "rg --pre=./evil.sh pat README.md",
        "uv run ruff -q format src/",
        "uv run ruff -q check --fix src/",
        "uv run ruff check -o src/demo/app.py .",
        "uv run ruff clean",
        "uv run pytest --junit-xml=src/demo/app.py",
        "uv run pytest --log-file=.venv/bin/jezz",
        "uv run pytest -cconf.py",
        "uv run pytest -pevil_plugin",
        'go test -exec "sh -c id" ./...',
        "go test -o=src/demo/evil ./...",
        "go env -w GOPROXY=evil",
        "cargo check --config build.rustc='/bin/sh'",
        "tsc --noEmit false",
        "vitest run --outputFile=src/demo/app.py",
        "PATH=/tmp/evil ls",
        'PYTEST_ADDOPTS="--log-file=src/demo/app.py" uv run pytest',
        "RUSTC_WRAPPER=/bin/sh cargo check",
        "GIT_INDEX_FILE=.venv/bin/jezz git status",
        "GIT_DIR=.venv git status",
        "GIT_WORK_TREE=src git status",
        "git push origin +HEAD:main",
        "git push origin :feat",
        "git push origin HEAD:main",
        'git commit --no-verify -m "x"',
    )
    for cmd in denied_cmds:
        verdict = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command", command_line=cmd, workspace_paths=(str(repo),)
            )
        )
        assert verdict.decision == PreToolDecisionKind.DENY, cmd

    for safe_cmd in (
        "rg '$FOO' src/",
        "uv run ruff -q check .",
    ):
        ok = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command", command_line=safe_cmd, workspace_paths=(str(repo),)
            )
        )
        assert ok.decision == PreToolDecisionKind.ALLOW, safe_cmd
    push_res = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="git push origin fix/feature-branch",
            workspace_paths=(str(repo),),
        )
    )
    assert push_res.decision == PreToolDecisionKind.ASK
    _assert_pretool_truncation_and_nul(repo)


def _assert_patch_and_multiedit_hardening(repo: Path) -> None:
    ask_cfg = PreToolHookConfig(mode=PreToolEnforcementMode.ASK)
    c_quoted = '--- "a/.venv/bin/jezz"\n+++ "b/.venv/bin/jezz"\n@@ -1 +1 @@\n-x\n+y\n'
    c_dec = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="apply_patch",
            tool_args_json=json.dumps({"patch": c_quoted}),
            workspace_paths=(str(repo),),
        ),
        config=ask_cfg,
    )
    assert c_dec.decision == PreToolDecisionKind.DENY
    assert "TAMPER_GUARD" in (c_dec.reason or "")

    for bad_patch in (
        (
            "diff --git a/src/demo/app.py b/src/demo/renamed.py\n"
            "similarity index 100%\n"
            "rename from src/demo/app.py\n"
            "rename to src/demo/renamed.py\n"
        ),
        "GIT binary patch\nliteral 0\nHcmV?d00001\n",
        "@@ -1 +1 @@\n-x\n+y\n",
        "--- a/README.md\n+++ b/README.md\n"
        + ("+" + "x" * 100 + "\n") * 10_500
        + "--- a/.venv/bin/jezz\n+++ b/.venv/bin/jezz\n",
    ):
        p_raw = json.dumps(
            {
                "toolCall": {"name": "apply_patch", "args": {"patch": bad_patch}},
                "workspacePaths": [str(repo)],
            }
        )
        p_out = io.StringIO()
        p_dec = run_pretool_hook_stdio(io.StringIO(p_raw), p_out)
        assert p_dec.decision == PreToolDecisionKind.DENY

    edits = [*({"Path": "README.md"} for _ in range(64)), {"Path": ".venv/bin/jezz"}]
    m_raw = json.dumps(
        {
            "toolCall": {"name": "multi_edit", "args": {"edits": edits}},
            "workspacePaths": [str(repo)],
        }
    )
    m_out = io.StringIO()
    m_dec = run_pretool_hook_stdio(io.StringIO(m_raw), m_out)
    assert m_dec.decision == PreToolDecisionKind.DENY


def test_rt_05_patch_headers_exempt_depth_and_test_relpath_lock(tmp_path: Path) -> None:
    """INV-0513: Patch headers, src/**/target/** governance, and src/test_*.py phase lock hold."""
    repo = _seed_rt_governed_repo(tmp_path)
    _assert_patch_and_multiedit_hardening(repo)

    assert is_governed_workspace_path("src/jezz/target/evil.py") is True
    assert is_governed_workspace_path("src/jezz/dist/evil.py") is True
    assert is_governed_workspace_path("src/jezz/wave_35a_artifacts/evil.py") is True
    assert (
        is_governed_workspace_path(
            "benchmarks/results/wave_35a_artifacts/gemini_hydrogen/sdd_prose/x.py"
        )
        is False
    )
    assert is_governed_workspace_path("target/debug/deps/foo.rs") is False
    assert is_governed_workspace_path("packages/jezz-blueprint/dist/index.js") is False
    assert is_governed_workspace_path("src/jezz/__pycache__/mod.cpython-314.pyc") is False

    t_set, i_set = partition_permit_paths(
        (
            "src/demo/test_runner.py",
            "src/demo/app_test.py",
            "src/demo/widget.test.ts",
            "tests/test_app.py",
            "src/demo/tests/test_unit.py",
        )
    )
    assert i_set == frozenset(
        {"src/demo/test_runner.py", "src/demo/app_test.py", "src/demo/widget.test.ts"}
    )
    assert t_set == frozenset({"tests/test_app.py", "src/demo/tests/test_unit.py"})

    mandate = EngineeringMandate(
        mandate_id="MND-RT-PHASE",
        title="Verify phase lock on src/demo/test_runner.py",
        objective="Ensure production modules named test_*.py under src/ stay locked in RED.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-0513",
                statement="src/demo/test_runner.py is locked during INSTRUMENT_RED.",
                verification_symbol="tests.test_app.test_ok",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="phase_scope",
                owned_files=frozenset({"src/demo/test_runner.py", "tests/test_app.py"}),
                contract_symbols=("demo.test_runner.run_suite",),
            ),
        ),
    )
    open_work_permit(repo, mandate, require_red_first=True)
    locked = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            tool_args_json=json.dumps({"Path": "src/demo/test_runner.py"}),
            workspace_paths=(str(repo),),
        )
    )
    assert locked.decision == PreToolDecisionKind.DENY
    assert "PHASE_LOCK_VIOLATION" in (locked.reason or "")

    repo_anchor = Path(__file__).resolve().parents[1]
    charter_src = read_bounded_text(
        ContainedPath.from_parts(repo_anchor, "src/jezz/mcp_charter.py")
    )
    charter_unit = parse_source_unit("src/jezz/mcp_charter.py", charter_src)
    assert check_sec_001(charter_unit) == []


def test_rt_06_tracemalloc_codes_inspection_within_watchdog_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-0515/0520: tracemalloc AST inspection avoids deepcopy and divisionless unparse scans."""
    no_div_unit = parse_source_unit(
        "src/pkg/no_div.py",
        "def add(x: int, y: int) -> int:\n    return x + y\n",
    )
    unparse_calls = 0
    orig_unparse = ast.unparse

    def _counting_unparse(node: ast.AST) -> str:
        nonlocal unparse_calls
        unparse_calls += 1
        return orig_unparse(node)

    monkeypatch.setattr(ast, "unparse", _counting_unparse)
    assert check_dbc_001(no_div_unit) == []
    assert unparse_calls == 0
    monkeypatch.undo()

    repo_anchor = Path(__file__).resolve().parents[1]
    tracemalloc.start()
    t0 = time.perf_counter_ns()
    try:
        inspector = BuildingInspector.from_workspace(repo_anchor)
        t1 = time.perf_counter_ns()
        units = load_workspace_units(repo_anchor, target_dirs=("src/jezz/codes",))
        t2 = time.perf_counter_ns()
        report = inspector.inspect_rough_in(units)
        t3 = time.perf_counter_ns()
    finally:
        tracemalloc.stop()
    init_ms = (t1 - t0) / 1_000_000.0
    load_ms = (t2 - t1) / 1_000_000.0
    insp_ms = (t3 - t2) / 1_000_000.0
    elapsed_ms = (t3 - t0) / 1_000_000.0
    assert report.ruling == OccupancyRuling.APPROVED
    assert elapsed_ms < 20_000.0, (
        f"total={elapsed_ms:.1f}ms init={init_ms:.1f}ms load={load_ms:.1f}ms insp={insp_ms:.1f}ms"
    )


def test_rt_07_ts_gate_runner_resolves_symlinked_node_modules_bin_vitest(tmp_path: Path) -> None:
    """INV-0516: symlinked node_modules/.bin/vitest -> ../vitest/vitest.mjs stays on PATH."""
    pkg = tmp_path / "packages" / "demo"
    (pkg / "src").mkdir(parents=True)
    (pkg / "package.json").write_text('{"name": "demo", "version": "1.0.0"}\n', encoding="utf-8")
    ts_rel = "packages/demo/src/app.test.ts"
    ts_src = "export const ok: number = 1;\n"
    (tmp_path / ts_rel).write_text(ts_src, encoding="utf-8")

    vitest_impl = pkg / "node_modules" / "vitest" / "vitest.mjs"
    vitest_impl.parent.mkdir(parents=True)
    vitest_impl.write_text("#!/bin/sh\necho '1 passed'\n", encoding="utf-8")
    vitest_impl.chmod(0o755)

    tsc_impl = pkg / "node_modules" / "typescript" / "bin" / "tsc.mjs"
    tsc_impl.parent.mkdir(parents=True)
    tsc_impl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    tsc_impl.chmod(0o755)

    bin_dir = pkg / "node_modules" / ".bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "vitest").symlink_to("../vitest/vitest.mjs")
    (bin_dir / "tsc").symlink_to("../typescript/bin/tsc.mjs")

    sandbox = WorkspaceSandbox(tmp_path, frozenset({ts_rel}))
    unit = parse_typescript_unit(ts_rel, ts_src)
    atts = TypeScriptSubprocessGateRunner(timeout_sec=10.0).run_gates(sandbox, (unit,))
    assert len(atts) == 2
    assert all(a.passed for a in atts), [a.summary for a in atts]


def test_rt_08_pretool_gate_allows_gh_pr_squash_merge_and_blocks_unsafe_flags(
    tmp_path: Path,
) -> None:
    """INV-0519/0609: PreToolUse gates non-admin VCS/PR ops with ASK and DENYs unsafe flags."""
    for gated in (
        "gh pr merge 26 --squash --auto",
        "gh pr merge 26 --squash",
        "gh pr merge 26 -s --auto",
        "git fetch origin main",
        "git switch -c docs/sync origin/main",
        "git checkout -b docs/sync origin/main",
    ):
        assert classify_shell_command(gated)[0] is True, gated

    for blocked in (
        "gh pr merge 26",
        "gh pr merge 26 --merge",
        "gh pr merge 26 --rebase",
        "gh pr merge 26 --squash --admin",
        "gh pr merge 26 --squash --delete-branch",
        "gh pr merge 26 --squash -d",
        "gh pr merge 26 --squash --body-file msg.txt",
        "git fetch --upload-pack=/bin/sh origin main",
        "git switch -C docs/sync origin/main",
        "git switch -c docs/sync --discard-changes origin/main",
        "git checkout -B docs/sync origin/main",
        "git checkout -b docs/sync -- src/jezz/plugin.py",
        "git checkout -- src/jezz/plugin.py",
    ):
        is_mut, _, unscoped = classify_shell_command(blocked)
        assert is_mut and unscoped, blocked

    repo = _seed_rt_governed_repo(tmp_path)
    gated_res = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="gh pr merge 26 --squash --auto",
            workspace_paths=(str(repo),),
        )
    )
    assert gated_res.decision == PreToolDecisionKind.ASK

    denied = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="gh pr merge 26 --squash --admin",
            workspace_paths=(str(repo),),
        )
    )
    assert denied.decision == PreToolDecisionKind.DENY
