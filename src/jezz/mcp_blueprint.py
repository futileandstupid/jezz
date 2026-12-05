"""MCP tool handlers for BlueprintGraph, LVS, Z3 SMT proofs, Permits, Custom Codes, & Learning."""

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, Field, TypeAdapter, ValidationError

from jezz.agents import (
    LearningEntry,
    OrchestratorObservationInput,
    TelemetryEvent,
    TelemetryEventKind,
    record_orchestrator_observation,
)
from jezz.codes.adapters import parse_any_source_unit, verify_custom_code_fixtures
from jezz.codes.blueprint import (
    BlueprintGraph,
    InvariantIdStr,
    RedlineDelta,
    extract_blueprint,
)
from jezz.codes.blueprint_lvs import (
    BlueprintLvsReport,
    apply_blueprint_redlines,
    verify_blueprint_lvs,
)
from jezz.codes.complexity import PermitProfile
from jezz.codes.discovery import (
    discover_workspace_units,
    load_contained_permit,
    onboard_conventions_from_file,
    onboard_conventions_from_text,
    read_contained_json,
)
from jezz.codes.polyglot_ir import InspectedUnit, is_supported_source_path
from jezz.codes.smt import BoundedSolverTimeoutMs, SmtProofReport, prove_workspace_contracts
from jezz.codes.taxonomy import (
    CodeOnboardingReport,
    CustomBuildingCodeSpec,
    CustomCodeVerificationReport,
    parse_custom_code_toml,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    ShortText,
    SourceCodeText,
    jezz_callable,
    read_bounded_text,
)
from jezz.hooks import ActiveWorkPermit
from jezz.mcp_charter import (
    CharterWireJson,
    OpenPermitToolArgs,
    PermitSealReceipt,
    PermitStatusReport,
    SealPermitToolArgs,
    VerifyRedToolArgs,
    run_mcp_open_permit,
    run_mcp_permit_status,
    run_mcp_seal_permit,
    run_mcp_verify_red_test,
)
from jezz.mcp_reload import HotReloadSupervisor

type GuardedSupervisor = Annotated[HotReloadSupervisor, InstanceGuard(HotReloadSupervisor)]
type GuardedServer = Annotated[MCPServer[object], InstanceGuard(MCPServer)]
type TargetDirsTuple = Annotated[
    tuple[IdentifierStr, ...],
    WIRE_TUPLE_VALIDATOR,
    Field(max_length=64),
]
type InvariantBindingsTuple = Annotated[
    tuple[tuple[InvariantIdStr, IdentifierStr], ...],
    WIRE_TUPLE_VALIDATOR,
    Field(max_length=512),
]

_REDLINE_LIST_ADAPTER: Final[TypeAdapter[tuple[RedlineDelta, ...]]] = TypeAdapter(
    tuple[RedlineDelta, ...]
)


def _restore_json_str(raw_value: object) -> object:
    if isinstance(raw_value, dict | list):
        return json.dumps(raw_value)
    return raw_value


_BLUEPRINT_WIRE_JSON_VALIDATOR: Final[BeforeValidator] = BeforeValidator(_restore_json_str)
type BlueprintWireJson = Annotated[
    str,
    _BLUEPRINT_WIRE_JSON_VALIDATOR,
    Field(min_length=2, max_length=2_000_000),
]


class BlueprintExtractToolArgs(BaseModel):
    """Typed IPC argument bundle for ``jbc_extract_blueprint``."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    target_dirs: TargetDirsTuple = ()
    title: ShortText = "Workspace Blueprint"
    permit_path: IdentifierStr | None = None
    redlines_json: BlueprintWireJson | None = None
    invariant_bindings: InvariantBindingsTuple = ()


class BlueprintLvsToolArgs(BaseModel):
    """Typed IPC argument bundle for ``jbc_verify_blueprint_lvs``."""

    model_config = STRICT_FROZEN_CONFIG

    target_blueprint_json: BlueprintWireJson | None = None
    target_blueprint_path: IdentifierStr | None = None
    workspace_subpath: IdentifierStr = "."
    target_dirs: TargetDirsTuple = ()
    permit_path: IdentifierStr | None = None


class SmtProveToolArgs(BaseModel):
    """Typed IPC argument bundle for ``jbc_prove_contracts``."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    target_dirs: TargetDirsTuple = ()
    symbol_filter: IdentifierStr | None = None
    timeout_ms: BoundedSolverTimeoutMs = 500
    file_path: IdentifierStr | None = None
    source_code: SourceCodeText | None = None


class CustomCodeVerifyToolArgs(BaseModel):
    """Typed IPC argument bundle for ``jbc_verify_custom_code``."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    code_path: IdentifierStr | None = None
    code_toml: SourceCodeText | None = None
    code_json: BlueprintWireJson | None = None


class CustomCodeOnboardToolArgs(BaseModel):
    """Typed IPC argument bundle for ``jbc_onboard_custom_code``."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    conventions_path: IdentifierStr | None = None
    prose_text: SourceCodeText | None = None
    prefix: IdentifierStr = "LOC"
    write_to_workspace: bool = False


class ObservationRecordToolArgs(BaseModel):
    """Typed IPC argument bundle for ``pce_record_observation``."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    kind: TelemetryEventKind
    summary: SourceCodeText
    remediation_hint: SourceCodeText = ""
    code_ids: TargetDirsTuple = ()
    subagent_role: IdentifierStr | None = None
    promote_immediately: bool = False


class ObservationReceipt(BaseModel):
    """Structured receipt returned by ``pce_record_observation``."""

    model_config = STRICT_FROZEN_CONFIG

    event: TelemetryEvent
    promoted_learning: LearningEntry | None = None


class _ExtendedReloadArgs(BaseModel):
    """Closed IPC envelope for WorkPermit, Custom Code, and Learning reload worker calls."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    open_permit_args: OpenPermitToolArgs | None = None
    verify_red_args: VerifyRedToolArgs | None = None
    seal_permit_args: SealPermitToolArgs | None = None
    custom_verify_args: CustomCodeVerifyToolArgs | None = None
    custom_onboard_args: CustomCodeOnboardToolArgs | None = None
    record_obs_args: ObservationRecordToolArgs | None = None


def _run_blueprint_tool_safely[ResultT](operation: Callable[[], ResultT]) -> ResultT:
    try:
        return operation()
    except ToolError:
        raise
    except (
        FileNotFoundError,
        SyntaxError,
        UnicodeDecodeError,
        ValidationError,
        ValueError,
        BudgetExceededError,
        OSError,
    ) as exc:
        detail = str(exc) or type(exc).__name__
        raise ToolError(detail) from exc


def _resolve_repo_dir(anchor_root: Path, workspace_subpath: str) -> Path:
    contained = ContainedPath.from_parts(anchor_root, workspace_subpath)
    if not contained.resolved_path.is_dir():
        msg = f"Workspace directory does not exist: '{workspace_subpath}'."
        raise FileNotFoundError(msg)
    return contained.resolved_path


def _resolve_profile(anchor_root: Path, permit_path: str | None) -> PermitProfile:
    if permit_path is None:
        return PermitProfile.STANDARD
    permit = load_contained_permit(ContainedPath.from_parts(anchor_root, permit_path))
    return permit.profile if permit is not None else PermitProfile.STANDARD


def _load_target_blueprint(
    anchor_root: Path,
    target_path: IdentifierStr | None,
    target_json: str | None,
) -> BlueprintGraph:
    if (target_path is None) == (target_json is None):
        msg = "Specify exactly one of 'target_blueprint_path' or 'target_blueprint_json'."
        raise ToolError(msg)
    if target_json is not None:
        return BlueprintGraph.model_validate_json(target_json)
    contained = ContainedPath.from_parts(anchor_root, target_path or "")
    return BlueprintGraph.model_validate_json(read_contained_json(contained))


@jezz_callable
def run_mcp_extract_blueprint(
    anchor_root: Path,
    args: BlueprintExtractToolArgs,
) -> BlueprintGraph:
    """Extract canonical BlueprintGraph (and apply optional redlines) under ``anchor_root``."""

    def _op() -> BlueprintGraph:
        repo = _resolve_repo_dir(anchor_root, args.workspace_subpath)
        profile = _resolve_profile(anchor_root, args.permit_path)
        units = discover_workspace_units(repo, target_dirs=args.target_dirs)
        baseline = extract_blueprint(
            units,
            title=args.title,
            profile=profile,
            invariant_bindings=args.invariant_bindings,
        )
        if args.redlines_json is None:
            return baseline
        deltas = _REDLINE_LIST_ADAPTER.validate_json(args.redlines_json)
        return apply_blueprint_redlines(baseline, deltas, title=args.title)

    return _run_blueprint_tool_safely(_op)


@jezz_callable
def run_mcp_verify_blueprint_lvs(
    anchor_root: Path,
    args: BlueprintLvsToolArgs,
) -> BlueprintLvsReport:
    """Verify physical workspace layout against a target BlueprintGraph schematic via LVS."""

    def _op() -> BlueprintLvsReport:
        repo = _resolve_repo_dir(anchor_root, args.workspace_subpath)
        target_bp = _load_target_blueprint(
            anchor_root, args.target_blueprint_path, args.target_blueprint_json
        )
        profile = (
            _resolve_profile(anchor_root, args.permit_path)
            if args.permit_path is not None
            else target_bp.profile
        )
        bindings = tuple(
            (ip.invariant_id, ip.verification_symbol) for ip in target_bp.invariant_pins
        )
        units = discover_workspace_units(repo, target_dirs=args.target_dirs)
        actual_bp = extract_blueprint(
            units,
            title=target_bp.title,
            profile=profile,
            invariant_bindings=bindings,
        )
        return verify_blueprint_lvs(actual_bp, target_bp, units=units)

    return _run_blueprint_tool_safely(_op)


def _make_extract_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., BlueprintGraph]:
    def _extract_tool(
        workspace_subpath: IdentifierStr = ".",
        target_dirs: TargetDirsTuple = (),
        title: ShortText = "Workspace Blueprint",
        permit_path: IdentifierStr | None = None,
        redlines_json: BlueprintWireJson | None = None,
        invariant_bindings: InvariantBindingsTuple = (),
    ) -> BlueprintGraph:
        req = BlueprintExtractToolArgs(
            workspace_subpath=workspace_subpath,
            target_dirs=target_dirs,
            title=title,
            permit_path=permit_path,
            redlines_json=redlines_json,
            invariant_bindings=invariant_bindings,
        )
        raw = json.dumps({"blueprint_extract_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "jbc_extract_blueprint",
            raw,
            BlueprintGraph,
            lambda: run_mcp_extract_blueprint(anchor_root, req),
        )

    return _extract_tool


def _make_lvs_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., BlueprintLvsReport]:
    def _lvs_tool(
        target_blueprint_json: BlueprintWireJson | None = None,
        target_blueprint_path: IdentifierStr | None = None,
        workspace_subpath: IdentifierStr = ".",
        target_dirs: TargetDirsTuple = (),
        permit_path: IdentifierStr | None = None,
    ) -> BlueprintLvsReport:
        req = BlueprintLvsToolArgs(
            target_blueprint_json=target_blueprint_json,
            target_blueprint_path=target_blueprint_path,
            workspace_subpath=workspace_subpath,
            target_dirs=target_dirs,
            permit_path=permit_path,
        )
        raw = json.dumps({"blueprint_lvs_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "jbc_verify_blueprint_lvs",
            raw,
            BlueprintLvsReport,
            lambda: run_mcp_verify_blueprint_lvs(anchor_root, req),
        )

    return _lvs_tool


def _overlay_smt_preview_units(
    repo: Path,
    base_units: Sequence[InspectedUnit],
    file_path: str | None,
    source_code: str | None,
) -> tuple[InspectedUnit, ...]:
    if file_path is None and source_code is None:
        return tuple(base_units)
    if file_path is None or source_code is None:
        msg = "Specify both 'file_path' and 'source_code' for in-memory SMT contract preview."
        raise ToolError(msg)
    rel = ContainedPath.from_parts(repo, file_path).relative_posix
    if rel == "." or not is_supported_source_path(rel):
        msg = (
            f"Preview file_path '{file_path}' must target a "
            "'.py', '.ts', '.tsx', '.rs', or '.go' file."
        )
        raise ToolError(msg)
    candidate = parse_any_source_unit(rel, source_code)
    retained = [u for u in base_units if u.file_path != candidate.file_path]
    retained.append(candidate)
    retained.sort(key=lambda u: u.file_path)
    return tuple(retained)


@jezz_callable
def run_mcp_prove_contracts(
    anchor_root: Path,
    args: SmtProveToolArgs,
) -> SmtProofReport:
    """Discharge polyglot AST/CST contracts via Z3 (with optional unsaved buffer overlay)."""

    def _op() -> SmtProofReport:
        repo = _resolve_repo_dir(anchor_root, args.workspace_subpath)
        base_units = discover_workspace_units(repo, target_dirs=args.target_dirs)
        effective_units = _overlay_smt_preview_units(
            repo, base_units, args.file_path, args.source_code
        )
        eff_filter = args.symbol_filter
        if eff_filter is None and args.file_path is not None:
            rel = ContainedPath.from_parts(repo, args.file_path).relative_posix
            effective_units = tuple(u for u in effective_units if u.file_path == rel)
        return prove_workspace_contracts(
            effective_units,
            symbol_filter=eff_filter,
            timeout_ms=args.timeout_ms,
        )

    return _run_blueprint_tool_safely(_op)


def _make_prove_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., SmtProofReport]:
    def _prove_tool(
        workspace_subpath: IdentifierStr = ".",
        target_dirs: TargetDirsTuple = (),
        symbol_filter: IdentifierStr | None = None,
        timeout_ms: BoundedSolverTimeoutMs = 500,
        file_path: IdentifierStr | None = None,
        source_code: SourceCodeText | None = None,
    ) -> SmtProofReport:
        req = SmtProveToolArgs(
            workspace_subpath=workspace_subpath,
            target_dirs=target_dirs,
            symbol_filter=symbol_filter,
            timeout_ms=timeout_ms,
            file_path=file_path,
            source_code=source_code,
        )
        raw = json.dumps({"smt_prove_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "jbc_prove_contracts",
            raw,
            SmtProofReport,
            lambda: run_mcp_prove_contracts(anchor_root, req),
        )

    return _prove_tool


def _load_custom_spec_arg(repo: Path, args: CustomCodeVerifyToolArgs) -> CustomBuildingCodeSpec:
    provided = sum(x is not None for x in (args.code_path, args.code_toml, args.code_json))
    if provided != 1:
        msg = "Specify exactly one of 'code_path', 'code_toml', or 'code_json'."
        raise ToolError(msg)
    if args.code_toml is not None:
        return parse_custom_code_toml(args.code_toml)
    if args.code_json is not None:
        return CustomBuildingCodeSpec.model_validate_json(args.code_json)
    contained = ContainedPath.from_parts(repo, args.code_path or "")
    raw_txt = read_bounded_text(contained, max_bytes=524_288)
    if contained.relative_posix.lower().endswith(".json"):
        return CustomBuildingCodeSpec.model_validate_json(raw_txt)
    return parse_custom_code_toml(raw_txt)


@jezz_callable
def run_mcp_verify_custom_code(
    anchor_root: Path,
    args: CustomCodeVerifyToolArgs,
) -> CustomCodeVerificationReport:
    """Verify a candidate ``CustomBuildingCodeSpec`` against its invalid and valid fixtures."""

    def _op() -> CustomCodeVerificationReport:
        repo = _resolve_repo_dir(anchor_root, args.workspace_subpath)
        spec = _load_custom_spec_arg(repo, args)
        return verify_custom_code_fixtures(spec, workspace_root=repo)

    return _run_blueprint_tool_safely(_op)


@jezz_callable
def run_mcp_onboard_custom_code(
    anchor_root: Path,
    args: CustomCodeOnboardToolArgs,
) -> CodeOnboardingReport:
    """Compile and fixture-verify custom building codes from prose conventions or files."""

    def _op() -> CodeOnboardingReport:
        repo = _resolve_repo_dir(anchor_root, args.workspace_subpath)
        if (args.conventions_path is None) == (args.prose_text is None):
            msg = "Specify exactly one of 'conventions_path' or 'prose_text'."
            raise ToolError(msg)
        if args.conventions_path is not None:
            return onboard_conventions_from_file(
                repo,
                args.conventions_path,
                prefix=args.prefix,
                write_to_workspace=args.write_to_workspace,
            )
        return onboard_conventions_from_text(
            repo,
            args.prose_text or "",
            prefix=args.prefix,
            write_to_workspace=args.write_to_workspace,
        )

    return _run_blueprint_tool_safely(_op)


def _make_verify_custom_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., CustomCodeVerificationReport]:
    def _verify_custom_tool(
        workspace_subpath: IdentifierStr = ".",
        code_path: IdentifierStr | None = None,
        code_toml: SourceCodeText | None = None,
        code_json: BlueprintWireJson | None = None,
    ) -> CustomCodeVerificationReport:
        req = CustomCodeVerifyToolArgs(
            workspace_subpath=workspace_subpath,
            code_path=code_path,
            code_toml=code_toml,
            code_json=code_json,
        )
        raw = json.dumps({"custom_verify_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "jbc_verify_custom_code",
            raw,
            CustomCodeVerificationReport,
            lambda: run_mcp_verify_custom_code(anchor_root, req),
        )

    return _verify_custom_tool


def _make_onboard_custom_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., CodeOnboardingReport]:
    def _onboard_custom_tool(
        workspace_subpath: IdentifierStr = ".",
        conventions_path: IdentifierStr | None = None,
        prose_text: SourceCodeText | None = None,
        prefix: IdentifierStr = "LOC",
        write_to_workspace: bool = False,
    ) -> CodeOnboardingReport:
        req = CustomCodeOnboardToolArgs(
            workspace_subpath=workspace_subpath,
            conventions_path=conventions_path,
            prose_text=prose_text,
            prefix=prefix,
            write_to_workspace=write_to_workspace,
        )
        raw = json.dumps({"custom_onboard_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "jbc_onboard_custom_code",
            raw,
            CodeOnboardingReport,
            lambda: run_mcp_onboard_custom_code(anchor_root, req),
        )

    return _onboard_custom_tool


@jezz_callable
def build_blueprint_mcp_tool_specs(
    anchor_root: Path,
    sup: GuardedSupervisor,
) -> Sequence[tuple[IdentifierStr, ShortText, ShortText, Callable[..., object]]]:
    """Build ``(name, title, description, handler)`` tuples for blueprint, LVS, & SMT tools."""
    return (
        (
            "jbc_extract_blueprint",
            "Extract Workspace BlueprintGraph",
            "Extract deterministic BlueprintGraph netlist IR (and optional redlines) from AST/CST.",
            _make_extract_handler(anchor_root, sup),
        ),
        (
            "jbc_verify_blueprint_lvs",
            "Verify Blueprint Layout-Versus-Schematic (LVS)",
            "Verify coarse-grained room walls, port pins, buses, risers, and invariants via LVS.",
            _make_lvs_handler(anchor_root, sup),
        ),
        (
            "jbc_prove_contracts",
            "Prove Polyglot Contracts via Z3 SMT",
            "Check contract non-vacuity and prove pure .py/.ts/.rs/.go bodies via Z3 VCGen.",
            _make_prove_handler(anchor_root, sup),
        ),
    )


@jezz_callable
def build_custom_code_mcp_tool_specs(
    anchor_root: Path,
    sup: GuardedSupervisor,
) -> Sequence[tuple[IdentifierStr, ShortText, ShortText, bool, Callable[..., object]]]:
    """Build ``(name, title, description, read_only, handler)`` tuples for custom code tools."""
    return (
        (
            "jbc_verify_custom_code",
            "Verify Custom Building Code Fixtures",
            "Verify a .jezz/codes/*.toml (or inline TOML/JSON) custom rule against its fixtures.",
            True,
            _make_verify_custom_handler(anchor_root, sup),
        ),
        (
            "jbc_onboard_custom_code",
            "Onboard Prose Conventions into Custom Building Codes",
            "Compile enforceable AST/CST/lexical rules from AGENTS.md or prose into .jezz/codes.",
            False,
            _make_onboard_custom_handler(anchor_root, sup),
        ),
    )


@jezz_callable
def run_mcp_record_observation(
    anchor_root: Path,
    args: ObservationRecordToolArgs,
) -> ObservationReceipt:
    """Record a coordinator subagent/runtime observation into Tier-1/Tier-2 storage."""

    def _op() -> ObservationReceipt:
        repo = _resolve_repo_dir(anchor_root, args.workspace_subpath)
        obs = OrchestratorObservationInput(
            kind=args.kind,
            summary=args.summary,
            remediation_hint=args.remediation_hint,
            code_ids=args.code_ids,
            subagent_role=args.subagent_role,
        )
        ev, promoted = record_orchestrator_observation(
            repo,
            obs,
            promote_immediately=args.promote_immediately,
        )
        return ObservationReceipt(event=ev, promoted_learning=promoted)

    return _run_blueprint_tool_safely(_op)


def _make_record_obs_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., ObservationReceipt]:
    def _obs_tool(
        kind: TelemetryEventKind,
        summary: SourceCodeText,
        remediation_hint: SourceCodeText = "",
        code_ids: TargetDirsTuple = (),
        subagent_role: IdentifierStr | None = None,
        promote_immediately: bool = False,
    ) -> ObservationReceipt:
        req = ObservationRecordToolArgs(
            kind=kind,
            summary=summary,
            remediation_hint=remediation_hint,
            code_ids=code_ids,
            subagent_role=subagent_role,
            promote_immediately=promote_immediately,
        )
        raw = json.dumps({"record_obs_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "pce_record_observation",
            raw,
            ObservationReceipt,
            lambda: run_mcp_record_observation(anchor_root, req),
        )

    return _obs_tool


@jezz_callable
def build_learning_mcp_tool_specs(
    anchor_root: Path,
    sup: GuardedSupervisor,
) -> Sequence[tuple[IdentifierStr, ShortText, ShortText, bool, Callable[..., object]]]:
    """Build ``(name, title, description, read_only, handler)`` tuples for telemetry tools."""
    return (
        (
            "pce_record_observation",
            "Record Orchestrator Subagent/Runtime Observation",
            "Capture sanitized prompt drift, Z3 counterexamples, or idioms into telemetry.",
            False,
            _make_record_obs_handler(anchor_root, sup),
        ),
    )


def _require_ext_arg[ArgT](value: ArgT | None, field_name: str, tool_name: str) -> ArgT:
    if value is None:
        raise ToolError(f"Missing required '{field_name}' for {tool_name}.")
    return value


type _ExtDispatchFn = Callable[[Path, _ExtendedReloadArgs], BaseModel]

_EXTENDED_WORKER_DISPATCH: Final[Mapping[str, _ExtDispatchFn]] = MappingProxyType(
    {
        "pce_permit_status": lambda root, a: run_mcp_permit_status(root, a.workspace_subpath),
        "pce_open_permit": lambda root, a: run_mcp_open_permit(
            root, _require_ext_arg(a.open_permit_args, "open_permit_args", "pce_open_permit")
        ),
        "pce_verify_red_test": lambda root, a: run_mcp_verify_red_test(
            root, _require_ext_arg(a.verify_red_args, "verify_red_args", "pce_verify_red_test")
        ),
        "pce_seal_permit": lambda root, a: run_mcp_seal_permit(
            root, _require_ext_arg(a.seal_permit_args, "seal_permit_args", "pce_seal_permit")
        ),
        "jbc_verify_custom_code": lambda root, a: run_mcp_verify_custom_code(
            root,
            _require_ext_arg(a.custom_verify_args, "custom_verify_args", "jbc_verify_custom_code"),
        ),
        "jbc_onboard_custom_code": lambda root, a: run_mcp_onboard_custom_code(
            root,
            _require_ext_arg(
                a.custom_onboard_args, "custom_onboard_args", "jbc_onboard_custom_code"
            ),
        ),
        "pce_record_observation": lambda root, a: run_mcp_record_observation(
            root,
            _require_ext_arg(a.record_obs_args, "record_obs_args", "pce_record_observation"),
        ),
    }
)


@jezz_callable
def dispatch_extended_worker_tool(
    anchor_root: Path,
    tool_name: IdentifierStr,
    arguments_json: SourceCodeText,
) -> BaseModel | None:
    """Dispatch Track 32-34 MCP tools inside reload workers, or return ``None`` if unhandled."""
    fn = _EXTENDED_WORKER_DISPATCH.get(tool_name)
    if fn is None:
        return None
    parsed = _run_blueprint_tool_safely(
        lambda: _ExtendedReloadArgs.model_validate_json(arguments_json)
    )
    return fn(anchor_root, parsed)


def _make_permit_status_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., PermitStatusReport]:
    def _permit_status_tool(workspace_subpath: IdentifierStr = ".") -> PermitStatusReport:
        raw = json.dumps({"workspace_subpath": workspace_subpath})
        return sup.invoke_or_local(
            "pce_permit_status",
            raw,
            PermitStatusReport,
            lambda: run_mcp_permit_status(anchor_root, workspace_subpath),
        )

    return _permit_status_tool


def _make_open_permit_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., ActiveWorkPermit]:
    def _open_permit_tool(
        mandate_json: CharterWireJson | None = None,
        mandate_path: IdentifierStr | None = None,
        require_red_first: bool = True,
        permit_id: IdentifierStr | None = None,
        workspace_subpath: IdentifierStr = ".",
        permit_path: IdentifierStr | None = None,
    ) -> ActiveWorkPermit:
        req = OpenPermitToolArgs(
            mandate_json=mandate_json,
            mandate_path=mandate_path,
            require_red_first=require_red_first,
            permit_id=permit_id,
            workspace_subpath=workspace_subpath,
            permit_path=permit_path,
        )
        raw = json.dumps({"open_permit_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "pce_open_permit",
            raw,
            ActiveWorkPermit,
            lambda: run_mcp_open_permit(anchor_root, req),
        )

    return _open_permit_tool


def _make_verify_red_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., ActiveWorkPermit]:
    def _verify_red_tool(
        workspace_subpath: IdentifierStr = ".",
        timeout_sec: Annotated[int, Field(ge=1, le=600)] = 120,
    ) -> ActiveWorkPermit:
        req = VerifyRedToolArgs(workspace_subpath=workspace_subpath, timeout_sec=timeout_sec)
        raw = json.dumps({"verify_red_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "pce_verify_red_test",
            raw,
            ActiveWorkPermit,
            lambda: run_mcp_verify_red_test(anchor_root, req),
        )

    return _verify_red_tool


def _make_seal_permit_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., PermitSealReceipt]:
    def _seal_permit_tool(
        workspace_subpath: IdentifierStr = ".",
        timeout_sec: Annotated[int, Field(ge=1, le=600)] = 120,
        permit_path: IdentifierStr | None = None,
    ) -> PermitSealReceipt:
        req = SealPermitToolArgs(
            workspace_subpath=workspace_subpath,
            timeout_sec=timeout_sec,
            permit_path=permit_path,
        )
        raw = json.dumps({"seal_permit_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "pce_seal_permit",
            raw,
            PermitSealReceipt,
            lambda: run_mcp_seal_permit(anchor_root, req),
        )

    return _seal_permit_tool


@jezz_callable
def build_work_permit_mcp_tool_specs(
    anchor_root: Path,
    sup: GuardedSupervisor,
) -> Sequence[tuple[IdentifierStr, ShortText, ShortText, bool, Callable[..., object]]]:
    """Build ``(name, title, description, read_only, handler)`` tuples for WorkPermit tools."""
    return (
        (
            "pce_permit_status",
            "Inspect Active PCE WorkPermit Status",
            "Check whether an ActiveWorkPermit lease is active and aligned with current Git HEAD.",
            True,
            _make_permit_status_handler(anchor_root, sup),
        ),
        (
            "pce_open_permit",
            "Open PCE WorkPermit Lease",
            "Validate Mandate lot lines and write an integrity-hashed .jezz/active_permit.json.",
            False,
            _make_open_permit_handler(anchor_root, sup),
        ),
        (
            "pce_verify_red_test",
            "Attest Failing RED Baseline Test",
            "Execute declared test_files against unmodified impl_files to unlock SYNTHESIZE_GREEN.",
            False,
            _make_verify_red_handler(anchor_root, sup),
        ),
        (
            "pce_seal_permit",
            "Seal Active PCE WorkPermit",
            "Verify GREEN tests, differential JBC occupancy, and Z3 proofs to archive receipt.",
            False,
            _make_seal_permit_handler(anchor_root, sup),
        ),
    )


@jezz_callable
def register_extended_mcp_tools(
    server: GuardedServer,
    anchor_root: Path,
    sup: GuardedSupervisor,
) -> None:
    """Register WorkPermit, Custom Building Code, and Telemetry/Learning tools on ``server``."""
    merged = (
        *build_work_permit_mcp_tool_specs(anchor_root, sup),
        *build_custom_code_mcp_tool_specs(anchor_root, sup),
        *build_learning_mcp_tool_specs(anchor_root, sup),
    )

    for name, title, desc, is_ro, handler in merged:
        server.add_tool(
            handler,
            name=name,
            title=title,
            description=desc,
            annotations=ToolAnnotations(
                read_only_hint=is_ro,
                destructive_hint=False,
                idempotent_hint=is_ro,
                open_world_hint=False,
            ),
            structured_output=True,
        )


__all__ = [
    "BlueprintExtractToolArgs",
    "BlueprintLvsToolArgs",
    "BlueprintWireJson",
    "CustomCodeOnboardToolArgs",
    "CustomCodeVerifyToolArgs",
    "ObservationReceipt",
    "ObservationRecordToolArgs",
    "SmtProveToolArgs",
    "build_blueprint_mcp_tool_specs",
    "build_custom_code_mcp_tool_specs",
    "build_learning_mcp_tool_specs",
    "dispatch_extended_worker_tool",
    "register_extended_mcp_tools",
    "run_mcp_extract_blueprint",
    "run_mcp_onboard_custom_code",
    "run_mcp_prove_contracts",
    "run_mcp_record_observation",
    "run_mcp_verify_blueprint_lvs",
    "run_mcp_verify_custom_code",
]
