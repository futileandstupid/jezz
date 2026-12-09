"""Verification suite for INV-CAL-001 (transitive BaseModel/RootModel) and INV-CAL-002 (charter)."""

import os
import subprocess
import sys
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.codes import (
    BuildingInspector,
    DifferentialScope,
    ManifestDependencies,
    OccupancyRuling,
    build_workspace_ast_graph,
    inspect_differential_rough_in,
    parse_source_unit,
    resolve_unit_pydantic_classes,
)
from jezz.codes.rules import check_cog_005
from jezz.guards import ContainedPath, read_bounded_text
from jezz.methodology import (
    AxisResolution,
    CharterSealInput,
    DomainInvariant,
    ElicitationAxis,
    EngineeringMandate,
    HazardMutationPolicy,
    MandateDependency,
    ModuleWriteScope,
    MutationPosture,
    ProjectCharter,
    compute_charter_seal,
    probe_workspace_reality,
    seal_project_charter,
    start_charter_intake,
)


def _seven_field_lines(prefix: str = "field") -> str:
    return "\n".join(f"    {prefix}_{idx}: str" for idx in range(1, 8))


def _sample_resolutions() -> tuple[AxisResolution, AxisResolution, AxisResolution]:
    return (
        AxisResolution(
            axis=ElicitationAxis.DOMAIN_ONTOLOGY,
            summary="Model immutable ledger records, payment events, and settlement batches.",
            decided_constraints=("All records carry deterministic identifiers.",),
        ),
        AxisResolution(
            axis=ElicitationAxis.HAZARD_MUTATION_POLICY,
            summary="Restrict execution to pure local workspace transformations.",
            decided_constraints=("Zero external network or subprocess side effects.",),
        ),
        AxisResolution(
            axis=ElicitationAxis.SCOPE_AND_EXCLUSIONS,
            summary="Single package alloy_core with domain, events, and settlement scopes.",
            decided_constraints=("Exclude external payment processor webhooks.",),
        ),
    )


def _build_multi_scope_charter(tmp_path: Path) -> ProjectCharter:
    pyproject = ContainedPath.from_parts(tmp_path, "pyproject.toml").resolved_path
    pyproject.write_text(
        '[project]\nname = "alloy-core"\nversion = "0.1.0"\ndependencies = ["pydantic>=2.10"]\n',
        encoding="utf-8",
    )
    probe = probe_workspace_reality(tmp_path)
    intake = start_charter_intake(
        "Alloy Ledger Core",
        "Pure deterministic accounting kernel for payment events and batch reconciliation.",
        probe,
        charter_id="CHR-ALLOY-CAL-01",
    )
    mnd_a = EngineeringMandate(
        mandate_id="MND-ALLOY-BASE-01",
        title="Core record and domain schemas",
        objective="Define closed immutable CoreRecord and account schemas.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-0223",
                statement="CoreRecord enforces strict frozen closed validation.",
                verification_symbol="tests.test_alloy.test_core_record",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="scope_base",
                owned_files=frozenset(
                    {
                        "src/alloy_core/__init__.py",
                        "src/alloy_core/base.py",
                        "src/alloy_core/accounts.py",
                    }
                ),
                contract_symbols=("alloy_core.base.CoreRecord",),
            ),
            ModuleWriteScope(
                scope_id="scope_events",
                owned_files=frozenset(
                    {
                        "src/alloy_core/events.py",
                        "src/alloy_core/batches.py",
                    }
                ),
                contract_symbols=("alloy_core.events.ScheduledPaymentEvent",),
            ),
            ModuleWriteScope(
                scope_id="scope_settle",
                owned_files=frozenset(
                    {
                        "src/alloy_core/settle.py",
                        "src/alloy_core/journal.py",
                        "tests/test_alloy.py",
                    }
                ),
                contract_symbols=("alloy_core.settle.reconcile_batch",),
                depends_on=frozenset({"scope_base", "scope_events"}),
            ),
        ),
    )
    mnd_b = EngineeringMandate(
        mandate_id="MND-ALLOY-EXPORT-02",
        title="Deterministic audit export",
        objective="Export reconciled ledger snapshots deterministically.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-0224",
                statement="Snapshot export preserves canonical event ordering.",
                verification_symbol="tests.test_export.test_snapshot_order",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="scope_export",
                owned_files=frozenset(
                    {
                        "src/alloy_core/export.py",
                        "tests/test_export.py",
                    }
                ),
                contract_symbols=("alloy_core.export.export_snapshot",),
            ),
        ),
    )
    return seal_project_charter(
        CharterSealInput(
            intake=intake,
            resolutions=_sample_resolutions(),
            hazard_policy=HazardMutationPolicy(
                mutation_posture=MutationPosture.LOCAL_WORKSPACE_ONLY
            ),
            scope_exclusions=("External bank wire execution is excluded.",),
            mandates=(mnd_a, mnd_b),
            mandate_dependencies=(
                MandateDependency(
                    mandate_id="MND-ALLOY-EXPORT-02",
                    depends_on="MND-ALLOY-BASE-01",
                ),
            ),
        )
    )


def test_inv_cal_001_transitive_basemodel_and_rootmodel_closure() -> None:
    """INV-CAL-001: Intra-module, whole-workspace, and differential transitive BaseModel closure."""
    single_unit = parse_source_unit(
        "src/alloy/single.py",
        "from pydantic import BaseModel, RootModel\n"
        "from jezz.guards import STRICT_FROZEN_CONFIG\n\n"
        "class CoreRecord(BaseModel):\n"
        "    model_config = STRICT_FROZEN_CONFIG\n\n"
        "class DomainEvent(CoreRecord):\n"
        "    event_id: str\n\n"
        "class ScheduledPaymentEvent(DomainEvent):\n"
        f"{_seven_field_lines('attr')}\n\n"
        "class RootIds(RootModel[tuple[str, ...]]):\n"
        "    pass\n\n"
        "class BatchIds(RootIds):\n"
        f"{_seven_field_lines('tag')}\n",
    )
    assert check_cog_005(single_unit) == []

    base_u = parse_source_unit(
        "src/alloy/domain/base.py",
        "from pydantic import BaseModel, RootModel\n"
        "from jezz.guards import STRICT_FROZEN_CONFIG\n\n"
        "class CoreRecord(BaseModel):\n"
        "    model_config = STRICT_FROZEN_CONFIG\n\n"
        "class RootSeq(RootModel[tuple[str, ...]]):\n"
        "    pass\n",
    )
    init_u = parse_source_unit(
        "src/alloy/domain/__init__.py",
        "from alloy.domain.base import CoreRecord, RootSeq\n\n"
        '__all__ = ["CoreRecord", "RootSeq"]\n',
    )
    mid_u = parse_source_unit(
        "src/alloy/domain/mid.py",
        "from .base import CoreRecord as BaseRec\n\n"
        "class LedgerRecord(BaseRec):\n"
        "    record_id: str\n",
    )
    pay_u = parse_source_unit(
        "src/alloy/events/payment.py",
        "from alloy.domain import RootSeq\n"
        "from alloy.domain.mid import LedgerRecord\n\n"
        "class ScheduledPaymentEvent(LedgerRecord):\n"
        f"{_seven_field_lines('pay')}\n\n"
        "class SettlementIds(RootSeq):\n"
        f"{_seven_field_lines('sid')}\n",
    )
    units = (base_u, init_u, mid_u, pay_u)
    graph = build_workspace_ast_graph(units)
    pyd_all = graph.pydantic_model_classes()
    assert "alloy.events.payment.ScheduledPaymentEvent" in pyd_all
    assert "alloy.events.payment.SettlementIds" in pyd_all
    assert resolve_unit_pydantic_classes(pay_u, ast_graph=graph) == frozenset(
        {"ScheduledPaymentEvent", "SettlementIds"}
    )
    assert check_cog_005(pay_u, ast_graph=graph) == []

    inspector = BuildingInspector(
        ManifestDependencies(
            runtime_roots=frozenset({"jezz", "pydantic"}),
            workspace_roots=frozenset({"alloy"}),
        )
    )
    rough = inspector.inspect_rough_in(units)
    assert rough.ruling == OccupancyRuling.APPROVED, [v.message for v in rough.findings]

    diff = inspect_differential_rough_in(
        inspector,
        units,
        DifferentialScope(changed_paths=frozenset({"src/alloy/events/payment.py"})),
    )
    assert diff.report.ruling == OccupancyRuling.APPROVED, [v.message for v in diff.report.findings]


def test_inv_cal_001_negative_controls_non_pydantic_io_and_cycles() -> None:
    """INV-CAL-001 negative controls: non-Pydantic fat classes, schema I/O, and cyclic bases."""
    non_pyd = parse_source_unit(
        "src/alloy/svc.py",
        "class BaseService:\n    pass\n\n"
        f"class FatProcessor(BaseService):\n{_seven_field_lines('slot')}\n",
    )
    non_pyd_hits = check_cog_005(non_pyd)
    assert len(non_pyd_hits) == 1
    assert "7 instance attributes" in non_pyd_hits[0].message

    impure_schema = parse_source_unit(
        "src/alloy/impure.py",
        "from pathlib import Path\n"
        "from pydantic import BaseModel\n"
        "from jezz.guards import STRICT_FROZEN_CONFIG\n\n"
        "class CoreRecord(BaseModel):\n"
        "    model_config = STRICT_FROZEN_CONFIG\n\n"
        "class ImpureEvent(CoreRecord):\n"
        f"{_seven_field_lines('col')}\n"
        "    def dump_disk(self, p: Path) -> None:\n"
        "        with open(p, 'w', encoding='utf-8') as fh:\n"
        "            fh.write('x')\n",
    )
    io_hits = check_cog_005(impure_schema)
    assert any("performs external I/O" in d.message for d in io_hits)
    assert not any("instance attributes" in d.message for d in io_hits)

    cyclic = parse_source_unit(
        "src/alloy/cyc.py",
        f"class Alpha(Beta):\n{_seven_field_lines('a')}\n\n"
        f"class Beta(Alpha):\n{_seven_field_lines('b')}\n",
    )
    assert len(check_cog_005(cyclic)) == 2


@settings(max_examples=25, deadline=None)
@given(
    chain_depth=st.integers(min_value=2, max_value=5),
    field_count=st.integers(min_value=6, max_value=10),
    root_kind=st.sampled_from(("BaseModel", "RootModel", "object")),
)
def test_property_transitive_pydantic_chain_depth_and_field_count(
    chain_depth: int,
    field_count: int,
    root_kind: str,
) -> None:
    """Property: Transitive inheritance of depth 2..5 allows >5 fields iff root is Pydantic."""
    root_base = "RootModel[tuple[str, ...]]" if root_kind == "RootModel" else root_kind
    mod0 = parse_source_unit(
        "src/prop/m0.py",
        "from pydantic import BaseModel, RootModel\n\n"
        f"class Cls0({root_base}):\n    tag0: str = 'x'\n",
    )
    chain_units = [mod0]
    for step in range(1, chain_depth):
        prev_mod = f"prop.m{step - 1}"
        prev_cls = f"Cls{step - 1}"
        body = (
            "\n".join(f"    f_{i}: int" for i in range(field_count))
            if step == chain_depth - 1
            else f"    tag{step}: str = 'x'"
        )
        chain_units.append(
            parse_source_unit(
                f"src/prop/m{step}.py",
                f"from {prev_mod} import {prev_cls}\n\nclass Cls{step}({prev_cls}):\n{body}\n",
            )
        )
    graph = build_workspace_ast_graph(tuple(chain_units))
    leaf_hits = check_cog_005(chain_units[-1], ast_graph=graph)
    is_pyd = root_kind in {"BaseModel", "RootModel"}
    assert (leaf_hits == []) is is_pyd


def test_inv_cal_002_pythonhashseed_invariant_charter_seal(tmp_path: Path) -> None:
    """INV-CAL-002: ModuleWriteScope and ProjectCharter seals are invariant across hash seeds."""
    scope = ModuleWriteScope(
        scope_id="scope_multi",
        owned_files=frozenset({"src/z.py", "src/a.py", "src/m.py"}),
        contract_symbols=("pkg.a.run",),
        depends_on=frozenset({"dep_z", "dep_a", "dep_m"}),
    )
    dumped = scope.model_dump(mode="json")
    assert dumped["owned_files"] == ["src/a.py", "src/m.py", "src/z.py"]
    assert dumped["depends_on"] == ["dep_a", "dep_m", "dep_z"]

    charter = _build_multi_scope_charter(tmp_path)
    assert compute_charter_seal(charter) == charter.charter_seal
    charter_contained = ContainedPath.from_parts(tmp_path, "charter.json")
    charter_contained.resolved_path.write_text(charter.model_dump_json(indent=2), encoding="utf-8")
    assert len(read_bounded_text(charter_contained)) > 64

    worker_py = ContainedPath.from_parts(tmp_path, "check_charter_seed.py").resolved_path
    worker_py.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "from jezz.guards import ContainedPath, read_bounded_text\n"
        "from jezz.methodology import ProjectCharter, compute_charter_seal\n"
        "target = Path(sys.argv[1]).resolve()\n"
        "raw = read_bounded_text(ContainedPath.from_parts(target.parent, target.name))\n"
        "loaded = ProjectCharter.model_validate_json(raw)\n"
        "recomputed = compute_charter_seal(loaded)\n"
        "assert recomputed == loaded.charter_seal\n"
        "print(recomputed)\n",
        encoding="utf-8",
    )

    observed_seals: list[str] = []
    for seed in ("1", "42", "999999"):
        proc = subprocess.run(
            (sys.executable, str(worker_py), str(charter_contained.resolved_path)),
            env={**dict(os.environ), "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        assert proc.returncode == 0, f"seed={seed} failed: {proc.stderr}"
        observed_seals.append(proc.stdout.strip())

    assert observed_seals == [charter.charter_seal, charter.charter_seal, charter.charter_seal]


def test_ast_graph_and_cohesion_column_and_line_bounds() -> None:
    """INV-0225: ast_graph.py and cohesion.py stay <= 100 columns and <= 1,000 total lines."""
    root = Path(__file__).resolve().parents[1]
    for rel in ("src/jezz/codes/ast_graph.py", "src/jezz/codes/cohesion.py"):
        lines = read_bounded_text(ContainedPath.from_parts(root, rel)).splitlines()
        assert len(lines) <= 1_000, f"{rel} has {len(lines)} lines"
        assert all(len(ln) <= 100 for ln in lines), f"{rel} exceeds 100 columns"
