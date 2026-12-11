"""Package-fingerprint hot-reload supervisor and PCE PreToolUse/permit filesystem helpers."""

import ast
import hashlib
import importlib
import itertools
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final, Literal

import icontract
from pydantic import BaseModel, Field

from jezz.guards import (
    BENIGN_READONLY_ENV_VARS,
    STRICT_FROZEN_CONFIG,
    UV_RUN_SAFE_FLAGS,
    BoundedText,
    ContainedPath,
    FiniteFloat,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    NonNegativeInt,
    ShellRoSpec,
    ShortText,
    SourceCodeText,
    build_ro_spec,
    extract_flag_values,
    extract_spec_positionals,
    jezz_callable,
    lex_shell_pipeline,
    matches_ro_flag_spec,
    non_flag_tokens,
    normalize_shell_command,
    read_bounded_text,
    strip_benign_env_and_uv_run,
)

type _TokenSeq = Annotated[Sequence[BoundedText], Field(max_length=4096)]
type _PathSet = Annotated[frozenset[IdentifierStr], Field(max_length=4096)]
type _ExemptPred = Annotated[
    Callable[[str, tuple[str, ...]], bool],
    InstanceGuard(object),
]
type _SegResult = tuple[bool, tuple[BoundedText, ...], bool]

_GIT_HEX40_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{40}$")
_GIT_EMPTY_TREE_SHA1: Final[str] = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_GIT_RM_SPEC: Final[ShellRoSpec] = build_ro_spec("-r -f --force -q --quiet --ignore-unmatch")

_ASSAYER_PR_VAL_FLAGS: Final[str] = "--report --repo --pr --sha --author --bot --token-uri"
_ASSAYER_RO_SPECS: Final[Mapping[str, ShellRoSpec]] = MappingProxyType(
    {
        "seal": build_ro_spec("-h --help", "--root --blueprint --dossier", allow_pos=False),
        "digest": build_ro_spec("-h --help", "--root", allow_pos=False),
        "review": build_ro_spec(
            "-h --help",
            "--root --label --author-model --reviewer-model --format",
            allow_pos=False,
        ),
        "pr": build_ro_spec("-h --help", _ASSAYER_PR_VAL_FLAGS, allow_pos=False),
    }
)
_ASSAYER_PR_ASK_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--apply",
    _ASSAYER_PR_VAL_FLAGS,
    allow_pos=False,
)
_ASSAYER_INIT_PLUGIN_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--overwrite",
    "--root",
    allow_pos=False,
)
_STEWARD_PR_VAL_FLAGS: Final[str] = (
    "--manifest --repo --title --body --body-file --head --base "
    "--checkout --app-id --installation-id --app-slug --private-key-uri --format"
)
STEWARD_PR_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-h --help",
    _STEWARD_PR_VAL_FLAGS,
    allow_pos=False,
)
STEWARD_PR_ASK_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--apply",
    _STEWARD_PR_VAL_FLAGS,
    allow_pos=False,
)
_REPO_SLUG_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"^\.?[a-z0-9][a-z0-9._-]{0,99}$")


class ReloadWorkerRequest(BaseModel):
    """Typed IPC request sent over stdin to a fresh-interpreter reload worker."""

    model_config = STRICT_FROZEN_CONFIG

    package_parent: ShortText
    workspace_root: ShortText
    worker_module: IdentifierStr
    worker_entrypoint: IdentifierStr
    tool_name: IdentifierStr
    arguments_json: SourceCodeText


class ReloadWorkerResponse(BaseModel):
    """Typed IPC response emitted on stdout by a fresh-interpreter reload worker."""

    model_config = STRICT_FROZEN_CONFIG

    status: Literal["ok", "tool_error", "import_failed"]
    payload_json: SourceCodeText = ""
    error: BoundedText = ""


@dataclass(frozen=True)
class _SupervisorSpec:
    """Immutable configuration binding workspace, watched package root, and worker target."""

    workspace_root: Path
    package_root: Path
    worker_module: str
    worker_entrypoint: str
    timeout_sec: float
    startup_fp: str


@dataclass
class _SnapshotState:
    """Mutable last-known-healthy source snapshot and reload generation ledger."""

    healthy_fp: str
    healthy_sources: dict[str, str]
    reload_generation: int
    last_reload_error: str


def _iter_package_py_files(resolved_pkg: Path) -> list[tuple[str, Path]]:
    budget = LoopBudget(max_steps=50_000)
    discovered: list[tuple[str, Path]] = []
    for py_path in sorted(resolved_pkg.rglob("*.py")):
        budget.tick()
        if "__pycache__" in py_path.parts or not py_path.is_file():
            continue
        rel = py_path.relative_to(resolved_pkg).as_posix()
        discovered.append((rel, py_path))
    return discovered


@icontract.ensure(lambda result: len(result) == 64)
@jezz_callable
def compute_package_fingerprint(
    package_root: Path,
) -> Annotated[str, Field(min_length=64, max_length=64)]:
    """Compute a SHA-256 digest of ``(rel_path, st_mtime_ns, st_size)`` across ``*.py`` files."""
    resolved = package_root.resolve()
    if not resolved.is_dir():
        msg = f"Package directory does not exist: '{package_root}'."
        raise FileNotFoundError(msg)
    hasher = hashlib.sha256()
    for rel, py_path in _iter_package_py_files(resolved):
        st = py_path.stat()
        hasher.update(f"{rel}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return hasher.hexdigest()


@jezz_callable
def capture_package_sources(package_root: Path) -> Mapping[str, str]:
    """Snapshot compile-verified UTF-8 Python sources under ``package_root``."""
    resolved = package_root.resolve()
    sources: dict[str, str] = {}
    for rel, _ in _iter_package_py_files(resolved):
        contained = ContainedPath.from_parts(resolved, rel)
        src = read_bounded_text(contained)
        ast.parse(src, filename=rel)
        sources[rel] = src
    return MappingProxyType(sources)


def _write_snapshot_tree(
    tmp_root: Path,
    package_name: str,
    sources: Mapping[str, str],
) -> Path:
    resolved_tmp = tmp_root.resolve()
    for rel, src in sources.items():
        contained = ContainedPath.from_parts(resolved_tmp, f"{package_name}/{rel}")
        contained.resolved_path.parent.mkdir(parents=True, exist_ok=True)
        contained.resolved_path.write_text(src, encoding="utf-8")
    return resolved_tmp


def _build_worker_env(package_parent: Path) -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    parent_str = str(package_parent.resolve())
    env["PYTHONPATH"] = f"{parent_str}{os.pathsep}{existing}" if existing else parent_str
    return env


def _invoke_worker_process(
    request: ReloadWorkerRequest,
    timeout_sec: float,
) -> ReloadWorkerResponse:
    worker_dir = Path(__file__).resolve().parent
    try:
        proc = subprocess.run(
            (sys.executable, "-P", "mcp_reload.py"),
            cwd=worker_dir,
            input=request.model_dump_json(),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_sec,
            env=_build_worker_env(Path(request.package_parent)),
        )
    except subprocess.TimeoutExpired:
        return ReloadWorkerResponse(
            status="import_failed",
            error=f"Hot-reload worker timed out after {timeout_sec:.1f}s.",
        )
    except OSError as exc:
        return ReloadWorkerResponse(
            status="import_failed",
            error=f"OS failure spawning reload worker: {type(exc).__name__}: {exc}",
        )

    raw_out = proc.stdout.strip()
    if proc.returncode == 0 and raw_out:
        return ReloadWorkerResponse.model_validate_json(raw_out)
    stderr_tail = (proc.stderr.strip() or raw_out or f"exit {proc.returncode}")[-1500:]
    return ReloadWorkerResponse(status="import_failed", error=stderr_tail)


def _decode_worker_response[ResultT: BaseModel](
    resp: ReloadWorkerResponse,
    response_type: type[ResultT],
) -> ResultT:
    from mcp.server.mcpserver.exceptions import ToolError

    if resp.status == "tool_error":
        raise ToolError(resp.error or "MCP tool execution failed.")
    if resp.status != "ok":
        raise ToolError(f"Hot-reload fallback failed: {resp.error}")
    return response_type.model_validate_json(resp.payload_json)


class HotReloadSupervisor:
    """Supervises fresh-interpreter MCP reloads while surviving transient mid-edit syntax faults."""

    @jezz_callable
    def __init__(
        self,
        workspace_root: Path,
        package_root: Path | None = None,
        *,
        worker_module: IdentifierStr = "jezz.mcp_server",
        worker_entrypoint: IdentifierStr = "dispatch_reloaded_mcp_call",
        reload_timeout_sec: Annotated[FiniteFloat, Field(gt=0.0, le=120.0)] = 30.0,
    ) -> None:
        default_pkg = Path(__file__).resolve().parent
        resolved_pkg = (package_root if package_root is not None else default_pkg).resolve()
        if not resolved_pkg.is_dir():
            msg = f"Watched package root does not exist: '{resolved_pkg}'."
            raise FileNotFoundError(msg)
        startup_fp = compute_package_fingerprint(resolved_pkg)
        self._spec = _SupervisorSpec(
            workspace_root=workspace_root.resolve(),
            package_root=resolved_pkg,
            worker_module=worker_module,
            worker_entrypoint=worker_entrypoint,
            timeout_sec=reload_timeout_sec,
            startup_fp=startup_fp,
        )
        self._state = _SnapshotState(
            healthy_fp=startup_fp,
            healthy_sources=dict(capture_package_sources(resolved_pkg)),
            reload_generation=0,
            last_reload_error="",
        )

    @property
    def startup_fingerprint(self) -> str:
        """Return the SHA-256 package fingerprint captured at server startup."""
        return self._spec.startup_fp

    @property
    def reload_generation(self) -> NonNegativeInt:
        """Return count of distinct mutated healthy package generations loaded."""
        return self._state.reload_generation

    @property
    def last_reload_error(self) -> str:
        """Return diagnostic message from the latest failed reload attempt, or ``''``."""
        return self._state.last_reload_error

    def _record_healthy_if_changed(self, current_fp: str) -> None:
        if current_fp == self._state.healthy_fp:
            return
        self._state.healthy_sources = dict(capture_package_sources(self._spec.package_root))
        self._state.healthy_fp = current_fp
        self._state.reload_generation += 1

    def _fallback_to_last_healthy[ResultT: BaseModel](
        self,
        tool_name: str,
        arguments_json: str,
        response_type: type[ResultT],
        local_call: Callable[[], ResultT],
    ) -> ResultT:
        if self._state.healthy_fp == self._spec.startup_fp and self._state.reload_generation == 0:
            return local_call()
        with tempfile.TemporaryDirectory() as tmp_dir:
            snap_parent = _write_snapshot_tree(
                Path(tmp_dir),
                self._spec.package_root.name,
                self._state.healthy_sources,
            )
            req = ReloadWorkerRequest(
                package_parent=str(snap_parent),
                workspace_root=str(self._spec.workspace_root),
                worker_module=self._spec.worker_module,
                worker_entrypoint=self._spec.worker_entrypoint,
                tool_name=tool_name,
                arguments_json=arguments_json,
            )
            resp = _invoke_worker_process(req, self._spec.timeout_sec)
            return _decode_worker_response(resp, response_type)

    @jezz_callable
    def invoke_or_local[ResultT: BaseModel](
        self,
        tool_name: IdentifierStr,
        arguments_json: SourceCodeText,
        response_type: Annotated[type[ResultT], InstanceGuard(type)],
        local_call: Annotated[Callable[[], ResultT], InstanceGuard(object)],
    ) -> ResultT:
        """Run ``local_call`` when package is unchanged, or dispatch via reload worker."""
        current_fp = compute_package_fingerprint(self._spec.package_root)
        if current_fp == self._spec.startup_fp and self._state.reload_generation == 0:
            self._state.last_reload_error = ""
            return local_call()

        req = ReloadWorkerRequest(
            package_parent=str(self._spec.package_root.parent),
            workspace_root=str(self._spec.workspace_root),
            worker_module=self._spec.worker_module,
            worker_entrypoint=self._spec.worker_entrypoint,
            tool_name=tool_name,
            arguments_json=arguments_json,
        )
        resp = _invoke_worker_process(req, self._spec.timeout_sec)
        if resp.status in {"ok", "tool_error"}:
            self._record_healthy_if_changed(current_fp)
            self._state.last_reload_error = ""
            return _decode_worker_response(resp, response_type)

        self._state.last_reload_error = resp.error
        return self._fallback_to_last_healthy(
            tool_name,
            arguments_json,
            response_type,
            local_call,
        )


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


@jezz_callable
def to_repo_rel_candidates(
    repo_root: Path,
    candidate_str: BoundedText,
    base_dir: Path | None = None,
) -> tuple[IdentifierStr, ...]:
    """Resolve ``candidate_str`` into in-workspace relative POSIX path(s), preserving symlinks."""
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


@jezz_callable
def is_repo_root_token(repo_root: Path, cand: BoundedText, anchor: Path) -> bool:
    """Return True iff ``cand`` resolves directly to ``repo_root`` itself."""
    cleaned = cand.strip().strip("'\"")
    if not cleaned or "\x00" in cleaned or cleaned.startswith(("/dev/", "&", "-")):
        return False
    raw_path = Path(cleaned)
    try:
        full = raw_path.resolve() if raw_path.is_absolute() else (anchor / raw_path).resolve()
    except OSError, ValueError:
        return False
    return full == repo_root.resolve()


def _has_git_head(resolved_root: Path) -> bool:
    try:
        proc = subprocess.run(
            ("git", "-C", str(resolved_root), "rev-parse", "--verify", "HEAD"),
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except OSError, subprocess.TimeoutExpired:
        return False
    return proc.returncode == 0 and _GIT_HEX40_RE.fullmatch(proc.stdout.strip().lower()) is not None


def _parse_nul_git_stdout(raw_stdout: str) -> frozenset[str]:
    entries = (tok.strip("/") for tok in raw_stdout.split("\0")[:50_000])
    return frozenset(p for p in entries if p)


def _query_git_tracked_at_ref(resolved_root: Path, git_ref: str) -> tuple[bool, frozenset[str]]:
    if git_ref == "UNBORN_HEAD":
        return True, frozenset()
    if git_ref != "HEAD" and _GIT_HEX40_RE.fullmatch(git_ref) is None:
        return False, frozenset()
    try:
        proc = subprocess.run(
            (
                "git",
                "-C",
                str(resolved_root),
                "diff",
                "-z",
                "--name-only",
                "--no-renames",
                "--end-of-options",
                _GIT_EMPTY_TREE_SHA1,
                git_ref,
            ),
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except OSError, subprocess.TimeoutExpired:
        return False, frozenset()
    if proc.returncode != 0:
        return False, frozenset()
    return True, _parse_nul_git_stdout(proc.stdout)


def _query_git_head_prefix_paths(
    resolved_root: Path,
    path_prefix: str,
) -> tuple[bool, frozenset[str]]:
    try:
        proc = subprocess.run(
            (
                "git",
                "-C",
                str(resolved_root),
                "diff",
                "-z",
                "--name-only",
                "--no-renames",
                _GIT_EMPTY_TREE_SHA1,
                "HEAD",
                "--",
                path_prefix,
            ),
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except OSError, subprocess.TimeoutExpired:
        return False, frozenset()
    if proc.returncode != 0:
        return False, frozenset()
    return True, _parse_nul_git_stdout(proc.stdout)


def _assert_py_test_module_non_vacuous(resolved_root: Path, rel: str) -> None:
    if not rel.endswith(".py"):
        return
    tree = ast.parse(
        read_bounded_text(ContainedPath.from_parts(resolved_root, rel)),
        filename=rel,
    )
    has_test = any(
        isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name.startswith("test_")
        for n in ast.walk(tree)
    )
    if not has_test:
        msg = f"Test module '{rel}' defines zero test_* functions (vacuous RED suite)."
        raise ValueError(msg)


def _is_runnable_test_filename(name: str) -> bool:
    low = name.lower()
    if low.endswith(".py"):
        return low.startswith("test_") or low.endswith("_test.py")
    if low.endswith((".ts", ".tsx", ".js")):
        return low.endswith(
            (".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx", ".test.js", ".spec.js")
        )
    return low.endswith(".rs") or low.endswith("_test.go")


def _discover_remaining_tests_dir_modules(resolved_root: Path) -> tuple[str, ...]:
    tests_dir = ContainedPath.from_parts(resolved_root, "tests").resolved_path
    if not tests_dir.is_dir():
        return ()
    found: list[str] = []
    budget = LoopBudget(max_steps=10_000)
    for cand in sorted(tests_dir.rglob("*")):
        budget.tick()
        if (
            not cand.is_file()
            or "__pycache__" in cand.parts
            or not _is_runnable_test_filename(cand.name)
        ):
            continue
        found.append(cand.relative_to(resolved_root).as_posix())
    return tuple(found[:512])


@jezz_callable
def resolve_verifiable_permit_test_files(
    repo_root: Path,
    test_files: _PathSet,
    head_sha: IdentifierStr,
    *,
    require_surviving: bool,
) -> tuple[IdentifierStr, ...]:
    """Partition ``test_files`` against ``head_sha`` and verify non-vacuous surviving suites."""
    resolved = repo_root.resolve()
    ordered = sorted(test_files)
    surviving = [
        rel for rel in ordered if ContainedPath.from_parts(resolved, rel).resolved_path.is_file()
    ]
    surviving_set = set(surviving)
    absent = [rel for rel in ordered if rel not in surviving_set]
    if absent:
        ok, head_tracked = _query_git_tracked_at_ref(resolved, head_sha)
        tracked = head_tracked if ok else frozenset()
        unborn_missing = [rel for rel in absent if rel not in tracked]
        if unborn_missing:
            msg = (
                f"Declared test_files {unborn_missing} do not exist on disk yet; "
                "write all permitted reproduction/property test files before verification."
            )
            raise ValueError(msg)
    if require_surviving and not surviving:
        msg = (
            "All declared permit test_files were deleted; at least one surviving test "
            "module is required when require_red_first=True."
        )
        raise ValueError(msg)
    for rel in surviving:
        _assert_py_test_module_non_vacuous(resolved, rel)
    if surviving:
        return tuple(surviving)
    return _discover_remaining_tests_dir_modules(resolved)


def _check_disk_entry(
    resolved_root: Path,
    entry: Path,
    phase_scope: frozenset[str],
    is_exempt_fn: Callable[[str, tuple[str, ...]], bool],
    stack: list[Path],
) -> bool:
    if not entry.is_symlink() and entry.is_dir():
        stack.append(entry)
        return True
    rel = entry.relative_to(resolved_root).as_posix()
    if is_exempt_fn(rel, PurePosixPath(rel).parts):
        return True
    return (entry.is_file() or entry.is_symlink()) and rel in phase_scope


def _all_disk_children_authorized(
    resolved_root: Path,
    target_dir: Path,
    phase_scope: frozenset[str],
    is_exempt_fn: Callable[[str, tuple[str, ...]], bool],
) -> bool:
    stack: list[Path] = [target_dir]
    budget = LoopBudget(max_steps=10_000)
    try:
        while stack:
            budget.tick()
            cur = stack.pop()
            for entry in sorted(cur.iterdir()):
                if not _check_disk_entry(resolved_root, entry, phase_scope, is_exempt_fn, stack):
                    return False
    except OSError:
        return False
    return True


def _resolve_contained_dir_if_valid(resolved_root: Path, norm: str) -> tuple[bool, Path | None]:
    lex_target = resolved_root / norm
    if lex_target.is_symlink() or lex_target.is_file():
        return False, None
    try:
        contained = ContainedPath.from_parts(resolved_root, norm).resolved_path
    except ValueError:
        return False, None
    if not contained.exists():
        return True, None
    return (True, contained) if contained.is_dir() else (False, None)


@jezz_callable
def is_authorized_permit_directory_target(
    repo_root: Path,
    rel_posix: IdentifierStr,
    phase_scope: _PathSet,
    governed_dir_roots: _PathSet,
    is_exempt_fn: _ExemptPred,
) -> bool:
    """Return True iff directory ``rel_posix`` has 100% disk and HEAD child coverage."""
    norm = rel_posix.strip("/")
    parts = PurePosixPath(norm).parts
    if len(parts) < 2 or norm in governed_dir_roots or parts[0] in {".git", ".venv"}:
        return False
    prefix = f"{norm}/"
    if not any(p.startswith(prefix) for p in phase_scope):
        return False
    resolved = repo_root.resolve()
    valid_dir, existing_dir = _resolve_contained_dir_if_valid(resolved, norm)
    if not valid_dir:
        return False
    if existing_dir is not None and not _all_disk_children_authorized(
        resolved, existing_dir, phase_scope, is_exempt_fn
    ):
        return False
    if _has_git_head(resolved):
        ok, head_paths = _query_git_head_prefix_paths(resolved, prefix)
        if not ok or any(p not in phase_scope for p in head_paths if p.startswith(prefix)):
            return False
    return True


@jezz_callable
def classify_git_rm_segment(
    git_tail: _TokenSeq,
    sub_idx: NonNegativeInt,
) -> _SegResult | None:
    """Classify ``git rm`` under closed flags as a scoped mutation, or ``None`` if not ``rm``."""
    if sub_idx >= len(git_tail) or git_tail[sub_idx] != "rm":
        return None
    if "-C" in git_tail[:sub_idx] or len(git_tail) > 64:
        return True, non_flag_tokens(git_tail), True
    pos = extract_spec_positionals(git_tail[sub_idx + 1 :], _GIT_RM_SPEC)
    if pos is not None and pos and "-" not in pos:
        return True, pos, False
    return True, non_flag_tokens(git_tail), True


@jezz_callable
def is_deletion_segment(tokens: _TokenSeq) -> bool:
    """Return True iff ``tokens`` is a standalone ``rm``, ``rmdir``, or ``git rm`` segment."""
    rem, bad = strip_benign_env_and_uv_run(tokens)
    if bad or not rem:
        return False
    verb, tail = PurePosixPath(rem[0]).name, rem[1:]
    if verb in {"rm", "rmdir"}:
        return True
    if verb != "git":
        return False
    rem_git = tuple(itertools.dropwhile(lambda t: t in {"-P", "--no-pager"}, tail))
    return bool(rem_git) and rem_git[0] == "rm"


def _classify_assayer_init_plugin(rest: Sequence[str], tail: Sequence[str]) -> _SegResult:
    if tuple(rest) in {("-h",), ("--help",)}:
        return False, (), False
    if not matches_ro_flag_spec(rest, _ASSAYER_INIT_PLUGIN_SPEC):
        return True, non_flag_tokens(tail), True
    roots = extract_flag_values(rest, frozenset({"--root"}))
    if len(roots) > 1 or (roots and not roots[0].strip()):
        return True, non_flag_tokens(tail), True
    raw_root = roots[0].strip() if roots else "."
    tgt = (
        ".agents/plugins/assayer"
        if raw_root == "."
        else f"{raw_root.rstrip('/')}/.agents/plugins/assayer"
    )
    return True, (tgt,), False


@jezz_callable
def classify_assayer_segment(tail: _TokenSeq) -> _SegResult:
    """Classify ``assayer`` CLI invocations under a closed positive PreToolUse flag policy."""
    if tuple(tail) in {("-h",), ("--help",)}:
        return False, (), False
    if not tail:
        return True, (), True
    sub, rest = tail[0], tail[1:]
    if (ro_spec := _ASSAYER_RO_SPECS.get(sub)) is not None:
        return (
            (False, (), False)
            if matches_ro_flag_spec(rest, ro_spec)
            else (
                True,
                non_flag_tokens(tail),
                True,
            )
        )
    if sub == "init-plugin":
        return _classify_assayer_init_plugin(rest, tail)
    return True, non_flag_tokens(tail), True


@jezz_callable
def is_gated_assayer_segment(tail: _TokenSeq) -> bool:
    """Return True iff ``tail`` is ``assayer pr ... --apply`` under closed positive flags."""
    return (
        len(tail) >= 2
        and tail[0] == "pr"
        and "--apply" in tail[1:]
        and matches_ro_flag_spec(tail[1:], _ASSAYER_PR_ASK_SPEC)
    )


@jezz_callable
def is_gated_steward_pr_tail(rest: _TokenSeq) -> bool:
    """Return True iff ``rest`` is ``steward pr ... --apply`` under closed positive flags."""
    return "--apply" in rest and matches_ro_flag_spec(rest, STEWARD_PR_ASK_SPEC)


def _step_sibling_uv_flag(
    after_env: Sequence[str],
    idx: int,
    seen_project: bool,
) -> tuple[int, bool, bool]:
    tok = after_env[idx]
    if tok in UV_RUN_SAFE_FLAGS:
        return 1, seen_project, False
    if tok == "--project" and idx + 1 < len(after_env) and not seen_project:
        ok = after_env[idx + 1] in {"../steward", "./../steward"}
        return (2, True, False) if ok else (-1, seen_project, True)
    if tok.startswith("--project=") and not seen_project:
        ok = tok.removeprefix("--project=") in {"../steward", "./../steward"}
        return (1, True, False) if ok else (-1, seen_project, True)
    return 0, seen_project, True


def _strip_sibling_steward_uv_prefix(after_env: Sequence[str]) -> Sequence[str] | None:
    if len(after_env) < 5 or PurePosixPath(after_env[0]).name != "uv" or after_env[1] != "run":
        return None
    idx, total = 2, len(after_env)
    seen_project = False
    budget = LoopBudget(max_steps=total + 2)
    while idx < total:
        budget.tick()
        step, seen_project, stop = _step_sibling_uv_flag(after_env, idx, seen_project)
        if step < 0:
            return None
        if stop:
            break
        idx += step
    return after_env[idx:] if seen_project else None


@jezz_callable
def is_gated_sibling_steward_segment(seg: _TokenSeq) -> bool:
    """Return True iff ``seg`` is ``uv run --project ../steward steward pr ...`` (ASK-gated)."""
    env_prefix = list(itertools.takewhile(lambda t: "=" in t and not t.startswith("-"), seg))
    if any(tok.split("=", maxsplit=1)[0] not in BENIGN_READONLY_ENV_VARS for tok in env_prefix):
        return False
    rem = _strip_sibling_steward_uv_prefix(seg[len(env_prefix) :])
    if rem is None or len(rem) < 2 or PurePosixPath(rem[0]).name != "steward" or rem[1] != "pr":
        return False
    pr_tail = rem[2:]
    return matches_ro_flag_spec(pr_tail, STEWARD_PR_RO_SPEC) or is_gated_steward_pr_tail(pr_tail)


def _load_optional_pretool_table(
    file_path: ContainedPath,
    *,
    nested_tool: bool,
) -> Mapping[str, object] | None:
    if not file_path.resolved_path.is_file():
        return None
    doc = tomllib.loads(read_bounded_text(file_path))
    if not nested_tool:
        pre = doc.get("pretool")
        return pre if isinstance(pre, Mapping) else None
    tool_tbl = doc.get("tool")
    jezz_tbl = tool_tbl.get("jezz") if isinstance(tool_tbl, Mapping) else None
    pre = jezz_tbl.get("pretool") if isinstance(jezz_tbl, Mapping) else None
    return pre if isinstance(pre, Mapping) else None


def _extract_slugs_from_table(tbl: Mapping[str, object]) -> set[str]:
    raw_repos = tbl.get("bot_pr_repos")
    if not isinstance(raw_repos, Sequence) or isinstance(raw_repos, str | bytes):
        return set()
    return {
        item.strip().lower()
        for item in raw_repos[:64]
        if isinstance(item, str) and _REPO_SLUG_TOKEN_RE.fullmatch(item.strip().lower())
    }


def _read_bot_pr_policy_toml(repo_root: Path) -> tuple[bool, frozenset[str]]:
    resolved = repo_root.resolve()
    candidates = (
        _load_optional_pretool_table(
            ContainedPath.from_parts(resolved, "jezz.toml"),
            nested_tool=False,
        ),
        _load_optional_pretool_table(
            ContainedPath.from_parts(resolved, "pyproject.toml"),
            nested_tool=True,
        ),
    )
    tables = [t for t in candidates if t is not None]
    req_bot = any(tbl.get("require_bot_pr") is True for tbl in tables)
    slugs: set[str] = set()
    for tbl in tables:
        slugs.update(_extract_slugs_from_table(tbl))
    return req_bot, frozenset(slugs)


def _gh_pr_create_hits_bot_policy(
    rem: Sequence[str],
    *,
    require_bot_pr: bool,
    bot_pr_repos: frozenset[str],
) -> bool:
    if len(rem) < 3 or PurePosixPath(rem[0]).name != "gh" or (rem[1], rem[2]) != ("pr", "create"):
        return False
    repo_vals = extract_flag_values(rem[3:], frozenset({"-R", "--repo"}))
    if not repo_vals:
        return require_bot_pr
    for raw_val in repo_vals:
        slug = raw_val.strip().rstrip("/").rsplit("/", maxsplit=1)[-1].removesuffix(".git").lower()
        if slug in bot_pr_repos or (require_bot_pr and not bot_pr_repos):
            return True
    return False


@jezz_callable
def command_violates_bot_pr_policy(repo_root: Path, cmd_line: BoundedText) -> BoundedText | None:
    """Return a DENY reason iff ``cmd_line`` runs ``gh pr create`` on a bot-separated repository."""
    try:
        req_bot, bot_repos = _read_bot_pr_policy_toml(repo_root)
    except OSError, ValueError:
        return None
    if not req_bot and not bot_repos:
        return None
    normalized = normalize_shell_command(cmd_line.strip()) if cmd_line.strip() else None
    if normalized is None:
        return None
    segments, _, lex_unscoped = lex_shell_pipeline(normalized)
    if lex_unscoped:
        return None
    for seg in segments[:64]:
        rem, bad = strip_benign_env_and_uv_run(seg)
        if not bad and _gh_pr_create_hits_bot_policy(
            rem, require_bot_pr=req_bot, bot_pr_repos=bot_repos
        ):
            return (
                "JBC/PCE PreToolUse Gate (BOT_PR_SEPARATION_REQUIRED): Direct 'gh pr create' "
                "authenticates as the active human account and deadlocks "
                "main-statutory-protection self-review. Publish the pull request under the "
                "Private GitHub App bot identity via 'uv run steward pr --repo <slug> --apply' "
                "(or 'uv run --project ../steward steward pr --repo <slug> --checkout . --apply' "
                "/ MCP 'steward_open_pr')."
            )
    return None


@jezz_callable
def run_reload_worker_stdio() -> NonNegativeInt:
    """Execute a single isolated MCP tool invocation from stdin and write JSON to stdout."""
    from mcp.server.mcpserver.exceptions import ToolError

    raw_in = sys.stdin.read(2_000_000)
    req = ReloadWorkerRequest.model_validate_json(raw_in)
    sys.path.insert(0, str(Path(req.package_parent).resolve()))
    try:
        if (req.worker_module, req.worker_entrypoint) != (
            "jezz.mcp_server",
            "dispatch_reloaded_mcp_call",
        ):
            msg = f"Unsupported reload target '{req.worker_module}.{req.worker_entrypoint}'."
            raise ValueError(msg)
        mod = importlib.import_module("jezz.mcp_server")
        dispatch_fn = mod.dispatch_reloaded_mcp_call
    except (SyntaxError, ImportError, AttributeError, ValueError, TypeError, OSError) as exc:
        err_resp = ReloadWorkerResponse(
            status="import_failed",
            error=f"{type(exc).__name__}: {exc}"[:4000],
        )
        sys.stdout.write(err_resp.model_dump_json())
        return 0

    try:
        payload_json = str(dispatch_fn(Path(req.workspace_root), req.tool_name, req.arguments_json))
    except ToolError as exc:
        tool_err = ReloadWorkerResponse(status="tool_error", error=str(exc)[:4000])
        sys.stdout.write(tool_err.model_dump_json())
        return 0

    ok_resp = ReloadWorkerResponse(status="ok", payload_json=payload_json)
    sys.stdout.write(ok_resp.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(run_reload_worker_stdio())
