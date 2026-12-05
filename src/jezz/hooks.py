"""Antigravity lifecycle hook engine enforcing PCE PreToolUse permits and JBC Stop gates."""

import argparse
import io
import json
import os
import shlex
import sys
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import TypeAdapter, ValidationError

from jezz.guards import (
    BoundedText,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    is_supported_source_path,
    jezz_callable,
    read_bounded_text,
)
from jezz.methodology.mandate import (
    ACTIVE_WORK_PERMIT_RELPATH,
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
    READONLY_TOOL_ALLOWLIST,
    classify_shell_command,
)

if TYPE_CHECKING:
    from jezz.codes.inspector import BuildingInspector
    from jezz.codes.permits import CodePermit, InspectionReport
    from jezz.codes.polyglot_ir import InspectedUnit

_MAX_HOOK_STDIN_CHARS: Final[int] = 4_194_304
_MAX_HOOK_FINDINGS: Final[int] = 10
_DEFAULT_PERMIT_RELPATH: Final[str] = ".jezz/permit.json"
_DOSSIERS_DIR_PREFIX: Final[str] = ".jezz/dossiers"
_PLUGIN_MANIFEST_RELPATH: Final[str] = ".agents/plugins/jezz/plugin.json"
_JEZZ_TOML_RELPATH: Final[str] = "jezz.toml"


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


def _word_tuple(spec: str) -> tuple[str, ...]:
    return tuple(spec.split())


_UNSCOPED_SENTINEL: Final[str] = "__JEZZ_UNSCOPED_OVERFLOW__"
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
_PATH_ARG_KEYS: Final[tuple[str, ...]] = _word_tuple(
    "Path AbsolutePath TargetFile file_path filePath pathInProject path target"
)
_NESTED_EDIT_LIST_KEYS: Final[tuple[str, ...]] = ("edits", "files", "chunks", "replacements")
_PATCH_TEXT_KEYS: Final[tuple[str, ...]] = ("patch", "diff", "patchText")
_GOVERNED_DIR_ROOTS: Final[frozenset[str]] = _words(
    "src tests packages crates cmd internal pkg templates"
)

type GuardedHookStream = Annotated[io.TextIOBase, InstanceGuard(io.TextIOBase)]

_RAW_HOOK_MAP_ADAPTER: Final[TypeAdapter[dict[BoundedText, object]]] = TypeAdapter(
    dict[BoundedText, object]
)


def _extract_nested_mcp_args(
    tool_name: str, args_obj: Mapping[str, object]
) -> tuple[str, Mapping[str, object]]:
    if tool_name == "call_mcp_tool":
        sub_tool = str(args_obj.get("ToolName") or args_obj.get("tool_name") or tool_name)
        sub_args = args_obj.get("Arguments")
        return sub_tool, (sub_args if isinstance(sub_args, Mapping) else args_obj)
    return tool_name, args_obj


def _direct_map_paths(args_map: Mapping[str, object]) -> list[str]:
    return [
        val.strip()[:4096]
        for key in _PATH_ARG_KEYS
        if isinstance(val := args_map.get(key), str) and val.strip()
    ]


def _unquote_patch_path(raw_spec: str) -> str:
    txt = raw_spec.split("\t", maxsplit=1)[0].strip()
    if len(txt) >= 2 and txt.startswith('"') and txt.endswith('"'):
        txt = txt[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if not txt or txt == "/dev/null":
        return ""
    return (txt[2:] if txt.startswith(("a/", "b/")) else txt)[:4096]


def _parse_diff_git_line(rest: str) -> list[str]:
    if rest.startswith('"'):
        try:
            toks = shlex.split(rest)
        except ValueError:
            return [_UNSCOPED_SENTINEL]
        return [p for tok in toks[:2] if (p := _unquote_patch_path(tok))]
    if " b/" in rest:
        left, right = rest.split(" b/", maxsplit=1)
        return [p for p in (_unquote_patch_path(left), _unquote_patch_path(f"b/{right}")) if p]
    return [p for tok in rest.split()[:2] if (p := _unquote_patch_path(tok))]


def _extract_patch_line_paths(line: str) -> list[str]:
    if line.startswith(("--- ", "+++ ")):
        p = _unquote_patch_path(line[4:])
        return [p] if p else []
    for pfx in ("rename from ", "rename to ", "copy from ", "copy to "):
        if line.startswith(pfx):
            p = _unquote_patch_path(line[len(pfx) :])
            return [p] if p else []
    if line.startswith("diff --git "):
        return _parse_diff_git_line(line[11:])
    return []


def _extract_patch_paths(patch_txt: str) -> list[str]:
    if len(patch_txt) > 1_048_576 or "GIT binary patch" in patch_txt:
        return [_UNSCOPED_SENTINEL]
    out: list[str] = []
    budget = LoopBudget(max_steps=100_000)
    for line in patch_txt.splitlines():
        budget.tick()
        out.extend(_extract_patch_line_paths(line))
    return out if out else [_UNSCOPED_SENTINEL]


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
            found.extend(_extract_patch_paths(patch_txt))
    return [*found[:255], _UNSCOPED_SENTINEL] if len(found) > 256 else found


def _contains_decoded_nul(root: object) -> bool:
    stack: list[object] = [root]
    budget = LoopBudget(max_steps=50_000)
    while stack:
        budget.tick()
        cur = stack.pop()
        if isinstance(cur, str) and "\x00" in cur:
            return True
        if isinstance(cur, Mapping):
            stack.extend(cur.keys())
            stack.extend(cur.values())
        elif isinstance(cur, Sequence) and not isinstance(cur, str | bytes | bytearray):
            stack.extend(cur)
    return False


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
    cmd_val = "\x00" if _contains_decoded_nul(decoded) else raw_cmd[:65_536]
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
    if not pyproject.resolved_path.is_file():
        return False
    return "[tool.jezz" in read_bounded_text(pyproject)


def _resolve_workspace_from_paths(
    override: Path | None,
    workspace_paths: Sequence[str],
    cwd: str | None,
) -> Path | None:
    if override is not None:
        return _safe_resolve_dir(override)
    for raw_path in workspace_paths:
        stripped = raw_path.strip()
        if stripped and "\x00" not in stripped:
            cand = _safe_resolve_dir(Path(stripped))
            if cand is not None:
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


def _rel_if_under_root(candidate_abs: Path, resolved_root: Path) -> str | None:
    try:
        rel = candidate_abs.relative_to(resolved_root).as_posix()
    except ValueError:
        return None
    return rel if rel and rel != "." else None


def _lexical_abs_preserving_leaf(raw_path: Path, anchor: Path) -> Path | None:
    try:
        joined = raw_path if raw_path.is_absolute() else (anchor / raw_path)
        normed = Path(os.path.normpath(str(joined)))
        parent_res = normed.parent.resolve()
        return parent_res / normed.name if normed.name else parent_res
    except OSError, ValueError:
        return None


def _to_repo_rel_candidates(
    repo_root: Path,
    candidate_str: str,
    base_dir: Path | None = None,
) -> tuple[str, ...]:
    cleaned = candidate_str.strip().strip("'\"")
    if not cleaned or "\x00" in cleaned or cleaned.startswith(("/dev/", "&", "-")):
        return ()
    resolved_root = repo_root.resolve()
    anchor = base_dir.resolve() if base_dir is not None else resolved_root
    raw_path = Path(cleaned)
    found: list[str] = []
    lex_abs = _lexical_abs_preserving_leaf(raw_path, anchor)
    if lex_abs is not None and (lex_rel := _rel_if_under_root(lex_abs, resolved_root)) is not None:
        found.append(lex_rel)
    try:
        res_abs = raw_path.resolve() if raw_path.is_absolute() else (anchor / raw_path).resolve()
    except OSError, ValueError:
        res_abs = None
    if (
        res_abs is not None
        and (res_rel := _rel_if_under_root(res_abs, resolved_root)) is not None
        and res_rel not in found
    ):
        found.append(res_rel)
    return tuple(found)


def _is_repo_root_token(repo_root: Path, cand: str, anchor: Path) -> bool:
    cleaned = cand.strip().strip("'\"")
    if not cleaned or "\x00" in cleaned or cleaned.startswith(("/dev/", "&", "-")):
        return False
    raw_path = Path(cleaned)
    try:
        full = raw_path.resolve() if raw_path.is_absolute() else (anchor / raw_path).resolve()
    except OSError, ValueError:
        return False
    return full == repo_root.resolve()


def _is_tamper_protected_path(rel_posix: str) -> bool:
    norm = rel_posix.strip("/")
    top = PurePosixPath(norm).parts[0] if norm else ""
    if top in {".venv", ".git"}:
        return True
    return (
        norm in {ACTIVE_WORK_PERMIT_RELPATH, _DEFAULT_PERMIT_RELPATH, _DOSSIERS_DIR_PREFIX}
        or norm.startswith(f"{ACTIVE_WORK_PERMIT_RELPATH}.")
        or norm.startswith(f"{_DOSSIERS_DIR_PREFIX}/")
    )


def _is_exempt_artifact_relpath(norm: str, parts: tuple[str, ...]) -> bool:
    if parts[0] in _ROOT_EXEMPT_SEGMENTS:
        return True
    if parts[0] == "benchmarks" and any(
        seg.startswith("wave_") and seg.endswith("_artifacts") for seg in parts[1:]
    ):
        return True
    if (
        len(parts) >= 3
        and parts[0] in {"packages", "crates", "apps", "templates"}
        and parts[2] in _MEMBER_BUILD_SEGMENTS
    ):
        return True
    return any(seg in _CACHE_ONLY_SEGMENTS for seg in parts) and not is_supported_source_path(norm)


@jezz_callable
def is_governed_workspace_path(rel_posix: IdentifierStr) -> bool:
    """Return True iff repo-relative ``rel_posix`` requires an ``ActiveWorkPermit`` to mutate."""
    norm = rel_posix.strip("/")
    parts = PurePosixPath(norm).parts
    if not parts or _is_exempt_artifact_relpath(norm, parts):
        return False
    if _is_tamper_protected_path(norm):
        return True
    if is_supported_source_path(norm) or PurePosixPath(norm).name in _GOVERNED_MANIFEST_NAMES:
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
        if _is_repo_root_token(repo_root, raw_tok, anchor):
            hits_root = True
            continue
        for rel in _to_repo_rel_candidates(repo_root, raw_tok, base_dir=anchor):
            if rel not in resolved_targets:
                resolved_targets.append(rel)
    return True, resolved_targets, (unscoped or hits_root)


def _validate_target_against_permit(rel_posix: str, permit: ActiveWorkPermit) -> str | None:
    authorized = permit.all_authorized_paths()
    if rel_posix not in authorized:
        return (
            f"JBC/PCE PreToolUse Gate (OUT_OF_SCOPE_MUTATION on '{rel_posix}'): "
            f"ActiveWorkPermit '{permit.permit_id}' authorizes only {sorted(authorized)[:12]}. "
            "Amend or open a scoped permit via 'pce_open_permit' first."
        )
    if (
        permit.require_red_first
        and permit.phase == WorkPermitPhase.INSTRUMENT_RED
        and rel_posix not in permit.test_files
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
        violation = _validate_target_against_permit(rel, permit_or_err)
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
        if _is_repo_root_token(repo_root, raw_p, cwd_anchor):
            hit_root = True
            continue
        for rel in _to_repo_rel_candidates(repo_root, raw_p, base_dir=cwd_anchor):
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


def _evaluate_command_pretool(
    repo_root: Path,
    cwd_anchor: Path,
    payload: PreToolHookInput,
    args_obj: Mapping[str, object],
    args_parse_failed: bool,
    mode: PreToolEnforcementMode,
) -> PreToolHookOutput:
    cmd_str = payload.command_line or str(
        args_obj.get("CommandLine") or args_obj.get("command") or ""
    )
    if args_parse_failed and not cmd_str:
        out = _evaluate_governed_targets(repo_root, [], True, mode)
        return _record_and_return_pretool(repo_root, out)
    is_mutating, cmd_targets, unscoped = _extract_command_mutation_targets(
        repo_root, cmd_str, cwd_anchor
    )
    if not is_mutating and not payload.args_truncated:
        return _allow_pretool()
    out = _evaluate_governed_targets(
        repo_root, cmd_targets, unscoped or payload.args_truncated, mode
    )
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

    cwd_anchor = _resolve_cwd_anchor(repo_root, payload.cwd)
    args_obj, args_parse_failed = _parse_hook_args_map(payload)
    norm_tool = payload.tool_name.rsplit(":", maxsplit=1)[-1].rsplit("__", maxsplit=1)[-1].lower()

    if norm_tool in READONLY_TOOL_ALLOWLIST:
        return _allow_pretool()

    if norm_tool.endswith("onboard_custom_code"):
        if payload.args_truncated or args_parse_failed or bool(args_obj.get("persist")):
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
            repo_root, targets, (not had_raw) or hit_root or args_parse_failed, cfg.mode
        )
        return _record_and_return_pretool(repo_root, out)

    if norm_tool in COMMAND_TOOLS:
        return _evaluate_command_pretool(
            repo_root, cwd_anchor, payload, args_obj, args_parse_failed, cfg.mode
        )

    _, _, unk_targets = _resolve_file_tool_targets(repo_root, cwd_anchor, payload, args_obj)
    out = _evaluate_governed_targets(repo_root, unk_targets, True, cfg.mode)
    return _record_and_return_pretool(repo_root, out)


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


def _load_hook_permit(repo_root: Path, explicit_permit: Path | None) -> CodePermit | None:
    from jezz.codes.discovery import load_contained_permit

    if explicit_permit is not None:
        resolved = explicit_permit.resolve()
        contained = ContainedPath.from_parts(resolved.parent, resolved.name)
        return load_contained_permit(contained)
    default_permit = ContainedPath.from_parts(repo_root, _DEFAULT_PERMIT_RELPATH)
    if default_permit.resolved_path.is_file():
        return load_contained_permit(default_permit)
    return None


def _inspect_workspace_changes(
    repo_root: Path,
    units: tuple[InspectedUnit, ...],
    inspector: BuildingInspector,
    permit: CodePermit | None,
    reference_date: date | None,
) -> InspectionReport | None:
    from jezz.codes.ratchet import (
        DiffBaseMode,
        DifferentialScope,
        GitDiffError,
        inspect_differential_rough_in,
        resolve_git_changed_paths,
    )

    try:
        changed = resolve_git_changed_paths(repo_root, base_ref="HEAD", include_untracked=True)
    except GitDiffError:
        return inspector.inspect_rough_in(units, permit=permit, reference_date=reference_date)
    if not changed:
        return None
    scope = DifferentialScope(
        changed_paths=changed,
        diff_mode=DiffBaseMode.GIT_REF,
        base_ref="HEAD",
        reference_date=reference_date,
    )
    return inspect_differential_rough_in(inspector, units, scope, permit=permit).report


def _format_stop_remediation(report: InspectionReport, repo_root: Path) -> str:
    violations = report.unwaived_violations()
    shown = violations[:_MAX_HOOK_FINDINGS]
    lines = [
        f"JBC v1.3 Statutory Stop Gate (RED_TAG — {len(violations)} unwaived violation(s) "
        "in modified workspace files):",
    ]
    for finding in shown:
        loc = f"{finding.location.file_path}:L{finding.location.line}"
        lines.append(
            f"- {finding.code_id} ({loc}): {finding.message} -> Fix: {finding.remediation}"
        )
    extra = len(violations) - len(shown)
    if extra > 0:
        lines.append(f"- ... (+{extra} additional violation(s))")
    cited_codes = tuple(dict.fromkeys(f.code_id for f in violations))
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


def _discover_or_block_syntax(repo_root: Path) -> tuple[InspectedUnit, ...] | StopHookOutput:
    from jezz.codes.discovery import discover_workspace_units

    try:
        return discover_workspace_units(repo_root)
    except SyntaxError as exc:
        loc = f"{exc.filename or '<unknown>'}:L{exc.lineno or 1}"
        return _block_stop(
            f"JBC v1.3 Statutory Stop Gate (SYNTAX_ERROR at {loc}): {exc.msg}. "
            "Repair invalid source syntax before completing your turn."
        )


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

    discovered = _discover_or_block_syntax(repo_root)
    if isinstance(discovered, StopHookOutput):
        return discovered
    if not discovered:
        return _allow_stop()

    from jezz.codes.discovery import build_workspace_inspector, parse_optional_iso_date

    permit = _load_hook_permit(repo_root, cfg.permit_path)
    ref_date = parse_optional_iso_date(cfg.as_of)
    inspector = build_workspace_inspector(repo_root, discovered)
    report = _inspect_workspace_changes(repo_root, discovered, inspector, permit, ref_date)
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
