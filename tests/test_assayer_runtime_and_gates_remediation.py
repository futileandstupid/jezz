"""Statutory regression and property tests closing Assayer Lens 3 & 4 runtime/gate findings."""

import asyncio
import contextlib
import os
import resource
import stat
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import jezz.agents as agents_pkg
from jezz.agents.agy_model import SubprocessAntigravityRunner
from jezz.agents.polyglot_gates import (
    PolyglotSubprocessGateRunner,
    TypeScriptSubprocessGateRunner,
)
from jezz.agents.routing import JezzGatesConfig, discover_gates_config
from jezz.agents.schemas import FilePatchArtifact
from jezz.agents.workspace import (
    InProcessGateRunner,
    UvSubprocessGateRunner,
    WorkspaceSandbox,
    verify_runtime_importable_patches,
)
from jezz.codes import parse_typescript_unit
from jezz.codes.inspector import BuildingInspector, ManifestDependencies, load_workspace_units
from jezz.codes.permits import GateKind, OccupancyRuling
from jezz.codes.rules.vrf import check_vrf_006
from jezz.guards import ContainedPath, LoopBudget


def _write_rel(root: Path, rel: str, text: str) -> Path:
    cp = ContainedPath.from_parts(root, rel)
    cp.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    cp.resolved_path.write_text(text, encoding="utf-8")
    return cp.resolved_path


def test_verify_runtime_importable_patches_preserves_host_modules_and_rollback_dirs(
    tmp_path: Path,
) -> None:
    """INV-301 (FND-FLT-001): isolated overlay import preserves host sys.modules & prunes dirs."""
    ws_before = sys.modules["jezz.agents.workspace"].WorkspaceSandbox
    _write_rel(tmp_path, "src/jezz/__init__.py", '"""Pkg."""\n')
    sb = WorkspaceSandbox(
        tmp_path,
        frozenset({"src/jezz/temp_mod.py", "src/newpkg/sub/mod.py"}),
    )

    clean_patch = FilePatchArtifact(
        file_path="src/jezz/temp_mod.py",
        source_code=(
            '"""Temp."""\n'
            "import sys\n"
            'assert "pydantic_ai" not in sys.modules, "child worker eagerly loaded pydantic_ai"\n'
            'assert "z3" not in sys.modules, "child worker eagerly loaded z3"\n'
            "VALUE: int = 1\n"
        ),
        rationale="probe lean isolated import",
    )
    assert verify_runtime_importable_patches(sb, (clean_patch,)) is None
    assert sys.modules["jezz.agents.workspace"].WorkspaceSandbox is ws_before
    assert "jezz.temp_mod" not in sys.modules
    assert len(TypeScriptSubprocessGateRunner().run_gates(sb, ())) == 2

    exit_patch = FilePatchArtifact(
        file_path="src/jezz/temp_mod.py",
        source_code='"""Exit probe."""\nimport sys\nsys.exit(9)\n',
        rationale="probe import-time SystemExit containment",
    )
    exit_err = verify_runtime_importable_patches(sb, (exit_patch,))
    assert exit_err is not None
    assert "SystemExit" in exit_err

    sb.create_checkpoint("cp0")
    sb.write_authorized_file("src/newpkg/sub/mod.py", '"""Created."""\nX: int = 1\n')
    assert ContainedPath.from_parts(tmp_path, "src/newpkg/sub").resolved_path.is_dir()
    sb.restore_checkpoint("cp0")
    assert not ContainedPath.from_parts(tmp_path, "src/newpkg/sub").resolved_path.exists()
    assert not ContainedPath.from_parts(tmp_path, "src/newpkg").resolved_path.exists()
    assert ContainedPath.from_parts(tmp_path, "src/jezz").resolved_path.is_dir()


_BROKEN_CALC_PY = '''\
"""Broken sample module with static type defect and wrong return value."""

import icontract

from jezz.guards import NonNegativeInt, jezz_callable


@icontract.require(lambda x, y: x >= 0 and y >= 0)
@icontract.ensure(lambda x, y, result: result == x + y)
@jezz_callable
def add_checked(x: NonNegativeInt, y: NonNegativeInt) -> NonNegativeInt:
    """Deliberately mistyped assignment and wrong arithmetic."""
    broken: NonNegativeInt = "not_an_int"
    _ = broken
    return x + y + 100
'''

_FAILING_TEST_PY = '''\
"""Failing and property test suite."""

from hypothesis import given
from hypothesis import strategies as st

from sample_pkg.calc import add_checked


def test_add_checked_fails() -> None:
    """Deterministically falsified test."""
    assert add_checked(2, 3) == 5


@given(st.integers(min_value=0, max_value=20), st.integers(min_value=0, max_value=20))
def test_add_prop(a: int, b: int) -> None:
    """Property check."""
    assert add_checked(a, b) == a + b
'''


def _self_ru_maxrss_kb() -> int:
    raw = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return max(1, raw // 1024) if sys.platform == "darwin" else max(1, raw)


def _ensure_parent_hiwater_rss_kb() -> int:
    curr_kb = _self_ru_maxrss_kb()
    if curr_kb < 184_320:
        buf = bytearray(160 * 1024 * 1024)
        for idx in range(0, len(buf), 65_536):
            buf[idx] = 1
        assert buf[0] == 1
        del buf
    return _self_ru_maxrss_kb()


def _assert_ts_trampoline_gates(tmp_path: Path) -> None:
    ts_ws = ContainedPath.from_parts(tmp_path, "ts_trampoline_ws").resolved_path
    _write_rel(ts_ws, "package.json", '{"name": "demo-ts", "version": "1.0.0"}\n')
    ts_src = "export const ok: number = 1;\n"
    _write_rel(ts_ws, "src/app.test.ts", ts_src)
    v_sh = _write_rel(ts_ws, "node_modules/.bin/vitest", "#!/bin/sh\necho '1 passed'\n")
    t_sh = _write_rel(ts_ws, "node_modules/.bin/tsc", "#!/bin/sh\nexit 0\n")
    v_sh.chmod(0o755)
    t_sh.chmod(0o755)
    ts_unit = parse_typescript_unit("src/app.test.ts", ts_src)
    ts_sb = WorkspaceSandbox(ts_ws, frozenset({"src/app.test.ts"}))
    ts_atts = TypeScriptSubprocessGateRunner(timeout_sec=10.0).run_gates(ts_sb, (ts_unit,))
    assert len(ts_atts) == 2
    assert all(a.passed for a in ts_atts)
    assert JezzGatesConfig().max_memory_kb == 524_288
    assert JezzGatesConfig(max_memory_kb=1_572_864).max_memory_kb == 1_572_864
    repo_cfg = discover_gates_config((Path(__file__).resolve().parents[1],))
    assert repo_cfg is not None
    assert repo_cfg.max_memory_kb == 1_572_864
    poly_atts = PolyglotSubprocessGateRunner(
        timeout_sec=10.0,
        max_memory_kb=1_572_864,
    ).run_gates(ts_sb, (ts_unit,))
    assert len(poly_atts) == 2
    assert all(a.max_memory_kb == 1_572_864 for a in poly_atts)


def test_gate_runners_reject_unbacked_fabrication_and_measure_child_rss(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-302 (FND-CLM-001): InProcessGateRunner rejects broken code & subprocess measures RSS."""
    ws_broken = ContainedPath.from_parts(tmp_path, "broken_ws").resolved_path
    _write_rel(ws_broken, "src/sample_pkg/__init__.py", '"""Sample package."""\n')
    _write_rel(ws_broken, "src/sample_pkg/calc.py", _BROKEN_CALC_PY)
    _write_rel(ws_broken, "tests/test_calc.py", _FAILING_TEST_PY)

    units = load_workspace_units(ws_broken)
    sb = WorkspaceSandbox(
        ws_broken,
        frozenset({"src/sample_pkg/calc.py", "tests/test_calc.py"}),
    )
    atts = InProcessGateRunner().run_gates(sb, units)
    by_kind = {att.gate_kind: att for att in atts}
    assert by_kind[GateKind.DYNAMIC_SUITE].passed is False
    assert by_kind[GateKind.STATIC_TYPES].passed is False

    inspector = BuildingInspector(
        ManifestDependencies(
            runtime_roots=frozenset({"icontract", "jezz"}),
            dev_roots=frozenset({"pytest", "hypothesis"}),
            workspace_roots=frozenset({"sample_pkg"}),
        )
    )
    final_rep = inspector.inspect_final(units, attestations=atts)
    assert final_rep.ruling == OccupancyRuling.RED_TAG

    parent_kb = _ensure_parent_hiwater_rss_kb()
    monkeypatch.setenv("PYTEST_ADDOPTS", "--unknown-outer-pytest-flag")
    monkeypatch.setenv("COV_CORE_SOURCE", "nonexistent_outer_cov_pkg")
    monkeypatch.setenv("JEZZ_FORCE_RSS_TRAMPOLINE", "1")

    rss_ws = ContainedPath.from_parts(tmp_path, "rss_ws").resolved_path
    _write_rel(
        rss_ws,
        "tests/test_big_alloc.py",
        (
            '"""RSS allocation probe."""\n\n'
            "def test_big_alloc() -> None:\n"
            '    """Touch 8 MiB buffer so child RSS exceeds 4 MiB while below parent RSS."""\n'
            "    buf = bytearray(8 * 1024 * 1024)\n"
            "    for idx in range(0, len(buf), 4096):\n"
            "        buf[idx] = 1\n"
            "    assert buf[0] == 1\n"
        ),
    )
    rss_units = load_workspace_units(rss_ws)
    rss_sb = WorkspaceSandbox(rss_ws, frozenset({"tests/test_big_alloc.py"}))
    rss_att = UvSubprocessGateRunner(ratchet_to_scope=True).run_gates(rss_sb, rss_units)[0]
    assert rss_att.passed is True
    assert 4096 < rss_att.peak_memory_kb < parent_kb
    assert rss_att.peak_memory_kb <= rss_att.max_memory_kb
    assert check_vrf_006((rss_att,)) == []
    tight_att = rss_att.model_copy(update={"max_memory_kb": 2048})
    assert len(check_vrf_006((tight_att,))) == 1
    _assert_ts_trampoline_gates(tmp_path)


def _pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


async def test_subprocess_antigravity_runner_reaps_child_on_cancelled_error(
    tmp_path: Path,
) -> None:
    """INV-303 (FND-FLT-002): task cancellation kills and reaps spawned agy child process."""
    bin_dir = ContainedPath.from_parts(tmp_path, "fake_bin").resolved_path
    pid_file = ContainedPath.from_parts(tmp_path, "agy_child.pid").resolved_path
    fake_agy = _write_rel(
        bin_dir,
        "agy",
        f"#!/bin/sh\necho $$ > '{pid_file}'\nexec sleep 30\n",
    )
    fake_agy.chmod(fake_agy.stat().st_mode | stat.S_IXUSR)

    runner = SubprocessAntigravityRunner(search_dir=bin_dir)
    spawn_budget = LoopBudget(max_steps=200)
    child_pid = 0
    try:
        async with asyncio.TaskGroup() as tg:
            task = tg.create_task(
                runner.run_turn("gemini-2.5-pro", "probe cancellation", timeout_sec=30.0)
            )
            while not (
                pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip().isdigit()
            ):
                spawn_budget.tick()
                await asyncio.sleep(0.01)
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            assert _pid_is_alive(child_pid) is True
            task.cancel()
        assert task.cancelled() is True
        reap_budget = LoopBudget(max_steps=50)
        while _pid_is_alive(child_pid):
            reap_budget.tick()
            await asyncio.sleep(0.01)
        assert _pid_is_alive(child_pid) is False
    finally:
        if child_pid > 0:
            with contextlib.suppress(ProcessLookupError):
                os.kill(child_pid, 9)


@settings(max_examples=25, deadline=None)
@given(
    segments=st.lists(
        st.sampled_from(("alpha", "beta", "gamma", "delta", "sub_pkg")),
        min_size=1,
        max_size=4,
        unique=True,
    ),
    preexisting_depth=st.integers(min_value=0, max_value=3),
)
def test_property_checkpoint_restore_prunes_only_post_checkpoint_dirs(
    segments: list[str],
    preexisting_depth: int,
) -> None:
    """Rollback prunes post-checkpoint dirs while preserving pre-existing ancestors."""
    with tempfile.TemporaryDirectory() as raw_dir:
        root = Path(raw_dir).resolve()
        clamped_pre = min(preexisting_depth, len(segments) - 1)
        if clamped_pre > 0:
            pre_rel = "/".join(segments[:clamped_pre])
            ContainedPath.from_parts(root, pre_rel).resolved_path.mkdir(parents=True, exist_ok=True)

        file_rel = "/".join((*segments, "unit.py"))
        sb = WorkspaceSandbox(root, frozenset({file_rel}))
        sb.create_checkpoint("base")
        sb.write_authorized_file(file_rel, '"""Leaf."""\nVAL: int = 7\n')
        assert ContainedPath.from_parts(root, file_rel).resolved_path.is_file()

        sb.restore_checkpoint("base")
        assert not ContainedPath.from_parts(root, file_rel).resolved_path.exists()
        for depth in range(1, len(segments) + 1):
            dir_cp = ContainedPath.from_parts(root, "/".join(segments[:depth]))
            if depth <= clamped_pre:
                assert dir_cp.resolved_path.is_dir()
            else:
                assert not dir_cp.resolved_path.exists()


def test_agents_package_lazy_reexports_and_dir_parity(tmp_path: Path) -> None:
    """Verify PEP 562 lazy re-exports in jezz.agents resolve all 14 submodules cleanly."""
    assert "PceWorkflowOrchestrator" in agents_pkg.__all__
    assert dir(agents_pkg) == sorted(agents_pkg.__all__)
    representative_exports = (
        "SubprocessAntigravityRunner",
        "PromptCacheMode",
        "PackageApiSummary",
        "TelemetryEventKind",
        "FrameNode",
        "PceWorkflowOrchestrator",
        "PolyglotSubprocessGateRunner",
        "JBC_GO_BRIEF",
        "TlsResilientModel",
        "InProcessProvisionRunner",
        "CliModelOverrides",
        "FilePatchArtifact",
        "PceModelSuite",
        "WorkspaceSandbox",
    )
    for sym in representative_exports:
        vars(agents_pkg).pop(sym, None)
        resolved = getattr(agents_pkg, sym)
        assert resolved is not None
        assert getattr(agents_pkg, sym) is resolved
    missing_attr = "NONEXISTENT_AGENTS_EXPORT_SYMBOL"
    with pytest.raises(AttributeError):
        _ = getattr(agents_pkg, missing_attr)
    sb = WorkspaceSandbox(tmp_path, frozenset())
    custom_atts = InProcessGateRunner(dynamic_check=lambda _sb, _u: 1).run_gates(sb, ())
    assert len(custom_atts) == 2
