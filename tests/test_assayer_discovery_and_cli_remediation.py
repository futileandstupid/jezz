"""Statutory regression and property tests closing Assayer discovery, CLI, and Action findings."""

import io
import os
import stat
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic_ai.models.test import TestModel

import jezz.cli as cli_mod
from jezz.agents.nodes import PceInteractionHooks
from jezz.agents.orchestrator import PceWorkflowOrchestrator
from jezz.agents.polyglot_gates import PolyglotSubprocessGateRunner
from jezz.agents.provision import InProcessProvisionRunner, ProvisionPort
from jezz.agents.schemas import PceRuntimeBudget
from jezz.agents.specialists import PceModelSuite
from jezz.agents.workspace import DynamicGatePort, WorkspaceSandbox
from jezz.behaviors import build_greenfield_contract_first_graph
from jezz.cli import main
from jezz.codes.blueprint import extract_blueprint
from jezz.codes.discovery import discover_workspace_units
from jezz.codes.inspector import BuildingInspector, compute_units_digest, load_workspace_units
from jezz.codes.permits import CodePermit, GateAttestation, GateKind, issue_certificate
from jezz.codes.polyglot_ir import InspectedUnit
from jezz.guards import ContainedPath, read_bounded_text
from jezz.methodology import (
    DomainInvariant,
    EngineeringDossier,
    EngineeringMandate,
    ModuleWriteScope,
)

_CLEAN_API_MOD = '''\
"""Clean monorepo subproject module."""

import icontract

from jezz.guards import PositiveInt, jezz_callable


@icontract.require(lambda amount: amount > 0)
@icontract.ensure(lambda amount, result: result == amount * 2)
@jezz_callable
def double_amount(amount: PositiveInt) -> PositiveInt:
    """Return twice a positive integer amount."""
    return amount * 2
'''

_CLEAN_API_TEST = '''\
"""Clean monorepo subproject test suite."""

from hypothesis import given
from hypothesis import strategies as st

from api_pkg.service import double_amount


def test_double_amount_exact() -> None:
    """Deterministic unit assertion."""
    assert double_amount(21) == 42


@given(st.integers(min_value=1, max_value=10_000))
def test_double_amount_property(val: int) -> None:
    """Property check over positive integers."""
    assert double_amount(val) == val * 2
'''

_SUBPROJECT_PYPROJECT = """\
[project]
name = "api-pkg"
version = "0.1.0"
requires-python = ">=3.14"
dependencies = ["icontract>=2.7", "jezz>=0.9.0"]

[dependency-groups]
dev = ["pytest>=9.0", "hypothesis>=6.100"]

[tool.jezz.gates]
max_memory_kb = 1048576
"""


def _write_rel(root: Path, rel: str, content: str) -> Path:
    cp = ContainedPath.from_parts(root, rel)
    cp.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    cp.resolved_path.write_text(content, encoding="utf-8")
    return cp.resolved_path


def _extract_action_gate_script() -> str:
    repo_root = Path(__file__).resolve().parents[1]
    action_txt = read_bounded_text(ContainedPath.from_parts(repo_root, "action.yml"))
    marker = "      run: |\n"
    idx = action_txt.find(marker)
    assert idx != -1
    raw_block = action_txt[idx + len(marker) :]
    lines = [line[8:] if line.startswith("        ") else line for line in raw_block.splitlines()]
    return "\n".join(lines) + "\n"


def test_load_workspace_units_deduplicates_symlinks_and_skips_dirs(tmp_path: Path) -> None:
    """INV-401 (FND-FLT-002): symlinked .py files deduplicate & .py-named dirs do not crash."""
    _write_rel(tmp_path, "src/pkg/__init__.py", '"""Pkg."""\n')
    real_py = _write_rel(tmp_path, "src/pkg/real.py", '"""Real."""\nCONST_X: int = 7\n')
    alias_py = ContainedPath.from_parts(tmp_path, "src/pkg/alias.py").resolved_path
    alias_py.symlink_to(real_py.name)

    dangling_py = ContainedPath.from_parts(tmp_path, "src/pkg/dangling.py").resolved_path
    dangling_py.symlink_to("missing_target.py")

    dir_py = ContainedPath.from_parts(tmp_path, "src/pkg/dir_named.py").resolved_path
    dir_py.mkdir(parents=True, exist_ok=True)

    py_units = load_workspace_units(tmp_path)
    py_paths = tuple(u.file_path for u in py_units)
    assert py_paths == ("src/pkg/__init__.py", "src/pkg/real.py")

    poly_units = discover_workspace_units(tmp_path)
    poly_paths = tuple(u.file_path for u in poly_units)
    assert poly_paths == ("src/pkg/__init__.py", "src/pkg/real.py")


def _seed_monorepo_subproject(mono_root: Path) -> Path:
    sub = ContainedPath.from_parts(mono_root, "services/api").resolved_path
    _write_rel(sub, "pyproject.toml", _SUBPROJECT_PYPROJECT)
    _write_rel(sub, "src/api_pkg/__init__.py", '"""API pkg."""\n')
    _write_rel(sub, "src/api_pkg/service.py", _CLEAN_API_MOD)
    _write_rel(sub, "tests/test_service.py", _CLEAN_API_TEST)

    permit = CodePermit.full_book(permit_id="PERMIT-SUBPROJECT-01")
    _write_rel(sub, "permit.json", permit.model_dump_json(indent=2) + "\n")

    units = discover_workspace_units(sub)
    bp = extract_blueprint(
        units,
        title="API Service Blueprint",
        invariant_bindings=(("INV-0401", "test_double_amount_exact"),),
    )
    _write_rel(sub, "blueprint.json", bp.model_dump_json(indent=2) + "\n")

    inspector = BuildingInspector.from_workspace(sub)
    atts = (
        GateAttestation(
            gate_kind=GateKind.DYNAMIC_SUITE,
            tool_name="pytest",
            passed=True,
            exit_code=0,
            checks_executed=2,
            duration_ms=12.0,
            peak_memory_kb=4096,
            summary="2 passed",
        ),
        GateAttestation(
            gate_kind=GateKind.STATIC_TYPES,
            tool_name="mypy",
            passed=True,
            exit_code=0,
            checks_executed=3,
            duration_ms=15.0,
            peak_memory_kb=4096,
            summary="Success: no issues found",
        ),
    )
    final_rep = inspector.inspect_final(units, attestations=atts, permit=permit)
    cert = issue_certificate(final_rep, artifact_digest=compute_units_digest(units))
    mandate = EngineeringMandate(
        mandate_id="MND-SUBPROJECT-01",
        title="Double amount API service",
        objective="Enforce exact positive amount doubling.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-0401",
                statement="double_amount(x) == 2 * x",
                verification_symbol="test_double_amount_exact",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="scope_api",
                owned_files=frozenset(
                    {
                        "src/api_pkg/__init__.py",
                        "src/api_pkg/service.py",
                        "tests/test_service.py",
                    }
                ),
                contract_symbols=("double_amount", "test_double_amount_exact"),
            ),
        ),
    )
    dossier = EngineeringDossier(
        mandate=mandate,
        permit=permit,
        behavior_graph=build_greenfield_contract_first_graph(),
        mutated_files=frozenset(
            {"src/api_pkg/__init__.py", "src/api_pkg/service.py", "tests/test_service.py"}
        ),
        inspection_report=final_rep,
        certificate=cert,
    )
    _write_rel(sub, "dossier.json", dossier.model_dump_json(indent=2) + "\n")
    return sub


def _assert_action_composite_gate(tmp_path: Path, mono: Path) -> None:
    script_path = _write_rel(tmp_path, "run_action_gate.sh", _extract_action_gate_script())
    fake_bin = ContainedPath.from_parts(tmp_path, "fake_bin").resolved_path
    repo_src = Path(__file__).resolve().parents[1] / "src"
    uv_shim = _write_rel(
        fake_bin,
        "uv",
        (
            "#!/bin/sh\n"
            'while [ "$#" -gt 0 ] && [ "$1" != "jezz" ]; do shift; done\n'
            "shift\n"
            f"PYTHONPATH='{repo_src}' exec '{sys.executable}' -m jezz \"$@\"\n"
        ),
    )
    uv_shim.chmod(uv_shim.stat().st_mode | stat.S_IXUSR)
    gh_out = _write_rel(tmp_path, "gh_out.txt", "")
    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
        "JEZZ_ACTION_PATH": str(Path(__file__).resolve().parents[1]),
        "JEZZ_PYTHON_VERSION": "3.14",
        "JEZZ_WORKDIR": "services/api",
        "JEZZ_MODE": "full",
        "JEZZ_BASE_REF": "",
        "JEZZ_EVENT_NAME": "push",
        "JEZZ_PR_BASE_REF": "",
        "JEZZ_LANGUAGES": "",
        "JEZZ_PERMIT": "permit.json",
        "JEZZ_PROFILE": "",
        "JEZZ_AS_OF": "",
        "JEZZ_FINAL_GATES": "false",
        "JEZZ_DOSSIER": "dossier.json",
        "JEZZ_BLUEPRINT_TARGET": "blueprint.json",
        "JEZZ_PROVE": "check",
        "JEZZ_PROVE_SYMBOL": "",
        "GITHUB_OUTPUT": str(gh_out),
    }
    proc = subprocess.run(
        ("bash", str(script_path)),
        cwd=mono,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30.0,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    gh_lines = gh_out.read_text(encoding="utf-8")
    assert "inspect_rc=0" in gh_lines
    assert "blueprint_rc=0" in gh_lines
    assert "audit_rc=0" in gh_lines


def _stub_passing_gates(
    _self: PolyglotSubprocessGateRunner,
    _sandbox: WorkspaceSandbox,
    _units: Sequence[InspectedUnit],
) -> tuple[GateAttestation, ...]:
    return (
        GateAttestation(
            gate_kind=GateKind.DYNAMIC_SUITE,
            tool_name="pytest",
            passed=True,
            exit_code=0,
            checks_executed=2,
            summary="2 passed",
        ),
        GateAttestation(
            gate_kind=GateKind.STATIC_TYPES,
            tool_name="mypy",
            passed=True,
            exit_code=0,
            checks_executed=2,
            summary="Success",
        ),
    )


def _assert_cli_inprocess_uses_subprocess_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_mem_kb: list[int] = []
    orig_runner = PolyglotSubprocessGateRunner

    def _spy_gate_runner(
        timeout_sec: float = 45.0,
        *,
        ratchet_to_scope: bool = False,
        max_memory_kb: int = 524_288,
    ) -> PolyglotSubprocessGateRunner:
        seen_mem_kb.append(max_memory_kb)
        return orig_runner(
            timeout_sec=timeout_sec,
            ratchet_to_scope=ratchet_to_scope,
            max_memory_kb=max_memory_kb,
        )

    monkeypatch.setattr(cli_mod, "PolyglotSubprocessGateRunner", _spy_gate_runner)
    monkeypatch.setattr(PolyglotSubprocessGateRunner, "run_gates", _stub_passing_gates)
    captured_ports: list[tuple[DynamicGatePort | None, ProvisionPort | None]] = []
    orig_orch = PceWorkflowOrchestrator

    def _spy_orch(
        suite: PceModelSuite,
        *,
        gate_runner: DynamicGatePort | None = None,
        provision_runner: ProvisionPort | None = None,
        budget: PceRuntimeBudget | None = None,
        elicitation_callback: PceInteractionHooks | None = None,
    ) -> PceWorkflowOrchestrator:
        captured_ports.append((gate_runner, provision_runner))
        return orig_orch(
            suite,
            gate_runner=gate_runner,
            provision_runner=provision_runner,
            budget=budget,
            elicitation_callback=elicitation_callback,
        )

    monkeypatch.setattr(cli_mod, "PceWorkflowOrchestrator", _spy_orch)
    monkeypatch.setattr(cli_mod, "resolve_cli_model", lambda _m: TestModel())
    _ = main(
        [
            "run",
            "services/api",
            "--model",
            "test",
            "--prompt",
            "Probe gate runner wiring",
            "--gate-runner",
            "in-process",
            "--plan-only",
        ],
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )
    assert len(captured_ports) == 1
    assert isinstance(captured_ports[0][0], PolyglotSubprocessGateRunner)
    assert isinstance(captured_ports[0][1], InProcessProvisionRunner)
    rc_final = main(
        ["inspect", "services/api", "--final", "--permit", "permit.json"],
        stdout=io.StringIO(),
    )
    assert rc_final == 0
    assert seen_mem_kb == [1_048_576, 1_048_576]


def test_action_and_cli_resolve_permit_blueprint_dossier_under_workdir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-402 (FND-CLM-002): CLI & Action resolve relative artifacts under working-directory."""
    mono = ContainedPath.from_parts(tmp_path, "mono").resolved_path
    _seed_monorepo_subproject(mono)
    root_permit = CodePermit.full_book(permit_id="PERMIT-MONOREPO-ROOT")
    _write_rel(mono, "root_permit.json", root_permit.model_dump_json(indent=2) + "\n")

    monkeypatch.chdir(mono)
    out_insp = io.StringIO()
    assert main(["inspect", "services/api", "--permit", "permit.json"], stdout=out_insp) == 0
    assert "PERMIT-SUBPROJECT-01" in out_insp.getvalue()

    out_root_p = io.StringIO()
    assert main(["inspect", "services/api", "--permit", "root_permit.json"], stdout=out_root_p) == 0
    assert "PERMIT-MONOREPO-ROOT" in out_root_p.getvalue()

    out_bp = io.StringIO()
    assert (
        main(["blueprint", "services/api", "--verify-target", "blueprint.json"], stdout=out_bp) == 0
    )

    out_aud = io.StringIO()
    assert main(["audit", "dossier.json", "--repo", "services/api"], stdout=out_aud) == 0
    assert "OCCUPANCY_SEALED" in out_aud.getvalue()

    _assert_action_composite_gate(tmp_path, mono)
    _assert_cli_inprocess_uses_subprocess_gate(monkeypatch)


@settings(max_examples=25, deadline=None)
@given(
    real_names=st.sets(
        st.sampled_from(("alpha", "beta", "gamma", "delta")),
        min_size=1,
        max_size=4,
    ),
    alias_pairs=st.lists(
        st.tuples(
            st.sampled_from(("link_one", "link_two", "link_three")),
            st.sampled_from(("alpha", "beta", "gamma", "delta")),
        ),
        max_size=3,
        unique_by=lambda pair: pair[0],
    ),
    dir_names=st.sets(
        st.sampled_from(("fake_dir_a.py", "fake_dir_b.py")),
        max_size=2,
    ),
)
def test_property_load_workspace_units_canonical_set_under_symlinks_and_dirs(
    real_names: set[str],
    alias_pairs: list[tuple[str, str]],
    dir_names: set[str],
) -> None:
    """Discovery returns each canonical real .py file at most once and skips .py directories."""
    with tempfile.TemporaryDirectory() as raw_dir:
        root = Path(raw_dir).resolve()
        expected: set[str] = set()
        for stem in sorted(real_names):
            rel = f"src/pkg/{stem}.py"
            _write_rel(root, rel, f'"""Mod {stem}."""\nVAL: int = 1\n')
            expected.add(rel)
        for d_name in sorted(dir_names):
            ContainedPath.from_parts(root, f"src/pkg/{d_name}").resolved_path.mkdir(
                parents=True, exist_ok=True
            )
        for alias_stem, target_stem in alias_pairs:
            link_path = ContainedPath.from_parts(root, f"src/pkg/{alias_stem}.py").resolved_path
            link_path.parent.mkdir(parents=True, exist_ok=True)
            link_path.symlink_to(f"{target_stem}.py")

        got_py = tuple(u.file_path for u in load_workspace_units(root))
        got_poly = tuple(u.file_path for u in discover_workspace_units(root))
        assert got_py == tuple(sorted(expected))
        assert got_poly == tuple(sorted(expected))
