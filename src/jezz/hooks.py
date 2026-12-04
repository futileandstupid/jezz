"""Antigravity lifecycle hook engine enforcing PCE PreToolUse permits and JBC Stop gates."""

import io
import itertools
import json
import re
import shlex
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import TypeAdapter, ValidationError

from jezz.agents import (
    TelemetryEventKind,
    format_self_healing_context,
    load_workspace_learnings,
    record_telemetry_event,
)
from jezz.codes.discovery import (
    build_workspace_inspector,
    discover_workspace_units,
    load_contained_permit,
    parse_optional_iso_date,
)
from jezz.codes.inspector import BuildingInspector
from jezz.codes.permits import CodePermit, InspectionReport
from jezz.codes.polyglot_ir import InspectedUnit, is_supported_source_path
from jezz.codes.ratchet import (
    DiffBaseMode,
    DifferentialScope,
    GitDiffError,
    inspect_differential_rough_in,
    resolve_git_changed_paths,
)
from jezz.guards import (
    BoundedText,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    jezz_callable,
    read_bounded_text,
)
from jezz.methodology.mandate import (
    ACTIVE_WORK_PERMIT_RELPATH,
    ActiveWorkPermit,
    HookWireJson,
    ImplDigestPairs,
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

_MAX_HOOK_STDIN_CHARS: Final[int] = 4_194_304
_MAX_HOOK_FINDINGS: Final[int] = 10
_DEFAULT_PERMIT_RELPATH: Final[str] = ".jezz/permit.json"
_DOSSIERS_DIR_PREFIX: Final[str] = ".jezz/dossiers"
_PLUGIN_MANIFEST_RELPATH: Final[str] = ".agents/plugins/jezz/plugin.json"
_JEZZ_TOML_RELPATH: Final[str] = "jezz.toml"
_PATCH_HEADER_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:\+\+\+|---)\s+(?:[ab]/)?([^\t\r\n]+)", re.MULTILINE
)
_SHELL_REDIRECT_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:^|[\s;|&])(?:\d?>>?|\|\s*tee(?:\s+-[A-Za-z0-9-]+)*)\s*"
    r"(?:'([^']+)'|\"([^\"]+)\"|([^\s;|&'\"<>]+))"
)
_SHELL_COMPOUND_SPLIT_RE: Final[re.Pattern[str]] = re.compile(r"(?:&&|\|\||[;|\n])")
_INLINE_SCRIPT_WRITE_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:python3?(?:\.\d+)?|node|perl|ruby)\b.*?\s-(?:c|e|m)\s+.*"
    r"(?:write_text|write_bytes|writeFileSync|appendFileSync|unlink|rmtree|"
    r"open\s*\(|shutil\.|os\.(?:replace|rename|remove))",
    re.DOTALL,
)
_SHELL_MUTATOR_BINARIES: Final[frozenset[str]] = frozenset(
    {"cp", "mv", "rm", "install", "dd", "truncate", "ln", "rsync", "tar", "patch", "rustfmt"}
)
_GIT_MUTATOR_SUBCOMMANDS: Final[frozenset[str]] = frozenset(
    {"apply", "checkout", "restore", "reset", "stash", "clean", "revert", "am", "cherry-pick"}
)
_PERMIT_SUBCOMMANDS: Final[frozenset[str]] = frozenset({"status", "open", "verify-red", "seal"})
_GOVERNED_MANIFEST_NAMES: Final[frozenset[str]] = frozenset(
    {"pyproject.toml", "jezz.toml", "package.json", "Cargo.toml", "go.mod", "action.yml"}
)
_EXEMPT_ARTIFACT_SEGMENTS: Final[frozenset[str]] = frozenset(
    {
        "wave_21c_artifacts",
        "wave_21d_artifacts",
        "wave_21e_artifacts",
        "wave_35a_artifacts",
        ".git",
        ".venv",
        "node_modules",
        "target",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)
_FILE_MUTATION_TOOLS: Final[frozenset[str]] = frozenset(
    {
        "edit_file",
        "write_file",
        "multi_edit",
        "replace_file_content",
        "create_file",
        "delete_file",
        "apply_patch",
        "rename_refactoring",
        "reformat_file",
        "optimize_imports",
    }
)
_FILE_MUTATION_SUFFIXES: Final[tuple[str, ...]] = (
    "apply_patch",
    "rename_refactoring",
    "reformat_file",
    "optimize_imports",
)
_COMMAND_TOOLS: Final[frozenset[str]] = frozenset(
    {"run_command", "execute_terminal_command", "bash"}
)
_PATH_ARG_KEYS: Final[tuple[str, ...]] = (
    "Path",
    "AbsolutePath",
    "TargetFile",
    "file_path",
    "filePath",
    "pathInProject",
    "path",
)
_NESTED_EDIT_LIST_KEYS: Final[tuple[str, ...]] = ("edits", "files", "chunks", "replacements")
_PATCH_TEXT_KEYS: Final[tuple[str, ...]] = ("patch", "diff", "patchText")

_VERB_PREDICATES: Final[Mapping[str, Callable[[Sequence[str]], bool]]] = MappingProxyType(
    {
        "git": lambda tail: (
            next((t for t in tail if not t.startswith("-")), "") in _GIT_MUTATOR_SUBCOMMANDS
        ),
        "sed": lambda tail: any(t == "-i" or t.startswith("-i") for t in tail),
        "perl": lambda tail: any(t.startswith("-") and ("i" in t or "e" in t) for t in tail),
        "sh": lambda tail: "-c" in tail,
        "bash": lambda tail: "-c" in tail,
        "zsh": lambda tail: "-c" in tail,
        "gofmt": lambda tail: "-w" in tail,
        "prettier": lambda tail: "-w" in tail or "--write" in tail,
        "eslint": lambda tail: "--fix" in tail,
        "ruff": lambda tail: (
            (tail[:1] == ["format"] and "--check" not in tail)
            or (tail[:1] == ["check"] and "--fix" in tail)
        ),
    }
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


def _collect_raw_arg_paths(args_map: Mapping[str, object]) -> list[str]:
    found = _direct_map_paths(args_map)
    for list_key in _NESTED_EDIT_LIST_KEYS:
        nested = args_map.get(list_key)
        if isinstance(nested, Sequence) and not isinstance(nested, str):
            for item in nested[:64]:
                if isinstance(item, Mapping):
                    found.extend(_direct_map_paths(item))
    for patch_key in _PATCH_TEXT_KEYS:
        patch_txt = args_map.get(patch_key)
        if isinstance(patch_txt, str):
            found.extend(
                hdr[:4096]
                for match in _PATCH_HEADER_RE.finditer(patch_txt[:1_048_576])
                if (hdr := match.group(1).strip()) and hdr != "/dev/null"
            )
    return found[:256]


def _extract_wire_envelope_meta(
    decoded: Mapping[str, object],
) -> tuple[tuple[str, ...], str, int, str | None]:
    ws_raw = decoded.get("workspacePaths") or decoded.get("workspace_paths") or ()
    ws_tuple = (
        tuple(str(x) for x in ws_raw)
        if isinstance(ws_raw, Sequence) and not isinstance(ws_raw, str)
        else ()
    )
    conv_id = str(decoded.get("conversationId") or decoded.get("conversation_id") or "")
    step_raw = decoded.get("stepIdx") if "stepIdx" in decoded else decoded.get("step_idx", 0)
    step_val = (
        step_raw
        if isinstance(step_raw, int) and not isinstance(step_raw, bool) and step_raw >= 0
        else 0
    )
    cwd_raw = decoded.get("cwd")
    return (
        ws_tuple[:64],
        conv_id[:65_536],
        step_val,
        (cwd_raw[:65_536] if isinstance(cwd_raw, str) else None),
    )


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
    cmd_val = str(eff_args.get("CommandLine") or eff_args.get("command") or "")
    return PreToolHookInput(
        tool_name=eff_name[:256],
        tool_args_json=serialized_args[:65_536],
        extracted_targets=tuple(_collect_raw_arg_paths(eff_args)),
        command_line=cmd_val[:65_536],
        args_truncated=len(serialized_args) > 65_536,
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


@jezz_callable
def has_jezz_workspace_marker(repo_root: Path) -> bool:
    """Return True iff ``repo_root`` has a plugin, permit, ``jezz.toml``, or ``[tool.jezz]``."""
    resolved = repo_root.resolve()
    if not resolved.is_dir():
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
        resolved_override = override.resolve()
        return resolved_override if resolved_override.is_dir() else None
    for raw_path in workspace_paths:
        stripped = raw_path.strip()
        if stripped and (candidate := Path(stripped).resolve()).is_dir():
            return candidate
    if cwd is not None and cwd.strip():
        cwd_candidate = Path(cwd.strip()).resolve()
        return cwd_candidate if cwd_candidate.is_dir() else None
    return None


def _resolve_cwd_anchor(repo_root: Path, cwd: str | None) -> Path:
    resolved_root = repo_root.resolve()
    if cwd is not None and cwd.strip():
        cand = Path(cwd.strip()).resolve()
        if cand.is_dir() and (cand == resolved_root or resolved_root in cand.parents):
            return cand
    return resolved_root


def _to_repo_rel_posix(
    repo_root: Path,
    candidate_str: str,
    base_dir: Path | None = None,
) -> str | None:
    cleaned = candidate_str.strip().strip("'\"")
    if not cleaned or cleaned.startswith(("/dev/", "&", "-")):
        return None
    resolved_root = repo_root.resolve()
    anchor = base_dir if base_dir is not None else resolved_root
    raw_path = Path(cleaned)
    full = raw_path.resolve() if raw_path.is_absolute() else (anchor / raw_path).resolve()
    try:
        rel = full.relative_to(resolved_root).as_posix()
    except ValueError:
        return None
    return rel if rel and rel != "." else None


def _is_tamper_protected_path(rel_posix: str) -> bool:
    return rel_posix in {
        ACTIVE_WORK_PERMIT_RELPATH,
        _DEFAULT_PERMIT_RELPATH,
        _DOSSIERS_DIR_PREFIX,
    } or rel_posix.startswith(f"{_DOSSIERS_DIR_PREFIX}/")


_GOVERNED_DIR_ROOTS: Final[frozenset[str]] = frozenset(
    {"src", "tests", "packages", "crates", "cmd", "internal", "pkg", "templates"}
)


@jezz_callable
def is_governed_workspace_path(rel_posix: IdentifierStr) -> bool:
    """Return True iff repo-relative ``rel_posix`` requires an ``ActiveWorkPermit`` to mutate."""
    norm = rel_posix.strip("/")
    parts = PurePosixPath(norm).parts
    if not parts or any(seg in _EXEMPT_ARTIFACT_SEGMENTS for seg in parts):
        return False
    if is_supported_source_path(norm) or PurePosixPath(norm).name in _GOVERNED_MANIFEST_NAMES:
        return True
    if PurePosixPath(norm).suffix == "" and parts[0] in _GOVERNED_DIR_ROOTS:
        return True
    return parts[0] in {".agents", ".github", ".jezz"}


def _is_standalone_jezz_permit_cli(tokens: Sequence[str], raw_cmd: str) -> bool:
    if any(op in raw_cmd for op in ("&&", "||", ";", "|", "\n", "`", "$(", ">", "<")):
        return False
    cleaned = [PurePosixPath(t).name for t in tokens]
    if len(cleaned) >= 3 and cleaned[:2] == ["jezz", "permit"]:
        return cleaned[2] in _PERMIT_SUBCOMMANDS
    if len(cleaned) >= 5 and cleaned[:4] == ["uv", "run", "jezz", "permit"]:
        return cleaned[4] in _PERMIT_SUBCOMMANDS
    return False


def _segment_is_mutating(tokens: Sequence[str]) -> bool:
    rem = list(itertools.dropwhile(lambda t: "=" in t and not t.startswith("-"), tokens))
    if len(rem) >= 3 and PurePosixPath(rem[0]).name == "uv" and rem[1] == "run":
        rem = rem[2:]
    if not rem:
        return False
    verb = PurePosixPath(rem[0]).name
    if verb in _SHELL_MUTATOR_BINARIES:
        return True
    checker = _VERB_PREDICATES.get(verb)
    return checker(rem[1:]) if checker is not None else False


def _references_tamper_ledger(repo_root: Path, base_dir: Path, tokens: Sequence[str]) -> bool:
    for tok in tokens[:128]:
        cand = tok.split("=", maxsplit=1)[-1] if tok.startswith(("of=", "--output=")) else tok
        rel = _to_repo_rel_posix(repo_root, cand, base_dir=base_dir)
        if rel is not None and _is_tamper_protected_path(rel):
            return True
    return False


def _arg_tail_after_mutator(tokens: Sequence[str]) -> Sequence[str]:
    rem = list(itertools.dropwhile(lambda t: "=" in t and not t.startswith("-"), tokens))
    if len(rem) >= 3 and PurePosixPath(rem[0]).name == "uv" and rem[1] == "run":
        rem = rem[2:]
    if not rem:
        return ()
    verb = PurePosixPath(rem[0]).name
    return rem[2:] if (verb in {"git", "ruff"} and len(rem) >= 2) else rem[1:]


def _is_repo_root_token(repo_root: Path, cand: str, anchor: Path) -> bool:
    cleaned = cand.strip().strip("'\"")
    if not cleaned or cleaned.startswith(("/dev/", "&", "-")):
        return False
    raw_path = Path(cleaned)
    full = raw_path.resolve() if raw_path.is_absolute() else (anchor / raw_path).resolve()
    return full == repo_root.resolve()


def _scan_mutating_segment(
    repo_root: Path,
    anchor: Path,
    seg_tokens: Sequence[str],
    targets: list[str],
) -> tuple[bool, bool]:
    if not _segment_is_mutating(seg_tokens):
        return False, False
    seg_rels: list[str] = []
    hits_root = False
    for tok in _arg_tail_after_mutator(seg_tokens)[:64]:
        if tok.startswith("-"):
            continue
        cand = tok.removeprefix("of=") if tok.startswith("of=") else tok
        if _is_repo_root_token(repo_root, cand, anchor):
            hits_root = True
            continue
        rel = _to_repo_rel_posix(repo_root, cand, base_dir=anchor)
        if rel is not None:
            seg_rels.append(rel)
    targets.extend(seg_rels)
    return True, (hits_root or not seg_rels)


def _extract_command_mutation_targets(
    repo_root: Path,
    cmd_line: str,
    base_dir: Path | None = None,
) -> tuple[bool, list[str], bool]:
    stripped = cmd_line.strip()
    if not stripped:
        return False, [], False
    anchor = base_dir if base_dir is not None else repo_root.resolve()
    try:
        full_tokens = shlex.split(stripped, comments=True)
    except ValueError:
        return True, [], True
    if _is_standalone_jezz_permit_cli(full_tokens, stripped):
        return False, [], False
    if _references_tamper_ledger(repo_root, anchor, full_tokens):
        return True, [ACTIVE_WORK_PERMIT_RELPATH], True

    targets = [
        rel
        for match in _SHELL_REDIRECT_RE.finditer(stripped)
        if (
            rel := _to_repo_rel_posix(
                repo_root,
                match.group(1) or match.group(2) or match.group(3) or "",
                base_dir=anchor,
            )
        )
        is not None
    ]
    unscoped = _INLINE_SCRIPT_WRITE_RE.search(stripped) is not None
    is_inplace = unscoped
    for seg in _SHELL_COMPOUND_SPLIT_RE.split(stripped)[:64]:
        try:
            seg_tokens = shlex.split(seg, comments=True)
        except ValueError:
            return True, targets, True
        if _references_tamper_ledger(repo_root, anchor, seg_tokens):
            return True, [ACTIVE_WORK_PERMIT_RELPATH], True
        seg_mut, seg_unscoped = _scan_mutating_segment(repo_root, anchor, seg_tokens, targets)
        is_inplace = is_inplace or seg_mut
        unscoped = unscoped or seg_unscoped
    return bool(targets or is_inplace), targets, unscoped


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
                    "statutory permit/dossier ledgers is prohibited; use 'pce_open_permit', "
                    "'pce_verify_red_test', or 'pce_seal_permit'."
                ),
            )
    governed = [rel for rel in targets if is_governed_workspace_path(rel)]
    if not governed and not require_permit_even_without_path:
        return _allow_pretool()

    permit_or_err = _check_loaded_permit_validity(repo_root, mode)
    if isinstance(permit_or_err, PreToolHookOutput):
        return permit_or_err

    if not governed and require_permit_even_without_path:
        if (
            permit_or_err.require_red_first
            and permit_or_err.phase == WorkPermitPhase.INSTRUMENT_RED
        ):
            return _reject_pretool(
                f"JBC/PCE PreToolUse Gate (PHASE_LOCK_VIOLATION): Unscoped mutating command "
                f"blocked during phase 'instrument_red' on permit '{permit_or_err.permit_id}'.",
                mode,
            )
        return _reject_pretool(
            f"JBC/PCE PreToolUse Gate (OUT_OF_SCOPE_MUTATION): Mutating tool/command omitted "
            f"explicit target file paths authorized by permit '{permit_or_err.permit_id}'.",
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
    kind: TelemetryEventKind,
    summary: str,
    code_ids: Sequence[str] = (),
) -> None:
    try:
        record_telemetry_event(repo_root, kind, summary[:2_000], code_ids=tuple(code_ids[:16]))
    except OSError, ValidationError, ValueError, BudgetExceededError:
        return


def _record_and_return_pretool(repo_root: Path, decision: PreToolHookOutput) -> PreToolHookOutput:
    if decision.decision != PreToolDecisionKind.ALLOW and decision.reason:
        _safe_emit_hook_telemetry(repo_root, TelemetryEventKind.HOOK_PRETOOL_DENY, decision.reason)
    return decision


def _resolve_file_tool_targets(
    repo_root: Path,
    cwd_anchor: Path,
    payload: PreToolHookInput,
    args_obj: Mapping[str, object],
) -> tuple[bool, list[str]]:
    raw_candidates = list(
        dict.fromkeys((*payload.extracted_targets, *_collect_raw_arg_paths(args_obj)))
    )
    resolved = [
        rel
        for raw_p in raw_candidates
        if (rel := _to_repo_rel_posix(repo_root, raw_p, base_dir=cwd_anchor)) is not None
    ]
    return bool(raw_candidates), resolved


def _parse_hook_args_map(payload: PreToolHookInput) -> tuple[Mapping[str, object], bool]:
    if payload.args_truncated:
        return {}, False
    try:
        return _RAW_HOOK_MAP_ADAPTER.validate_json(payload.tool_args_json), False
    except ValidationError, ValueError:
        return {}, True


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
    if not is_mutating:
        return _allow_pretool()
    out = _evaluate_governed_targets(repo_root, cmd_targets, unscoped, mode)
    return _record_and_return_pretool(repo_root, out)


@jezz_callable
def evaluate_pretool_hook(
    payload: PreToolHookInput,
    config: PreToolHookConfig | None = None,
) -> PreToolHookOutput:
    """Evaluate Antigravity ``PreToolUse`` hook against active PCE WorkPermit & RED locks."""
    cfg = config or PreToolHookConfig()
    repo_root = _resolve_workspace_from_paths(
        cfg.workspace_override, payload.workspace_paths, payload.cwd
    )
    if repo_root is None or (cfg.require_jezz_marker and not has_jezz_workspace_marker(repo_root)):
        return _allow_pretool()

    cwd_anchor = _resolve_cwd_anchor(repo_root, payload.cwd)
    args_obj, args_parse_failed = _parse_hook_args_map(payload)
    norm_tool = payload.tool_name.rsplit(":", maxsplit=1)[-1].rsplit("__", maxsplit=1)[-1].lower()

    if norm_tool.endswith("onboard_custom_code"):
        if payload.args_truncated or args_parse_failed or bool(args_obj.get("persist")):
            out = _evaluate_governed_targets(
                repo_root, [".jezz/codes/onboarded.toml"], True, cfg.mode
            )
            return _record_and_return_pretool(repo_root, out)
        return _allow_pretool()

    if norm_tool in _FILE_MUTATION_TOOLS or norm_tool.endswith(_FILE_MUTATION_SUFFIXES):
        had_raw, targets = _resolve_file_tool_targets(repo_root, cwd_anchor, payload, args_obj)
        out = _evaluate_governed_targets(
            repo_root, targets, (not had_raw) or args_parse_failed, cfg.mode
        )
        return _record_and_return_pretool(repo_root, out)

    if norm_tool in _COMMAND_TOOLS:
        return _evaluate_command_pretool(
            repo_root, cwd_anchor, payload, args_obj, args_parse_failed, cfg.mode
        )
    return _allow_pretool()


@jezz_callable
def run_pretool_hook_stdio(
    stdin: GuardedHookStream,
    stdout: GuardedHookStream,
    config: PreToolHookConfig | None = None,
) -> PreToolHookOutput:
    """Read Antigravity ``PreToolUse`` JSON from ``stdin`` and emit the statutory decision."""
    cfg = config or PreToolHookConfig()
    raw_chunk = stdin.read(_MAX_HOOK_STDIN_CHARS + 1)
    if len(raw_chunk) > _MAX_HOOK_STDIN_CHARS:
        decision = _reject_pretool(
            "JBC/PCE PreToolUse Gate (OVERSIZED_HOOK_PAYLOAD): PreToolUse stdin exceeded 4 MiB.",
            cfg.mode,
        )
    elif not raw_chunk.strip():
        decision = _allow_pretool()
    else:
        try:
            parsed = parse_pretool_hook_json(raw_chunk.strip())
        except ValidationError, ValueError:
            decision = _reject_pretool(
                "JBC/PCE PreToolUse Gate (MALFORMED_HOOK_PAYLOAD): Invalid PreToolUse stdin JSON.",
                cfg.mode,
            )
        else:
            decision = evaluate_pretool_hook(parsed, config=cfg)
    stdout.write(f"{decision.to_wire_json()}\n")
    stdout.flush()
    return decision


def _load_hook_permit(repo_root: Path, explicit_permit: Path | None) -> CodePermit | None:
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
        healing = format_self_healing_context(
            load_workspace_learnings(repo_root), code_ids=cited_codes[:16]
        )
    except OSError, ValidationError, ValueError, BudgetExceededError:
        healing = ""
    if healing:
        lines.append(healing)
    lines.append(
        "Remediate all cited JBC provisions and verify clean occupancy via "
        "`jbc_inspect_differential` or `jezz inspect` before completing your turn."
    )
    return "\n".join(lines)


def _discover_or_block_syntax(repo_root: Path) -> tuple[InspectedUnit, ...] | StopHookOutput:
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


@jezz_callable
def evaluate_stop_hook(
    payload: StopHookInput,
    config: StopHookConfig | None = None,
) -> StopHookOutput:
    """Evaluate Antigravity ``Stop`` hook against the Differential Occupancy Ratchet."""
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

    permit = _load_hook_permit(repo_root, cfg.permit_path)
    ref_date = parse_optional_iso_date(cfg.as_of)
    inspector = build_workspace_inspector(repo_root, discovered)
    report = _inspect_workspace_changes(repo_root, discovered, inspector, permit, ref_date)
    if report is not None and not report.is_occupiable:
        cited_codes = tuple(dict.fromkeys(f.code_id for f in report.unwaived_violations()))
        reason = _format_stop_remediation(report, repo_root)
        _safe_emit_hook_telemetry(
            repo_root, TelemetryEventKind.HOOK_STOP_BLOCK, reason, cited_codes
        )
        return _block_stop(reason)
    if report is not None:
        unsealed = _check_unsealed_active_permit(repo_root)
        if unsealed is not None:
            _safe_emit_hook_telemetry(
                repo_root, TelemetryEventKind.HOOK_STOP_BLOCK, unsealed.reason or ""
            )
            return unsealed
    return _allow_stop()


@jezz_callable
def run_stop_hook_stdio(
    stdin: GuardedHookStream,
    stdout: GuardedHookStream,
    config: StopHookConfig | None = None,
) -> StopHookOutput:
    """Read Antigravity ``Stop`` JSON from ``stdin`` and emit the statutory decision."""
    raw = stdin.read(_MAX_HOOK_STDIN_CHARS).strip()
    if not raw:
        decision = _allow_stop()
    else:
        try:
            parsed = parse_stop_hook_json(raw)
        except ValidationError, ValueError:
            decision = _allow_stop()
        else:
            decision = evaluate_stop_hook(parsed, config=config)
    stdout.write(f"{decision.to_wire_json()}\n")
    stdout.flush()
    return decision


__all__ = [
    "ACTIVE_WORK_PERMIT_RELPATH",
    "ActiveWorkPermit",
    "ImplDigestPairs",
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
