"""Fourth external review abductive RED->GREEN & class-closure suite (INV-401 .. INV-421)."""

import json
import textwrap
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from jezz.codes import (
    ContractProofStatus,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_workspace_contracts,
)
from jezz.codes.polyglot_ir import (
    UnicodeAlphabetMap,
    build_unicode_alphabet_map,
    decode_z3_smtlib_str,
)
from jezz.codes.rules.flt import check_flt_003
from jezz.codes.rules_sec_obs import check_sec_001
from jezz.evals.evaluators import expand_dataset_for_trials
from jezz.evals.runner import default_harness_deps, run_sdd_control_case
from jezz.evals.schemas import BenchmarkArm, BenchmarkRunConfig
from jezz.evals.sdd_baseline import build_sdd_implement_agent
from jezz.evals.tasks import build_track4_benchmark_cases
from jezz.evals.verifier import (
    ArmExecutionMetrics,
    InProcessWorkspaceVerifier,
    UvWorkspaceVerifier,
    grade_workspace_artifacts,
    provision_scratch_workspace,
)
from jezz.guards import ContainedPath

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read_repo_text(rel_path: str) -> str:
    return ContainedPath.from_parts(REPO_ROOT, rel_path).resolved_path.read_text(encoding="utf-8")


def _all_doc_texts() -> dict[str, str]:
    docs_dir = ContainedPath.from_parts(REPO_ROOT, "docs").resolved_path
    out = {
        "README.md": _read_repo_text("README.md"),
        "benchmarks/README.md": _read_repo_text("benchmarks/README.md"),
    }
    for md in sorted(docs_dir.rglob("*.md")):
        rel = md.relative_to(REPO_ROOT).as_posix()
        out[rel] = md.read_text(encoding="utf-8")
    return out


def test_r4_01_unicode_alphabet_doc_and_quotient_terminology() -> None:
    """INV-401: UnicodeAlphabetMap and docs describe quotient compression, not bijection."""
    cls_doc = (UnicodeAlphabetMap.__doc__ or "").lower()
    fn_doc = (build_unicode_alphabet_map.__doc__ or "").lower()
    assert "bijection" not in cls_doc
    assert "bijective" not in fn_doc

    for rel, content in _all_doc_texts().items():
        low = content.lower()
        assert "unicode bijection" not in low, f"{rel} still claims Unicode bijection"
        assert "bijective `[u+0000, u+10ffff]`" not in low, f"{rel} mislabels full range bijective"
        assert "bijective `[u+0000, u+10ffff]" not in low, f"{rel} mislabels full range bijective"
        assert "bijectively and order-preservingly compresses" not in low, f"{rel} mislabels map"


@settings(max_examples=25)
@given(
    wrapper_argv=st.sampled_from(
        (
            '["timeout", "5", "sh", "-c", cmd]',
            '["timeout", "-k", "2", "5s", "bash", "-lc", cmd]',
            '["nice", "-n", "10", "sh", "-c", cmd]',
            '["sudo", "-u", "root", "zsh", "-c", cmd]',
            '["sudo", "-u", "root", "-g", "wheel", "env", "-C", ".", "sh", "-c", cmd]',
            '["doas", "-u", "operator", "dash", "-c", cmd]',
            '["chrt", "-f", "1", "sh", "-c", cmd]',
            '["ionice", "-c", "3", "sh", "-c", cmd]',
            '["taskset", "-c", "0", "sh", "-c", cmd]',
            '["xargs", "sh", "-c", cmd]',
        )
    )
)
def test_r4_02_wrapper_grammar_and_flag_arg_pairs(wrapper_argv: str) -> None:
    """INV-402: Wrappers taking separate option values (timeout, nice -n, sudo -u) are caught."""
    py_u = parse_source_unit(
        "src/pkg/wrap_probe.py",
        f"import subprocess\ndef f(cmd: str) -> None:\n"
        f"    subprocess.run({wrapper_argv}, timeout=5)\n",
    )
    assert len(check_sec_001(py_u)) == 1

    safe_u = parse_source_unit(
        "src/pkg/wrap_safe.py",
        textwrap.dedent(
            """\
            import subprocess
            GIT_BIN = "/usr/bin/git"
            def f(branch: str) -> None:
                subprocess.run(["timeout", "5", GIT_BIN, "status", "--", branch], timeout=5)
                subprocess.run(["nice", "-n", "10", GIT_BIN, "log"], timeout=5)
                subprocess.run(["sudo", "-u", "backup", GIT_BIN, "fetch"], timeout=5)
            """
        ),
    )
    assert check_sec_001(safe_u) == []


def test_r4_03_env_shell_binary_across_four_languages() -> None:
    """INV-403: $SHELL / os.Getenv('SHELL') / process.env.SHELL / env::var('SHELL') caught."""
    py_u = parse_source_unit(
        "src/pkg/env_sh.py",
        textwrap.dedent(
            """\
            import os
            import subprocess

            def f(cmd: str) -> None:
                subprocess.run([os.environ["SHELL"], "-c", cmd], timeout=5)
                subprocess.run([os.getenv("SHELL", "/bin/sh"), "-c", cmd], timeout=5)
                os.execv(os.environ.get("SHELL", "/bin/sh"), ["sh", "-c", cmd])
            """
        ),
    )
    assert len(check_sec_001(py_u)) == 3

    ts_u = parse_typescript_unit(
        "src/env_sh.ts",
        textwrap.dedent(
            """\
            import { execFile, spawn } from "node:child_process";
            export function f(cmd: string): void {
              spawn(process.env.SHELL ?? "sh", ["-c", cmd]);
              execFile(process.env["COMSPEC"] ?? "cmd.exe", ["/c", cmd]);
            }
            """
        ),
    )
    assert len([h for h in ts_u.hazards if h.code_id == "JBC-SEC-001"]) == 2

    go_u = parse_go_unit(
        "runner/env_sh.go",
        textwrap.dedent(
            """\
            package runner
            import (
                "os"
                "os/exec"
                "syscall"
            )
            func RunEnv(cmd string) error {
                c := exec.Command(os.Getenv("SHELL"), "-c", cmd)
                err := syscall.Exec(os.Getenv("SHELL"), []string{"sh", "-c", cmd}, nil)
                if c == nil {
                    return err
                }
                return err
            }
            """
        ),
    )
    assert len([h for h in go_u.hazards if h.code_id == "JBC-SEC-001"]) == 2

    rs_u = parse_rust_unit(
        "src/env_sh.rs",
        textwrap.dedent(
            """\
            use std::process::Command;
            pub fn run_env(cmd: &str) {
                let sh = std::env::var("SHELL").unwrap_or_default();
                let _ = Command::new(sh).arg("-c").arg(cmd).status();
            }
            """
        ),
    )
    assert len([h for h in rs_u.hazards if h.code_id == "JBC-SEC-001"]) == 1


@settings(max_examples=20)
@given(
    interp_pair=st.sampled_from(
        (
            ("python3", "-c"),
            ("python3.14", "-c"),
            ("/usr/bin/python", "-c"),
            ("node", "-e"),
            ("node", "--eval"),
            ("bun", "-e"),
            ("deno", "eval"),
            ("powershell", "-e"),
            ("powershell.exe", "-ec"),
            ("pwsh", "-e"),
            ("perl", "-e"),
            ("ruby", "-e"),
            ("php", "-r"),
            ("lua", "-e"),
            ("osascript", "-e"),
        )
    )
)
def test_r4_04_interpreter_inline_eval_vectors(interp_pair: tuple[str, str]) -> None:
    """INV-404: Inline code-evaluation flags across scripting runtimes trigger JBC-SEC-001."""
    prog, flag = interp_pair
    py_u = parse_source_unit(
        "src/pkg/interp_eval.py",
        f"import subprocess\ndef f(code: str) -> None:\n"
        f'    subprocess.run(["{prog}", "{flag}", code], timeout=5)\n',
    )
    assert len(check_sec_001(py_u)) == 1

    ts_u = parse_typescript_unit(
        "src/interp_eval.ts",
        f'import {{ spawn }} from "node:child_process";\n'
        f'export function f(code: string): void {{ spawn("{prog}", ["{flag}", code]); }}\n',
    )
    assert len([h for h in ts_u.hazards if h.code_id == "JBC-SEC-001"]) == 1

    safe_py = parse_source_unit(
        "src/pkg/interp_safe.py",
        "import subprocess\ndef f(script_arg: str) -> None:\n"
        '    subprocess.run(["git", "commit", "-m", script_arg], timeout=5)\n',
    )
    assert check_sec_001(safe_py) == []


def test_r4_05_mutated_argv_across_four_languages() -> None:
    """INV-405: argv built via +=, append, extend, push triggers JBC-SEC-001 in all 4 languages."""
    py_u = parse_source_unit(
        "src/pkg/mut_argv.py",
        textwrap.dedent(
            """\
            import subprocess

            def f(cmd: str) -> None:
                a1 = ["sh"]
                a1.append("-c")
                a1.append(cmd)
                subprocess.run(a1, timeout=5)

                a2 = ["bash"]
                a2.extend(["-lc", cmd])
                subprocess.run(a2, timeout=5)

                a3 = ["python3"]
                a3 += ["-c", cmd]
                subprocess.run(a3, timeout=5)
            """
        ),
    )
    assert len(check_sec_001(py_u)) == 3

    ts_u = parse_typescript_unit(
        "src/mut_argv.ts",
        textwrap.dedent(
            """\
            import { spawn } from "node:child_process";
            export function f(cmd: string): void {
              const a1: string[] = [];
              a1.push("-c", cmd);
              spawn("sh", a1);

              const a2 = ["-e"];
              a2.push(cmd);
              spawn("node", a2);
            }
            """
        ),
    )
    assert len([h for h in ts_u.hazards if h.code_id == "JBC-SEC-001"]) == 2

    go_u = parse_go_unit(
        "runner/mut_argv.go",
        textwrap.dedent(
            """\
            package runner
            import (
                "os/exec"
                "syscall"
            )
            func RunMut(cmd string) error {
                a1 := []string{"-c"}
                a1 = append(a1, cmd)
                c := exec.Command("sh", a1...)
                var a2 []string
                a2 = append(a2, "sh", "-c", cmd)
                err := syscall.Exec("/bin/sh", a2, nil)
                if c == nil {
                    return err
                }
                return err
            }
            """
        ),
    )
    assert len([h for h in go_u.hazards if h.code_id == "JBC-SEC-001"]) == 2

    rs_u = parse_rust_unit(
        "src/mut_argv.rs",
        textwrap.dedent(
            """\
            use std::process::Command;
            pub fn run_mut(cmd: &str) {
                let mut args = Vec::new();
                args.push("-c");
                args.push(cmd);
                let _ = Command::new("sh").args(&args).status();
            }
            """
        ),
    )
    assert len([h for h in rs_u.hazards if h.code_id == "JBC-SEC-001"]) == 1


def test_r4_06_python_getattr_const_and_dynamic_fail_closed() -> None:
    """INV-406: getattr with bound string constants, concat, and dynamic exec modules caught."""
    py_u = parse_source_unit(
        "src/pkg/getattr_const.py",
        textwrap.dedent(
            """\
            import importlib
            import os
            import subprocess

            ATTR_SYS = "system"
            ATTR_RUN = "run"
            MOD_SP = "subprocess"

            def f(cmd: str, dyn_attr: str) -> None:
                getattr(os, ATTR_SYS)(cmd)
                getattr(subprocess, ATTR_RUN)(cmd, shell=True, timeout=5)
                getattr(os, "sys" + "tem")(cmd)
                importlib.import_module(MOD_SP).getoutput(cmd)
                getattr(subprocess, dyn_attr)(cmd)
            """
        ),
    )
    assert len(check_sec_001(py_u)) == 5


def test_r4_07_python_mutated_kwargs_dict_soundness() -> None:
    """INV-407: Post-init dict mutations (opts['shell']=True, update, |=) caught."""
    py_u = parse_source_unit(
        "src/pkg/mut_dict.py",
        textwrap.dedent(
            """\
            import subprocess

            def f(cmd: str, dyn_k: str, dyn_v: object) -> None:
                opts1: dict[str, object] = {"timeout": 5}
                opts1["shell"] = True
                subprocess.run(cmd, **opts1)

                opts2: dict[str, object] = {}
                opts2.update({"shell": True, "timeout": 5})
                subprocess.run(cmd, **opts2)

                opts3: dict[str, object] = {"timeout": 5}
                opts3 |= {"shell": 1}
                subprocess.run(cmd, **opts3)

                opts4: dict[str, object] = {"timeout": 5}
                opts4[dyn_k] = dyn_v
                subprocess.run(["ls"], **opts4)
            """
        ),
    )
    assert len(check_sec_001(py_u)) == 4


def test_r4_08_python_functools_partial_propagation() -> None:
    """INV-408: functools.partial pre-bound shell/exec targets trigger JBC-SEC-001."""
    py_u = parse_source_unit(
        "src/pkg/partial_exec.py",
        textwrap.dedent(
            """\
            import functools
            from functools import partial
            import os
            import subprocess

            def f(cmd: str) -> None:
                sh_runner = partial(subprocess.run, shell=True, timeout=5)
                sh_runner(cmd)
                partial(subprocess.run, shell=True, timeout=5)(cmd)
                sys_runner = functools.partial(os.system)
                sys_runner(cmd)
            """
        ),
    )
    assert len(check_sec_001(py_u)) >= 3

    safe_u = parse_source_unit(
        "src/pkg/partial_safe.py",
        textwrap.dedent(
            """\
            from functools import partial
            import subprocess

            def f() -> None:
                git_status = partial(subprocess.run, ["git", "status"], timeout=5)
                git_status()
            """
        ),
    )
    assert check_sec_001(safe_u) == []


def test_r4_09_python_sys_modules_resolution() -> None:
    """INV-409: sys.modules['os'] / .get('subprocess') resolves to canonical module targets."""
    py_u = parse_source_unit(
        "src/pkg/sys_mods.py",
        textwrap.dedent(
            """\
            import sys

            MOD_SP = "subprocess"

            def f(cmd: str, blob: bytes, dyn_mod: str) -> None:
                sys.modules["os"].system(cmd)
                sys.modules[MOD_SP].run(cmd, shell=True, timeout=5)
                sys.modules.get("pickle").loads(blob)
                sys.modules[dyn_mod].system(cmd)
            """
        ),
    )
    assert len(check_sec_001(py_u)) == 4


def test_r4_10_flt_003_session_client_and_popen_timeouts() -> None:
    """INV-410: JBC-FLT-003 enforces timeouts on Session/Client and Popen.communicate/wait."""
    bad_u = parse_source_unit(
        "src/pkg/flt_session_popen.py",
        textwrap.dedent(
            """\
            import httpx
            import requests
            import subprocess

            def bad_io(url: str) -> None:
                requests.Session().get(url)
                with requests.Session() as sess:
                    sess.post(url)
                with httpx.Client() as client:
                    client.get(url)
                with subprocess.Popen(["git", "status"]) as proc:
                    proc.communicate()
                leaked = subprocess.Popen(["git", "status"])
                leaked.wait(timeout=5)
            """
        ),
    )
    assert len(check_flt_003(bad_u)) >= 5

    good_u = parse_source_unit(
        "src/pkg/flt_session_popen_ok.py",
        textwrap.dedent(
            """\
            import httpx
            import requests
            import subprocess

            def good_io(url: str) -> None:
                with requests.Session() as sess:
                    sess.get(url, timeout=5.0)
                with httpx.Client(timeout=5.0) as client:
                    client.get(url)
                with subprocess.Popen(["git", "status"]) as proc:
                    proc.communicate(timeout=5.0)
            """
        ),
    )
    assert check_flt_003(good_u) == []


def test_r4_11_invariant_receiver_alias_mutation_fails_closed() -> None:
    """INV-411: Aliasing self (me = self; me.x = -5) breaks invariant and fails closed."""

    @icontract.invariant(lambda self: self.x > 0)
    class RuntimeAliasBox:
        def __init__(self, x: int) -> None:
            self.x = x

        def clobber(self) -> None:
            me = self
            me.x = -5

    box = RuntimeAliasBox(3)
    with pytest.raises(icontract.ViolationError):
        box.clobber()

    unit = parse_source_unit(
        "src/pkg/inv_alias.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            @icontract.invariant(lambda self: self.x > 0)
            class AliasBox:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def clobber(self) -> None:
                    me = self
                    me.x = -5
            """
        ),
    )
    rep = prove_workspace_contracts((unit,))
    assert not rep.all_callables_proved_deductively
    assert rep.results[0].status != ContractProofStatus.PROVED_DEDUCTIVE


def test_r4_12_invariant_helper_escape_fails_closed() -> None:
    """INV-412: Passing self to a mutating helper breaks invariant at runtime and fails closed."""

    @icontract.invariant(lambda self: self.x > 0)
    class RuntimeHelperBox:
        def __init__(self, x: int) -> None:
            self.x = x

        def clobber(self) -> None:
            _smash(self)

    def _smash(target: RuntimeHelperBox) -> None:
        target.x = -5

    box = RuntimeHelperBox(3)
    with pytest.raises(icontract.ViolationError):
        box.clobber()

    unit = parse_source_unit(
        "src/pkg/inv_helper.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            def _smash(obj: "HelperBox") -> None:
                obj.x = -5

            @icontract.invariant(lambda self: self.x > 0)
            class HelperBox:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def clobber(self) -> None:
                    _smash(self)
            """
        ),
    )
    rep = prove_workspace_contracts((unit,))
    assert not rep.all_callables_proved_deductively
    assert {r.symbol: r.status for r in rep.results}[
        "HelperBox"
    ] == ContractProofStatus.UNPROVED_OPAQUE


def test_r4_13_invariant_setattr_and_dunder_dict_fails_closed() -> None:
    """INV-413: setattr / object.__setattr__ / self.__dict__ mutations fail closed."""

    @icontract.invariant(lambda self: self.x > 0)
    class RuntimeSetattrBox:
        def __init__(self, x: int) -> None:
            self.x = x

        def clobber(self) -> None:
            self.x = -5

    box = RuntimeSetattrBox(3)
    with pytest.raises(icontract.ViolationError):
        box.clobber()

    unit = parse_source_unit(
        "src/pkg/inv_setattr.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            @icontract.invariant(lambda self: self.x > 0)
            class SetattrBox:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def clobber(self) -> None:
                    setattr(self, "x", -5)

            @icontract.invariant(lambda self: self.x > 0)
            class DictMutBox:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def clobber(self) -> None:
                    self.__dict__["x"] = -5
            """
        ),
    )
    rep = prove_workspace_contracts((unit,))
    by_sym = {r.symbol: r.status for r in rep.results}
    assert by_sym["SetattrBox"] == ContractProofStatus.UNPROVED_OPAQUE
    assert by_sym["DictMutBox"] == ContractProofStatus.UNPROVED_OPAQUE


def test_r4_14_icontract_dbc_inherited_contracts_discharged_or_opaque() -> None:
    """INV-414: icontract.DBC inherited postconditions and invariants are enforced by VCGen."""

    class RuntimeBaseVault(icontract.DBC):
        def __init__(self, reserve: int) -> None:
            self.reserve = reserve

        @icontract.ensure(lambda result: result >= 100)
        def floor_amount(self, x: int) -> int:
            return x + self.reserve

    class RuntimeBrokenVault(RuntimeBaseVault):
        def floor_amount(self, x: int) -> int:
            return x + (self.reserve * 0)

    with pytest.raises(icontract.ViolationError):
        RuntimeBrokenVault(100).floor_amount(1)

    unit = parse_source_unit(
        "src/pkg/dbc_inherit.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            class BaseVault(icontract.DBC):
                @icontract.ensure(lambda result: result >= 100)
                def floor_amount(self, x: PositiveInt) -> PositiveInt:
                    return x + 100

            class BrokenSubVault(BaseVault):
                def floor_amount(self, x: PositiveInt) -> PositiveInt:
                    return x

            class SoundSubVault(BaseVault):
                def floor_amount(self, x: PositiveInt) -> PositiveInt:
                    return x + 200

            @icontract.invariant(lambda self: self.x >= 10)
            class BaseInvBox(icontract.DBC):
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x + 10

            class BrokenSubInvBox(BaseInvBox):
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x
            """
        ),
    )
    rep = prove_workspace_contracts((unit,))
    by_sym = {r.symbol: r.status for r in rep.results}
    assert by_sym["BrokenSubVault.floor_amount"] == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["SoundSubVault.floor_amount"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert by_sym["BrokenSubInvBox"] == ContractProofStatus.COUNTEREXAMPLE_FOUND


def test_r4_15_no_overstated_universal_architect_scaling_claim() -> None:
    """INV-415: Docs must not claim Architect scaling degrades 'every model family and language'."""
    for rel, content in _all_doc_texts().items():
        low = content.lower()
        assert "every model family and language" not in low, f"{rel} overstates universal scaling"
        assert "violations across every language tested" not in low, (
            f"{rel} overstates language universality"
        )
        assert "degraded jbc compliance in every ecosystem tested" not in low, (
            f"{rel} overstates Wave 21A universality"
        )


def test_r4_16_oracle_seed_vs_stochastic_llm_trials_terminology() -> None:
    """INV-416: Docs distinguish seeded property oracles from stochastic LLM trials."""
    assert "deterministic seeds" not in (expand_dataset_for_trials.__doc__ or "").lower()
    for rel, content in _all_doc_texts().items():
        low = content.lower()
        assert "with deterministic seeds" not in low, (
            f"{rel} claims LLM builds use deterministic seeds"
        )
        assert "deterministic `--seed` and `--trials`" not in low, (
            f"{rel} conflates oracle seed with stochastic trials"
        )


@pytest.mark.anyio
async def test_r4_17_sdd_require_verify_prompt_and_validator_parity(tmp_path: Path) -> None:
    """INV-417: require_verify=True states mandatory rule in Stage 4 prompt and enforces retry."""
    py_case, _ = build_track4_benchmark_cases()[0]
    ws = provision_scratch_workspace(
        tmp_path, "sdd_req_verify_ws", py_case.package_name, REPO_ROOT, sync_venv=False
    ).resolved_path
    deps = default_harness_deps(
        tmp_path, jezz_root=REPO_ROOT, config=BenchmarkRunConfig(sync_workspace_venv=False)
    )

    calls = [0]

    def scripted_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls[0] += 1
        out_tool = info.output_tools[0].name
        if calls[0] == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=out_tool,
                        args={
                            "patches": [
                                {
                                    "file_path": f"src/{py_case.package_name}/mod.py",
                                    "source_code": "def ok() -> int:\n    return 1\n",
                                    "rationale": "implement mod",
                                }
                            ],
                            "completed_tasks_markdown": "- [x] 1.1 Implement mod\n",
                        },
                    )
                ]
            )
        if calls[0] == 2:
            prompt_blob = "\n".join(str(m) for m in messages).lower()
            assert "mandatory" in prompt_blob or "must call `verify_workspace_draft`" in prompt_blob
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="verify_workspace_draft",
                        args={
                            "patches": [
                                {
                                    "file_path": f"src/{py_case.package_name}/mod.py",
                                    "source_code": "def ok() -> int:\n    return 1\n",
                                    "rationale": "implement mod",
                                }
                            ]
                        },
                    )
                ]
            )
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=out_tool,
                    args={
                        "patches": [
                            {
                                "file_path": f"src/{py_case.package_name}/mod.py",
                                "source_code": "def ok() -> int:\n    return 1\n",
                                "rationale": "implement mod",
                            }
                        ],
                        "completed_tasks_markdown": "- [x] 1.1 Implement mod\n",
                    },
                )
            ]
        )

    req_agent: Agent[None, object] = build_sdd_implement_agent(
        FunctionModel(scripted_model),
        language=py_case.language,
        ws_dir=ws,
        gate_runner=deps.gate_runner,
        require_verify=True,
    )
    res = await req_agent.run("# spec.md\nSHALL\n#### Scenario: ok\n- [ ] 1.1 Implement mod\n")
    assert res.usage.tool_calls == 1
    assert calls[0] == 3

    def stubborn_model(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=info.output_tools[0].name,
                    args={
                        "patches": [
                            {
                                "file_path": f"src/{py_case.package_name}/mod.py",
                                "source_code": "def ok() -> int:\n    return 1\n",
                                "rationale": "implement mod",
                            }
                        ],
                        "completed_tasks_markdown": "- [x] 1.1 Implement mod\n",
                    },
                )
            ]
        )

    stubborn_agent = build_sdd_implement_agent(
        FunctionModel(stubborn_model),
        language=py_case.language,
        ws_dir=ws,
        gate_runner=deps.gate_runner,
        require_verify=True,
    )
    with pytest.raises(UnexpectedModelBehavior):
        await stubborn_agent.run("# spec.md\nSHALL\n")


@pytest.mark.anyio
async def test_r4_18_failed_arm_preserves_accumulated_token_telemetry(tmp_path: Path) -> None:
    """INV-418: Failed benchmark runs retain LLM tokens spent before retry exhaustion."""
    py_case, _ = build_track4_benchmark_cases()[0]

    def failing_sdd_model(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        out_name = info.output_tools[0].name
        usage = RequestUsage(input_tokens=10_000, output_tokens=2_000, cache_read_tokens=1_000)
        if out_name == "final_result":
            return ModelResponse(parts=[TextPart(content="not valid tool call")], usage=usage)
        return ModelResponse(parts=[TextPart(content="invalid output")], usage=usage)

    cfg = BenchmarkRunConfig(sync_workspace_venv=False, sdd_require_verify_tool=True)
    art_dir = ContainedPath.from_parts(tmp_path, "artifacts").resolved_path
    deps = default_harness_deps(tmp_path, jezz_root=REPO_ROOT, config=cfg, artifacts_dir=art_dir)
    outcome = await run_sdd_control_case(py_case, FunctionModel(failing_sdd_model), deps)
    assert outcome.completed_cleanly is False
    assert outcome.input_tokens >= 10_000
    assert outcome.output_tokens >= 2_000
    assert outcome.cache_read_tokens >= 1_000
    assert outcome.requests >= 1


def test_r4_19_empty_or_scaffold_only_workspace_fails_typecheck(tmp_path: Path) -> None:
    """INV-419: Scaffold-only workspaces without emitted implementation modules fail typecheck."""
    py_case, _ = build_track4_benchmark_cases()[0]
    ws = provision_scratch_workspace(
        tmp_path, "empty_py_ws", py_case.package_name, REPO_ROOT, sync_venv=True
    ).resolved_path
    uv_verdict = UvWorkspaceVerifier(timeout_sec=30.0).verify_workspace(ws, py_case)
    assert uv_verdict.src_typecheck_passed is False
    assert uv_verdict.mypy_strict_passed is False
    assert uv_verdict.self_tests_passed is False

    inproc_verdict = InProcessWorkspaceVerifier(assume_mypy_clean=True).verify_workspace(
        ws, py_case
    )
    assert inproc_verdict.src_typecheck_passed is False
    assert inproc_verdict.mypy_strict_passed is False

    outcome = grade_workspace_artifacts(
        ws,
        py_case,
        ArmExecutionMetrics(
            arm=BenchmarkArm.SDD_PROSE,
            completed_cleanly=False,
            sdd_markdown_valid=False,
            spec_review_lines=0,
            requests=3,
            tool_calls=0,
            input_tokens=15_000,
            output_tokens=3_000,
            wall_clock_sec=1.5,
            failure_note="failed",
        ),
        InProcessWorkspaceVerifier(assume_mypy_clean=True),
    )
    assert outcome.emitted_code_lines == 0
    assert outcome.oracle_verdict.src_typecheck_passed is False
    assert outcome.oracle_verdict.mypy_strict_passed is False

    w21d_py = json.loads(_read_repo_text("benchmarks/results/wave_21d_python.json"))
    for comp in w21d_py["comparisons"]:
        for row in comp["control_outcomes"]:
            if not row["completed_cleanly"] and row["emitted_code_lines"] <= 2:
                assert row["oracle_verdict"]["src_typecheck_passed"] is False
                assert row["oracle_verdict"]["mypy_strict_passed"] is False


def test_r4_20_docs_forbid_permanent_whole_class_closure_hyperbole() -> None:
    """INV-420: Docs must not claim bugs are 'closed permanently at the whole-class level'."""
    for rel, content in _all_doc_texts().items():
        low = content.lower()
        assert "closed permanently at the whole-class level" not in low, f"{rel} has hyperbole"
        assert "at the whole-bug-class level" not in low, f"{rel} has hyperbole"
        assert "never escape twice" not in low, f"{rel} has permanent-closure hyperbole"
        assert "entire language grammar" not in low, f"{rel} overstates static grammar closure"


def test_r4_21_full_branch_coverage_on_invariant_and_sdd_require_verify() -> None:
    """INV-421: Exercise all fail-closed @invariant branches and sound immutable @invariant."""
    unit = parse_source_unit(
        "src/pkg/inv_all_branches.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import PositiveInt

            def _opaque_fn(v: int) -> int:
                return int(str(v))

            @icontract.invariant(lambda self: self.x > 0)
            class NoInitInv:
                x: int = 5

            @icontract.invariant(lambda self: self.x > 0)
            class VarargInitInv:
                def __init__(self, *xs: int) -> None:
                    self.x = 1

            @icontract.invariant(lambda self: len(self.items) > 0)
            class UnmodeledParamInv:
                def __init__(self, items: list[int]) -> None:
                    self.items = items

            @icontract.invariant(lambda self: self.x > 0)
            class OpaqueRhsInv:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = _opaque_fn(x)

            @icontract.invariant(lambda self: _opaque_fn(self.x) > 0)
            class OpaquePredInv:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

            @icontract.invariant(lambda self: self.x > 0)
            class DirectMutInv:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def bump(self) -> None:
                    self.x += 1

            @icontract.invariant(lambda self: self.x > 0)
            class SoundImmutableInv:
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def read_x(self) -> int:
                    return self.x
            """
        ),
    )
    rep = prove_workspace_contracts((unit,))
    by_sym = {r.symbol: r.status for r in rep.results}
    for opaque_cls in (
        "NoInitInv",
        "VarargInitInv",
        "UnmodeledParamInv",
        "OpaqueRhsInv",
        "OpaquePredInv",
        "DirectMutInv",
    ):
        assert by_sym[opaque_cls] == ContractProofStatus.UNPROVED_OPAQUE
    assert by_sym["SoundImmutableInv"] == ContractProofStatus.PROVED_DEDUCTIVE


def test_r4_rt_01_smt_redteam_soundness() -> None:
    """Red-team SMT-1..SMT-6 & UnicodeAlphabetMap: close nested/reexport/meta/BoolOp/UF."""
    defs_u = parse_source_unit(
        "src/pkg/defs.py",
        textwrap.dedent(
            """\
            import icontract
            class SecretDBC(icontract.DBC):
                @icontract.ensure(lambda result: result > 0)
                def compute(self, x: int) -> int:
                    return 1
            Base = SecretDBC
            """
        ),
    )
    unrelated_u = parse_source_unit("src/pkg/other.py", "class Base:\n    pass\n")
    main_u = parse_source_unit(
        "src/pkg/main.py",
        textwrap.dedent(
            """\
            from typing import Final
            import icontract
            from jezz.guards import PositiveInt, jezz_callable
            from pkg.defs import Base as ReexportedBase

            LIMIT: Final[int] = -10
            META = {"metaclass": icontract.DBCMeta}

            class TopBase(icontract.DBC):
                @icontract.ensure(lambda result: result > 0)
                def f(self, x: int) -> int:
                    return 1

            class Ns:
                class TopBase:
                    pass

            class SubNested(TopBase):
                @icontract.ensure(lambda result: result < 0)
                def f(self, x: int) -> int:
                    return -1

            class SubReexport(ReexportedBase):
                @icontract.ensure(lambda result: result < 0)
                def compute(self, x: int) -> int:
                    return -1

            class MetaBase(**META):
                @icontract.ensure(lambda result: result > 0)
                def g(self, x: int) -> int:
                    return 1

            class SubMeta(MetaBase):
                @icontract.ensure(lambda result: result < 0)
                def g(self, x: int) -> int:
                    return -1

            @icontract.invariant(lambda self: self.x > 0)
            class ClsMutBox:
                @jezz_callable
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                @classmethod
                def make_bad(cls) -> "ClsMutBox":
                    b = cls(1)
                    b.x = -5
                    return b

            @icontract.invariant(lambda self: self.x > 0)
            class PeerMutBox:
                @jezz_callable
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def clobber(self, other: "PeerMutBox") -> int:
                    other.x = -5
                    return self.x

            @icontract.invariant(lambda self: self.x > 0 and LIMIT > 0)
            class ShadowBox:
                @jezz_callable
                def __init__(self, LIMIT: PositiveInt) -> None:
                    self.x = LIMIT

            @icontract.invariant(lambda self: self.x > 0)
            class NonSelfBox:
                @jezz_callable
                def __init__(self, x: PositiveInt) -> None:
                    self.x = x

                def read(this) -> int:
                    return this.x

            class PropCrash:
                @icontract.ensure(lambda result: result > 0)
                @property
                def val(self) -> int:
                    return 1

            class BaseWide(icontract.DBC):
                @icontract.require(lambda x: x >= -10)
                @icontract.ensure(lambda result: result > 0)
                def h(self, x: int) -> int:
                    return 1

            class SubNarrow(BaseWide):
                def h(self, x: PositiveInt) -> int:
                    return x

            @icontract.require(lambda a, b: a > 1 and b > 1)
            @icontract.ensure(lambda result: result == 1)
            def bad_boolop(a: int, b: int) -> int:
                return a and b

            _BAG: list[str] = ["a", "b"]
            def impure_next(k: str) -> str:
                return _BAG.pop()

            @icontract.ensure(lambda k, result: result == impure_next(k))
            def bad_uf(k: str) -> str:
                return impure_next(k)
            """
        ),
    )
    rep = prove_workspace_contracts((defs_u, unrelated_u, main_u))
    by_sym = {r.symbol: r.status for r in rep.results}
    for sym in (
        "SubNested.f",
        "SubReexport.compute",
        "SubMeta.g",
        "ClsMutBox",
        "PeerMutBox",
        "ShadowBox",
        "NonSelfBox",
        "PropCrash.val",
        "SubNarrow.h",
        "bad_boolop",
        "bad_uf",
    ):
        assert by_sym[sym] != ContractProofStatus.PROVED_DEDUCTIVE, f"{sym} was unsoundly proved!"

    # UnicodeAlphabetMap overflow (>32,769 landmarks + gaps) and high-offset witness decoding
    dense_astral = "".join(chr(0x30000 + 2 * i) for i in range(33_000))
    with pytest.raises(ValueError, match="Plane-2"):
        build_unicode_alphabet_map((dense_astral,), ())
    umap = build_unicode_alphabet_map((), (r"^[\U00030000-\U00040000]+$",))
    assert umap is not None
    decoded = decode_z3_smtlib_str(chr(umap.fwd[0x30000] + 100), umap=umap)
    assert ord(decoded) >= 0x30000


def test_r4_rt_02_sec_001_redteam_bypasses() -> None:
    """Red-team SEC-1..SEC-7: wrapper dynamic env, dynamic shell argv, methodcaller, shorthand."""
    py_u = parse_source_unit(
        "src/pkg/rt_sec.py",
        textwrap.dedent(
            """\
            import operator, os, pickle, runpy, sqlite3, subprocess

            def f(
                cmd: str, v: str, flag: str, argv: list[str], data: bytes, db: sqlite3.Cursor
            ) -> None:
                subprocess.run(["env", f"K={v}", "sh", "-c", cmd], timeout=5)
                subprocess.run(["env", "-S", cmd], timeout=5)
                subprocess.run(["bash", *argv], timeout=5)
                subprocess.run(["python3", f"-c{cmd}"], timeout=5)
                operator.methodcaller("system", cmd)(os)
                (fn := eval)(cmd)
                a = b = os.system
                b(cmd)
                [p] = [pickle.loads]
                p(data)
                {"k": eval}["k"](cmd)
                runpy.run_path(cmd)
                db.execute(sql=f"SELECT * FROM t WHERE x = {v}")
                use_sh = False
                use_sh |= True
                subprocess.run(cmd, shell=use_sh, timeout=5)
            """
        ),
    )
    assert len(check_sec_001(py_u)) >= 12

    ts_u = parse_typescript_unit(
        "src/rt_sec.ts",
        textwrap.dedent(
            """\
            import { spawnSync } from "node:child_process";
            export async function runTs(cmd: string, v: string): Promise<void> {
              const shell = true;
              spawnSync(cmd, [], { shell, timeout: 1000 });
              spawnSync("env", [`K=${v}`, "sh", "-c", cmd], { timeout: 1000 });
              spawnSync("sh", ["-c", cmd].slice(), { timeout: 1000 });
              const { exec } = await import("node:child_process");
              exec(cmd);
              let dynEval: (s: string) => unknown;
              dynEval = eval;
              dynEval(cmd);
              const re = /abc/;
              re.exec(`${v}_ok`);
            }
            """
        ),
    )
    assert len([h for h in ts_u.hazards if h.code_id == "JBC-SEC-001"]) == 6

    go_u = parse_go_unit(
        "runner/rt_sec.go",
        textwrap.dedent(
            """\
            package runner
            import (
                "context"
                "fmt"
                "os/exec"
            )
            func RunGo(ctx context.Context, cmd string, v string) error {
                c1 := exec.CommandContext(ctx, "env", fmt.Sprintf("K=%s", v), "sh", "-c", cmd)
                c2 := exec.CommandContext(ctx, "/bin/sh")
                c2.Args = []string{"sh", "-c", cmd}
                var run = exec.CommandContext
                c3 := run(ctx, "sh", "-c", cmd)
                if c1 == nil || c2 == nil || c3 == nil {
                    return nil
                }
                return nil
            }
            """
        ),
    )
    assert len([h for h in go_u.hazards if h.code_id == "JBC-SEC-001"]) == 5

    rs_u = parse_rust_unit(
        "src/rt_sec.rs",
        textwrap.dedent(
            """\
            use std::process::Command;
            type Proc = std::process::Command;
            pub fn run_rs(cmd: &str, v: &str) {
                let _ = Command::new("env")
                    .arg(format!("K={v}"))
                    .arg("sh")
                    .arg("-c")
                    .arg(cmd)
                    .status();
                let mut split_c;
                split_c = Command::new("sh");
                let _ = split_c.arg("-c").arg(cmd).status();
                let _ = Proc::new("sh").arg("-c").arg(cmd).status();
            }
            """
        ),
    )
    assert len([h for h in rs_u.hazards if h.code_id == "JBC-SEC-001"]) == 3


def test_r4_rt_03_flt_003_redteam_bypasses() -> None:
    """Red-team FLT-1..FLT-4: Go/Rust/TS/Python unbounded subprocess waits & TS opts variable."""
    py_u = parse_source_unit(
        "src/pkg/rt_flt.py",
        textwrap.dedent(
            """\
            import os, subprocess
            from asyncio import create_subprocess_exec

            NO_LIMIT = None

            async def f(pid: int) -> None:
                with subprocess.Popen(["sleep", "999"]) as proc:
                    _ = proc.pid
                subprocess.run(["sleep", "999"], timeout=NO_LIMIT)
                os.spawnvp(os.P_WAIT, "sleep", ["sleep", "999"])
                os.waitpid(pid, 0)
                ap = await create_subprocess_exec("sleep", "999")
                await ap.wait()
            """
        ),
    )
    assert len(check_flt_003(py_u)) >= 5

    ts_u = parse_typescript_unit(
        "src/rt_flt.ts",
        textwrap.dedent(
            """\
            import { execFileSync, spawnSync } from "node:child_process";
            export function runFlt(): void {
              execFileSync("sleep", ["999"]);
              spawnSync("git", ["config", "http.timeout"]);
              spawnSync("sleep", ["999"], { timeout: undefined });
              spawnSync("sleep", ["999"], { timeout: 0 });
              const safeOpts = { timeout: 5000 };
              spawnSync("ls", [], safeOpts);
            }
            """
        ),
    )
    assert len([h for h in ts_u.hazards if h.code_id == "JBC-FLT-003"]) == 4

    go_u = parse_go_unit(
        "runner/rt_flt.go",
        textwrap.dedent(
            """\
            package runner
            import (
                "context"
                "os/exec"
            )
            func RunFlt(boundedCtx context.Context) error {
                c1 := exec.Command("sleep", "999")
                c2 := exec.CommandContext(context.Background(), "sleep", "999")
                c3 := exec.CommandContext(boundedCtx, "ls")
                if c1 == nil || c2 == nil || c3 == nil {
                    return nil
                }
                return nil
            }
            """
        ),
    )
    assert len([h for h in go_u.hazards if h.code_id == "JBC-FLT-003"]) == 2

    rs_u = parse_rust_unit(
        "src/rt_flt.rs",
        textwrap.dedent(
            """\
            use std::process::Command;
            pub fn run_flt() {
                let _ = Command::new("sleep").arg("999").status();
            }
            """
        ),
    )
    assert len([h for h in rs_u.hazards if h.code_id == "JBC-FLT-003"]) == 1


def test_r4_rt_04_residual_redteam_round2_closure() -> None:
    """Red-team Round 2: close __dict__, SimpleQueue UF, dup class, split Path+Args, & chain_top."""
    smt_defs = parse_source_unit(
        "src/pkg/redefs.py",
        textwrap.dedent(
            """\
            import icontract
            class Decoy:
                pass
            class SecretDBC(icontract.DBC):
                @icontract.ensure(lambda result: result > 0)
                def compute(self, x: int) -> int:
                    return 1
            Base = Decoy
            Base = SecretDBC
            """
        ),
    )
    smt_u = parse_source_unit(
        "src/pkg/rt_r2_smt.py",
        textwrap.dedent(
            """\
            import functools, icontract, queue
            from pkg.redefs import Base

            class SubReassigned(Base):
                @icontract.ensure(lambda result: result == -1)
                def compute(self, x: int) -> int:
                    return -1

            class DupBase(icontract.DBC):
                @icontract.ensure(lambda result: result > 0)
                def compute(self, x: int) -> int:
                    return 1

            class SubDup(DupBase):
                @icontract.ensure(lambda result: result == -1)
                def compute(self, x: int) -> int:
                    return -1

            class DupBase:
                pass

            @icontract.invariant(lambda self: self.x > 0)
            class DictClobberBox:
                def __init__(self, x: int) -> None:
                    if x <= 0:
                        raise ValueError("pos")
                    self.x = x
                def clobber(self, other: "DictClobberBox") -> int:
                    other.__dict__.update(x=-5)
                    return self.x

            class BadDecorators:
                @icontract.ensure(lambda result: result > 0)
                @classmethod
                def cm(cls) -> int:
                    return 1

                @icontract.ensure(lambda result: result > 0)
                @functools.cached_property
                def cp(self) -> int:
                    return 1

            _Q: queue.SimpleQueue[str] = queue.SimpleQueue()

            def next_q(k: str) -> str:
                return _Q.get()

            @icontract.ensure(lambda k, result: result == next_q(k))
            def take_q(k: str) -> str:
                return next_q(k)
            """
        ),
    )
    rep = prove_workspace_contracts((smt_defs, smt_u))
    by_sym = {r.symbol: r.status for r in rep.results}
    for sym in (
        "SubReassigned.compute",
        "SubDup.compute",
        "DictClobberBox",
        "BadDecorators.cm",
        "BadDecorators.cp",
        "take_q",
    ):
        assert by_sym[sym] == ContractProofStatus.UNPROVED_OPAQUE, sym

    py_sec = parse_source_unit(
        "src/pkg/rt_r2_sec.py",
        textwrap.dedent(
            """\
            import runpy, subprocess
            from contextlib import nullcontext
            from os import system

            def f(code: str, cmd: str, mod: str) -> None:
                subprocess.run(["python3", "-u", f"-c{code}"], timeout=5)
                subprocess.run(["npx", f"--call={cmd}"], timeout=5)
                subprocess.run(["busybox", cmd], timeout=5)
                subprocess.run(["python3", "-u", "script.py", cmd], timeout=5)
                d = {"k": eval}
                d["k"](code)
                vars()["system"](cmd)
                runpy.run_module(mod)
                use_shell = False
                with nullcontext(True) as use_shell:
                    subprocess.run(cmd, shell=use_shell, timeout=5)
            """
        ),
    )
    assert len(check_sec_001(py_sec)) == 9

    py_flt = parse_source_unit(
        "src/pkg/rt_r2_flt.py",
        textwrap.dedent(
            """\
            import asyncio, contextlib, math, subprocess

            INF = math.inf
            T = INF

            async def g() -> None:
                with (p := subprocess.Popen(["sleep", "999"])):
                    _ = p.pid
                with contextlib.ExitStack() as st:
                    st.enter_context(subprocess.Popen(["sleep", "999"]))
                subprocess.run(["sleep", "999"], timeout=T)
                ap = await asyncio.create_subprocess_exec("sleep", "999")
                await asyncio.wait_for(ap.wait(), timeout=None)
            """
        ),
    )
    assert len(check_flt_003(py_flt)) >= 4

    ts_u = parse_typescript_unit(
        "src/rt_r2.ts",
        textwrap.dedent(
            """\
            import { execFile, spawnSync } from "node:child_process";
            import { promisify } from "node:util";
            export async function runR2(cmd: string, code: string): Promise<void> {
              let ex: any;
              ({ exec: ex } = await import("node:child_process"));
              ex(cmd);
              Bun.spawn(["sh", "-c", cmd]);
              new Deno.Command("sh", { args: ["-c", cmd] });
              (() => {}).constructor(code)();
              const z = 0;
              spawnSync("sleep", ["999"], { timeout: -1 });
              spawnSync("sleep", ["999"], { timeout: z });
              const pExec = promisify(execFile);
              await pExec("sleep", ["999"]);
              const fInit = { signal: AbortSignal.timeout(5000) };
              await fetch(new URL("https://example.com"), fInit);
            }
            """
        ),
    )
    assert len([h for h in ts_u.hazards if h.code_id == "JBC-SEC-001"]) == 5
    assert len([h for h in ts_u.hazards if h.code_id == "JBC-FLT-003"]) == 3

    go_u = parse_go_unit(
        "runner/rt_r2.go",
        textwrap.dedent(
            """\
            package runner
            import (
                "context"
                "os/exec"
            )
            func RunGoR2(u string) error {
                ctx := context.Background()
                cmd := exec.CommandContext(ctx, "/bin/sh")
                cmd.Args = []string{"worker", "-c", u}
                raw := &exec.Cmd{Path: "/usr/bin/sleep", Args: []string{"sleep", "999"}}
                err := raw.Run()
                if cmd == nil {
                    return err
                }
                return err
            }
            """
        ),
    )
    assert len([h for h in go_u.hazards if h.code_id == "JBC-SEC-001"]) == 1
    assert len([h for h in go_u.hazards if h.code_id == "JBC-FLT-003"]) == 2

    rs_u = parse_rust_unit(
        "src/rt_r2.rs",
        textwrap.dedent(
            """\
            use std::process::Command;
            pub fn run_rs_r2() -> std::io::Result<()> {
                // wait_timeout(5) in comment must not suppress FLT-003
                let mut cmd = Command::new("sleep").arg("999");
                let _ = cmd.status()?;
                let mut child = Command::new("sleep").spawn()?;
                let _ = child.wait()?;
                Ok(())
            }
            """
        ),
    )
    assert len([h for h in rs_u.hazards if h.code_id == "JBC-FLT-003"]) == 2
