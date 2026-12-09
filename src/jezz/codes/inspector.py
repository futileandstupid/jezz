"""Automated Software Building Inspector (JBC v1.3) and Pillar 1 runtime governance bridge."""

import configparser
import hashlib
import re
import tomllib
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final, Literal

import icontract
from pydantic import BaseModel, Field

from jezz.behaviors.runtime import AgentExecutionState
from jezz.codes.adapters import detect_unit_triggers, evaluate_custom_registry
from jezz.codes.ast_graph import build_workspace_ast_graph
from jezz.codes.ast_utils import RawDiscrepancy, SourceUnit, parse_source_unit
from jezz.codes.call_flow import refine_discrepancies_with_call_flow
from jezz.codes.codebook import CODE_BOOK, codes_for_triggers
from jezz.codes.compartment import check_cog_006
from jezz.codes.complexity import PermitProfile, ResolvedComplexityLimits
from jezz.codes.permits import (
    CertificateOfOccupancy,
    CodePermit,
    CodeSectionVerdict,
    CodeVariance,
    FindingDisposition,
    GateAttestation,
    InspectionFinding,
    InspectionReport,
    OccupancyRuling,
    RedTagError,
    SealDigestStr,
    Sec001AllowlistPolicy,
    issue_certificate,
)
from jezz.codes.polyglot import (
    check_polyglot_cog_003,
    check_polyglot_unit_code,
    load_cargo_toml_manifest,
    load_go_mod_manifest,
    load_package_json_manifest,
)
from jezz.codes.polyglot_ir import EcosystemManifest, InspectedUnit, PolyglotManifest, PolyglotUnit
from jezz.codes.rules import (
    check_cog_001,
    check_cog_001_and_002,
    check_cog_002,
    check_cog_003,
    check_cog_004,
    check_cog_005,
    check_dbc_001,
    check_dbc_002,
    check_dbc_003,
    check_dbc_004,
    check_dbc_005,
    check_flt_001,
    check_flt_002,
    check_flt_003,
    check_flt_004,
    check_flt_005,
    check_flt_006,
    check_obs_001,
    check_obs_002,
    check_obs_003,
    check_sec_001,
    check_sec_002,
    check_sec_003,
    check_sec_004,
    check_sec_005,
    check_sec_006,
    check_vrf_001,
    check_vrf_002,
    check_vrf_003_batch,
    check_vrf_004,
    check_vrf_005,
    check_vrf_006,
)
from jezz.codes.taxonomy import (
    CodeSeverity,
    CodeTrigger,
    CustomCodeDefinition,
    InspectionMethod,
    WorkspaceCustomCodeRegistry,
    load_workspace_custom_registry,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    NonNegativeInt,
    jezz_callable,
    read_bounded_text,
)

_PEP508_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PYPI_IMPORT_ALIASES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "agent_client_protocol": "acp",
        "attrs": "attr",
        "beautifulsoup4": "bs4",
        "gitpython": "git",
        "logfire_api": "logfire",
        "opencv_python": "cv2",
        "pillow": "PIL",
        "py_key_value_aio": "key_value",
        "pydantic_ai_backend": "pydantic_ai_backends",
        "pydantic_ai_slim": "pydantic_ai",
        "pyjwt": "jwt",
        "python_dotenv": "dotenv",
        "python_multipart": "multipart",
        "pyyaml": "yaml",
        "scikit_learn": "sklearn",
        "z3_solver": "z3",
    }
)
_DEV_EXTRA_GROUP_NAMES: Final[frozenset[str]] = frozenset(
    {"dev", "test", "tests", "testing", "lint", "docs", "typing", "typecheck"}
)

type _RuleFn = Callable[[SourceUnit], list[RawDiscrepancy]]


@dataclass(frozen=True)
class _ReportAssemblyCtx:
    """Cohesive inspection report assembly context across statutory and custom codes."""

    detected_triggers: frozenset[CodeTrigger]
    effective_ids: frozenset[str]
    unit_count: int
    reference_date: date
    custom_defs: Mapping[str, CustomCodeDefinition]


def _build_per_unit_rules() -> Mapping[str, _RuleFn]:
    rules: dict[str, _RuleFn] = {
        "JBC-DBC-001": check_dbc_001,
        "JBC-DBC-002": check_dbc_002,
        "JBC-DBC-003": check_dbc_003,
        "JBC-DBC-004": check_dbc_004,
        "JBC-DBC-005": check_dbc_005,
        "JBC-FLT-001": check_flt_001,
        "JBC-FLT-002": check_flt_002,
        "JBC-FLT-003": check_flt_003,
        "JBC-FLT-004": check_flt_004,
        "JBC-FLT-005": check_flt_005,
        "JBC-FLT-006": check_flt_006,
        "JBC-SEC-001": check_sec_001,
        "JBC-SEC-002": check_sec_002,
        "JBC-SEC-003": check_sec_003,
        "JBC-SEC-004": check_sec_004,
        "JBC-SEC-005": check_sec_005,
        "JBC-SEC-006": check_sec_006,
        "JBC-COG-001": check_cog_001,
        "JBC-COG-002": check_cog_002,
        "JBC-COG-004": check_cog_004,
        "JBC-COG-005": check_cog_005,
        "JBC-OBS-001": check_obs_001,
        "JBC-OBS-002": check_obs_002,
        "JBC-OBS-003": check_obs_003,
        "JBC-VRF-001": check_vrf_001,
        "JBC-VRF-002": check_vrf_002,
        "JBC-VRF-004": check_vrf_004,
    }
    return MappingProxyType(rules)


_PER_UNIT_RULES: Final[Mapping[str, _RuleFn]] = _build_per_unit_rules()


class ManifestDependencies(BaseModel):
    """Normalized root import names declared in ``pyproject.toml``."""

    model_config = STRICT_FROZEN_CONFIG

    runtime_roots: Annotated[frozenset[IdentifierStr], Field(max_length=4096)] = frozenset()
    dev_roots: Annotated[frozenset[IdentifierStr], Field(max_length=4096)] = frozenset()
    workspace_roots: Annotated[frozenset[IdentifierStr], Field(max_length=10_000)] = frozenset()
    sec001_policy: Sec001AllowlistPolicy = Sec001AllowlistPolicy()


@jezz_callable
def normalize_pep508_to_import_root(requirement: BoundedText) -> BoundedText:
    """Convert a PEP 508 dependency specifier (e.g., ``pydantic-ai>=2.0``) to import root."""
    match = _PEP508_NAME_RE.match(requirement)
    if match is None:
        return ""
    normalized = re.sub(r"[-.]+", "_", match.group(1)).lower()
    return _PYPI_IMPORT_ALIASES.get(normalized, normalized)


def _extract_dep_strings(raw_group: object) -> list[str]:
    if not isinstance(raw_group, list):
        return []
    return [item for item in raw_group if isinstance(item, str)]


def _collect_group_deps(section: object) -> list[str]:
    if not isinstance(section, dict):
        return []
    collected: list[str] = []
    for group_items in section.values():
        collected.extend(_extract_dep_strings(group_items))
    return collected


def _partition_optional_deps(section: object) -> tuple[list[str], list[str]]:
    if not isinstance(section, dict):
        return [], []
    runtime_extras: list[str] = []
    dev_extras: list[str] = []
    for group_name, group_items in section.items():
        specs = _extract_dep_strings(group_items)
        target = dev_extras if str(group_name).lower() in _DEV_EXTRA_GROUP_NAMES else runtime_extras
        target.extend(specs)
    return runtime_extras, dev_extras


def _expand_import_roots(specs: Sequence[str]) -> set[str]:
    roots: set[str] = set()
    for spec in specs:
        match = _PEP508_NAME_RE.match(spec)
        if match is None:
            continue
        raw_norm = re.sub(r"[-.]+", "_", match.group(1)).lower()
        roots.add(raw_norm)
        roots.add(_PYPI_IMPORT_ALIASES.get(raw_norm, raw_norm))
    return roots


@jezz_callable
def load_setup_cfg_dependencies(
    setup_cfg_target: ContainedPath,
) -> tuple[frozenset[IdentifierStr], frozenset[IdentifierStr]]:
    """Parse ``setup.cfg`` ``[options]`` and ``[options.extras_require]`` dependency roots."""
    raw_cfg = read_bounded_text(setup_cfg_target, max_bytes=524_288)
    parser = configparser.ConfigParser()
    parser.read_string(raw_cfg)
    raw_install = parser.get("options", "install_requires", fallback="")
    runtime_lines = [ln.strip() for ln in raw_install.splitlines() if ln.strip()]
    dev_lines: list[str] = []
    if parser.has_section("options.extras_require"):
        for group_name, raw_val in parser.items("options.extras_require"):
            specs = [ln.strip() for ln in raw_val.splitlines() if ln.strip()]
            dest = dev_lines if group_name.lower() in _DEV_EXTRA_GROUP_NAMES else runtime_lines
            dest.extend(specs)
    return frozenset(_expand_import_roots(runtime_lines)), frozenset(
        _expand_import_roots(dev_lines)
    )


def _package_root_from_rel_spec(raw_spec: str) -> str | None:
    trimmed = raw_spec.strip().strip("/")
    if trimmed.startswith("src/"):
        trimmed = trimmed[4:]
    head = trimmed.split("/", maxsplit=1)[0].split(".", maxsplit=1)[0]
    return head if head.isidentifier() else None


def _extract_hatch_wheel_packages(tool: dict[str, object]) -> list[str]:
    hatch = tool.get("hatch")
    build = hatch.get("build") if isinstance(hatch, dict) else None
    targets = build.get("targets") if isinstance(build, dict) else None
    wheel = targets.get("wheel") if isinstance(targets, dict) else None
    raw_pkgs = wheel.get("packages") if isinstance(wheel, dict) else None
    return _extract_dep_strings(raw_pkgs)


def _extract_pyproject_package_roots(data: dict[str, object]) -> set[str]:
    tool = data.get("tool")
    if not isinstance(tool, dict):
        return set()
    setuptools_tbl = tool.get("setuptools")
    setuptools_pkgs = (
        _extract_dep_strings(setuptools_tbl.get("packages"))
        if isinstance(setuptools_tbl, dict)
        else []
    )
    roots: set[str] = set()
    for raw in (*_extract_hatch_wheel_packages(tool), *setuptools_pkgs):
        pkg = _package_root_from_rel_spec(raw)
        if pkg is not None:
            roots.add(pkg)
    return roots


def _discover_src_layout_roots(repo_root: Path) -> set[str]:
    src_contained = ContainedPath.from_parts(repo_root.resolve(), "src")
    if not src_contained.resolved_path.is_dir():
        return set()
    roots: set[str] = set()
    for entry in sorted(src_contained.resolved_path.iterdir()):
        candidate = entry.stem if entry.suffix == ".py" and entry.is_file() else entry.name
        if (entry.is_dir() or entry.suffix == ".py") and candidate.isidentifier():
            roots.add(candidate)
    return roots - {"__init__"}


@jezz_callable
def load_pyproject_dependencies(pyproject_target: ContainedPath) -> ManifestDependencies:
    """Parse ``pyproject.toml`` to extract runtime, dev, and project import roots."""
    raw_toml = read_bounded_text(pyproject_target, max_bytes=524_288)
    data = tomllib.loads(raw_toml)
    project = data.get("project", {})
    opt_runtime_specs, opt_dev_specs = _partition_optional_deps(
        project.get("optional-dependencies", {})
    )
    runtime_specs = [
        *_extract_dep_strings(project.get("dependencies", [])),
        *opt_runtime_specs,
    ]
    runtime_roots = _expand_import_roots(runtime_specs)

    dev_specs = [
        *_collect_group_deps(data.get("dependency-groups", {})),
        *opt_dev_specs,
    ]
    dev_roots = _expand_import_roots(dev_specs)

    ws_roots: set[str] = {"tests", *_extract_pyproject_package_roots(data)}
    proj_name = project.get("name")
    if isinstance(proj_name, str) and proj_name:
        ws_roots.add(normalize_pep508_to_import_root(proj_name))

    return ManifestDependencies(
        runtime_roots=frozenset(runtime_roots),
        dev_roots=frozenset(dev_roots),
        workspace_roots=frozenset(ws_roots),
    )


@jezz_callable
def load_workspace_units(
    repo_root: Path,
    *,
    target_dirs: Annotated[Sequence[IdentifierStr], Field(max_length=64)] = ("src", "tests"),
) -> Annotated[tuple[SourceUnit, ...], InstanceGuard(tuple)]:
    """Load and parse all Python ``.py`` files under ``target_dirs`` inside ``repo_root``."""
    resolved_root = repo_root.resolve()
    units: list[SourceUnit] = []
    for rel_dir in target_dirs:
        dir_contained = ContainedPath.from_parts(resolved_root, rel_dir)
        if not dir_contained.resolved_path.exists():
            continue
        for py_path in sorted(dir_contained.resolved_path.rglob("*.py")):
            rel_posix = py_path.relative_to(resolved_root).as_posix()
            file_contained = ContainedPath.from_parts(resolved_root, rel_posix)
            source = read_bounded_text(file_contained)
            units.append(parse_source_unit(file_contained.relative_posix, source))
    return tuple(units)


@icontract.require(lambda units: len(units) >= 1, "At least one InspectedUnit is required.")
@icontract.ensure(lambda result: len(result) == 64)
@jezz_callable
def compute_units_digest(
    units: Annotated[Sequence[InspectedUnit], Field(min_length=1, max_length=100_000)],
) -> Annotated[str, Field(min_length=64, max_length=64)]:
    """Compute a deterministic SHA-256 hex digest over sorted ``(file_path, source)`` pairs."""
    hasher = hashlib.sha256()
    for unit in sorted(units, key=lambda u: u.file_path):
        hasher.update(unit.file_path.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(unit.source.encode("utf-8"))
        hasher.update(b"\x00")
    return hasher.hexdigest()


def _detect_triggers_raw(units: Sequence[InspectedUnit]) -> frozenset[CodeTrigger]:
    detected: set[CodeTrigger] = {CodeTrigger.UNIVERSAL}
    for unit in units:
        detected |= detect_unit_triggers(unit)
    return frozenset(detected)


@jezz_callable
def detect_hazard_triggers(
    units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
) -> Annotated[frozenset[CodeTrigger], InstanceGuard(frozenset)]:
    """Auto-detect occupancy/hazard triggers across ``units`` so hazards cannot go unbound."""
    return _detect_triggers_raw(units)


def _format_expired_variance_message(base_message: str, expired_var: CodeVariance) -> str:
    sunset = expired_var.expires_on.isoformat() if expired_var.expires_on is not None else "unknown"
    suffix = f" [Expired variance '{expired_var.variance_id}' (sunset {sunset})]"
    combined = f"{base_message}{suffix}"
    return combined if len(combined) <= 1024 else f"{combined[:1021]}..."


def _resolve_code_meta(
    code_id: str,
    custom_defs: Mapping[str, CustomCodeDefinition],
) -> tuple[CodeSeverity, InspectionMethod, bool]:
    builtin = CODE_BOOK.get(code_id)
    if builtin is not None:
        return builtin.severity, builtin.inspection_method, builtin.variance_permitted
    custom = custom_defs.get(code_id)
    if custom is not None:
        return custom.severity, custom.inspection_method, custom.variance_permitted
    return CodeSeverity.LIFE_SAFETY, InspectionMethod.AST_STATIC, False


def _validate_declared_custom_variances(
    permit: CodePermit,
    custom_defs: Mapping[str, CustomCodeDefinition],
) -> None:
    for var in permit.variances:
        if var.code_id in CODE_BOOK:
            continue
        custom = custom_defs.get(var.code_id)
        if custom is not None and not custom.variance_permitted:
            msg = (
                f"Code '{var.code_id}' ({custom.severity}) is non-waivable; "
                f"variance '{var.variance_id}' denied."
            )
            raise ValueError(msg)


def _apply_permit_variances(
    discrepancies: Sequence[RawDiscrepancy],
    permit: CodePermit,
    reference_date: date,
    custom_defs: Mapping[str, CustomCodeDefinition],
) -> list[InspectionFinding]:
    if not permit.variances:
        return [
            InspectionFinding.model_construct(
                code_id=raw.code_id,
                severity=_resolve_code_meta(raw.code_id, custom_defs)[0],
                disposition=FindingDisposition.VIOLATION,
                location=raw.location,
                message=raw.message,
                remediation=raw.remediation,
                variance_id=None,
            )
            for raw in discrepancies
        ]
    _validate_declared_custom_variances(permit, custom_defs)
    findings: list[InspectionFinding] = []
    for raw in discrepancies:
        severity, _method, waivable = _resolve_code_meta(raw.code_id, custom_defs)
        matched_var = permit.find_variance(raw.code_id, raw.location, reference_date=reference_date)
        if matched_var is not None:
            if not waivable:
                msg = f"Code '{raw.code_id}' ({severity}) is non-waivable; variance denied."
                raise ValueError(msg)
            findings.append(
                InspectionFinding(
                    code_id=raw.code_id,
                    severity=severity,
                    disposition=FindingDisposition.VARIANCE_WAIVED,
                    location=raw.location,
                    message=raw.message,
                    remediation=raw.remediation,
                    variance_id=matched_var.variance_id,
                )
            )
            continue
        expired_var = permit.find_expired_variance(
            raw.code_id, raw.location, reference_date=reference_date
        )
        message = (
            _format_expired_variance_message(raw.message, expired_var)
            if expired_var is not None
            else raw.message
        )
        findings.append(
            InspectionFinding(
                code_id=raw.code_id,
                severity=severity,
                disposition=FindingDisposition.VIOLATION,
                location=raw.location,
                message=message,
                remediation=raw.remediation,
            )
        )
    return findings


def _build_section_verdicts(
    findings: Sequence[InspectionFinding],
    ctx: _ReportAssemblyCtx,
) -> tuple[CodeSectionVerdict, ...]:
    by_code: dict[str, list[InspectionFinding]] = {cid: [] for cid in ctx.effective_ids}
    for finding in findings:
        if finding.code_id in by_code:
            by_code[finding.code_id].append(finding)

    verdicts: list[CodeSectionVerdict] = []
    for cid in sorted(ctx.effective_ids):
        items = by_code[cid]
        violations = sum(1 for f in items if f.disposition == FindingDisposition.VIOLATION)
        waived = sum(1 for f in items if f.disposition == FindingDisposition.VARIANCE_WAIVED)
        _sev, method, _waivable = _resolve_code_meta(cid, ctx.custom_defs)
        summary = (
            f"Inspected {ctx.unit_count} unit(s) via {method}: "
            f"{violations} violation(s), {waived} waived."
        )
        verdicts.append(
            CodeSectionVerdict(
                code_id=cid,
                passed=(violations == 0),
                violation_count=violations,
                waived_count=waived,
                evidence_summary=summary,
            )
        )
    return tuple(verdicts)


def _derive_ruling(verdicts: Sequence[CodeSectionVerdict]) -> OccupancyRuling:
    if any(not v.passed for v in verdicts):
        return OccupancyRuling.RED_TAG
    if any(v.waived_count > 0 for v in verdicts):
        return OccupancyRuling.APPROVED_WITH_VARIANCES
    return OccupancyRuling.APPROVED


def _assemble_report_internal(
    permit: CodePermit,
    raw_discrepancies: Sequence[RawDiscrepancy],
    ctx: _ReportAssemblyCtx,
) -> InspectionReport:
    findings = _apply_permit_variances(
        raw_discrepancies, permit, ctx.reference_date, ctx.custom_defs
    )
    verdicts = _build_section_verdicts(findings, ctx)
    ruling = _derive_ruling(verdicts)
    if not permit.variances:
        return InspectionReport.model_construct(
            permit_id=permit.permit_id,
            ruling=ruling,
            auto_detected_triggers=ctx.detected_triggers,
            effective_code_ids=ctx.effective_ids,
            section_verdicts=verdicts,
            findings=tuple(findings),
        )
    return InspectionReport(
        permit_id=permit.permit_id,
        ruling=ruling,
        auto_detected_triggers=ctx.detected_triggers,
        effective_code_ids=ctx.effective_ids,
        section_verdicts=verdicts,
        findings=tuple(findings),
    )


@jezz_callable
def assemble_inspection_report(
    permit: Annotated[CodePermit, InstanceGuard(CodePermit)],
    detected_triggers: Annotated[frozenset[CodeTrigger], InstanceGuard(frozenset)],
    effective_ids: Annotated[frozenset[IdentifierStr], InstanceGuard(frozenset)],
    raw_discrepancies: Annotated[Sequence[RawDiscrepancy], InstanceGuard(Sequence)],
    unit_count: NonNegativeInt,
    reference_date: date,
) -> Annotated[InspectionReport, InstanceGuard(InspectionReport)]:
    """Apply active/expired variances and assemble a canonical ``InspectionReport``."""
    ctx = _ReportAssemblyCtx(
        detected_triggers=detected_triggers,
        effective_ids=effective_ids,
        unit_count=unit_count,
        reference_date=reference_date,
        custom_defs=MappingProxyType({}),
    )
    return _assemble_report_internal(permit, raw_discrepancies, ctx)


def _partition_inspected_units(
    units: Sequence[InspectedUnit],
) -> tuple[list[SourceUnit], list[PolyglotUnit]]:
    py_units: list[SourceUnit] = []
    poly_units: list[PolyglotUnit] = []
    for unit in units:
        if isinstance(unit, SourceUnit):
            py_units.append(unit)
        else:
            poly_units.append(unit)
    return py_units, poly_units


def _run_python_per_unit_code(
    manifest: ManifestDependencies,
    code_id: str,
    units: Sequence[SourceUnit],
    limits: ResolvedComplexityLimits | None = None,
    context_units: Sequence[InspectedUnit] | None = None,
) -> list[RawDiscrepancy]:
    if code_id == "JBC-COG-001":
        return [item for unit in units for item in check_cog_001(unit, limits=limits)]
    if code_id == "JBC-COG-002":
        return [item for unit in units for item in check_cog_002(unit, limits=limits)]
    if code_id == "JBC-COG-005":
        graph = build_workspace_ast_graph(context_units if context_units is not None else units)
        return [item for unit in units for item in check_cog_005(unit, ast_graph=graph)]
    if code_id == "JBC-SEC-001":
        pol = manifest.sec001_policy
        return [item for unit in units for item in check_sec_001(unit, sec001_policy=pol)]
    rule_fn = _PER_UNIT_RULES.get(code_id)
    if rule_fn is not None:
        return [item for unit in units for item in rule_fn(unit)]
    if code_id == "JBC-VRF-003":
        unit_roots = {
            u.module_name.split(".", maxsplit=1)[0]
            for u in units
            if u.module_name and not u.is_test_file
        }
        return check_vrf_003_batch(
            units,
            runtime_roots=manifest.runtime_roots,
            dev_roots=manifest.dev_roots,
            workspace_roots=manifest.workspace_roots | unit_roots,
        )
    return []


def _run_polyglot_per_unit_code(
    poly_manifest: PolyglotManifest,
    code_id: str,
    units: Sequence[PolyglotUnit],
    limits: ResolvedComplexityLimits | None = None,
) -> list[RawDiscrepancy]:
    if not units:
        return []
    local_roots = frozenset(
        u.module_name.split(".", maxsplit=1)[0]
        for u in units
        if u.module_name and not u.is_test_file
    )
    return [
        item
        for unit in units
        for item in check_polyglot_unit_code(
            code_id, unit, poly_manifest, local_roots=local_roots, limits=limits
        )
    ]


def _collect_per_unit_raw(
    manifest: ManifestDependencies,
    units: Sequence[InspectedUnit],
    active_code_ids: AbstractSet[str],
    polyglot_manifest: PolyglotManifest | None = None,
    limits: ResolvedComplexityLimits | None = None,
    context_units: Sequence[InspectedUnit] | None = None,
) -> list[RawDiscrepancy]:
    py_units, poly_units = _partition_inspected_units(units)
    eff_ctx = context_units if context_units is not None else units
    eff_poly = polyglot_manifest or PolyglotManifest()
    discrepancies: list[RawDiscrepancy] = []
    both_cog = "JBC-COG-001" in active_code_ids and "JBC-COG-002" in active_code_ids
    for code_id in sorted(active_code_ids):
        if py_units:
            if both_cog and code_id == "JBC-COG-001":
                discrepancies.extend(
                    item for u in py_units for item in check_cog_001_and_002(u, limits=limits)
                )
            elif not (both_cog and code_id == "JBC-COG-002"):
                discrepancies.extend(
                    _run_python_per_unit_code(manifest, code_id, py_units, limits, eff_ctx)
                )
        if poly_units:
            discrepancies.extend(_run_polyglot_per_unit_code(eff_poly, code_id, poly_units, limits))
    return discrepancies


@jezz_callable
def collect_per_unit_discrepancies(
    manifest: Annotated[ManifestDependencies, InstanceGuard(ManifestDependencies)],
    units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
    active_code_ids: Annotated[AbstractSet[IdentifierStr], InstanceGuard(AbstractSet)],
    *,
    polyglot_manifest: PolyglotManifest | None = None,
    limits: ResolvedComplexityLimits | None = None,
    context_units: Sequence[InspectedUnit] | None = None,
) -> Annotated[list[RawDiscrepancy], InstanceGuard(list)]:
    """Run all per-unit static AST/CST/lexical/cohesion codes across ``units``."""
    return _collect_per_unit_raw(
        manifest, units, active_code_ids, polyglot_manifest, limits, context_units
    )


def _collect_whole_graph_statutory_discrepancies(
    units: Sequence[InspectedUnit],
    py_units: Sequence[SourceUnit],
    poly_units: Sequence[PolyglotUnit],
    active_code_ids: AbstractSet[str],
    profile: PermitProfile,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if "JBC-COG-003" in active_code_ids:
        if py_units:
            out.extend(check_cog_003(py_units))
        if poly_units:
            out.extend(check_polyglot_cog_003(poly_units))
    if "JBC-COG-006" in active_code_ids:
        out.extend(check_cog_006(units, profile=profile))
    return out


def _extract_sec001_bins(raw_data: dict[str, object], *, is_pyproject: bool) -> dict[str, object]:
    if is_pyproject:
        tool = raw_data.get("tool")
        jezz_tbl = tool.get("jezz") if isinstance(tool, dict) else None
        sec = jezz_tbl.get("sec_001") if isinstance(jezz_tbl, dict) else None
    else:
        sec = raw_data.get("sec_001")
    bins = sec.get("allowed_binaries") if isinstance(sec, dict) else None
    return bins if isinstance(bins, dict) else {}


def _load_workspace_sec001_policy(resolved_root: Path) -> Sec001AllowlistPolicy:
    merged: dict[str, object] = {}
    for cfg_name, is_py in (("pyproject.toml", True), ("jezz.toml", False)):
        cfg = ContainedPath.from_parts(resolved_root, cfg_name)
        if cfg.resolved_path.is_file():
            data = tomllib.loads(read_bounded_text(cfg, max_bytes=524_288))
            merged.update(_extract_sec001_bins(data, is_pyproject=is_py))
    return (
        Sec001AllowlistPolicy.model_validate({"allowed_binaries": merged})
        if merged
        else Sec001AllowlistPolicy()
    )


def _load_python_manifest_for_repo(repo_root: Path) -> ManifestDependencies:
    pyproject = ContainedPath.from_parts(repo_root, "pyproject.toml")
    base = (
        load_pyproject_dependencies(pyproject)
        if pyproject.resolved_path.is_file()
        else ManifestDependencies()
    )
    src_roots = _discover_src_layout_roots(repo_root)
    sec_pol = _load_workspace_sec001_policy(repo_root)
    setup_cfg = ContainedPath.from_parts(repo_root, "setup.cfg")
    cfg_run, cfg_dev = (
        load_setup_cfg_dependencies(setup_cfg)
        if setup_cfg.resolved_path.is_file()
        else (frozenset(), frozenset())
    )
    return ManifestDependencies(
        runtime_roots=frozenset(base.runtime_roots | cfg_run),
        dev_roots=frozenset(base.dev_roots | cfg_dev),
        workspace_roots=frozenset(base.workspace_roots | src_roots),
        sec001_policy=sec_pol,
    )


class BuildingInspector:
    """Deterministic polyglot enforcement engine for the Jezz Software Building Code (JBC v1.3)."""

    @jezz_callable
    def __init__(
        self,
        manifest: ManifestDependencies | None = None,
        *,
        polyglot_manifest: PolyglotManifest | None = None,
        custom_registry: WorkspaceCustomCodeRegistry | None = None,
        workspace_root: Path | None = None,
    ) -> None:
        py_manifest = manifest or ManifestDependencies(workspace_roots=frozenset({"jezz"}))
        self.manifest = py_manifest
        self.polyglot_manifest = polyglot_manifest or PolyglotManifest(
            python=EcosystemManifest(
                runtime_roots=py_manifest.runtime_roots,
                dev_roots=py_manifest.dev_roots,
                workspace_roots=py_manifest.workspace_roots,
            )
        )
        self.custom_registry = custom_registry or WorkspaceCustomCodeRegistry()
        self.workspace_root = workspace_root.resolve() if workspace_root is not None else None

    @classmethod
    @jezz_callable
    def from_workspace(
        cls,
        repo_root: Path,
        *,
        allow_custom_plugins: bool | None = None,
    ) -> BuildingInspector:
        """Create a ``BuildingInspector`` grounded in manifests and ``.jezz/codes`` provisions."""
        resolved_root = repo_root.resolve()
        py_manifest = _load_python_manifest_for_repo(resolved_root)
        poly_manifest = PolyglotManifest(
            python=EcosystemManifest(
                runtime_roots=py_manifest.runtime_roots,
                dev_roots=py_manifest.dev_roots,
                workspace_roots=py_manifest.workspace_roots,
            ),
            typescript=load_package_json_manifest(resolved_root),
            rust=load_cargo_toml_manifest(resolved_root),
            go=load_go_mod_manifest(resolved_root),
        )
        custom_reg = load_workspace_custom_registry(
            resolved_root, allow_custom_plugins=allow_custom_plugins
        )
        return BuildingInspector(
            manifest=py_manifest,
            polyglot_manifest=poly_manifest,
            custom_registry=custom_reg,
            workspace_root=resolved_root,
        )

    @jezz_callable
    def custom_definitions(self) -> Mapping[IdentifierStr, CustomCodeDefinition]:
        """Return an immutable mapping of loaded custom code IDs to ``CustomCodeDefinition``s."""
        return MappingProxyType(
            {s.definition.code_id: s.definition for s in self.custom_registry.codes}
        )

    @jezz_callable
    def assemble_report(
        self,
        permit: Annotated[CodePermit, InstanceGuard(CodePermit)],
        detected_triggers: Annotated[frozenset[CodeTrigger], InstanceGuard(frozenset)],
        effective_ids: Annotated[frozenset[IdentifierStr], InstanceGuard(frozenset)],
        raw_discrepancies: Annotated[Sequence[RawDiscrepancy], InstanceGuard(Sequence)],
        unit_count: NonNegativeInt,
        reference_date: date,
    ) -> Annotated[InspectionReport, InstanceGuard(InspectionReport)]:
        """Assemble an ``InspectionReport`` across bound statutory and custom definitions."""
        ctx = _ReportAssemblyCtx(
            detected_triggers=detected_triggers,
            effective_ids=effective_ids,
            unit_count=unit_count,
            reference_date=reference_date,
            custom_defs=self.custom_definitions(),
        )
        return _assemble_report_internal(permit, raw_discrepancies, ctx)

    def _collect_static_discrepancies(
        self,
        units: Sequence[InspectedUnit],
        active_code_ids: AbstractSet[str],
        limits: ResolvedComplexityLimits | None = None,
        profile: PermitProfile = PermitProfile.STANDARD,
    ) -> list[RawDiscrepancy]:
        py_units, poly_units = _partition_inspected_units(units)
        per_unit_ids = frozenset(
            cid
            for cid in active_code_ids
            if cid in CODE_BOOK and cid not in {"JBC-COG-003", "JBC-COG-006"}
        )
        discrepancies = [
            *_collect_whole_graph_statutory_discrepancies(
                units, py_units, poly_units, active_code_ids, profile
            ),
            *_collect_per_unit_raw(
                self.manifest,
                units,
                per_unit_ids,
                self.polyglot_manifest,
                limits,
                units,
            ),
        ]
        refined = refine_discrepancies_with_call_flow(
            units,
            discrepancies,
            frozenset(active_code_ids),
        )
        custom_hits = evaluate_custom_registry(
            self.custom_registry,
            units,
            frozenset(active_code_ids),
            workspace_root=self.workspace_root,
        )
        return [*refined, *custom_hits]

    @jezz_callable
    def inspect_rough_in(
        self,
        units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
        *,
        permit: CodePermit | None = None,
        reference_date: date | None = None,
    ) -> Annotated[InspectionReport, InstanceGuard(InspectionReport)]:
        """Run static AST/CST/graph/lexical rough-in inspection (BHV-18 VERIFY_STATIC)."""
        active_permit = permit or CodePermit.full_book(permit_id="PERMIT-ROUGH-IN")
        active_date = reference_date if reference_date is not None else datetime.now(UTC).date()
        detected = _detect_triggers_raw(units)
        triggered_ids = {c.code_id for c in codes_for_triggers(detected)}
        custom_ids = {
            s.definition.code_id
            for s in self.custom_registry.codes
            if s.definition.triggers & detected
        }
        candidate_ids = active_permit.bound_code_ids | triggered_ids | custom_ids
        static_ids = frozenset(
            cid
            for cid in candidate_ids
            if cid not in CODE_BOOK
            or CODE_BOOK[cid].inspection_method != InspectionMethod.GATE_ATTESTATION
        )
        raw = self._collect_static_discrepancies(
            units,
            static_ids,
            limits=active_permit.effective_complexity_limits(),
            profile=active_permit.profile,
        )
        ctx = _ReportAssemblyCtx(
            detected, static_ids, len(units), active_date, self.custom_definitions()
        )
        return _assemble_report_internal(active_permit, raw, ctx)

    @jezz_callable
    def inspect_final(
        self,
        units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
        *,
        permit: CodePermit | None = None,
        attestations: Annotated[Sequence[GateAttestation], Field(max_length=64)] = (),
        reference_date: date | None = None,
    ) -> Annotated[InspectionReport, InstanceGuard(InspectionReport)]:
        """Run full rough-in + gate-attestation final inspection for occupancy certification."""
        active_permit = permit or CodePermit.full_book(permit_id="PERMIT-FINAL")
        active_date = reference_date if reference_date is not None else datetime.now(UTC).date()
        detected = _detect_triggers_raw(units)
        triggered_ids = {c.code_id for c in codes_for_triggers(detected)}
        custom_ids = {
            s.definition.code_id
            for s in self.custom_registry.codes
            if s.definition.triggers & detected
        }
        effective_ids = frozenset(active_permit.bound_code_ids | triggered_ids | custom_ids)

        raw = self._collect_static_discrepancies(
            units,
            effective_ids,
            limits=active_permit.effective_complexity_limits(),
            profile=active_permit.profile,
        )
        if "JBC-VRF-005" in effective_ids:
            raw.extend(check_vrf_005(attestations))
        if "JBC-VRF-006" in effective_ids:
            raw.extend(check_vrf_006(attestations))

        ctx = _ReportAssemblyCtx(
            detected, effective_ids, len(units), active_date, self.custom_definitions()
        )
        return _assemble_report_internal(active_permit, raw, ctx)


@jezz_callable
def bind_permit_to_state(state: AgentExecutionState, permit: CodePermit) -> None:
    """Bind a ``CodePermit`` into Pillar 1 ``AgentExecutionState`` (BHV-03 BIND_CODES)."""
    state.problem.bound_code_ids = set(permit.bound_code_ids)


@jezz_callable
def record_inspection_to_state(
    state: AgentExecutionState,
    report: InspectionReport,
    *,
    stage: Literal["rough_in", "final"],
) -> None:
    """Record an ``InspectionReport`` into Pillar 1 ``EvidenceState``."""
    state.evidence.static_checks_passed = report.is_occupiable
    if stage == "final":
        state.evidence.dynamic_checks_passed = report.is_occupiable
    state.evidence.verification_records.append(
        f"{stage}:{report.permit_id}:{report.ruling}:{len(report.unwaived_violations())}_violations"
    )


@jezz_callable
def certify_occupancy_in_state(
    state: AgentExecutionState,
    report: InspectionReport,
    *,
    artifact_digest: Annotated[str, Field(min_length=8, max_length=128)],
    blueprint_netlist_digest: SealDigestStr | None = None,
) -> CertificateOfOccupancy:
    """Enforce bound-code coverage and issue a ``CertificateOfOccupancy`` at BHV-21 CERTIFY."""
    if not state.problem.bound_code_ids:
        msg = "Cannot certify occupancy when ProblemState.bound_code_ids is empty."
        raise RedTagError(msg, report)

    uninspected = state.problem.bound_code_ids - set(report.effective_code_ids)
    if uninspected:
        msg = f"Bound codes were omitted from final inspection: {sorted(uninspected)}."
        raise RedTagError(msg, report)

    certificate = issue_certificate(
        report,
        artifact_digest=artifact_digest,
        blueprint_netlist_digest=blueprint_netlist_digest,
    )
    state.evidence.certified = True
    state.workspace.sealed_commit = certificate.inspector_seal
    return certificate
