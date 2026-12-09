"""PCE verification suite for companion consolidation, subcompartments, and bus breaker guards."""

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

import jezz.behaviors as behaviors_pkg
import jezz.codes.blueprint as blueprint_pkg
import jezz.evals as evals_pkg
from jezz.codes import (
    PermitProfile,
    analyze_workspace_compartments,
    check_cog_006,
    discover_workspace_units,
    extract_blueprint,
    parse_source_unit,
    prove_workspace_contracts,
)
from jezz.codes.smt import ContractProofStatus
from jezz.guards import ContainedPath

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_companion_consolidation_and_export_parity() -> None:
    """INV-0171: Package jezz drops to <= 98 modules while preserving barrel exports & Z3 proof."""
    units = discover_workspace_units(REPO_ROOT)
    summary = analyze_workspace_compartments(units)
    pkg_counts = {p.package_key: p.module_count for p in summary.packages}
    assert pkg_counts[".:jezz"] <= 98

    for removed_rel in (
        "src/jezz/codes/blueprint/extractor.py",
        "src/jezz/behaviors/fibonacci.py",
        "src/jezz/behaviors/transitions.py",
        "src/jezz/evals/polyglot_oracles.py",
    ):
        assert not ContainedPath.from_parts(REPO_ROOT, removed_rel).resolved_path.exists()

    for sym in (
        "FIBONACCI_BASIS_CARDINALITY",
        "fibonacci_index",
        "fibonacci_number",
        "is_fibonacci",
        "is_perfect_square",
        "ALLOWED_TRANSITIONS",
        "explain_transition",
        "is_transition_allowed",
    ):
        assert hasattr(behaviors_pkg, sym), sym
    assert hasattr(evals_pkg, "build_non_python_benchmark_cases")
    assert hasattr(blueprint_pkg, "extract_blueprint")
    assert hasattr(blueprint_pkg, "resolve_unit_room_id")

    tax_units = [u for u in units if u.file_path == "src/jezz/behaviors/taxonomy.py"]
    assert len(tax_units) == 1
    proof = prove_workspace_contracts(tax_units, symbol_filter="explain_transition")
    assert proof.proved_deductive_count >= 1
    assert all(ob.status == ContractProofStatus.PROVED_DEDUCTIVE for ob in proof.results)


def test_python_bus_breaker_guard_alignment() -> None:
    """INV-0172: Non-schema classes pass bus guards while unclosed schemas/callables fail."""
    units = discover_workspace_units(REPO_ROOT)
    bp = extract_blueprint(units, title="Jezz Bus Guard Check")
    unguarded_buses = [b.bus_id for b in bp.buses if not b.has_breaker_guard]
    assert unguarded_buses == []

    safe_core = parse_source_unit(
        "src/demo/core/types.py",
        "from dataclasses import dataclass\n"
        "from enum import StrEnum\n"
        "from typing import Protocol\n"
        "from pydantic import BaseModel\n"
        "from jezz.guards import STRICT_FROZEN_CONFIG, STRICT_MUTABLE_CONFIG, jezz_callable\n\n"
        "class Mode(StrEnum):\n    FAST = 'fast'\n\n"
        "class CoreError(RuntimeError):\n    pass\n\n"
        "class RunnerPort(Protocol):\n    def run(self) -> int: ...\n\n"
        "@dataclass(frozen=True)\nclass FrozenToken:\n    val: int\n\n"
        "class ServiceEngine:\n    def execute(self) -> int:\n        return 1\n\n"
        "class MutableState(BaseModel):\n    model_config = STRICT_MUTABLE_CONFIG\n    n: int = 0\n\n"
        "class StrictWire(BaseModel):\n    model_config = STRICT_FROZEN_CONFIG\n    k: str\n\n"
        "@jezz_callable\ndef compute(x: int) -> int:\n    return x\n",
    )
    safe_api = parse_source_unit(
        "src/demo/api/entry.py",
        "from demo.core.types import (\n"
        "    CoreError, FrozenToken, Mode, MutableState, RunnerPort, ServiceEngine, StrictWire, compute\n"
        ")\n"
        "from jezz.guards import jezz_callable\n\n"
        "@jezz_callable\ndef serve(x: int) -> int:\n"
        "    _ = (Mode('fast'), CoreError(), FrozenToken(x), ServiceEngine())\n"
        "    _ = (MutableState(), StrictWire(k='a'))\n"
        "    return compute(x)\n",
    )
    safe_bp = extract_blueprint((safe_core, safe_api))
    assert len(safe_bp.buses) == 1
    assert safe_bp.buses[0].has_breaker_guard is True

    loose_model_core = parse_source_unit(
        "src/demo/core/loose.py",
        "from pydantic import BaseModel\n\nclass UnclosedSchema(BaseModel):\n    raw: str\n",
    )
    loose_model_api = parse_source_unit(
        "src/demo/api/entry.py",
        "from demo.core.loose import UnclosedSchema\n\n"
        "def build_loose(x: str) -> UnclosedSchema:\n    return UnclosedSchema(raw=x)\n",
    )
    assert extract_blueprint((loose_model_core, loose_model_api)).buses[0].has_breaker_guard is False

    mut_dc_core = parse_source_unit(
        "src/demo/core/mut_dc.py",
        "from dataclasses import dataclass\n\n@dataclass\nclass MutableBag:\n    raw: str\n",
    )
    mut_dc_api = parse_source_unit(
        "src/demo/api/entry.py",
        "from demo.core.mut_dc import MutableBag\n\n"
        "def build_bag(x: str) -> MutableBag:\n    return MutableBag(raw=x)\n",
    )
    assert extract_blueprint((mut_dc_core, mut_dc_api)).buses[0].has_breaker_guard is False


@settings(max_examples=20, deadline=None)
@given(
    cls_suffix=st.from_regex(r"[A-Z][a-z]{2,8}", fullmatch=True),
    is_closed=st.booleans(),
)
def test_property_pydantic_bus_guard_iff_strictly_closed(
    cls_suffix: str,
    is_closed: bool,
) -> None:
    """Property: Cross-room BaseModel coupling passes has_breaker_guard iff schema is closed."""
    cfg_line = "    model_config = STRICT_FROZEN_CONFIG\n" if is_closed else ""
    cfg_imp = "from jezz.guards import STRICT_FROZEN_CONFIG\n" if is_closed else ""
    core = parse_source_unit(
        "src/app/domain/models.py",
        f"from pydantic import BaseModel\n{cfg_imp}\n"
        f"class Wire{cls_suffix}(BaseModel):\n{cfg_line}    code: str\n",
    )
    gw = parse_source_unit(
        "src/app/gateway/handler.py",
        f"from app.domain.models import Wire{cls_suffix}\n\n"
        f"def wrap(c: str) -> Wire{cls_suffix}:\n    return Wire{cls_suffix}(code=c)\n",
    )
    bp = extract_blueprint((core, gw))
    assert len(bp.buses) == 1
    assert bp.buses[0].has_breaker_guard is is_closed


def test_rules_subcompartment_core_relocation() -> None:
    """INV-0173: cog, dbc, flt, and vrf relocate under src/jezz/codes/rules/ cleanly."""
    for mod_stem in ("cog", "dbc", "flt", "vrf"):
        new_rel = f"src/jezz/codes/rules/{mod_stem}.py"
        old_rel = f"src/jezz/codes/rules_{mod_stem}.py"
        assert ContainedPath.from_parts(REPO_ROOT, new_rel).resolved_path.is_file(), new_rel
        assert not ContainedPath.from_parts(REPO_ROOT, old_rel).resolved_path.exists(), old_rel


def test_polyglot_hazard_scanners_relocation() -> None:
    """INV-0174: go_hazards, rust_hazards, and ts_hazards relocate under codes/polyglot/."""
    for mod_stem in ("go_hazards", "rust_hazards", "ts_hazards"):
        new_rel = f"src/jezz/codes/polyglot/{mod_stem}.py"
        old_rel = f"src/jezz/codes/polyglot_{mod_stem}.py"
        assert ContainedPath.from_parts(REPO_ROOT, new_rel).resolved_path.is_file(), new_rel
        assert not ContainedPath.from_parts(REPO_ROOT, old_rel).resolved_path.exists(), old_rel


def test_polyglot_core_and_parsers_relocation() -> None:
    """INV-0175: cst, manifests, go, and rust relocate under codes/polyglot/."""
    for mod_stem in ("cst", "manifests", "go", "rust"):
        new_rel = f"src/jezz/codes/polyglot/{mod_stem}.py"
        old_rel = f"src/jezz/codes/polyglot_{mod_stem}.py"
        assert ContainedPath.from_parts(REPO_ROOT, new_rel).resolved_path.is_file(), new_rel
        assert not ContainedPath.from_parts(REPO_ROOT, old_rel).resolved_path.exists(), old_rel


def test_rules_subcompartment_portal_and_final_polyglot_leaves() -> None:
    """INV-0176: rules/ exposes 6 modules behind a single portal and polyglot/{ts,rules} move."""
    assert ContainedPath.from_parts(
        REPO_ROOT, "src/jezz/codes/rules/__init__.py"
    ).resolved_path.is_file()
    assert ContainedPath.from_parts(
        REPO_ROOT, "src/jezz/codes/rules/sec_obs.py"
    ).resolved_path.is_file()
    assert not ContainedPath.from_parts(
        REPO_ROOT, "src/jezz/codes/rules_sec_obs.py"
    ).resolved_path.exists()
    for mod_stem in ("ts", "rules"):
        new_rel = f"src/jezz/codes/polyglot/{mod_stem}.py"
        old_rel = f"src/jezz/codes/polyglot_{mod_stem}.py"
        assert ContainedPath.from_parts(REPO_ROOT, new_rel).resolved_path.is_file(), new_rel
        assert not ContainedPath.from_parts(REPO_ROOT, old_rel).resolved_path.exists(), old_rel

    units = discover_workspace_units(REPO_ROOT)
    assert check_cog_006(units, profile=PermitProfile.STANDARD) == []
    summary = analyze_workspace_compartments(units)
    by_key = {m.compartment_key: m for m in summary.compartments}
    rules_comp = by_key[".:jezz/codes/rules"]
    assert rules_comp.subtree_module_count == 6
    assert rules_comp.external_portal_count == 1

