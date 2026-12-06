"""Round 6 Wave 2A: JBC-SEC-001 callable sinks, loaders, argv '--', and [sec_001] allowlists."""

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from jezz.codes import (
    BuildingInspector,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
)
from jezz.codes.dep_graph import has_shell_exec_vector
from jezz.codes.rules_sec_obs import check_sec_001


def _py_sec001_count(source: str, file_path: str = "src/pkg/service.py") -> int:
    unit = parse_source_unit(file_path, source)
    return len(check_sec_001(unit))


@pytest.mark.parametrize(
    "snippet",
    [
        (
            "import os, threading\ndef f(c: str) -> None:\n"
            "    threading.Thread(target=os.system, args=(c,)).start()\n"
        ),
        (
            "import subprocess, threading\ndef f(a: list[str]) -> None:\n"
            "    threading.Timer(0.1, subprocess.run, args=(a,)).start()\n"
        ),
        (
            "import subprocess\nfrom concurrent.futures import ThreadPoolExecutor\n"
            "def f(a: list[str]) -> None:\n"
            "    ThreadPoolExecutor(max_workers=1).submit(subprocess.run, a)\n"
        ),
        (
            "import asyncio\nasync def f(s: str) -> object:\n"
            "    return await asyncio.to_thread(eval, s)\n"
        ),
        (
            "import asyncio, os\nasync def f(c: str) -> object:\n"
            "    loop = asyncio.get_running_loop()\n"
            "    return await loop.run_in_executor(None, os.system, c)\n"
        ),
        (
            "import os, sched\ndef f(c: str) -> None:\n"
            "    sched.scheduler().enter(0, 1, os.system, argument=(c,))\n"
        ),
        "import atexit, os\ndef f(c: str) -> None:\n    atexit.register(os.system, c)\n",
        "import operator\ndef f(s: str) -> object:\n    return operator.call(eval, s)\n",
        "def f(items: list[str]) -> list[object]:\n    return list(map(eval, items))\n",
        (
            "import subprocess\ndef f(a: list[str]) -> None:\n"
            "    runner = subprocess.run\n    runner(a, timeout=5)\n"
        ),
    ],
)
def test_inv_0603_python_first_class_sink_references_blocked(snippet: str) -> None:
    """INV-0603: Passing execution/deserialization sinks as callables emits JBC-SEC-001."""
    assert _py_sec001_count(snippet) >= 1


def test_inv_0603_safe_functools_partial_still_allowed() -> None:
    """Verified functools.partial over static safe argv remains permitted."""
    src = (
        "import functools, subprocess\n"
        "def f() -> None:\n"
        "    fn = functools.partial(subprocess.run, ['git', 'status'], timeout=5)\n"
        "    fn()\n"
    )
    assert _py_sec001_count(src) == 0


def test_inv_0603_polyglot_first_class_sink_references_blocked() -> None:
    """INV-0603: TypeScript, Go, and Rust non-callee sink references emit JBC-SEC-001."""
    ts_timer = parse_typescript_unit(
        "src/runner.ts",
        "export function run(code: string): void { setTimeout(eval, 0, code); }\n",
    )
    assert any(h.code_id == "JBC-SEC-001" for h in ts_timer.hazards)

    ts_map = parse_typescript_unit(
        "src/batch.ts",
        "import { execSync } from 'node:child_process';\n"
        "export function runAll(cmds: string[]): Buffer[] { return cmds.map(execSync); }\n",
    )
    assert any(h.code_id == "JBC-SEC-001" for h in ts_map.hazards)

    go_unit = parse_go_unit(
        "internal/runner/exec.go",
        'package runner\nimport "os/exec"\nfunc Bind() any { fn := exec.Command; return fn }\n',
    )
    assert any(h.code_id == "JBC-SEC-001" for h in go_unit.hazards)

    rs_unit = parse_rust_unit(
        "src/runner.rs",
        "use std::process::Command;\n"
        "pub fn build(xs: &[&str]) -> usize { xs.iter().map(Command::new).count() }\n",
    )
    assert any(h.code_id == "JBC-SEC-001" for h in rs_unit.hazards)


@pytest.mark.parametrize(
    "snippet",
    [
        "import pdb\ndef f(s: str) -> None:\n    pdb.Pdb().run(s)\n",
        "import cProfile\ndef f(s: str) -> None:\n    cProfile.Profile().run(s)\n",
        "import profile\ndef f(s: str) -> None:\n    profile.Profile().runctx(s, {}, {})\n",
        "import trace\ndef f(s: str) -> None:\n    trace.Trace().run(s)\n",
        "import tkinter\ndef f(s: str) -> str:\n    return tkinter.Tcl().eval(s)\n",
        "import code\nclass SubInterp(code.InteractiveInterpreter):\n    pass\n",
        "import importlib.util\ndef f(p: str) -> object:\n"
        "    spec = importlib.util.spec_from_file_location('plug', p)\n"
        "    return spec\n",
        "import importlib.util\ndef f(spec: object, mod: object) -> None:\n"
        "    spec.loader.exec_module(mod)\n",
        "import importlib.machinery\ndef f(p: str) -> object:\n"
        "    return importlib.machinery.FileFinder(p)\n",
        "import importlib.machinery\ndef f(p: str) -> object:\n"
        "    return importlib.machinery.PathFinder.find_spec('m', [p])\n",
        "import zipimport\ndef f(p: str) -> object:\n    return zipimport.zipimporter(p)\n",
        "def f(factory: object) -> object:\n    return factory().load_module('m')\n",
        "import torch\ndef f(p: str) -> object:\n    return torch.load(p)\n",
        "import joblib\ndef f(p: str) -> object:\n    return joblib.load(p)\n",
        "import pandas as pd\ndef f(p: str) -> object:\n    return pd.read_pickle(p)\n",
        "import numpy as np\ndef f(p: str) -> object:\n    return np.load(p, allow_pickle=True)\n",
        "from ruamel.yaml import YAML\ndef f() -> object:\n    return YAML(typ='unsafe')\n",
        "from ruamel.yaml import YAML\ndef f() -> object:\n    return YAML()\n",
        "import jsonpickle\ndef f(s: str) -> object:\n    return jsonpickle.loads(s)\n",
        "import dill\ndef f(p: str) -> None:\n    dill.load_session(p)\n",
        "from mako.template import Template\ndef f(s: str) -> object:\n    return Template(s)\n",
        "import keras\ndef f(p: str) -> object:\n"
        "    return keras.models.load_model(p, safe_mode=False)\n",
    ],
)
def test_inv_0604_object_methods_pep451_and_third_party_loaders_blocked(snippet: str) -> None:
    """INV-0604: Stdlib object-method exec, PEP 451 loaders, and unsafe ML loaders fail closed."""
    assert _py_sec001_count(snippet) >= 1


@pytest.mark.parametrize(
    "safe_snippet",
    [
        "import torch\ndef f(p: str) -> object:\n    return torch.load(p, weights_only=True)\n",
        "import numpy as np\ndef f(p: str) -> object:\n    return np.load(p)\n",
        "import numpy as np\ndef f(p: str) -> object:\n    return np.load(p, allow_pickle=False)\n",
        "from ruamel.yaml import YAML\ndef f() -> object:\n    return YAML(typ='safe')\n",
        "import keras\ndef f(p: str) -> object:\n    return keras.models.load_model(p)\n",
    ],
)
def test_inv_0604_safe_constrained_ml_loaders_allowed(safe_snippet: str) -> None:
    """Safe loader modes (weights_only=True, allow_pickle=False, typ='safe') pass SEC-001."""
    assert _py_sec001_count(safe_snippet) == 0


@pytest.mark.parametrize(
    "unsafe_tokens",
    [
        ["git", "clone", None],
        ["git", "diff", None],
        ["cargo", "test", None],
        ["go", "test", None],
        ["npm", "install", None],
        ["python3", "-m", "pytest", None],
        ["ruff", "check", None],
        ["ffmpeg", "-y", "-i", None, None],
        ["docker", "inspect", "--", None],
    ],
)
def test_inv_0605_unguarded_dynamic_argv_prior_to_double_dash_rejected(
    unsafe_tokens: list[str | None],
) -> None:
    """INV-0605: Dynamic operands prior to '--' or for unconfigured binaries fail closed."""
    assert has_shell_exec_vector(unsafe_tokens) is True


@pytest.mark.parametrize(
    "safe_tokens",
    [
        ["git", "clone", "--", None],
        ["git", "diff", "--end-of-options", None, "--"],
        ["git", "commit", "-m", None],
        ["cargo", "test", "-p", None],
        ["cargo", "test", "--", None],
        ["go", "test", "./..."],
        ["npm", "install", "--", None],
        ["python3", "-m", "pytest", "--", None],
        ["ruff", "check", "--", None],
    ],
)
def test_inv_0605_option_terminated_or_value_bound_argv_allowed(
    safe_tokens: list[str | None],
) -> None:
    """INV-0605: Option terminators ('--' / '--end-of-options') and value flags pass."""
    assert has_shell_exec_vector(safe_tokens) is False


@settings(max_examples=25, deadline=None)
@given(
    sub=st.sampled_from(("clone", "diff", "log", "fetch", "pull")),
)
def test_inv_0605_property_git_unguarded_positional_vs_double_dash(sub: str) -> None:
    """Property: git subcommands reject bare None operand and accept '--' terminated operand."""
    assert has_shell_exec_vector(["git", sub, None]) is True
    assert has_shell_exec_vector(["git", sub, "--", None]) is False


def test_f1_6_src_ab_test_and_conftest_enforce_sec001() -> None:
    """F1.6: Production modules named ab_test.py or conftest.py under src/ enforce SEC-001."""
    src = (
        "import subprocess\ndef run(argv: list[str]) -> None:\n"
        "    subprocess.run(argv, timeout=5)\n"
    )
    assert _py_sec001_count(src, "src/pkg/ab_test.py") == 1
    assert _py_sec001_count(src, "src/pkg/conftest.py") == 1


def test_f4_1_workspace_sec001_allowed_binaries_policy_wiring(tmp_path: Path) -> None:
    """F4.1: BuildingInspector.from_workspace wires [sec_001.allowed_binaries] from jezz.toml."""
    media_src = (
        "import subprocess\n"
        "from jezz.guards import IdentifierStr, jezz_callable\n\n"
        "@jezz_callable\n"
        "def transcode(inp: IdentifierStr, out: IdentifierStr, cid: IdentifierStr) -> None:\n"
        "    subprocess.run(['ffmpeg', '-y', '-i', inp, out], check=False, timeout=30)\n"
        "    subprocess.run(['docker', 'inspect', '--', cid], check=False, timeout=30)\n"
    )
    unit = parse_source_unit("src/media/transcode.py", media_src)
    default_inspector = BuildingInspector.from_workspace(tmp_path)
    default_report = default_inspector.inspect_rough_in((unit,))
    sec_hits = [f for f in default_report.unwaived_violations() if f.code_id == "JBC-SEC-001"]
    assert len(sec_hits) == 2

    jezz_toml = tmp_path / "jezz.toml"
    jezz_toml.write_text(
        "[sec_001.allowed_binaries.ffmpeg]\n"
        'allowed_flags = ["-y", "-i"]\n'
        'value_flags = ["-i"]\n'
        "require_double_dash = false\n\n"
        "[sec_001.allowed_binaries.docker]\n"
        'allowed_subcommands = ["inspect"]\n'
        'allowed_flags = ["--format"]\n'
        'value_flags = ["--format"]\n'
        "require_double_dash = true\n",
        encoding="utf-8",
    )
    configured_inspector = BuildingInspector.from_workspace(tmp_path)
    configured_report = configured_inspector.inspect_rough_in((unit,))
    sec_after = [f for f in configured_report.unwaived_violations() if f.code_id == "JBC-SEC-001"]
    assert sec_after == []

    jezz_toml.write_text(
        '[sec_001.allowed_binaries.bash]\nallowed_flags = ["-l"]\n', encoding="utf-8"
    )
    with pytest.raises(ValidationError):
        BuildingInspector.from_workspace(tmp_path)


def test_inv_0611_deep_rust_cst_and_long_argv_budgets_and_test_sink_refs() -> None:
    """INV-0611: Deep Rust CSTs (>32 levels) and long argv lists never raise BudgetExceededError."""
    nested_open = "{ if flag " * 40
    nested_close = " }" * 40
    chained_args = "".join('.arg("--stat")' for _ in range(50))
    deep_rs = (
        "use std::process::Command;\n"
        f"pub fn deep(flag: bool) -> i32 {{ let mut x = 1; "
        f"{nested_open}{{ x += 1; }}{nested_close}\n"
        f'    let _ = Command::new("git"){chained_args}; x }}\n'
    )
    rs_unit = parse_rust_unit("src/deep_parser.rs", deep_rs)
    assert rs_unit.file_path == "src/deep_parser.rs"

    long_git_argv = ["git", *(["--no-pager"] * 90), "status", "--", *(["path.py"] * 90)]
    assert has_shell_exec_vector(long_git_argv) is False

    rs_test = parse_rust_unit(
        "tests/sink_test.rs",
        "use std::process::Command;\nfn t() { let f = Command::new; let _ = f; }\n",
    )
    ts_test = parse_typescript_unit(
        "tests/sink.test.ts",
        'import { exec } from "node:child_process";\nconst f = exec;\nconsole.info(f);\n',
    )
    go_test = parse_go_unit(
        "tests/sink_test.go",
        'package p\nimport "os/exec"\nfunc T() { f := exec.Command; _ = f }\n',
    )
    assert any(h.code_id == "JBC-SEC-001" for h in rs_test.hazards)
    assert any(h.code_id == "JBC-SEC-001" for h in ts_test.hazards)
    assert any(h.code_id == "JBC-SEC-001" for h in go_test.hazards)
