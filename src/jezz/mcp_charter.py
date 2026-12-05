"""MCP tool handlers and stateful lifecycle controllers for PCE charters and WorkPermits."""

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Final

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, BeforeValidator, Field, ValidationError

from jezz.agents import (
    load_workspace_memory,
    record_certified_mandate_memory,
    save_workspace_memory,
)
from jezz.codes.complexity import PermitProfile
from jezz.codes.discovery import (
    build_workspace_inspector,
    discover_workspace_units,
    load_contained_permit,
    read_contained_json,
)
from jezz.codes.inspector import BuildingInspector
from jezz.codes.permits import CodePermit
from jezz.codes.ratchet import (
    DiffBaseMode,
    DifferentialScope,
    GitDiffError,
    inspect_differential_rough_in,
    resolve_git_changed_paths,
)
from jezz.codes.smt import prove_workspace_contracts
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    ShortText,
    is_supported_source_path,
    jezz_callable,
    read_bounded_text,
)
from jezz.hooks import is_governed_workspace_path
from jezz.mcp_reload import HotReloadSupervisor
from jezz.methodology.charter import (
    CharterIntakeSession,
    CharterSealInput,
    ProjectCharter,
    probe_workspace_reality,
    seal_project_charter,
    start_charter_intake,
)
from jezz.methodology.lot_line import LotLineAssessment, assess_mandate_lot_line
from jezz.methodology.mandate import (
    ACTIVE_WORK_PERMIT_RELPATH,
    CHARTER_RELPATH,
    ActiveWorkPermit,
    EngineeringMandate,
    PermitSealReceipt,
    PermitStatusReport,
    WorkPermitPhase,
    WorkPermitSealSpec,
    clear_active_work_permit,
    compute_permit_receipt_seal,
    compute_work_permit_seal,
    load_active_work_permit,
    partition_permit_paths,
    resolve_git_head_sha,
    save_active_work_permit,
)

_NON_PERMIT_ID_RE: Final[re.Pattern[str]] = re.compile(r"[^A-Za-z0-9_-]+")
_DOSSIER_DIR_REL: Final[str] = ".jezz/dossiers"

type GuardedSupervisor = Annotated[HotReloadSupervisor, InstanceGuard(HotReloadSupervisor)]
type TargetDirsTuple = Annotated[
    tuple[IdentifierStr, ...],
    WIRE_TUPLE_VALIDATOR,
    Field(max_length=64),
]
type CandidateNamesTuple = Annotated[
    tuple[IdentifierStr, ...],
    WIRE_TUPLE_VALIDATOR,
    Field(max_length=64),
]


def _restore_json_text(raw_value: object) -> object:
    if isinstance(raw_value, dict | list):
        return json.dumps(raw_value)
    return raw_value


_JSON_TEXT_VALIDATOR: Final[BeforeValidator] = BeforeValidator(_restore_json_text)
type CharterWireJson = Annotated[
    str,
    _JSON_TEXT_VALIDATOR,
    Field(min_length=2, max_length=2_000_000),
]
type Sha256DigestStr = Annotated[
    str,
    Field(min_length=71, max_length=71, pattern=r"^sha256:[0-9a-f]{64}$"),
]


def _sha256_text(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def _file_digest_or_absent(resolved_root: Path, rel_path: str) -> str:
    target = ContainedPath.from_parts(resolved_root, rel_path)
    if not target.resolved_path.is_file():
        return "ABSENT"
    with target.resolved_path.open("rb") as fh:
        raw = fh.read(8_388_608)
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def _git_dirty_paths(resolved_root: Path) -> set[str]:
    proc = subprocess.run(
        ("git", "-C", str(resolved_root), "status", "--porcelain", "-z", "--untracked-files=all"),
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if proc.returncode != 0:
        return set()
    tokens = [tok for tok in proc.stdout.split("\0") if tok]
    dirty: set[str] = set()
    skip_next = False
    for idx, entry in enumerate(tokens):
        if skip_next:
            skip_next = False
            continue
        if len(entry) < 4:
            continue
        xy = entry[:2]
        rel = entry[3:].strip("/")
        if rel:
            dirty.add(rel)
        if ("R" in xy or "C" in xy) and idx + 1 < len(tokens):
            old_rel = tokens[idx + 1].strip("/")
            if old_rel:
                dirty.add(old_rel)
            skip_next = True
    return dirty


class CharterIntakeToolArgs(BaseModel):
    """Typed IPC argument bundle for ``pce_start_intake``."""

    model_config = STRICT_FROZEN_CONFIG

    title: ShortText
    vision: Annotated[str, Field(min_length=12, max_length=65_536)]
    charter_id: IdentifierStr | None = None
    workspace_subpath: IdentifierStr = "."
    candidate_binaries: CandidateNamesTuple = ()
    candidate_packages: CandidateNamesTuple = ()


class CharterSealToolArgs(BaseModel):
    """Typed IPC argument bundle for ``pce_seal_charter``."""

    model_config = STRICT_FROZEN_CONFIG

    seal_input_json: CharterWireJson | None = None
    seal_input_path: IdentifierStr | None = None
    workspace_subpath: IdentifierStr = "."
    target_dirs: TargetDirsTuple = ()
    permit_path: IdentifierStr | None = None


class OpenPermitToolArgs(BaseModel):
    """Typed IPC argument bundle for ``pce_open_permit``."""

    model_config = STRICT_FROZEN_CONFIG

    mandate_json: CharterWireJson | None = None
    mandate_path: IdentifierStr | None = None
    require_red_first: bool = True
    conversation_id: BoundedText = ""
    permit_id: IdentifierStr | None = None
    workspace_subpath: IdentifierStr = "."
    permit_path: IdentifierStr | None = None


class VerifyRedToolArgs(BaseModel):
    """Typed IPC argument bundle for ``pce_verify_red_test``."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    timeout_sec: Annotated[int, Field(ge=1, le=600)] = 120


class SealPermitToolArgs(BaseModel):
    """Typed IPC argument bundle for ``pce_seal_permit``."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_subpath: IdentifierStr = "."
    timeout_sec: Annotated[int, Field(ge=1, le=600)] = 120
    permit_path: IdentifierStr | None = None


def _derive_permit_id(mandate_id: str) -> str:
    stem = _NON_PERMIT_ID_RE.sub("-", mandate_id.removeprefix("MND-")).strip("-").upper()[:48]
    return f"PRM-{stem or 'WORK'}"


@jezz_callable
def get_work_permit_status(repo_root: Path) -> PermitStatusReport:
    """Inspect ``repo_root`` for an active ``ActiveWorkPermit`` and verify ``HEAD`` parity."""
    resolved = repo_root.resolve()
    head_sha = resolve_git_head_sha(resolved)
    permit = load_active_work_permit(resolved)
    if permit is None:
        return PermitStatusReport(
            has_active_permit=False,
            current_head_sha=head_sha,
            head_matches=True,
            permit=None,
        )
    return PermitStatusReport(
        has_active_permit=True,
        current_head_sha=head_sha,
        head_matches=(permit.head_sha == head_sha),
        permit=permit,
    )


def _check_clean_impl_before_open(
    resolved: Path,
    head_sha: str,
    impl_files: frozenset[str],
    require_red_first: bool,
) -> None:
    if not require_red_first or not impl_files or head_sha == "UNBORN_HEAD":
        return
    dirty_impls = sorted(_git_dirty_paths(resolved) & set(impl_files))
    if dirty_impls:
        msg = (
            f"Implementation file(s) {dirty_impls} already have uncommitted modifications "
            "against HEAD; commit or revert before opening a require_red_first=True WorkPermit."
        )
        raise ValueError(msg)


def _assert_permit_red_policy(
    mandate_id: str,
    require_red_first: bool,
    test_files: frozenset[str],
    impl_files: frozenset[str],
) -> None:
    prod_impls = sorted(rel for rel in impl_files if is_supported_source_path(rel))
    if not require_red_first and prod_impls:
        msg = (
            f"Mandate '{mandate_id}' forbids require_red_first=False when impl_files "
            f"contains production source modules {prod_impls[:5]}."
        )
        raise ValueError(msg)
    if require_red_first and not test_files:
        msg = (
            f"Mandate '{mandate_id}' omits test modules in write_scopes, "
            "which is required when require_red_first=True."
        )
        raise ValueError(msg)


def _enforce_charter_scope_containment(resolved: Path, mandate: EngineeringMandate) -> None:
    charter_path = ContainedPath.from_parts(resolved, CHARTER_RELPATH)
    if not charter_path.resolved_path.is_file():
        return
    charter = ProjectCharter.model_validate_json(read_contained_json(charter_path))
    owned = mandate.authorized_files()
    excluded = owned & set(charter.scope_exclusions)
    in_slice = any(owned <= s.authorized_files() for s in charter.mandate_queue)
    if excluded or not in_slice:
        msg = (
            f"CHARTER_SCOPE_EXCEEDED: Mandate '{mandate.mandate_id}' owned_files "
            f"{sorted(owned)[:8]} exceed sealed '{CHARTER_RELPATH}' slice scopes."
        )
        raise ValueError(msg)


@jezz_callable
def open_work_permit(
    repo_root: Path,
    mandate: EngineeringMandate,
    *,
    require_red_first: bool = True,
    conversation_id: BoundedText = "",
    permit_id: IdentifierStr | None = None,
    profile: PermitProfile = PermitProfile.STANDARD,
) -> ActiveWorkPermit:
    """Validate ``mandate`` lot lines and persist an integrity-hashed ``ActiveWorkPermit``."""
    resolved = repo_root.resolve()
    if mandate.requires_elicitation:
        msg = (
            f"Mandate '{mandate.mandate_id}' has unresolved open_ambiguities; "
            "resolve all ambiguities before opening a WorkPermit."
        )
        raise ValueError(msg)
    _enforce_charter_scope_containment(resolved, mandate)
    test_files, impl_files = partition_permit_paths(tuple(sorted(mandate.authorized_files())))
    _assert_permit_red_policy(mandate.mandate_id, require_red_first, test_files, impl_files)

    units = discover_workspace_units(resolved)
    inspector = BuildingInspector.from_workspace(resolved)
    lot = assess_mandate_lot_line(
        mandate,
        units,
        manifest=inspector.manifest,
        polyglot_manifest=inspector.polyglot_manifest,
        profile=profile,
    )
    if lot.exceeds_package_ceiling or lot.exceeds_compartment_ceiling:
        msg = (
            f"LotLineAssessment rejected '{mandate.mandate_id}' "
            f"({lot.disposition}): {lot.rationale}"
        )
        raise ValueError(msg)

    head_sha = resolve_git_head_sha(resolved)
    _check_clean_impl_before_open(resolved, head_sha, impl_files, require_red_first)
    preexisting_dirty = (
        frozenset(sorted(_git_dirty_paths(resolved))[:512])
        if head_sha != "UNBORN_HEAD"
        else frozenset()
    )
    baseline_digests = tuple(
        (rel, _file_digest_or_absent(resolved, rel)) for rel in sorted(impl_files)
    )
    resolved_pid = permit_id if permit_id is not None else _derive_permit_id(mandate.mandate_id)
    phase = (
        WorkPermitPhase.INSTRUMENT_RED if require_red_first else WorkPermitPhase.SYNTHESIZE_GREEN
    )
    lot_disp = str(lot.disposition)
    seal = compute_work_permit_seal(
        WorkPermitSealSpec(
            permit_id=resolved_pid,
            mandate=mandate,
            head_sha=head_sha,
            conversation_id=conversation_id,
            phase=phase,
            require_red_first=require_red_first,
            test_files=test_files,
            impl_files=impl_files,
            preexisting_dirty_paths=preexisting_dirty,
            baseline_impl_digests=baseline_digests,
            red_attestation_digest="",
            lot_line_disposition=lot_disp,
        )
    )
    permit = ActiveWorkPermit(
        permit_id=resolved_pid,
        mandate=mandate,
        head_sha=head_sha,
        conversation_id=conversation_id,
        phase=phase,
        require_red_first=require_red_first,
        test_files=test_files,
        impl_files=impl_files,
        preexisting_dirty_paths=preexisting_dirty,
        baseline_impl_digests=baseline_digests,
        red_attestation_digest="",
        lot_line_disposition=lot_disp,
        permit_seal=seal,
    )
    save_active_work_permit(resolved, permit)
    return permit


def _require_valid_active_permit(resolved_root: Path) -> ActiveWorkPermit:
    permit = load_active_work_permit(resolved_root)
    if permit is None:
        msg = "No ActiveWorkPermit found at '.jezz/active_permit.json'; call pce_open_permit first."
        raise ValueError(msg)
    current_head = resolve_git_head_sha(resolved_root)
    if permit.head_sha != current_head:
        msg = (
            f"ActiveWorkPermit '{permit.permit_id}' is stale (bound to {permit.head_sha[:12]}, "
            f"current HEAD is {current_head[:12]})."
        )
        raise ValueError(msg)
    return permit


def _assert_py_test_has_functions(tree: ast.Module, rel: str) -> None:
    has_test = any(
        isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test_")
        for node in ast.walk(tree)
    )
    if not has_test:
        msg = f"Test module '{rel}' defines zero test_* functions (vacuous RED suite)."
        raise ValueError(msg)


def _verify_test_files_exist_and_parse(
    resolved_root: Path,
    test_files: frozenset[str],
) -> list[str]:
    ordered = sorted(test_files)
    missing = [
        rel
        for rel in ordered
        if not ContainedPath.from_parts(resolved_root, rel).resolved_path.is_file()
    ]
    if missing:
        msg = (
            f"Declared test_files {missing} do not exist on disk yet; "
            "write all permitted reproduction/property test files before verification."
        )
        raise ValueError(msg)
    for rel in ordered:
        if rel.endswith(".py"):
            target = ContainedPath.from_parts(resolved_root, rel)
            tree = ast.parse(read_bounded_text(target), filename=rel)
            _assert_py_test_has_functions(tree, rel)
    return ordered


def _ensure_impl_files_unmodified(resolved_root: Path, permit: ActiveWorkPermit) -> None:
    if not permit.impl_files:
        return
    drifted = [
        rel
        for rel, base_dig in permit.baseline_impl_digests
        if _file_digest_or_absent(resolved_root, rel) != base_dig
    ]
    if permit.head_sha != "UNBORN_HEAD":
        drifted.extend(_git_dirty_paths(resolved_root) & set(permit.impl_files))
    premature = sorted(set(drifted))
    if premature:
        msg = (
            f"Implementation file(s) {premature} were modified before RED baseline attestation; "
            "revert implementation edits so RED is proved against unmodified HEAD."
        )
        raise ValueError(msg)


def _default_ecosystem_test_cmd(existing_tests: Sequence[str]) -> tuple[str, ...]:
    if all(p.endswith(".py") for p in existing_tests):
        return (sys.executable, "-m", "pytest", "-q", "--", *existing_tests)
    if all(p.endswith((".ts", ".tsx", ".js")) for p in existing_tests):
        return ("node", "--test", "--", *existing_tests)
    if any(p.endswith(".rs") for p in existing_tests):
        return ("cargo", "test", "--quiet")
    if any(p.endswith(".go") for p in existing_tests):
        return ("go", "test", "./...")
    return (sys.executable, "-m", "pytest", "-q", "--", *existing_tests)


def _run_permit_test_command(
    resolved_root: Path,
    existing_tests: Sequence[str],
    timeout_sec: int,
) -> subprocess.CompletedProcess[str]:
    cmd = _default_ecosystem_test_cmd(existing_tests)
    run_env = dict(os.environ)
    src_dir = ContainedPath.from_parts(resolved_root, "src").resolved_path
    if src_dir.is_dir():
        prev_py = run_env.get("PYTHONPATH", "")
        run_env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{prev_py}" if prev_py else str(src_dir)
    return subprocess.run(
        cmd,
        cwd=resolved_root,
        env=run_env,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_sec,
    )


def _validate_red_failure_exit(
    permit_id: str,
    proc: subprocess.CompletedProcess[str],
    is_default_pytest: bool,
) -> None:
    if proc.returncode == 0:
        msg = (
            f"RED baseline verification failed for '{permit_id}': test suite PASSED "
            "(exit 0) on unmodified implementation; test is vacuous or already satisfied."
        )
        raise ValueError(msg)
    if not is_default_pytest:
        return
    combined = f"{proc.stdout}\n{proc.stderr}"
    if proc.returncode in {3, 4, 5}:
        msg = (
            f"RED baseline verification failed for '{permit_id}': pytest exited with code "
            f"{proc.returncode} without executing failing assertions ({combined.strip()[:300]})."
        )
        raise ValueError(msg)
    if proc.returncode == 2 and not any(
        tok in combined for tok in ("ImportError", "ModuleNotFoundError", "AttributeError")
    ):
        msg = (
            f"RED baseline verification failed for '{permit_id}': pytest collection aborted "
            f"without target symbol failure ({combined.strip()[:300]})."
        )
        raise ValueError(msg)


@jezz_callable
def verify_permit_red_baseline(
    repo_root: Path,
    *,
    timeout_sec: Annotated[int, Field(ge=1, le=600)] = 120,
) -> ActiveWorkPermit:
    """Run ``permit.test_files`` on unmodified ``impl_files`` to unlock ``SYNTHESIZE_GREEN``."""
    resolved = repo_root.resolve()
    permit = _require_valid_active_permit(resolved)
    _ensure_impl_files_unmodified(resolved, permit)
    existing_tests = _verify_test_files_exist_and_parse(resolved, permit.test_files)
    is_default_py = all(p.endswith(".py") for p in existing_tests)
    proc = _run_permit_test_command(resolved, existing_tests, timeout_sec)
    _validate_red_failure_exit(permit.permit_id, proc, is_default_py)

    red_digest = _sha256_text(f"exit={proc.returncode}\n{proc.stdout}\n{proc.stderr}")
    new_seal = compute_work_permit_seal(
        WorkPermitSealSpec(
            permit_id=permit.permit_id,
            mandate=permit.mandate,
            head_sha=permit.head_sha,
            conversation_id=permit.conversation_id,
            phase=WorkPermitPhase.SYNTHESIZE_GREEN,
            require_red_first=permit.require_red_first,
            test_files=permit.test_files,
            impl_files=permit.impl_files,
            preexisting_dirty_paths=permit.preexisting_dirty_paths,
            baseline_impl_digests=permit.baseline_impl_digests,
            red_attestation_digest=red_digest,
            lot_line_disposition=permit.lot_line_disposition,
        )
    )
    unlocked = permit.model_copy(
        update={
            "phase": WorkPermitPhase.SYNTHESIZE_GREEN,
            "red_attestation_digest": red_digest,
            "permit_seal": new_seal,
        }
    )
    save_active_work_permit(resolved, unlocked)
    return unlocked


def _assert_no_unauthorized_dirty_paths(resolved_root: Path, permit: ActiveWorkPermit) -> None:
    if permit.head_sha == "UNBORN_HEAD":
        return
    authorized = set(permit.all_authorized_paths()) | set(permit.preexisting_dirty_paths)
    unauth = sorted(
        rel
        for rel in _git_dirty_paths(resolved_root)
        if rel != ACTIVE_WORK_PERMIT_RELPATH
        and not rel.startswith(f"{_DOSSIER_DIR_REL}/")
        and is_governed_workspace_path(rel)
        and rel not in authorized
    )
    if unauth:
        msg = (
            f"Cannot seal permit '{permit.permit_id}': unauthorized modified path(s) "
            f"{unauth} fall outside permit scope."
        )
        raise ValueError(msg)


def _load_seal_code_permit(
    resolved_root: Path, explicit_permit_path: Path | None
) -> CodePermit | None:
    if explicit_permit_path is not None:
        p_res = explicit_permit_path.resolve()
        return load_contained_permit(ContainedPath.from_parts(p_res.parent, p_res.name))
    default_cp = ContainedPath.from_parts(resolved_root, ".jezz/permit.json")
    return load_contained_permit(default_cp) if default_cp.resolved_path.is_file() else None


def _verify_occupancy_and_contracts_for_seal(
    resolved_root: Path,
    permit: ActiveWorkPermit,
    explicit_permit_path: Path | None,
) -> tuple[int, str]:
    _assert_no_unauthorized_dirty_paths(resolved_root, permit)
    units = discover_workspace_units(resolved_root)
    inspector = build_workspace_inspector(resolved_root, units)
    code_permit = _load_seal_code_permit(resolved_root, explicit_permit_path)

    try:
        changed = resolve_git_changed_paths(resolved_root, base_ref="HEAD", include_untracked=True)
    except GitDiffError:
        changed = frozenset(permit.all_authorized_paths())
    target_paths = changed if changed else frozenset(permit.all_authorized_paths())
    diff_scope = DifferentialScope(
        changed_paths=target_paths,
        diff_mode=DiffBaseMode.EXPLICIT_PATHS,
    )
    report = inspect_differential_rough_in(inspector, units, diff_scope, permit=code_permit).report
    if not report.is_occupiable:
        viol_summary = "; ".join(
            f"{v.code_id}@{v.location.file_path}:L{v.location.line}"
            for v in report.unwaived_violations()[:8]
        )
        msg = f"Cannot seal permit '{permit.permit_id}': JBC RED_TAG ({viol_summary})."
        raise ValueError(msg)

    touched_units = tuple(
        sorted((u for u in units if u.file_path in set(target_paths)), key=lambda u: u.file_path)
    )
    proof = prove_workspace_contracts(touched_units) if touched_units else None
    if proof is not None and (proof.vacuous_count > 0 or proof.counterexample_count > 0):
        msg = (
            f"Cannot seal permit '{permit.permit_id}': Z3 contract proof failed "
            f"(vacuous={proof.vacuous_count}, counterexamples={proof.counterexample_count})."
        )
        raise ValueError(msg)
    ob_count = proof.total_obligations if proof is not None else 0
    art_digest = _sha256_text(
        "|".join(f"{u.file_path}:{_sha256_text(u.source)}" for u in touched_units)
    )
    return ob_count, art_digest


@jezz_callable
def seal_active_work_permit(
    repo_root: Path,
    *,
    timeout_sec: Annotated[int, Field(ge=1, le=600)] = 120,
    permit_path: Path | None = None,
) -> PermitSealReceipt:
    """Verify GREEN tests, clean JBC differential occupancy, and Z3 contracts to seal permit."""
    resolved = repo_root.resolve()
    permit = _require_valid_active_permit(resolved)
    if permit.require_red_first and permit.phase != WorkPermitPhase.SYNTHESIZE_GREEN:
        msg = (
            f"Cannot seal permit '{permit.permit_id}' while in phase '{permit.phase}'; "
            "execute verify_permit_red_baseline first."
        )
        raise ValueError(msg)

    green_digest = _sha256_text("no_test_files")
    if permit.test_files:
        existing_tests = _verify_test_files_exist_and_parse(resolved, permit.test_files)
        proc = _run_permit_test_command(resolved, existing_tests, timeout_sec)
        if proc.returncode != 0:
            snippet = (proc.stdout + "\n" + proc.stderr).strip()[:600]
            msg = f"Cannot seal permit '{permit.permit_id}': tests failed ({snippet})."
            raise ValueError(msg)
        green_digest = _sha256_text(f"exit=0\n{proc.stdout}\n{proc.stderr}")

    ob_count, art_digest = _verify_occupancy_and_contracts_for_seal(resolved, permit, permit_path)
    sealed_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    dossier_rel = f"{_DOSSIER_DIR_REL}/{permit.permit_id}.json"
    receipt_seal = compute_permit_receipt_seal(
        permit.permit_id,
        permit.mandate.mandate_id,
        permit.head_sha,
        permit.red_attestation_digest,
        green_digest,
        art_digest,
    )
    receipt = PermitSealReceipt(
        permit_id=permit.permit_id,
        mandate_id=permit.mandate.mandate_id,
        head_sha=permit.head_sha,
        red_attestation_digest=permit.red_attestation_digest,
        green_test_digest=green_digest,
        artifact_digest=art_digest,
        dossier_relpath=dossier_rel,
        contract_obligations_checked=ob_count,
        sealed_at_iso=sealed_at,
        receipt_seal=receipt_seal,
    )
    dossier_target = ContainedPath.from_parts(resolved, dossier_rel)
    dossier_target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    dossier_target.resolved_path.write_text(
        receipt.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )

    mem = load_workspace_memory(resolved)
    updated_mem = record_certified_mandate_memory(
        mem,
        permit.mandate,
        artifact_digest=art_digest.removeprefix("sha256:"),
    )
    save_workspace_memory(resolved, updated_mem)
    clear_active_work_permit(resolved)
    return receipt


def _run_charter_tool_safely[ResultT](operation: Callable[[], ResultT]) -> ResultT:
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


def _resolve_target_repo(anchor_root: Path, workspace_subpath: str) -> Path:
    contained = ContainedPath.from_parts(anchor_root, workspace_subpath)
    if not contained.resolved_path.is_dir():
        msg = f"Workspace directory does not exist: '{workspace_subpath}'."
        raise FileNotFoundError(msg)
    return contained.resolved_path


def _load_seal_input(
    anchor_root: Path,
    seal_input_path: IdentifierStr | None,
    seal_input_json: str | None,
) -> CharterSealInput:
    if (seal_input_path is None) == (seal_input_json is None):
        msg = "Specify exactly one of 'seal_input_path' or 'seal_input_json'."
        raise ToolError(msg)
    if seal_input_json is not None:
        return CharterSealInput.model_validate_json(seal_input_json)
    target = ContainedPath.from_parts(anchor_root, seal_input_path or "")
    return CharterSealInput.model_validate_json(read_contained_json(target))


def _load_mandate_payload(
    anchor_root: Path,
    mandate_path: IdentifierStr | None,
    mandate_json: str | None,
) -> EngineeringMandate:
    if (mandate_path is None) == (mandate_json is None):
        msg = "Specify exactly one of 'mandate_path' or 'mandate_json'."
        raise ToolError(msg)
    if mandate_json is not None:
        return EngineeringMandate.model_validate_json(mandate_json)
    target = ContainedPath.from_parts(anchor_root, mandate_path or "")
    return EngineeringMandate.model_validate_json(read_contained_json(target))


def _load_opt_permit(anchor_root: Path, permit_path: IdentifierStr | None) -> CodePermit | None:
    tgt = ContainedPath.from_parts(anchor_root, permit_path) if permit_path is not None else None
    return load_contained_permit(tgt)


@jezz_callable
def run_mcp_lot_line_assessment(
    anchor_root: Path,
    mandate_path: IdentifierStr | None = None,
    mandate_json: CharterWireJson | None = None,
    workspace_subpath: IdentifierStr = ".",
    target_dirs: TargetDirsTuple = (),
    permit_path: IdentifierStr | None = None,
) -> LotLineAssessment:
    """Evaluate JBC-COG-006 floorplates and CRP lot-line shear jailed under ``anchor_root``."""
    target_repo = _resolve_target_repo(anchor_root, workspace_subpath)
    mandate = _load_mandate_payload(anchor_root, mandate_path, mandate_json)
    permit = _load_opt_permit(anchor_root, permit_path)
    units = discover_workspace_units(target_repo, target_dirs=target_dirs)
    inspector = BuildingInspector.from_workspace(target_repo)
    profile = permit.profile if permit is not None else PermitProfile.STANDARD
    return assess_mandate_lot_line(
        mandate,
        units,
        manifest=inspector.manifest,
        polyglot_manifest=inspector.polyglot_manifest,
        profile=profile,
    )


@jezz_callable
def run_mcp_start_intake(anchor_root: Path, args: CharterIntakeToolArgs) -> CharterIntakeSession:
    """Execute reality-probed Phase 0/I charter intake jailed under ``anchor_root``."""

    def _op() -> CharterIntakeSession:
        target_repo = _resolve_target_repo(anchor_root, args.workspace_subpath)
        probe = probe_workspace_reality(
            target_repo,
            candidate_binaries=args.candidate_binaries,
            candidate_packages=args.candidate_packages,
        )
        units = discover_workspace_units(target_repo)
        return start_charter_intake(
            args.title,
            args.vision,
            probe,
            charter_id=args.charter_id,
            units=units,
        )

    return _run_charter_tool_safely(_op)


@jezz_callable
def run_mcp_seal_charter(anchor_root: Path, args: CharterSealToolArgs) -> ProjectCharter:
    """Validate 3-axis resolutions, lot lines, and permit topology, then seal ProjectCharter."""

    def _op() -> ProjectCharter:
        target_repo = _resolve_target_repo(anchor_root, args.workspace_subpath)
        seal_req = _load_seal_input(anchor_root, args.seal_input_path, args.seal_input_json)
        permit = _load_opt_permit(anchor_root, args.permit_path)
        profile = permit.profile if permit is not None else PermitProfile.STANDARD
        units = discover_workspace_units(target_repo, target_dirs=args.target_dirs)
        inspector = BuildingInspector.from_workspace(target_repo)
        return seal_project_charter(
            seal_req,
            units,
            manifest=inspector.manifest,
            polyglot_manifest=inspector.polyglot_manifest,
            profile=profile,
        )

    return _run_charter_tool_safely(_op)


@jezz_callable
def run_mcp_open_permit(anchor_root: Path, args: OpenPermitToolArgs) -> ActiveWorkPermit:
    """Open an integrity-hashed ``ActiveWorkPermit`` jailed under ``anchor_root``."""

    def _op() -> ActiveWorkPermit:
        target_repo = _resolve_target_repo(anchor_root, args.workspace_subpath)
        mandate = _load_mandate_payload(target_repo, args.mandate_path, args.mandate_json)
        code_permit = _load_opt_permit(anchor_root, args.permit_path)
        profile = code_permit.profile if code_permit is not None else PermitProfile.STANDARD
        return open_work_permit(
            target_repo,
            mandate,
            require_red_first=args.require_red_first,
            conversation_id=args.conversation_id,
            permit_id=args.permit_id,
            profile=profile,
        )

    return _run_charter_tool_safely(_op)


@jezz_callable
def run_mcp_verify_red_test(anchor_root: Path, args: VerifyRedToolArgs) -> ActiveWorkPermit:
    """Verify failing RED test baseline jailed under ``anchor_root``."""

    def _op() -> ActiveWorkPermit:
        target_repo = _resolve_target_repo(anchor_root, args.workspace_subpath)
        return verify_permit_red_baseline(target_repo, timeout_sec=args.timeout_sec)

    return _run_charter_tool_safely(_op)


@jezz_callable
def run_mcp_seal_permit(anchor_root: Path, args: SealPermitToolArgs) -> PermitSealReceipt:
    """Seal active WorkPermit jailed under ``anchor_root``."""

    def _op() -> PermitSealReceipt:
        target_repo = _resolve_target_repo(anchor_root, args.workspace_subpath)
        p_path = (
            ContainedPath.from_parts(anchor_root, args.permit_path).resolved_path
            if args.permit_path is not None
            else None
        )
        return seal_active_work_permit(
            target_repo,
            timeout_sec=args.timeout_sec,
            permit_path=p_path,
        )

    return _run_charter_tool_safely(_op)


@jezz_callable
def run_mcp_permit_status(
    anchor_root: Path,
    workspace_subpath: IdentifierStr = ".",
) -> PermitStatusReport:
    """Inspect active WorkPermit status jailed under ``anchor_root``."""
    return _run_charter_tool_safely(
        lambda: get_work_permit_status(_resolve_target_repo(anchor_root, workspace_subpath))
    )


def _make_intake_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., CharterIntakeSession]:
    def _start_intake_tool(
        title: ShortText,
        vision: Annotated[str, Field(min_length=12, max_length=65_536)],
        charter_id: IdentifierStr | None = None,
        workspace_subpath: IdentifierStr = ".",
        candidate_binaries: CandidateNamesTuple = (),
        candidate_packages: CandidateNamesTuple = (),
    ) -> CharterIntakeSession:
        req = CharterIntakeToolArgs(
            title=title,
            vision=vision,
            charter_id=charter_id,
            workspace_subpath=workspace_subpath,
            candidate_binaries=candidate_binaries,
            candidate_packages=candidate_packages,
        )
        raw = json.dumps({"intake_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "pce_start_intake",
            raw,
            CharterIntakeSession,
            lambda: run_mcp_start_intake(anchor_root, req),
        )

    return _start_intake_tool


def _make_seal_handler(
    anchor_root: Path,
    sup: HotReloadSupervisor,
) -> Callable[..., ProjectCharter]:
    def _seal_charter_tool(
        seal_input_json: CharterWireJson | None = None,
        seal_input_path: IdentifierStr | None = None,
        workspace_subpath: IdentifierStr = ".",
        target_dirs: TargetDirsTuple = (),
        permit_path: IdentifierStr | None = None,
    ) -> ProjectCharter:
        req = CharterSealToolArgs(
            seal_input_json=seal_input_json,
            seal_input_path=seal_input_path,
            workspace_subpath=workspace_subpath,
            target_dirs=target_dirs,
            permit_path=permit_path,
        )
        raw = json.dumps({"seal_charter_args": req.model_dump(mode="json")})
        return sup.invoke_or_local(
            "pce_seal_charter",
            raw,
            ProjectCharter,
            lambda: run_mcp_seal_charter(anchor_root, req),
        )

    return _seal_charter_tool


@jezz_callable
def build_charter_mcp_tool_specs(
    anchor_root: Path,
    sup: GuardedSupervisor,
) -> Sequence[tuple[IdentifierStr, ShortText, ShortText, Callable[..., object]]]:
    """Build ``(name, title, description, handler)`` tuples for read-only PCE charter MCP tools."""
    return (
        (
            "pce_start_intake",
            "Start PCE Project Charter Intake",
            "Probe workspace/CLI/package reality and generate 3-axis Phase 0/I intake questions.",
            _make_intake_handler(anchor_root, sup),
        ),
        (
            "pce_seal_charter",
            "Seal PCE Project Charter",
            "Verify 3-axis completeness, hazard posture, and phased permit DAG to seal a charter.",
            _make_seal_handler(anchor_root, sup),
        ),
    )


__all__ = [
    "CharterIntakeToolArgs",
    "CharterSealToolArgs",
    "CharterWireJson",
    "OpenPermitToolArgs",
    "PermitSealReceipt",
    "PermitStatusReport",
    "SealPermitToolArgs",
    "VerifyRedToolArgs",
    "build_charter_mcp_tool_specs",
    "get_work_permit_status",
    "open_work_permit",
    "run_mcp_lot_line_assessment",
    "run_mcp_open_permit",
    "run_mcp_permit_status",
    "run_mcp_seal_charter",
    "run_mcp_seal_permit",
    "run_mcp_start_intake",
    "run_mcp_verify_red_test",
    "seal_active_work_permit",
    "verify_permit_red_baseline",
]
