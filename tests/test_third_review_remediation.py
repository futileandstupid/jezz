"""Third external review remediation & class-closure suite (INV-R3-01 .. INV-R3-05)."""

import io
import textwrap
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.cli import main as run_cli
from jezz.cli_parsers import build_cli_parser
from jezz.codes import (
    ContractProofStatus,
    SmtProofReport,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_workspace_contracts,
)
from jezz.codes.rules_sec_obs import check_sec_001
from jezz.evals.schemas import BenchmarkRunConfig
from jezz.evals.tasks import build_track4_benchmark_cases
from jezz.evals.verifier import UvWorkspaceVerifier, provision_scratch_workspace
from jezz.guards import ContainedPath

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_rel(root: Path, rel_path: str, content: str) -> Path:
    target = ContainedPath.from_parts(root, rel_path).resolved_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def test_sec_001_closes_python_shell_exec_spawn_async_and_deser_classes() -> None:
    """INV-R3-01a: Python stdlib shell, os.exec*, os.spawn*, asyncio, and unsafe deser sinks."""
    bad_py = parse_source_unit(
        "src/pkg/py_sink_classes.py",
        textwrap.dedent(
            """\
            import asyncio
            import os
            import pickle
            import shelve
            import subprocess
            import yaml

            async def run_all_hazards(
                cmd: str, loop: asyncio.AbstractEventLoop, stream: object, db_path: str
            ) -> None:
                subprocess.getoutput(cmd)
                subprocess.getstatusoutput(cmd)
                await asyncio.create_subprocess_shell(cmd)
                await loop.subprocess_shell(object, cmd)
                os.execv("/bin/sh", ["sh", "-c", cmd])
                os.execl("/bin/bash", "bash", "-lc", cmd)
                os.execvp("env", ["env", "sh", "-ec", cmd])
                os.spawnv(os.P_WAIT, "/bin/sh", ["sh", "-c", cmd])
                os.posix_spawn("/bin/sh", ["sh", "-c", cmd], {})
                await asyncio.create_subprocess_exec("sh", "-c", cmd)
                subprocess.run(["-c", cmd], executable="/bin/sh", timeout=5)
                argv = ["zsh", "-c", cmd]
                subprocess.run(argv, timeout=5)
                yaml.unsafe_load(cmd)
                yaml.full_load(cmd)
                list(yaml.load_all(cmd))
                shelve.open(db_path)
                pickle.Unpickler(stream)
            """
        ),
    )
    hits = check_sec_001(bad_py)
    assert len(hits) == 17

    safe_py = parse_source_unit(
        "src/pkg/py_safe_exec.py",
        textwrap.dedent(
            """\
            import asyncio
            import os
            import subprocess
            import yaml

            GIT_BIN = "/usr/bin/git"

            async def run_safe(branch: str, doc: str) -> None:
                subprocess.run([GIT_BIN, "status", "--", branch], timeout=5)
                os.execv(GIT_BIN, ["git", "status"])
                await asyncio.create_subprocess_exec(GIT_BIN, "status")
                list(yaml.load_all(doc, Loader=yaml.SafeLoader))
            """
        ),
    )
    assert check_sec_001(safe_py) == []


def test_sec_001_closes_ts_rust_and_go_shell_argv_vm_and_syscall_classes() -> None:
    """INV-R3-01b: TypeScript shell argv/vm/new Function, Go syscall/StartProcess, Rust Command."""
    ts_unit = parse_typescript_unit(
        "src/ts_sink_classes.ts",
        textwrap.dedent(
            """\
            import { exec, execFileSync, spawn } from "node:child_process";
            import { promisify } from "node:util";
            import * as vm from "node:vm";

            const execAsync = promisify(exec);

            export async function runTsHazards(cmd: string): Promise<void> {
              spawn("sh", ["-c", cmd]);
              execFileSync("/usr/bin/env", ["bash", "-lc", cmd]);
              const opts = { shell: true };
              spawn("ls", ["-la"], opts);
              const fn = new Function("return " + cmd);
              fn();
              vm.runInNewContext(cmd);
              await execAsync(cmd);
            }
            """
        ),
    )
    ts_hits = [h for h in ts_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(ts_hits) == 7

    go_unit = parse_go_unit(
        "internal/runner/go_sink_classes.go",
        textwrap.dedent(
            """\
            package runner

            import (
                "os"
                "os/exec"
                "syscall"
            )

            func RunGoHazards(cmd string) error {
                shBin := "/bin/sh"
                _, err1 := os.StartProcess(shBin, []string{"sh", "-c", cmd}, nil)
                err2 := syscall.Exec(shBin, []string{"sh", "-ec", cmd}, nil)
                c3 := exec.Command("env", "sh", "-lc", cmd)
                c4 := &exec.Cmd{Path: shBin, Args: []string{"sh", "-c", cmd}}
                if err1 != nil || err2 != nil || c3 == nil || c4 == nil {
                    return err1
                }
                return nil
            }
            """
        ),
    )
    go_hits = [h for h in go_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(go_hits) == 4

    rs_unit = parse_rust_unit(
        "src/rs_sink_classes.rs",
        textwrap.dedent(
            """\
            use std::process;
            use std::process::Command;

            pub fn run_rs_hazards(cmd: &str) {
                let _ = process::Command::new("env").args(["sh", "-ec", cmd]).status();
                let mut split_cmd = Command::new("/bin/bash");
                let _ = split_cmd.arg("-lc").arg(cmd).status();
            }
            """
        ),
    )
    rs_hits = [h for h in rs_unit.hazards if h.code_id == "JBC-SEC-001"]
    assert len(rs_hits) == 2


@settings(max_examples=25)
@given(
    shell_name=st.sampled_from(("sh", "bash", "zsh", "dash", "ksh", "fish")),
    flag=st.sampled_from(("-c", "-lc", "-ec", "-xc")),
    use_env=st.booleans(),
)
def test_property_sec_001_catches_shell_wrapper_and_flag_combinations(
    shell_name: str,
    flag: str,
    use_env: bool,
) -> None:
    """Property: all POSIX shell x wrapper x -*c flag combinations trigger JBC-SEC-001."""
    argv_py = (
        f'["/usr/bin/env", "{shell_name}", "{flag}", cmd]'
        if use_env
        else f'["{shell_name}", "{flag}", cmd]'
    )
    py_unit = parse_source_unit(
        "src/pkg/prop_shell.py",
        f"import os\ndef f(cmd: str) -> None:\n    os.execvp('env', {argv_py})\n",
    )
    assert len(check_sec_001(py_unit)) == 1

    ts_call = (
        f'spawn("env", ["{shell_name}", "{flag}", cmd]);'
        if use_env
        else f'spawn("{shell_name}", ["{flag}", cmd]);'
    )
    ts_unit = parse_typescript_unit(
        "src/prop_shell.ts",
        f'import {{ spawn }} from "node:child_process";\n'
        f"export function f(cmd: string): void {{ {ts_call} }}\n",
    )
    assert len([h for h in ts_unit.hazards if h.code_id == "JBC-SEC-001"]) == 1


def test_smt_full_21bit_unicode_rejects_astral_plane_14_false_contracts() -> None:
    """INV-R3-02: Z3 models full U+0000..U+10FFFF and falsifies U+E0067 false contracts."""
    import re

    tag_re = re.compile(r"\U000e0067")

    @icontract.ensure(lambda result: not bool(tag_re.match(result)))
    def runtime_astral_probe(s: str) -> str:
        return s

    with pytest.raises(icontract.ViolationError):
        runtime_astral_probe("\U000e0067")

    unit = parse_source_unit(
        "src/pkg/astral_unicode.py",
        textwrap.dedent(
            """\
            import re
            import icontract
            from jezz.guards import BoundedInt, ShortText, jezz_callable

            _TAG_RE = re.compile(r"\\U000e0067")
            _OLD_Z3_CEILING_RE = re.compile(r"^[\\x00-\\U0002ffff]*\\Z")

            @icontract.ensure(lambda result: "\\U000e0067" not in result)
            @jezz_callable
            def false_literal_astral(s: ShortText) -> ShortText:
                return s

            @icontract.ensure(lambda result: not bool(_TAG_RE.match(result)))
            @jezz_callable
            def false_regex_astral(s: ShortText) -> ShortText:
                if len(s) > 1:
                    raise ValueError("too long")
                return s

            @icontract.ensure(lambda result: bool(_OLD_Z3_CEILING_RE.match(result)))
            @jezz_callable
            def false_2ffff_ceiling(s: ShortText) -> ShortText:
                return s

            @icontract.ensure(lambda result: result == 1)
            @jezz_callable
            def sound_astral_codepoint_len() -> BoundedInt:
                return len("\\U000e0067")
            """
        ),
    )
    report = prove_workspace_contracts((unit,))
    by_sym = {r.symbol: r for r in report.results}
    assert by_sym["false_literal_astral"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["false_regex_astral"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["false_2ffff_ceiling"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["sound_astral_codepoint_len"].status == ContractProofStatus.PROVED_DEDUCTIVE

    ts_len_unit = parse_typescript_unit(
        "src/utf16_len.ts",
        textwrap.dedent(
            """\
            /**
             * @requires s == "\\u{E0067}"
             * @ensures result == 1
             */
            export function badUtf16Len(s: string): number {
              return s.length;
            }
            """
        ),
    )
    ts_rep = prove_workspace_contracts((ts_len_unit,))
    assert ts_rep.results[0].status != ContractProofStatus.PROVED_DEDUCTIVE


def test_smt_class_invariant_and_shared_contract_decorators_fail_closed(tmp_path: Path) -> None:
    """INV-R3-03 (V18/V19): Class @invariant, shared decorators, and external decorators."""

    @icontract.invariant(lambda self: self.x < 0)
    class RuntimeBrokenBox:
        def __init__(self, x: int) -> None:
            self.x = x

    with pytest.raises(icontract.ViolationError):
        RuntimeBrokenBox(5)

    _write_rel(
        tmp_path,
        "pyproject.toml",
        '[project]\nname = "inv-and-shared"\nversion = "0.1.0"\n'
        'dependencies = ["icontract>=2.7.3", "jezz>=0.7.1", "pydantic>=2.14.4"]\n',
    )
    _write_rel(
        tmp_path,
        "src/inv_and_shared/shared_contracts.py",
        textwrap.dedent(
            """\
            import icontract

            must_be_negative = icontract.ensure(lambda result: result < 0)
            """
        ),
    )
    _write_rel(
        tmp_path,
        "src/inv_and_shared/domain.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt, jezz_callable
            from .shared_contracts import must_be_negative

            @icontract.ensure(lambda x, result: result == x + 1)
            @jezz_callable
            def pure_inc(x: PositiveInt) -> PositiveInt:
                return x + 1

            @icontract.invariant(lambda self: self.x < 0)
            class BrokenCounter:
                def __init__(self, x: int) -> None:
                    self.x = x

            @must_be_negative
            @jezz_callable
            def broken_via_shared_decorator(x: PositiveInt) -> PositiveInt:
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
    rep = SmtProofReport.model_validate_json(out.getvalue())
    by_sym = {r.symbol: r.status for r in rep.results}
    assert "BrokenCounter" in by_sym
    assert by_sym["BrokenCounter"] != ContractProofStatus.PROVED_DEDUCTIVE
    assert by_sym["broken_via_shared_decorator"] == ContractProofStatus.COUNTEREXAMPLE_FOUND

    ext_dec_unit = parse_source_unit(
        "src/pkg/external_dec.py",
        textwrap.dedent(
            """\
            import icontract
            from some_third_party_contracts import enforce_domain_rule
            from jezz.guards import PositiveInt, jezz_callable

            @icontract.ensure(lambda x, result: result == x + 1)
            @jezz_callable
            def pure_inc(x: PositiveInt) -> PositiveInt:
                return x + 1

            @enforce_domain_rule
            def opaque_decorated(x: PositiveInt) -> PositiveInt:
                return x
            """
        ),
    )
    ext_rep = prove_workspace_contracts((ext_dec_unit,))
    assert not ext_rep.all_callables_proved_deductively
    assert {r.symbol: r.status for r in ext_rep.results}[
        "opaque_decorated"
    ] == ContractProofStatus.UNPROVED_OPAQUE


def test_verifier_splits_src_vs_tests_typecheck_and_sdd_require_verify(tmp_path: Path) -> None:
    """INV-R3-05: UvWorkspaceVerifier separates src/ vs tests/ typecheck; SDD verify gate works."""
    py_case, _ = build_track4_benchmark_cases()[0]
    ws = provision_scratch_workspace(
        tmp_path,
        "split_mypy_probe",
        py_case.package_name,
        REPO_ROOT,
        sync_venv=True,
    ).resolved_path
    _write_rel(
        ws,
        f"src/{py_case.package_name}/clean_mod.py",
        "def double_cents(x: int) -> int:\n    return x * 2\n",
    )
    _write_rel(
        ws,
        "tests/test_dirty_types.py",
        f"from {py_case.package_name}.clean_mod import double_cents\n\n"
        "def test_ok() -> None:\n"
        "    val: int = double_cents(3)  # type: ignore[assignment]\n"
        "    assert val == 6\n",
    )
    verdict = UvWorkspaceVerifier(timeout_sec=30.0).verify_workspace(ws, py_case)
    assert verdict.src_typecheck_passed is True
    assert verdict.mypy_strict_passed is False
    assert verdict.self_tests_passed is True

    default_cfg = BenchmarkRunConfig()
    assert default_cfg.sdd_enable_verify_tool is True
    assert default_cfg.sdd_require_verify_tool is False
    parser = build_cli_parser()
    ns = parser.parse_args(["benchmark", str(tmp_path), "--sdd-require-verify"])
    assert ns.sdd_require_verify is True
