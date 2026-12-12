"""Antigravity lifecycle hook engine enforcing PCE PreToolUse permits and JBC Stop gates."""

import argparse
import io
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import TypeAdapter, ValidationError

from jezz.guards import (
    UNSCOPED_PATCH_SENTINEL,
    BoundedText,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    contains_decoded_nul,
    extract_patch_paths,
    is_supported_source_path,
    jezz_callable,
    read_bounded_text,
)
from jezz.mcp_reload import (
    command_violates_bot_pr_policy,
    is_authorized_permit_directory_target,
    is_repo_root_token,
    to_repo_rel_candidates,
)
from jezz.methodology.mandate import (
    ACTIVE_WORK_PERMIT_RELPATH,
    CHARTER_RELPATH,
    ActiveWorkPermit,
    HookWireJson,
    ImplDigestPairs,
    PermitSealStr,
    PreToolDecisionKind,
    PreToolEnforcementMode,
    PreToolHookConfig,
    PreToolHookInput,
    PreToolHookOutput,
    StopHookConfig,
    StopHookDecisionKind,
    StopHookInput,
    StopHookOutput,
    WorkPermitPhase,
    WorkPermitSealSpec,
    clear_active_work_permit,
    compute_work_permit_seal,
    load_active_work_permit,
    parse_stop_hook_json,
    partition_permit_paths,
    resolve_git_head_sha,
    save_active_work_permit,
)
from jezz.plugin import (
    COMMAND_TOOLS,
    FILE_MUTATION_SUFFIXES,
    FILE_MUTATION_TOOLS,
    PERMIT_ISSUANCE_TOOLS,
    READONLY_TOOL_ALLOWLIST,
    STEWARD_CONDITIONAL_MCP_TOOLS,
    bootstrap_init_targets_active_workspace,
    classify_shell_command,
    is_bootstrap_init_shell_cmd,
    is_deletion_only_shell_cmd,
    is_human_gated_vcs_command,
    is_permit_issuance_shell_cmd,
    is_supervisor_permit_locked,
    resolve_permit_open_decision_name,
    resolve_workspace_mcp_tool_policy,
)

if TYPE_CHECKING:
    from jezz.codes.permits import InspectionReport

_MAX_HOOK_STDIN_CHARS: Final[int] = 4_194_304
_DEFAULT_PERMIT_RELPATH: Final[str] = ".jezz/permit.json"
_DOSSIERS_DIR_PREFIX: Final[str] = ".jezz/dossiers"
_PLUGIN_MANIFEST_RELPATH: Final[str] = ".agents/plugins/jezz/plugin.json"
_JEZZ_TOML_RELPATH: Final[str] = "jezz.toml"


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


def _word_tuple(spec: str) -> tuple[str, ...]:
    return tuple(spec.split())


_UNSCOPED_SENTINEL: Final[str] = UNSCOPED_PATCH_SENTINEL
_GOVERNED_MANIFEST_NAMES: Final[frozenset[str]] = _words(
    "pyproject.toml jezz.toml package.json Cargo.toml go.mod action.yml"
)
_ROOT_EXEMPT_SEGMENTS: Final[frozenset[str]] = _words(
    "wave_21c_artifacts wave_21d_artifacts wave_21e_artifacts wave_35a_artifacts "
    "node_modules target dist build coverage htmlcov __pycache__ "
    ".pytest_cache .mypy_cache .ruff_cache"
)
_MEMBER_BUILD_SEGMENTS: Final[frozenset[str]] = _words("node_modules target dist build coverage")
_CACHE_ONLY_SEGMENTS: Final[frozenset[str]] = _words(
    "__pycache__ .pytest_cache .mypy_cache .ruff_cache"
)
_WAVE_ARTIFACT_SEGMENTS: Final[frozenset[str]] = _words(
    "wave_21c_artifacts wave_21d_artifacts wave_21e_artifacts wave_35a_artifacts"
)
_GOVERNED_EXEC_EXTS: Final[frozenset[str]] = _words(
    ".py .pyw .pyi .ts .tsx .mts .cts .js .mjs .cjs .jsx .rs .go"
)
_PATH_ARG_KEYS: Final[tuple[str, ...]] = _word_tuple(
    "Path AbsolutePath TargetFile file_path filePath pathInProject path target"
)
_NESTED_EDIT_LIST_KEYS: Final[tuple[str, ...]] = ("edits", "files", "chunks", "replacements")
_PATCH_TEXT_KEYS: Final[tuple[str, ...]] = ("patch", "diff", "patchText")
_GOVERNED_DIR_ROOTS: Final[frozenset[str]] = _words(
    "src tests packages crates cmd internal pkg templates"
)
_PROTECTED_TOP_DIR_ROOTS: Final[frozenset[str]] = _GOVERNED_DIR_ROOTS | _words(
    ".agents .github .jezz"
)

type GuardedHookStream = Annotated[io.TextIOBase, InstanceGuard(io.TextIOBase)]

_RAW_HOOK_MAP_ADAPTER: Final[TypeAdapter[dict[BoundedText, object]]] = TypeAdapter(
    dict[BoundedText, object]
)


def _normalize_hook_tool_stem(raw_name: str) -> str:
    return raw_name.strip().rsplit(":", maxsplit=1)[-1].rsplit("__", maxsplit=1)[-1].lower()


def _extract_nested_mcp_args(
    tool_name: str, args_obj: Mapping[str, object]
) -> tuple[str, Mapping[str, object]]:
    if _normalize_hook_tool_stem(tool_name) != "call_mcp_tool":
        return tool_name, args_obj
    raw_sub = args_obj.get("ToolName") or args_obj.get("tool_name") or args_obj.get("toolName")
    sub_tool = str(raw_sub).strip() if isinstance(raw_sub, str) and raw_sub.strip() else tool_name
    sub_args = args_obj.get("Arguments") if "Arguments" in args_obj else args_obj.get("arguments")
    if isinstance(sub_args, Mapping):
        return sub_tool, sub_args
    if isinstance(sub_args, str) and len(sub_args) <= 65_536:
        try:
            return sub_tool, _RAW_HOOK_MAP_ADAPTER.validate_json(sub_args)
        except ValidationError, ValueError:
            return sub_tool, {"apply": "__unparsed__"}
    return sub_tool, ({} if sub_args is None else args_obj)


def _direct_map_paths(args_map: Mapping[str, object]) -> list[str]:
    return [
        val.strip()[:4096]
        for key in _PATH_ARG_KEYS
        if isinstance(val := args_map.get(key), str) and val.strip()
    ]


def _collect_nested_edit_paths(nested: Sequence[object]) -> list[str]:
    out: list[str] = [_UNSCOPED_SENTINEL] if len(nested) > 64 else []
    for item in nested[:64]:
        dp = _direct_map_paths(item) if isinstance(item, Mapping) else []
        out.extend(dp if dp else [_UNSCOPED_SENTINEL])
    return out


def _collect_raw_arg_paths(args_map: Mapping[str, object]) -> list[str]:
    found = _direct_map_paths(args_map)
    for list_key in _NESTED_EDIT_LIST_KEYS:
        nested = args_map.get(list_key)
        if isinstance(nested, Sequence) and not isinstance(nested, str):
            found.extend(_collect_nested_edit_paths(nested))
    for patch_key in _PATCH_TEXT_KEYS:
        patch_txt = args_map.get(patch_key)
        if isinstance(patch_txt, str):
            if len(patch_txt) > 1_048_576:
                found.append(_UNSCOPED_SENTINEL)
            else:
                found.extend(extract_patch_paths(patch_txt))
    return [*found[:255], _UNSCOPED_SENTINEL] if len(found) > 256 else found


def _extract_wire_envelope_meta(
    decoded: Mapping[str, object],
) -> tuple[tuple[str, ...], str, int, str | None]:
    ws_raw = decoded.get("workspacePaths") or decoded.get("workspace_paths") or ()
    ws = (
        tuple(str(x) for x in ws_raw[:64])
        if isinstance(ws_raw, Sequence) and not isinstance(ws_raw, str)
        else ()
    )
    conv_id = str(decoded.get("conversationId") or decoded.get("conversation_id") or "")[:65_536]
    s_raw = decoded.get("stepIdx") if "stepIdx" in decoded else decoded.get("step_idx", 0)
    s_val = s_raw if isinstance(s_raw, int) and not isinstance(s_raw, bool) and s_raw >= 0 else 0
    cwd_raw = decoded.get("cwd")
    return ws, conv_id, s_val, (cwd_raw[:65_536] if isinstance(cwd_raw, str) else None)


@jezz_callable
def parse_pretool_hook_json(raw_json: HookWireJson) -> PreToolHookInput:
    """Project an Antigravity ``PreToolUse`` JSON payload into a strict ``PreToolHookInput``."""
    decoded = _RAW_HOOK_MAP_ADAPTER.validate_json(raw_json)
    tc = decoded.get("toolCall") or decoded.get("tool_call") or {}
    tc_map = tc if isinstance(tc, Mapping) else {}
    raw_name = (
        str(
            tc_map.get("name") or decoded.get("toolName") or decoded.get("tool_name") or "unknown"
        ).strip()
        or "unknown"
    )
    raw_args = (
        tc_map["args"]
        if "args" in tc_map
        else (
            decoded.get("toolArgs") or decoded.get("tool_input") or decoded.get("tool_args") or {}
        )
    )
    eff_name, eff_args = _extract_nested_mcp_args(
        raw_name, raw_args if isinstance(raw_args, Mapping) else {}
    )
    serialized_args = json.dumps(eff_args)
    ws_tuple, conv_id, step_val, cwd_val = _extract_wire_envelope_meta(decoded)
    raw_cmd = str(eff_args.get("CommandLine") or eff_args.get("command") or "")
    cmd_val = "\x00" if contains_decoded_nul(decoded) else raw_cmd[:65_536]
    return PreToolHookInput(
        tool_name=eff_name[:256],
        tool_args_json=serialized_args[:65_536],
        extracted_targets=tuple(_collect_raw_arg_paths(eff_args)),
        command_line=cmd_val,
        args_truncated=len(serialized_args) > 65_536 or len(raw_cmd) > 65_536,
        conversation_id=conv_id,
        step_idx=step_val,
        workspace_paths=ws_tuple,
        cwd=cwd_val,
    )


def _allow_stop() -> StopHookOutput:
    return StopHookOutput(decision=StopHookDecisionKind.ALLOW)


def _block_stop(reason: str) -> StopHookOutput:
    return StopHookOutput(decision=StopHookDecisionKind.CONTINUE, reason=reason[:16_000])


def _allow_pretool() -> PreToolHookOutput:
    return PreToolHookOutput(decision=PreToolDecisionKind.ALLOW)


def _reject_pretool(reason: str, mode: PreToolEnforcementMode) -> PreToolHookOutput:
    kind = (
        PreToolDecisionKind.DENY if mode == PreToolEnforcementMode.DENY else PreToolDecisionKind.ASK
    )
    return PreToolHookOutput(decision=kind, reason=reason[:16_000])


def _safe_resolve_dir(raw_dir: Path) -> Path | None:
    try:
        resolved = raw_dir.resolve()
        return resolved if resolved.is_dir() else None
    except OSError, ValueError:
        return None


@jezz_callable
def has_jezz_workspace_marker(repo_root: Path) -> bool:
    """Return True iff ``repo_root`` has a plugin, permit, ``jezz.toml``, or ``[tool.jezz]``."""
    resolved = _safe_resolve_dir(repo_root)
    if resolved is None:
        return False
    for marker_rel in (_PLUGIN_MANIFEST_RELPATH, _DEFAULT_PERMIT_RELPATH, _JEZZ_TOML_RELPATH):
        if ContainedPath.from_parts(resolved, marker_rel).resolved_path.is_file():
            return True
    pyproject = ContainedPath.from_parts(resolved, "pyproject.toml")
    return pyproject.resolved_path.is_file() and "[tool.jezz" in read_bounded_text(pyproject)


def _resolve_workspace_from_paths(
    override: Path | None,
    workspace_paths: Sequence[str],
    cwd: str | None,
) -> Path | None:
    if override is not None:
        return _safe_resolve_dir(override)
    for raw_path in workspace_paths:
        stripped = raw_path.strip()
        if stripped and "\x00" not in stripped and (cand := _safe_resolve_dir(Path(stripped))):
            return cand
    if cwd is not None and cwd.strip() and "\x00" not in cwd:
        return _safe_resolve_dir(Path(cwd.strip()))
    return None


def _resolve_cwd_anchor(repo_root: Path, cwd: str | None) -> Path:
    resolved_root = repo_root.resolve()
    if cwd is not None and cwd.strip() and "\x00" not in cwd:
        cand = _safe_resolve_dir(Path(cwd.strip()))
        if cand is not None and (cand == resolved_root or resolved_root in cand.parents):
            return cand
    return resolved_root


def _is_tamper_protected_path(rel_posix: str) -> bool:
    norm = rel_posix.strip("/")
    if (PurePosixPath(norm).parts[0] if norm else "") in {".venv", ".git"}:
        return True
    protected = {
        ACTIVE_WORK_PERMIT_RELPATH,
        CHARTER_RELPATH,
        _DEFAULT_PERMIT_RELPATH,
        _DOSSIERS_DIR_PREFIX,
    }
    return (
        norm in protected
        or norm.startswith((f"{ACTIVE_WORK_PERMIT_RELPATH}.", f"{CHARTER_RELPATH}."))
        or norm.startswith(f"{_DOSSIERS_DIR_PREFIX}/")
    )


def _is_exec_or_build_hook_path(norm: str, parts: tuple[str, ...]) -> bool:
    if is_supported_source_path(norm, include_ambient_dts=True):
        return True
    return PurePosixPath(norm).suffix.lower() in _GOVERNED_EXEC_EXTS or ".cargo" in parts


def _is_exempt_artifact_relpath(norm: str, parts: tuple[str, ...]) -> bool:
    if parts[0] in _WAVE_ARTIFACT_SEGMENTS:
        return True
    if parts[0] == "benchmarks" and any(
        seg.startswith("wave_") and seg.endswith("_artifacts") for seg in parts[1:]
    ):
        return True
    if _is_exec_or_build_hook_path(norm, parts):
        return False
    if parts[0] in _ROOT_EXEMPT_SEGMENTS:
        return True
    if (
        len(parts) >= 3
        and parts[0] in {"packages", "crates", "apps", "templates"}
        and parts[2] in _MEMBER_BUILD_SEGMENTS
    ):
        return True
    return any(seg in _CACHE_ONLY_SEGMENTS for seg in parts)


@jezz_callable
def is_governed_workspace_path(rel_posix: IdentifierStr) -> bool:
    """Return True iff repo-relative ``rel_posix`` requires an ``ActiveWorkPermit`` to mutate."""
    norm = rel_posix.strip("/")
    parts = PurePosixPath(norm).parts
    if not parts or _is_exempt_artifact_relpath(norm, parts):
        return False
    if _is_tamper_protected_path(norm) or _is_exec_or_build_hook_path(norm, parts):
        return True
    if PurePosixPath(norm).name in _GOVERNED_MANIFEST_NAMES:
        return True
    if PurePosixPath(norm).suffix == "" and parts[0] in _GOVERNED_DIR_ROOTS:
        return True
    return parts[0] in {".agents", ".github", ".jezz"}


def _extract_command_mutation_targets(
    repo_root: Path,
    cmd_line: str,
    base_dir: Path | None = None,
) -> tuple[bool, list[str], bool]:
    anchor = base_dir.resolve() if base_dir is not None else repo_root.resolve()
    is_mutating, raw_targets, unscoped = classify_shell_command(cmd_line[:65_536])
    if not is_mutating:
        return False, [], False
    resolved_targets: list[str] = []
    hits_root = False
    for raw_tok in raw_targets:
        if is_repo_root_token(repo_root, raw_tok, anchor):
            hits_root = True
            continue
        for rel in to_repo_rel_candidates(repo_root, raw_tok, base_dir=anchor):
            if rel not in resolved_targets:
                resolved_targets.append(rel)
    return True, resolved_targets, (unscoped or hits_root)


def _is_target_in_scope(
    repo_root: Path,
    rel_posix: str,
    scope: frozenset[str],
    *,
    allow_dir: bool,
) -> bool:
    if rel_posix in scope:
        return True
    return allow_dir and is_authorized_permit_directory_target(
        repo_root, rel_posix, scope, _PROTECTED_TOP_DIR_ROOTS, _is_exempt_artifact_relpath
    )


def _validate_target_against_permit(
    repo_root: Path,
    rel_posix: str,
    permit: ActiveWorkPermit,
    *,
    allow_dir_target: bool = True,
) -> str | None:
    authorized = permit.all_authorized_paths()
    if not _is_target_in_scope(repo_root, rel_posix, authorized, allow_dir=allow_dir_target):
        return (
            f"JBC/PCE PreToolUse Gate (OUT_OF_SCOPE_MUTATION on '{rel_posix}'): "
            f"ActiveWorkPermit '{permit.permit_id}' authorizes only {sorted(authorized)[:12]}. "
            "Amend or open a scoped permit via 'pce_open_permit' first."
        )
    if (
        permit.require_red_first
        and permit.phase == WorkPermitPhase.INSTRUMENT_RED
        and not _is_target_in_scope(
            repo_root, rel_posix, permit.test_files, allow_dir=allow_dir_target
        )
    ):
        return (
            f"JBC/PCE PreToolUse Gate (PHASE_LOCK_VIOLATION on '{rel_posix}'): "
            f"Permit '{permit.permit_id}' is in phase 'instrument_red'. Author failing RED "
            f"reproduction tests in {sorted(permit.test_files)} and attest failure via "
            "'pce_verify_red_test' (or 'uv run jezz permit verify-red') before editing "
            "implementation files."
        )
    return None


def _check_loaded_permit_validity(
    repo_root: Path,
    mode: PreToolEnforcementMode,
) -> ActiveWorkPermit | PreToolHookOutput:
    try:
        permit = load_active_work_permit(repo_root)
    except (ValidationError, ValueError, OSError, BudgetExceededError) as exc:
        return PreToolHookOutput(
            decision=PreToolDecisionKind.DENY,
            reason=f"JBC/PCE PreToolUse Gate (CORRUPT_WORK_PERMIT): {exc}"[:16_000],
        )
    if permit is None:
        return _reject_pretool(
            "JBC/PCE PreToolUse Gate (UNPERMITTED_MUTATION): Governed workspace mutations "
            "are hard-locked until a PCE WorkPermit is opened. Execute Phase I-II permitting "
            "via MCP tool 'pce_open_permit' (or 'uv run jezz permit open') first.",
            mode,
        )
    current_head = resolve_git_head_sha(repo_root)
    if permit.head_sha != current_head:
        return _reject_pretool(
            f"JBC/PCE PreToolUse Gate (STALE_WORK_PERMIT): Permit '{permit.permit_id}' was "
            f"bound to HEAD '{permit.head_sha[:12]}', but current HEAD is '{current_head[:12]}'. "
            "Seal or reopen a fresh WorkPermit for current HEAD.",
            mode,
        )
    return permit


def _evaluate_governed_targets(
    repo_root: Path,
    targets: Sequence[str],
    require_permit_even_without_path: bool,
    mode: PreToolEnforcementMode,
    *,
    allow_dir_targets: bool = False,
) -> PreToolHookOutput:
    for rel in targets:
        if _is_tamper_protected_path(rel):
            return PreToolHookOutput(
                decision=PreToolDecisionKind.DENY,
                reason=(
                    f"JBC/PCE PreToolUse Gate (TAMPER_GUARD on '{rel}'): Direct mutation of "
                    "protected runtime, Git, or statutory permit/dossier paths is prohibited."
                ),
            )
    governed = [rel for rel in targets if is_governed_workspace_path(rel)]
    if not governed and not require_permit_even_without_path:
        return _allow_pretool()

    permit_or_err = _check_loaded_permit_validity(repo_root, mode)
    if isinstance(permit_or_err, PreToolHookOutput):
        return permit_or_err

    if require_permit_even_without_path:
        if (
            permit_or_err.require_red_first
            and permit_or_err.phase == WorkPermitPhase.INSTRUMENT_RED
        ):
            return _reject_pretool(
                f"JBC/PCE PreToolUse Gate (PHASE_LOCK_VIOLATION): Unscoped mutating tool/command "
                f"blocked during phase 'instrument_red' on permit '{permit_or_err.permit_id}'.",
                mode,
            )
        return _reject_pretool(
            f"JBC/PCE PreToolUse Gate (OUT_OF_SCOPE_MUTATION): Unscoped mutating tool/command "
            f"cannot be statically bounded to paths authorized by '{permit_or_err.permit_id}'.",
            mode,
        )

    budget = LoopBudget(max_steps=256)
    for rel in governed:
        budget.tick()
        violation = _validate_target_against_permit(
            repo_root, rel, permit_or_err, allow_dir_target=allow_dir_targets
        )
        if violation is not None:
            return _reject_pretool(violation, mode)
    return _allow_pretool()


def _safe_emit_hook_telemetry(
    repo_root: Path,
    event_name: str,
    summary: str,
    code_ids: Sequence[str] = (),
) -> None:
    try:
        from jezz.agents import TelemetryEventKind, record_telemetry_event

        record_telemetry_event(
            repo_root,
            TelemetryEventKind(event_name),
            summary[:2_000],
            code_ids=tuple(code_ids[:16]),
        )
    except OSError, ValidationError, ValueError, BudgetExceededError, ImportError, SyntaxError:
        return


def _record_and_return_pretool(repo_root: Path, decision: PreToolHookOutput) -> PreToolHookOutput:
    if decision.decision != PreToolDecisionKind.ALLOW and decision.reason:
        _safe_emit_hook_telemetry(repo_root, "hook_pretool_deny", decision.reason)
    return decision


def _resolve_file_tool_targets(
    repo_root: Path,
    cwd_anchor: Path,
    payload: PreToolHookInput,
    args_obj: Mapping[str, object],
) -> tuple[bool, bool, list[str]]:
    merged = list(dict.fromkeys((*payload.extracted_targets, *_collect_raw_arg_paths(args_obj))))
    overflow = _UNSCOPED_SENTINEL in merged
    raw_candidates = [p for p in merged if p != _UNSCOPED_SENTINEL]
    resolved: list[str] = []
    hit_root = overflow
    for raw_p in raw_candidates:
        if is_repo_root_token(repo_root, raw_p, cwd_anchor):
            hit_root = True
            continue
        for rel in to_repo_rel_candidates(repo_root, raw_p, base_dir=cwd_anchor):
            if rel not in resolved:
                resolved.append(rel)
    return bool(raw_candidates), hit_root, resolved


def _parse_hook_args_map(payload: PreToolHookInput) -> tuple[Mapping[str, object], bool]:
    if payload.args_truncated:
        return {}, False
    try:
        return _RAW_HOOK_MAP_ADAPTER.validate_json(payload.tool_args_json), False
    except ValidationError, ValueError:
        return {}, True


def _payload_has_nul_byte(p: PreToolHookInput) -> bool:
    items = (p.tool_name, p.tool_args_json, p.command_line, p.cwd or "", *p.extracted_targets)
    return any("\x00" in item for item in (*items, *p.workspace_paths))


def _decide_permit_issuance(repo_root: Path, cfg: PreToolHookConfig) -> PreToolHookOutput:
    raw = str(cfg.permit_open_decision) if cfg.permit_open_decision else None
    dec = PreToolDecisionKind(resolve_permit_open_decision_name(repo_root, raw))
    if dec == PreToolDecisionKind.ALLOW:
        return _allow_pretool()
    reason = (
        "JBC/PCE PreToolUse Gate (SUPERVISOR_LOCKED_PERMIT_ISSUANCE): In-band permit or "
        "charter creation is prohibited while JEZZ_PERMIT_HMAC_KEY or supervisor lock is set."
        if dec == PreToolDecisionKind.DENY
        else "JBC/PCE PreToolUse Gate (PERMIT_ISSUANCE_CONFIRMATION): Human confirmation "
        "required to open an ActiveWorkPermit or seal a ProjectCharter."
    )
    return _record_and_return_pretool(repo_root, PreToolHookOutput(decision=dec, reason=reason))


def _decide_bootstrap_init(repo_root: Path, cwd_anchor: Path, cmd_str: str) -> PreToolHookOutput:
    if is_supervisor_permit_locked() and bootstrap_init_targets_active_workspace(
        cmd_str, repo_root, cwd_anchor
    ):
        msg = (
            "JBC/PCE PreToolUse Gate (SUPERVISOR_LOCKED_BOOTSTRAP): Workspace or global "
            "jezz init is prohibited while JEZZ_PERMIT_HMAC_KEY or supervisor lock is set."
        )
        return _record_and_return_pretool(
            repo_root, PreToolHookOutput(decision=PreToolDecisionKind.DENY, reason=msg)
        )
    msg = (
        "JBC/PCE PreToolUse Gate (WORKSPACE_BOOTSTRAP_CONFIRMATION): Human confirmation "
        "required to scaffold or initialize a workspace via jezz init."
    )
    return _record_and_return_pretool(
        repo_root, PreToolHookOutput(decision=PreToolDecisionKind.ASK, reason=msg)
    )


def _evaluate_special_command_gate(
    repo_root: Path,
    cwd_anchor: Path,
    cmd_str: str,
    cfg: PreToolHookConfig,
) -> PreToolHookOutput | None:
    if is_permit_issuance_shell_cmd(cmd_str):
        return _decide_permit_issuance(repo_root, cfg)
    if is_bootstrap_init_shell_cmd(cmd_str):
        return _decide_bootstrap_init(repo_root, cwd_anchor, cmd_str)
    if (bot_pr_err := command_violates_bot_pr_policy(repo_root, cmd_str)) is not None:
        return _record_and_return_pretool(
            repo_root, PreToolHookOutput(decision=PreToolDecisionKind.DENY, reason=bot_pr_err)
        )
    if is_human_gated_vcs_command(cmd_str):
        msg = (
            "JBC/PCE PreToolUse Gate (VCS_RELEASE_CONFIRMATION): Human confirmation required "
            "for Git history, push, pull-request, issue, release, or fleet apply operation."
        )
        return _record_and_return_pretool(
            repo_root, PreToolHookOutput(decision=PreToolDecisionKind.ASK, reason=msg)
        )
    return None


def _evaluate_command_pretool(
    repo_root: Path,
    cwd_anchor: Path,
    payload: PreToolHookInput,
    args_obj: Mapping[str, object],
    args_parse_failed: bool,
    cfg: PreToolHookConfig,
) -> PreToolHookOutput:
    cmd_str = payload.command_line or str(
        args_obj.get("CommandLine") or args_obj.get("command") or ""
    )
    if args_parse_failed and not cmd_str:
        return _record_and_return_pretool(
            repo_root, _evaluate_governed_targets(repo_root, [], True, cfg.mode)
        )
    if not payload.args_truncated and (
        gated := _evaluate_special_command_gate(repo_root, cwd_anchor, cmd_str, cfg)
    ):
        return gated
    is_mutating, cmd_targets, unscoped = _extract_command_mutation_targets(
        repo_root, cmd_str, cwd_anchor
    )
    if not is_mutating and not payload.args_truncated:
        return _allow_pretool()
    allow_dirs = not payload.args_truncated and is_deletion_only_shell_cmd(cmd_str)
    out = _evaluate_governed_targets(
        repo_root,
        cmd_targets,
        unscoped or payload.args_truncated,
        cfg.mode,
        allow_dir_targets=allow_dirs,
    )
    return _record_and_return_pretool(repo_root, out)


def _evaluate_control_plane_mcp_tool(
    repo_root: Path,
    norm_tool: str,
    payload: PreToolHookInput,
    args_obj: Mapping[str, object],
    args_parse_failed: bool,
) -> PreToolHookOutput | None:
    if norm_tool in STEWARD_CONDITIONAL_MCP_TOOLS:
        if (
            not payload.args_truncated
            and not args_parse_failed
            and args_obj.get("apply", False) is False
        ):
            return _allow_pretool()
        msg = (
            f"JBC/PCE PreToolUse Gate (CONTROL_PLANE_APPLY_CONFIRMATION): Human confirmation "
            f"required to execute mutating control-plane tool '{norm_tool}'."
        )
        return _record_and_return_pretool(
            repo_root, PreToolHookOutput(decision=PreToolDecisionKind.ASK, reason=msg)
        )
    mcp_policy = resolve_workspace_mcp_tool_policy(repo_root)
    if norm_tool in mcp_policy.ask_tools:
        msg = (
            f"JBC/PCE PreToolUse Gate (CONFIGURED_MCP_CONFIRMATION): Human confirmation "
            f"required for configured [pretool].ask_mcp_tools tool '{norm_tool}'."
        )
        return _record_and_return_pretool(
            repo_root, PreToolHookOutput(decision=PreToolDecisionKind.ASK, reason=msg)
        )
    return _allow_pretool() if norm_tool in mcp_policy.readonly_tools else None


def _evaluate_non_allowlist_tool(
    repo_root: Path,
    norm_tool: str,
    payload: PreToolHookInput,
    cfg: PreToolHookConfig,
) -> PreToolHookOutput:
    cwd_anchor = _resolve_cwd_anchor(repo_root, payload.cwd)
    args_obj, args_parse_failed = _parse_hook_args_map(payload)
    if norm_tool.endswith("onboard_custom_code"):
        wants_write = bool(args_obj.get("write_to_workspace") or args_obj.get("persist"))
        if payload.args_truncated or args_parse_failed or wants_write:
            out = _evaluate_governed_targets(
                repo_root, [".jezz/codes/onboarded.toml"], False, cfg.mode
            )
            return _record_and_return_pretool(repo_root, out)
        return _allow_pretool()
    if norm_tool in FILE_MUTATION_TOOLS or norm_tool.endswith(FILE_MUTATION_SUFFIXES):
        had_raw, hit_root, targets = _resolve_file_tool_targets(
            repo_root, cwd_anchor, payload, args_obj
        )
        out = _evaluate_governed_targets(
            repo_root,
            targets,
            (not had_raw) or hit_root or args_parse_failed,
            cfg.mode,
            allow_dir_targets=(norm_tool == "delete_file"),
        )
        return _record_and_return_pretool(repo_root, out)
    if norm_tool in COMMAND_TOOLS:
        return _evaluate_command_pretool(
            repo_root, cwd_anchor, payload, args_obj, args_parse_failed, cfg
        )
    mcp_dec = _evaluate_control_plane_mcp_tool(
        repo_root, norm_tool, payload, args_obj, args_parse_failed
    )
    if mcp_dec is not None:
        return mcp_dec
    _, _, unk_targets = _resolve_file_tool_targets(repo_root, cwd_anchor, payload, args_obj)
    out = _evaluate_governed_targets(repo_root, unk_targets, True, cfg.mode)
    return _record_and_return_pretool(repo_root, out)


@jezz_callable
def evaluate_pretool_hook(
    payload: PreToolHookInput,
    config: PreToolHookConfig | None = None,
) -> PreToolHookOutput:
    """Evaluate Antigravity ``PreToolUse`` hook against default-deny allowlists & WorkPermits."""
    if _payload_has_nul_byte(payload):
        return PreToolHookOutput(
            decision=PreToolDecisionKind.DENY,
            reason="JBC/PCE PreToolUse Gate (NUL_BYTE_PAYLOAD): Embedded NUL byte prohibited.",
        )
    cfg = config or PreToolHookConfig()
    repo_root = _resolve_workspace_from_paths(
        cfg.workspace_override, payload.workspace_paths, payload.cwd
    )
    if repo_root is None or (cfg.require_jezz_marker and not has_jezz_workspace_marker(repo_root)):
        return _allow_pretool()
    norm_tool = _normalize_hook_tool_stem(payload.tool_name)
    if norm_tool in READONLY_TOOL_ALLOWLIST:
        return _allow_pretool()
    if norm_tool in PERMIT_ISSUANCE_TOOLS:
        return _decide_permit_issuance(repo_root, cfg)
    return _evaluate_non_allowlist_tool(repo_root, norm_tool, payload, cfg)


def _decide_pretool_stdio(raw_chunk: str, cfg: PreToolHookConfig) -> PreToolHookOutput:
    if len(raw_chunk) > _MAX_HOOK_STDIN_CHARS:
        return PreToolHookOutput(
            decision=PreToolDecisionKind.DENY,
            reason="JBC/PCE PreToolUse Gate (OVERSIZED_HOOK_PAYLOAD): PreToolUse stdin > 4 MiB.",
        )
    if "\x00" in raw_chunk:
        return PreToolHookOutput(
            decision=PreToolDecisionKind.DENY,
            reason="JBC/PCE PreToolUse Gate (NUL_BYTE_PAYLOAD): Embedded NUL byte in stdin.",
        )
    if not raw_chunk.strip():
        return _allow_pretool()
    try:
        parsed = parse_pretool_hook_json(raw_chunk.strip())
        return evaluate_pretool_hook(parsed, config=cfg)
    except ValidationError, ValueError, OSError, BudgetExceededError:
        return PreToolHookOutput(
            decision=PreToolDecisionKind.DENY,
            reason="JBC/PCE PreToolUse Gate (MALFORMED_HOOK_PAYLOAD): Invalid stdin JSON.",
        )


@jezz_callable
def run_pretool_hook_stdio(
    stdin: GuardedHookStream,
    stdout: GuardedHookStream,
    config: PreToolHookConfig | None = None,
) -> PreToolHookOutput:
    """Read Antigravity ``PreToolUse`` JSON from ``stdin`` and emit the statutory decision."""
    cfg = config or PreToolHookConfig()
    decision = _decide_pretool_stdio(stdin.read(_MAX_HOOK_STDIN_CHARS + 1), cfg)
    stdout.write(f"{decision.to_wire_json()}\n")
    stdout.flush()
    return decision


def _format_stop_remediation(report: InspectionReport, repo_root: Path) -> str:
    from jezz.methodology.dossier import format_stop_violation_summary

    lines = [format_stop_violation_summary(report)]
    cited_codes = tuple(dict.fromkeys(f.code_id for f in report.unwaived_violations()))
    try:
        from jezz.agents import format_self_healing_context, load_workspace_learnings

        healing = format_self_healing_context(
            load_workspace_learnings(repo_root), code_ids=cited_codes[:16]
        )
    except OSError, ValidationError, ValueError, BudgetExceededError, ImportError, SyntaxError:
        healing = ""
    if healing:
        lines.append(healing)
    lines.append(
        "Remediate all cited JBC provisions and verify clean occupancy via "
        "`jbc_inspect_differential` or `jezz inspect` before completing your turn."
    )
    return "\n".join(lines)


def _check_unsealed_active_permit(repo_root: Path) -> StopHookOutput | None:
    try:
        active = load_active_work_permit(repo_root)
    except (ValidationError, ValueError, OSError, BudgetExceededError) as exc:
        return _block_stop(
            f"JBC/PCE Statutory Stop Gate (CORRUPT_WORK_PERMIT): {exc}. "
            "Repair or seal the active work permit before completing your turn."
        )
    if active is None:
        return None
    return _block_stop(
        f"JBC/PCE Statutory Stop Gate (UNSEALED_WORK_PERMIT): ActiveWorkPermit "
        f"'{active.permit_id}' remains open in phase '{active.phase}'. Seal the permit via "
        "`pce_seal_permit` (or `uv run jezz permit seal`) before completing your turn."
    )


def _stop_payload_has_nul(payload: StopHookInput) -> bool:
    return any(
        "\x00" in item
        for item in (payload.termination_reason, payload.cwd or "", *payload.workspace_paths)
    )


@jezz_callable
def evaluate_stop_hook(
    payload: StopHookInput,
    config: StopHookConfig | None = None,
) -> StopHookOutput:
    """Evaluate Antigravity ``Stop`` hook against the Differential Occupancy Ratchet."""
    if _stop_payload_has_nul(payload):
        return _block_stop("JBC/PCE Statutory Stop Gate (NUL_BYTE_PAYLOAD): Embedded NUL byte.")
    cfg = config or StopHookConfig()
    if (
        payload.termination_reason != "NO_TOOL_CALL"
        or payload.execution_num >= cfg.max_continuations
    ):
        return _allow_stop()
    repo_root = _resolve_workspace_from_paths(
        cfg.workspace_override, payload.workspace_paths, payload.cwd
    )
    if repo_root is None or (cfg.require_jezz_marker and not has_jezz_workspace_marker(repo_root)):
        return _allow_stop()

    from jezz.methodology.dossier import inspect_stop_hook_workspace

    report, syntax_err = inspect_stop_hook_workspace(repo_root, cfg.permit_path, cfg.as_of)
    if syntax_err is not None:
        return _block_stop(syntax_err)
    if report is not None and not report.is_occupiable:
        cited_codes = tuple(dict.fromkeys(f.code_id for f in report.unwaived_violations()))
        reason = _format_stop_remediation(report, repo_root)
        _safe_emit_hook_telemetry(repo_root, "hook_stop_block", reason, cited_codes)
        return _block_stop(reason)
    if report is not None:
        unsealed = _check_unsealed_active_permit(repo_root)
        if unsealed is not None:
            _safe_emit_hook_telemetry(repo_root, "hook_stop_block", unsealed.reason or "")
            return unsealed
    return _allow_stop()


def _decide_stop_stdio(raw_chunk: str, config: StopHookConfig | None) -> StopHookOutput:
    if len(raw_chunk) > _MAX_HOOK_STDIN_CHARS or not raw_chunk.strip():
        return _allow_stop()
    try:
        parsed = parse_stop_hook_json(raw_chunk.strip())
    except ValidationError, ValueError:
        return _allow_stop()
    try:
        return evaluate_stop_hook(parsed, config=config)
    except ValidationError, ValueError, OSError, BudgetExceededError:
        return _block_stop(
            "JBC/PCE Statutory Stop Gate (MALFORMED_HOOK_PAYLOAD): Invalid Stop workspace payload."
        )


@jezz_callable
def run_stop_hook_stdio(
    stdin: GuardedHookStream,
    stdout: GuardedHookStream,
    config: StopHookConfig | None = None,
) -> StopHookOutput:
    """Read Antigravity ``Stop`` JSON from ``stdin`` and emit the statutory decision."""
    decision = _decide_stop_stdio(stdin.read(_MAX_HOOK_STDIN_CHARS + 1), config)
    stdout.write(f"{decision.to_wire_json()}\n")
    stdout.flush()
    return decision


def _build_isolated_hook_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m jezz.hooks")
    sub = parser.add_subparsers(dest="hook_event", required=True)
    p_pre = sub.add_parser("pre-tool")
    p_pre.add_argument("--root", dest="workspace_root", type=Path, default=None)
    p_pre.add_argument(
        "--mode",
        dest="enforcement_mode",
        choices=tuple(m.value for m in PreToolEnforcementMode),
        default=PreToolEnforcementMode.DENY.value,
    )
    p_pre.add_argument("--require-marker", dest="require_marker", action="store_true")
    p_stop = sub.add_parser("stop")
    p_stop.add_argument("--root", dest="workspace_root", type=Path, default=None)
    p_stop.add_argument("--max-continuations", dest="max_continuations", type=int, default=3)
    p_stop.add_argument("--require-marker", dest="require_marker", action="store_true")
    p_stop.add_argument("--permit", type=Path, default=None)
    p_stop.add_argument("--as-of", dest="as_of", default=None)
    return parser


def _run_hooks_module_main(argv: Sequence[str] | None = None) -> int:
    ns = _build_isolated_hook_parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    in_s = sys.stdin if isinstance(sys.stdin, io.TextIOBase) else io.StringIO("")
    out_s = sys.stdout if isinstance(sys.stdout, io.TextIOBase) else io.StringIO()
    if str(ns.hook_event) == "pre-tool":
        mode = PreToolEnforcementMode(str(ns.enforcement_mode))
        cfg = PreToolHookConfig(
            workspace_override=ns.workspace_root, mode=mode, require_jezz_marker=ns.require_marker
        )
        run_pretool_hook_stdio(in_s, out_s, config=cfg)
        return 0
    s_cfg = StopHookConfig(
        workspace_override=ns.workspace_root,
        max_continuations=int(ns.max_continuations),
        require_jezz_marker=bool(ns.require_marker),
        permit_path=ns.permit,
        as_of=str(ns.as_of) if ns.as_of is not None else None,
    )
    run_stop_hook_stdio(in_s, out_s, config=s_cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(_run_hooks_module_main())


__all__ = [
    "ACTIVE_WORK_PERMIT_RELPATH",
    "ActiveWorkPermit",
    "ImplDigestPairs",
    "PermitSealStr",
    "PreToolDecisionKind",
    "PreToolEnforcementMode",
    "PreToolHookConfig",
    "PreToolHookInput",
    "PreToolHookOutput",
    "StopHookConfig",
    "StopHookDecisionKind",
    "StopHookInput",
    "StopHookOutput",
    "WorkPermitPhase",
    "WorkPermitSealSpec",
    "clear_active_work_permit",
    "compute_work_permit_seal",
    "evaluate_pretool_hook",
    "evaluate_stop_hook",
    "has_jezz_workspace_marker",
    "is_governed_workspace_path",
    "load_active_work_permit",
    "parse_pretool_hook_json",
    "parse_stop_hook_json",
    "partition_permit_paths",
    "resolve_git_head_sha",
    "run_pretool_hook_stdio",
    "run_stop_hook_stdio",
    "save_active_work_permit",
]
