"""Fifth external review whole-class allowlist & self-healing suite (INV-0501 .. INV-0508)."""

import io
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.cli import main
from jezz.codes import (
    ContractProofStatus,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_obligations,
    prove_workspace_contracts,
)
from jezz.codes.rules_sec_obs import check_sec_001
from jezz.codes.smt import extract_python_unit_obligations
from jezz.guards import ContainedPath, read_bounded_text
from jezz.hooks import (
    ACTIVE_WORK_PERMIT_RELPATH,
    PreToolDecisionKind,
    PreToolEnforcementMode,
    PreToolHookConfig,
    PreToolHookInput,
    StopHookDecisionKind,
    StopHookOutput,
    evaluate_pretool_hook,
    run_pretool_hook_stdio,
    run_stop_hook_stdio,
)
from jezz.mcp_charter import open_work_permit
from jezz.methodology.mandate import (
    DomainInvariant,
    EngineeringMandate,
    ModuleWriteScope,
    WorkPermitSealSpec,
    compute_work_permit_seal,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

_RESERVED_SAFE_BINS = frozenset(
    {
        "git",
        "pytest",
        "mypy",
        "ruff",
        "tsc",
        "vitest",
        "agy",
        "echo",
        "printf",
        "sleep",
        "true",
        "false",
        "cat",
        "ls",
        "mkdir",
        "rm",
        "cp",
        "mv",
        "chmod",
        "stat",
        "shasum",
        "sha256sum",
        "jq",
    }
)


def _py_sec001_lines(src: str) -> list[int]:
    unit = parse_source_unit("src/pkg/probe_r5.py", textwrap.dedent(src))
    return [h.location.line for h in check_sec_001(unit)]


def _ts_sec001_count(src: str) -> int:
    unit = parse_typescript_unit("src/probe_r5.ts", textwrap.dedent(src))
    return sum(1 for h in unit.hazards if h.code_id == "JBC-SEC-001")


def _go_sec001_count(src: str) -> int:
    unit = parse_go_unit("runner/probe_r5.go", textwrap.dedent(src))
    return sum(1 for h in unit.hazards if h.code_id == "JBC-SEC-001")


def _rs_sec001_count(src: str) -> int:
    unit = parse_rust_unit("src/probe_r5.rs", textwrap.dedent(src))
    return sum(1 for h in unit.hazards if h.code_id == "JBC-SEC-001")


@pytest.mark.parametrize(
    "call_stmt",
    [
        "subprocess.run(argv, timeout=5)",
        "subprocess.run(shlex.split(raw), timeout=5)",
        "subprocess.run(raw.split(), timeout=5)",
        "subprocess.run(list(argv), timeout=5)",
        "subprocess.run([x for x in argv], timeout=5)",
        'subprocess.run(cfg["cmd"], timeout=5)',
        "subprocess.run(holder.cmd, timeout=5)",
        'subprocess.run([prog, "status"], timeout=5)',
        "subprocess.run([*argv], timeout=5)",
        'subprocess.run(["git", "status"] if flag else ["sh", "-c", raw], timeout=5)',
        'subprocess.run(["safe"], executable=prog, timeout=5)',
        "subprocess.run([sys.executable, flag_str, raw], timeout=5)",
        'subprocess.run([shutil.which("sh") or "sh", "-c", raw], timeout=5)',
        'subprocess.run(["/bin/sh"], timeout=5)',
        'subprocess.run(["/bin/bash", raw], timeout=5)',
        'os.execv(prog, ["git", "status"])',
        "os.execv(*pair)",
        "os.spawnvp(os.P_WAIT, prog, argv)",
    ],
)
def test_r5_01_python_unnamed_dynamic_argv_variants_fail_closed(call_stmt: str) -> None:
    """INV-0501a: Every unresolved or dynamic Python argv/executable form triggers JBC-SEC-001."""
    src = (
        "import os, shlex, shutil, subprocess, sys\n"
        "class Holder:\n"
        "    cmd: list[str]\n"
        "def run_probe(\n"
        "    argv: list[str], raw: str, prog: str, flag_str: str, flag: bool\n"
        ") -> None:\n"
        "    cfg = {'cmd': argv}\n"
        "    holder = Holder()\n"
        "    pair = (prog, argv)\n"
        f"    {call_stmt}\n"
    )
    assert len(_py_sec001_lines(src)) >= 1


def test_r5_01_unresolved_and_dynamic_argv_fails_closed_across_four_languages() -> None:
    """INV-0501b: Async/branch/helper Python plus TS, Go, and Rust dynamic argv fail closed."""
    py_branch_and_async = """\
        import asyncio
        import subprocess

        def _unused_helper(cmd: list[str]) -> None:
            subprocess.run(cmd, timeout=5)

        def _leaky_helper(cmd: list[str]) -> None:
            subprocess.run(cmd, timeout=5)

        async def run_all(
            loop: asyncio.AbstractEventLoop,
            proto: type[asyncio.SubprocessProtocol],
            prog: str,
            argv: list[str],
            cond: bool,
        ) -> None:
            _leaky_helper(argv)
            branch_cmd = ["git", "status"]
            if cond:
                branch_cmd = ["sh", "-c", prog]
            subprocess.run(branch_cmd, timeout=5)
            await asyncio.create_subprocess_exec(prog, "status")
            await asyncio.create_subprocess_exec(*argv)
            await loop.subprocess_exec(proto, prog, "status")
    """
    assert len(_py_sec001_lines(py_branch_and_async)) >= 6

    ts_src = """\
        import { execFileSync, fork, spawn, spawnSync } from "node:child_process";
        export function runTs(
          prog: string,
          code: string,
          dynOpts: Record<string, boolean>,
          dynArgv: string[],
        ): void {
          spawnSync(prog, ["status"], { timeout: 1000 });
          execFileSync(prog, ["-v"], { timeout: 1000 });
          spawn("git", dynArgv);
          spawnSync("git", ["status"], dynOpts);
          spawnSync("git", ["status"], { ...dynOpts, timeout: 1000 });
          spawnSync(process.execPath, ["-e", code], { timeout: 1000 });
          fork(prog);
          let mutBin = "ls";
          mutBin = "sh";
          spawnSync(mutBin, ["-c", code], { timeout: 1000 });
          Bun.spawn(dynArgv);
          new Deno.Command(prog, { args: ["a"] });
        }
    """
    assert _ts_sec001_count(ts_src) == 10

    go_src = """\
        package runner
        import (
            "context"
            "os"
            "os/exec"
            "syscall"
        )
        func RunGo(ctx context.Context, prog string, code string, dynArgs []string) error {
            c1 := exec.CommandContext(ctx, prog)
            c2 := exec.CommandContext(ctx, prog, "status")
            c3 := exec.CommandContext(ctx, "env", dynArgs...)
            c4 := &exec.Cmd{Path: prog, Args: []string{"ls"}}
            c5 := &exec.Cmd{Args: []string{"sh", "-c", code}}
            _, err1 := os.StartProcess(prog, []string{"ls"}, nil)
            err2 := syscall.Exec(prog, []string{"ls"}, nil)
            p := "ls"
            p = "sh"
            c6 := exec.CommandContext(ctx, p, "-c", code)
            if c1 == nil || c2 == nil || c3 == nil || c4 == nil || c5 == nil || c6 == nil {
                return err1
            }
            return err2
        }
    """
    assert _go_sec001_count(go_src) == 8

    rs_src = """\
        use std::process::Command;
        pub fn run_rs(prog: &str, flag: &str, code: &str, dyn_vec: Vec<String>) {
            let _ = Command::new(prog).status();
            let _ = Command::new("env").args(dyn_vec).status();
            let _ = Command::new("python3").arg(flag).arg(code).status();
            let _ = tokio::process::Command::new(prog).status();
            let mut p = "ls";
            p = "sh";
            let _ = Command::new(p).status();
            let _ = Command::new("/bin/sh").status();
        }
    """
    assert _rs_sec001_count(rs_src) == 6


@pytest.mark.parametrize(
    "argv_expr",
    [
        '["su", "svc", "-c", cmd]',
        '["su", "-", "root", "-c", cmd]',
        '["runuser", "-u", "svc", "--", cmd]',
        '["sg", "wheel", "-c", cmd]',
        '["pkexec", "/bin/sh"]',
        '["awk", "BEGIN {system(\\"id\\")}"]',
        '["gawk", cmd]',
        '["mawk", cmd]',
        '["sed", "-e", "1e id"]',
        '["expect", "-c", cmd]',
        '["tclsh"]',
        '["osascript", "-e", cmd]',
        '["flock", "lockfile", "sh", "-c", cmd]',
        '["xvfb-run", "sh", "-c", cmd]',
        '["zip", "-TT", cmd, "a.zip", "b"]',
        '["tar", f"--to-command={cmd}", "-xf", "a.tar"]',
        '["rsync", "-e", cmd, "a", "b"]',
        '["gdb", "-batch", "-ex", cmd]',
        '["git", "-c", f"core.sshCommand={cmd}", "fetch"]',
        '["env", f"LD_PRELOAD={cmd}", "git", "status"]',
    ],
)
def test_r5_02_wrappers_privilege_switchers_and_unnamed_gtfobins_fail_closed(
    argv_expr: str,
) -> None:
    """INV-0502: su, awk, sed, expect, osascript, and unnamed wrapper/GTFOBins vectors fail."""
    src = (
        f"import subprocess\ndef f(cmd: str) -> None:\n    subprocess.run({argv_expr}, timeout=5)\n"
    )
    assert len(_py_sec001_lines(src)) == 1


@settings(max_examples=40, deadline=None)
@given(
    bin_stem=st.from_regex(r"[a-z][a-z0-9_-]{3,12}", fullmatch=True).filter(
        lambda s: s not in _RESERVED_SAFE_BINS
    )
)
def test_r5_02_property_unlisted_parameterized_binaries_fail_closed(bin_stem: str) -> None:
    """Property: any non-allowlisted binary invoked with a dynamic argument fails closed."""
    src = (
        "import subprocess\n"
        "def f(dyn_arg: str) -> None:\n"
        f'    subprocess.run(["{bin_stem}", dyn_arg], timeout=5)\n'
    )
    assert len(_py_sec001_lines(src)) == 1


def test_r5_03_python_list_insert_and_per_callable_lexical_scoping() -> None:
    """INV-0503: list.insert(0, 'sh') is caught and cross-function 'cmd' reuse stays isolated."""
    insert_src = """\
        import subprocess

        def prepend_shell(payload: str, idx: int) -> None:
            c1 = ["-c", payload]
            c1.insert(0, "sh")
            subprocess.run(c1, timeout=5)
            c2 = ["sh", payload]
            c2.insert(1, "-c")
            subprocess.run(c2, timeout=5)
            c3 = ["git", "status"]
            c3.insert(idx, payload)
            subprocess.run(c3, timeout=5)
    """
    assert len(_py_sec001_lines(insert_src)) == 3

    scoped_src = """\
        import subprocess

        def safe_first(msg: str) -> None:
            cmd = ["git", "commit", "-m", msg]
            subprocess.run(cmd, timeout=5)

        def bad_middle(payload: str) -> None:
            cmd = ["sh", "-c", payload]
            subprocess.run(cmd, timeout=5)

        def safe_last() -> None:
            cmd = ["sleep", "1"]
            subprocess.run(cmd, timeout=5)
    """
    assert _py_sec001_lines(scoped_src) == [9]


def test_r5_04_ffi_timeit_compile_and_dynamic_module_families_fail_closed() -> None:
    """INV-0504: ctypes, cffi, timeit, compile, codeop, dyn import_module, vm, plugin, libc fail."""
    py_src = """\
        import cffi
        import cloudpickle
        import codeop
        import ctypes
        import dill
        import importlib
        import jsonpickle
        import pdb
        import timeit

        def run_families(code: str, blob: bytes, mod_name: str) -> None:
            ctypes.CDLL(None).system(b"id")
            cffi.FFI()
            timeit.timeit(code, number=1)
            timeit.repeat(code, number=1)
            timeit.Timer(code)
            compile(code, "<mem>", "exec")
            codeop.compile_command(code)
            pdb.run(code)
            dill.loads(blob)
            cloudpickle.loads(blob)
            jsonpickle.decode(code)
            importlib.import_module(mod_name).anything(code)
            dyn_m = __import__(mod_name)
            dyn_m.custom_entry(code)
    """
    assert len(set(_py_sec001_lines(py_src))) == 13

    ts_src = """\
        import vm from "node:vm";
        export async function runVm(code: string, spec: string): Promise<void> {
          vm.runInNewContext(code);
          new vm.Script(code);
          await import(spec);
          setTimeout("alert(1)", 10);
        }
    """
    assert _ts_sec001_count(ts_src) == 4

    go_src = """\
        package runner
        import (
            "plugin"
            "syscall"
        )
        func LoadDynamic(soPath string) error {
            _, err := plugin.Open(soPath)
            _, _, _ = syscall.Syscall(0, 0, 0, 0)
            return err
        }
    """
    assert _go_sec001_count(go_src) == 2

    rs_src = """\
        pub fn run_ffi(so_path: &str, cmd_ptr: *const i8) {
            let _ = libloading::Library::new(so_path);
            let _ = libc::system(cmd_ptr);
        }
    """
    assert _rs_sec001_count(rs_src) == 2


def test_r5_05_external_field_and_reflective_mutations_downgrade_invariant_proof() -> None:
    """INV-0505: External b.x = -5, -=, del, setattr, __dict__, vars, & subclass muts downgrade."""

    @icontract.invariant(lambda self: self.x > 0)
    class _RuntimePlainInvBox:
        def __init__(self, x: int) -> None:
            self.x = x

        def read_x(self) -> int:
            return self.x

    rt_box = _RuntimePlainInvBox(5)
    rt_box.x = -5
    with pytest.raises(icontract.ViolationError):
        rt_box.read_x()

    cases = (
        ("direct_set", "b = TargetBox(5)\nb.x = -5"),
        ("aug_sub", "b = TargetBox(5)\nb.x -= 10"),
        ("del_attr", "b = TargetBox(5)\ndel b.x"),
        ("tuple_unpack", "b = TargetBox(5)\nb.x, _ = (-5, 1)"),
        ("setattr_const", 'b = TargetBox(5)\nsetattr(b, "x", -5)'),
        ("setattr_dyn", "def clobber(b: TargetBox, k: str) -> None:\n    setattr(b, k, -5)"),
        ("obj_setattr", 'b = TargetBox(5)\nobject.__setattr__(b, "x", -5)'),
        ("dunder_dict", 'b = TargetBox(5)\nb.__dict__["x"] = -5'),
        ("vars_mut", 'b = TargetBox(5)\nvars(b)["x"] = -5'),
        (
            "subclass_mut",
            "class EvilSub(TargetBox):\n    def smash(self) -> None:\n        self.x = -5",
        ),
    )
    model_header = textwrap.dedent(
        """\
        import icontract
        from jezz.guards import PositiveInt, jezz_callable

        @icontract.invariant(lambda self: self.x > 0)
        class TargetBox:
            @jezz_callable
            def __init__(self, x: PositiveInt) -> None:
                self.x = x

            @jezz_callable
            def read_x(self) -> int:
                return self.x
        """
    )
    for label, mut_snippet in cases:
        same_mod = parse_source_unit("src/pkg/box_mod.py", f"{model_header}\n{mut_snippet}\n")
        rep = prove_workspace_contracts((same_mod,))
        by_sym = {r.symbol: r.status for r in rep.results}
        assert by_sym["TargetBox"] == ContractProofStatus.UNPROVED_OPAQUE, label
        single_rep = prove_obligations(extract_python_unit_obligations(same_mod))
        single_by_sym = {r.symbol: r.status for r in single_rep.results}
        assert single_by_sym["TargetBox"] == ContractProofStatus.UNPROVED_OPAQUE, label

    clean_def = parse_source_unit("src/pkg/clean_model.py", model_header)
    cross_mut = parse_source_unit(
        "src/pkg/mutator.py",
        (
            "from pkg.clean_model import TargetBox\n\n"
            "def poison(b: TargetBox) -> None:\n    b.x = -5\n"
        ),
    )
    cross_rep = prove_workspace_contracts((clean_def, cross_mut))
    cross_by_sym = {r.symbol: r.status for r in cross_rep.results}
    assert cross_by_sym["TargetBox"] == ContractProofStatus.UNPROVED_OPAQUE

    sound_unit = parse_source_unit(
        "src/pkg/sound_inv.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            @icontract.invariant(lambda self: self.x > 0)
            class UnrelatedSelfMut:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def bump(self) -> None:
                    self.x += 1

            @icontract.invariant(lambda self: self.x > 0)
            class SoundImmutableBox:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def read_x(self) -> int:
                    return self.x
            """
        ),
    )
    sound_rep = prove_workspace_contracts((sound_unit,))
    sound_by_sym = {r.symbol: r.status for r in sound_rep.results}
    assert sound_by_sym["UnrelatedSelfMut"] == ContractProofStatus.UNPROVED_OPAQUE
    assert sound_by_sym["SoundImmutableBox"] == ContractProofStatus.PROVED_DEDUCTIVE


def _seed_r5_governed_repo(tmp_path: Path) -> Path:
    repo = ContainedPath.from_parts(tmp_path, "r5_governed_repo").resolved_path
    repo.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "pyproject.toml").resolved_path.write_text(
        textwrap.dedent(
            """\
            [project]
            name = "r5-demo"
            version = "0.1.0"
            dependencies = ["icontract>=2.7.3", "jezz>=0.1.0", "pydantic>=2.14.4"]

            [tool.jezz.models]
            default = "google:gemini-3.8-flash"
            """
        ),
        encoding="utf-8",
    )
    src_pkg = ContainedPath.from_parts(repo, "src/r5_demo").resolved_path
    src_pkg.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, "src/r5_demo/__init__.py").resolved_path.write_text(
        '"""Demo package."""\n', encoding="utf-8"
    )
    ContainedPath.from_parts(repo, "src/r5_demo/calc.py").resolved_path.write_text(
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
            from r5_demo.calc import fee_cents

            def test_baseline() -> None:
                assert fee_cents(100) == 5
            """
        ),
        encoding="utf-8",
    )
    venv_bin = ContainedPath.from_parts(repo, ".venv/bin").resolved_path
    venv_bin.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(repo, ".venv/bin/jezz").resolved_path.write_text(
        "#!/bin/sh\nexit 0\n", encoding="utf-8"
    )
    for git_args in (
        ("init", "-b", "main"),
        ("config", "user.email", "test@jezz.local"),
        ("config", "user.name", "Jezz Test"),
        ("add", "pyproject.toml", "src", "tests"),
        ("commit", "-m", "chore: seed baseline"),
    ):
        subprocess.run(
            ("git", "-C", str(repo), *git_args),
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
    return repo


def _r5_prod_mandate() -> EngineeringMandate:
    return EngineeringMandate(
        mandate_id="MND-R5-DEMO",
        title="Enforce ceiling fee calculation on odd amounts",
        objective="Ensure fee_cents rounds fractional cents upward.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-0599",
                statement="fee_cents(21) returns 2 rather than 1.",
                verification_symbol="tests.test_calc.test_rounds_up",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="calc_scope",
                owned_files=frozenset({"src/r5_demo/calc.py", "tests/test_calc.py"}),
                contract_symbols=("r5_demo.calc.fee_cents",),
            ),
        ),
    )


def test_r5_06_pretool_default_deny_readonly_allowlist(tmp_path: Path) -> None:
    """INV-0506: PreToolUse enforces default-deny allowlists over commands & tools."""
    repo = _seed_r5_governed_repo(tmp_path)
    denied_commands = (
        "sed -i.bak 's/20/10/' src/r5_demo/calc.py",
        "sed 's/20/10/' src/r5_demo/calc.py",
        "perl -pi -e 's/20/10/' src/r5_demo/calc.py",
        "awk -i inplace '{print}' src/r5_demo/calc.py",
        "python3 -c 'print(1)'",
        "python3 scripts/mutate.py",
        "uv run python scripts/mutate.py",
        "node -e 'process.exit(0)'",
        "curl -s https://example.com -o src/r5_demo/calc.py",
        "wget -O src/r5_demo/calc.py https://example.com",
        "touch src/r5_demo/new_mod.py",
        "mkdir src/r5_demo/subpkg",
        "tee src/r5_demo/calc.py",
        "chmod +x src/r5_demo/calc.py",
        "uv add requests",
        "uv sync",
        "npm install lodash",
        "cargo add serde",
        "go get example.com/pkg",
        "git merge feature-branch",
        "git rebase main",
        "git pull origin main",
        "find src -name '*.py' -delete",
        "echo $(touch src/r5_demo/x.py)",
        "echo `touch src/r5_demo/x.py`",
    )
    for cmd in denied_commands:
        verdict = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command",
                command_line=cmd,
                workspace_paths=(str(repo),),
            )
        )
        assert verdict.decision == PreToolDecisionKind.DENY, cmd

    for unknown_tool_payload in (
        PreToolHookInput(
            tool_name="custom_ide_mutator",
            tool_args_json=json.dumps({"target": "src/r5_demo/calc.py"}),
            workspace_paths=(str(repo),),
        ),
        PreToolHookInput(
            tool_name="jetbrains:build_project",
            tool_args_json="{}",
            workspace_paths=(str(repo),),
        ),
    ):
        unk_verdict = evaluate_pretool_hook(unknown_tool_payload)
        assert unk_verdict.decision == PreToolDecisionKind.DENY

    allowed_commands = (
        "git status -s",
        "git diff HEAD",
        "git log -n 5",
        "git rev-parse HEAD",
        "/usr/bin/grep -rn -E 'fee_cents|NonNegativeInt' src/",
        "rg 'a|b > c' src/",
        "wc -l src/r5_demo/calc.py",
        "ls -la src/r5_demo",
        "uv run pytest -q",
        "uv run mypy .",
        "uv run ruff check .",
        "uv run ruff format --check .",
        "uv run jezz inspect .",
        "uv run jezz prove .",
        "uv run jezz blueprint .",
        "uv run jezz permit status .",
        "npm --prefix packages/jezz-blueprint test",
        "cargo test",
        "go test ./...",
    )
    for ro_cmd in allowed_commands:
        ro_verdict = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command",
                command_line=ro_cmd,
                workspace_paths=(str(repo),),
            )
        )
        assert ro_verdict.decision == PreToolDecisionKind.ALLOW, ro_cmd

    for ro_tool in ("read_file", "update_steps", "invoke_subagent", "jbc_preview_source"):
        tool_verdict = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name=ro_tool,
                tool_args_json="{}",
                workspace_paths=(str(repo),),
            )
        )
        assert tool_verdict.decision == PreToolDecisionKind.ALLOW, ro_tool

    open_work_permit(repo, _r5_prod_mandate(), require_red_first=True)
    dummy_arg_bypass = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="run_command",
            command_line="python3 -c 'print(1)' tests/test_calc.py",
            workspace_paths=(str(repo),),
        )
    )
    assert dummy_arg_bypass.decision == PreToolDecisionKind.DENY


def test_r5_07_pretool_venv_tamper_nul_safety_and_isolated_startup(tmp_path: Path) -> None:
    """INV-0507: .venv/.git tamper guard, NUL-safe JSON exit 0, and isolated hook imports."""
    repo = _seed_r5_governed_repo(tmp_path)
    venv_py_link = ContainedPath.from_parts(repo, ".venv/bin/python").resolved_path
    if not venv_py_link.exists():
        venv_py_link.symlink_to(sys.executable)

    open_work_permit(repo, _r5_prod_mandate(), require_red_first=True)
    for tamper_rel in (
        ".venv/bin/jezz",
        ".venv/bin/python",
        ".venv/pyvenv.cfg",
        ".git/config",
        ".git/hooks/pre-commit",
    ):
        file_verdict = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="write_file",
                tool_args_json=json.dumps({"Path": tamper_rel}),
                workspace_paths=(str(repo),),
            ),
            config=PreToolHookConfig(mode=PreToolEnforcementMode.ASK),
        )
        assert file_verdict.decision == PreToolDecisionKind.DENY, tamper_rel
        assert "TAMPER_GUARD" in (file_verdict.reason or ""), tamper_rel

        cmd_verdict = evaluate_pretool_hook(
            PreToolHookInput(
                tool_name="run_command",
                command_line=f"echo x > {tamper_rel}",
                workspace_paths=(str(repo),),
            ),
            config=PreToolHookConfig(mode=PreToolEnforcementMode.ASK),
        )
        assert cmd_verdict.decision == PreToolDecisionKind.DENY, tamper_rel
        assert "TAMPER_GUARD" in (cmd_verdict.reason or ""), tamper_rel

    for bad_pretool_raw in (
        '{"toolCall":{"name":"edit_file","args":{"Path":"src/\x00bad.py"}}}',
        json.dumps(
            {
                "toolCall": {"name": "edit_file", "args": {"Path": "src/\u0000bad.py"}},
                "workspacePaths": [str(repo)],
            }
        ),
        json.dumps(
            {
                "toolCall": {"name": "edit_file", "args": {"Path": "src/r5_demo/calc.py"}},
                "workspacePaths": [f"{repo}\u0000evil"],
            }
        ),
        "{invalid-json",
    ):
        pre_out = io.StringIO()
        pre_dec = run_pretool_hook_stdio(io.StringIO(bad_pretool_raw), pre_out)
        assert pre_dec.decision == PreToolDecisionKind.DENY
        assert json.loads(pre_out.getvalue())["decision"] == "deny"

    stop_nul_out = io.StringIO()
    stop_nul_dec = run_stop_hook_stdio(
        io.StringIO(
            json.dumps(
                {
                    "terminationReason": "NO_TOOL_CALL",
                    "executionNum": 0,
                    "workspacePaths": [f"{repo}\u0000evil"],
                }
            )
        ),
        stop_nul_out,
    )
    assert stop_nul_dec.decision == StopHookDecisionKind.CONTINUE
    assert (
        StopHookOutput.model_validate_json(stop_nul_out.getvalue()).decision
        == StopHookDecisionKind.CONTINUE
    )

    for unparseable_stop_raw in (
        '{"terminationReason":"NO_TOOL_CALL","workspacePaths":["/tmp/\x00bad"]}',
        "{invalid-stop-json",
    ):
        stop_out = io.StringIO()
        stop_dec = run_stop_hook_stdio(io.StringIO(unparseable_stop_raw), stop_out)
        assert stop_dec.decision == StopHookDecisionKind.ALLOW
        assert (
            StopHookOutput.model_validate_json(stop_out.getvalue()).decision
            == StopHookDecisionKind.ALLOW
        )

    isolated_probe = subprocess.run(
        (
            sys.executable,
            "-m",
            "jezz.hooks",
            "pre-tool",
            "--root",
            str(repo),
        ),
        input=json.dumps(
            {
                "toolCall": {"name": "edit_file", "args": {"Path": "src/r5_demo/calc.py"}},
                "workspacePaths": [str(repo)],
            }
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert isolated_probe.returncode == 0, isolated_probe.stderr
    assert json.loads(isolated_probe.stdout)["decision"] == "deny"

    import_check = subprocess.run(
        (
            sys.executable,
            "-c",
            (
                "import io, json, sys; "
                "from jezz.hooks import run_pretool_hook_stdio; "
                "buf = io.StringIO(); "
                'run_pretool_hook_stdio(io.StringIO(\'{"toolName":"read_file"}\'), buf); '
                "bad = [m for m in sys.modules if m.startswith(('jezz.codes', 'jezz.agents'))]; "
                "assert not bad, bad"
            ),
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert import_check.returncode == 0, import_check.stderr


def _assert_honest_permit_framing() -> None:
    for rel_doc in (
        "src/jezz/plugin.py",
        ".agents/plugins/jezz/rules/AGENTS.md",
        "src/jezz/mcp_charter.py",
        "src/jezz/mcp_blueprint.py",
        "src/jezz/cli_parsers.py",
        "src/jezz/methodology/mandate.py",
    ):
        txt = read_bounded_text(ContainedPath.from_parts(REPO_ROOT, rel_doc))
        assert "signed `ActiveWorkPermit`" not in txt, rel_doc
        assert "signed ``ActiveWorkPermit``" not in txt, rel_doc
        assert "signed ActiveWorkPermit" not in txt, rel_doc
        assert "signed .jezz/active_permit.json" not in txt, rel_doc
        assert "cryptographically verify ``.jezz/active_permit.json``" not in txt, rel_doc

    matrix_doc = read_bounded_text(
        ContainedPath.from_parts(REPO_ROOT, "docs/agent-testing-matrix.md")
    ).lower()
    assert "cooperative" in matrix_doc
    assert "jezz_permit_hmac_key" in matrix_doc


def test_r5_08_production_red_first_lock_hmac_key_and_honest_framing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-0508: Forbid require_red_first=False on code, support HMAC key, honest framing."""
    repo = _seed_r5_governed_repo(tmp_path)
    mandate = _r5_prod_mandate()
    with pytest.raises(ValueError, match="require_red_first=False"):
        open_work_permit(repo, mandate, require_red_first=False)

    mandate_file = ContainedPath.from_parts(tmp_path, "mandate.json").resolved_path
    mandate_file.write_text(mandate.model_dump_json(indent=2), encoding="utf-8")
    cli_out = io.StringIO()
    cli_err = io.StringIO()
    exit_code = main(
        ["permit", "open", str(repo), "--mandate", str(mandate_file), "--no-red-first"],
        stdout=cli_out,
        stderr=cli_err,
    )
    assert exit_code == 2
    assert "require_red_first=False" in cli_err.getvalue()

    docs_mandate = EngineeringMandate(
        mandate_id="MND-R5-DOCS",
        title="Update architecture notes",
        objective="Document PreToolUse cooperative guardrail boundary.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-0598",
                statement="Architecture notes describe cooperative PreToolUse posture.",
                verification_symbol="docs.notes",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="docs_scope",
                owned_files=frozenset({"docs/notes.md"}),
                contract_symbols=("docs.notes",),
            ),
        ),
    )
    docs_permit = open_work_permit(repo, docs_mandate, require_red_first=False)
    assert docs_permit.require_red_first is False

    monkeypatch.delenv("JEZZ_PERMIT_HMAC_KEY", raising=False)
    unkeyed_seal = compute_work_permit_seal(
        WorkPermitSealSpec(
            permit_id="PRM-R5-HMAC",
            mandate=mandate,
            head_sha=docs_permit.head_sha,
            test_files=frozenset({"tests/test_calc.py"}),
            impl_files=frozenset({"src/r5_demo/calc.py"}),
            baseline_impl_digests=(("src/r5_demo/calc.py", "sha256:" + "0" * 64),),
        )
    )
    assert unkeyed_seal.startswith("sha256:")

    monkeypatch.setenv("JEZZ_PERMIT_HMAC_KEY", "test-supervisor-hmac-secret")
    hmac_permit = open_work_permit(repo, mandate, require_red_first=True, permit_id="PRM-R5-HMAC")
    assert hmac_permit.permit_seal.startswith("hmac-sha256:")

    valid_test_edit = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            tool_args_json=json.dumps({"Path": "tests/test_calc.py"}),
            workspace_paths=(str(repo),),
        )
    )
    assert valid_test_edit.decision == PreToolDecisionKind.ALLOW

    permit_path = ContainedPath.from_parts(repo, ACTIVE_WORK_PERMIT_RELPATH)
    raw_obj = json.loads(read_bounded_text(permit_path))
    raw_obj["permit_seal"] = "sha256:" + "a" * 64
    permit_path.resolved_path.write_text(json.dumps(raw_obj), encoding="utf-8")
    forged_edit = evaluate_pretool_hook(
        PreToolHookInput(
            tool_name="edit_file",
            tool_args_json=json.dumps({"Path": "tests/test_calc.py"}),
            workspace_paths=(str(repo),),
        )
    )
    assert forged_edit.decision == PreToolDecisionKind.DENY
    assert "CORRUPT_WORK_PERMIT" in (forged_edit.reason or "")
    _assert_honest_permit_framing()
