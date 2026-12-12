"""Isolated overlay import verification, measured child-RSS execution, and staging guards."""

import ast
import contextlib
import importlib
import importlib.abc
import os
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import IO, TYPE_CHECKING, Annotated, Final, cast

from pydantic import BaseModel, Field, ValidationError

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedInt,
    BoundedText,
    FiniteFloat,
    IdentifierStr,
    InstanceGuard,
    PositiveInt,
    ShortText,
    jezz_callable,
)

_MAIN_SPEC_NAME: Final[str] = str(
    getattr(getattr(sys.modules.get("__main__"), "__spec__", None), "name", "") or ""
)
if TYPE_CHECKING or _MAIN_SPEC_NAME not in {
    "jezz.agents.overlay_staging",
    "jezz.agents.workspace",
}:
    from jezz.codes.ast_utils import SourceUnit, dotted_expr_name
    from jezz.codes.polyglot_ir import InspectedUnit, PolyglotUnit
    from jezz.codes.smt import ContractProofStatus, prove_workspace_contracts

    type GuardedInspectedUnit = Annotated[
        InspectedUnit,
        InstanceGuard((SourceUnit, PolyglotUnit)),
    ]

_OVERLAY_RESULT_MARKER: Final[str] = "__JEZZ_OVERLAY_JSON__:"
SCRUBBED_OUTER_PYTEST_ENV: Final[frozenset[str]] = frozenset(
    {
        "VIRTUAL_ENV",
        "COV_CORE_SOURCE",
        "COV_CORE_CONFIG",
        "COV_CORE_DATAFILE",
        "COV_CORE_BRANCH",
        "PYTEST_CURRENT_TEST",
        "PYTEST_ADDOPTS",
    }
)
_PY_GATE_KINDS: Final[frozenset[str]] = frozenset({"uv_pytest", "py_pytest", "uv_mypy", "py_mypy"})
_TS_GATE_KINDS: Final[frozenset[str]] = frozenset({"vitest", "npm_test", "node_test", "tsc"})

_JEZZ_PEP695_ALIASES: Final[frozenset[str]] = frozenset(
    {
        "IdentifierStr",
        "NonEmptyStr",
        "ShortText",
        "BoundedText",
        "SourceCodeText",
        "LineNumber",
        "ColumnOffset",
        "NonNegativeInt",
        "PositiveInt",
        "BoundedInt",
        "FiniteFloat",
    }
)


class StagedOverlayEntry(BaseModel):
    """Serializable staged module path and optional package search directories."""

    model_config = STRICT_FROZEN_CONFIG

    staged_file: BoundedText
    search_dirs: Annotated[tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=16)] = ()
    is_package: bool = False


type _OverlayModPair = Annotated[
    tuple[IdentifierStr, BoundedText],
    WIRE_TUPLE_VALIDATOR,
]


class OverlayWorkerRequest(BaseModel):
    """IPC request payload driving isolated child-process overlay import smoke checks."""

    model_config = STRICT_FROZEN_CONFIG

    entries: Annotated[dict[BoundedText, StagedOverlayEntry], Field(max_length=256)]
    roots: Annotated[tuple[IdentifierStr, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=64)]
    mod_pairs: Annotated[
        tuple[_OverlayModPair, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ]
    extra_sys_paths: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    ignore_missing_local_imports: bool = False


class OverlayWorkerResponse(BaseModel):
    """IPC verdict emitted by the isolated child-process overlay import worker."""

    model_config = STRICT_FROZEN_CONFIG

    error: ShortText | None = None


class _RssTrampolineRequest(BaseModel):
    """IPC payload instructing the clean trampoline child to execute and wait4 a gate tool."""

    model_config = STRICT_FROZEN_CONFIG

    result_fd: PositiveInt
    timeout_sec: Annotated[FiniteFloat, Field(gt=0.0, le=1800.0)]
    kind: IdentifierStr
    args: Annotated[tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=4096)] = ()
    env_pairs: Annotated[
        tuple[_OverlayModPair, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=4096),
    ] = ()


class _RssTrampolineResponse(BaseModel):
    """IPC response carrying uncontaminated child exit status and POSIX wait4 peak RSS."""

    model_config = STRICT_FROZEN_CONFIG

    status: IdentifierStr
    returncode: BoundedInt
    peak_memory_kb: PositiveInt


@dataclass(frozen=True)
class MeasuredSubprocessResult:
    """Completed subprocess output paired with POSIX ``wait4`` peak child RSS in KiB."""

    returncode: int
    stdout: str
    stderr: str
    peak_memory_kb: PositiveInt


@jezz_callable
def is_monkeypatched_subprocess_run() -> bool:
    """Return True when ``subprocess.run`` is test-monkeypatched or ``os.wait4`` is absent."""
    return subprocess.run.__module__ != "subprocess" or not hasattr(os, "wait4")


@jezz_callable
def should_use_rss_trampoline() -> bool:
    """Return True when POSIX ``wait4`` must run via the clean RSS trampoline subprocess."""
    return sys.platform != "darwin" or os.environ.get("JEZZ_FORCE_RSS_TRAMPOLINE") == "1"


def _read_decoded_temp_streams(out_f: IO[bytes], err_f: IO[bytes]) -> tuple[str, str]:
    out_f.seek(0)
    err_f.seek(0)
    out_txt = out_f.read(2_000_000).decode("utf-8", errors="replace")
    err_txt = err_f.read(2_000_000).decode("utf-8", errors="replace")
    return out_txt, err_txt


def _wait4_proc_rusage(proc: subprocess.Popen[bytes], timeout_sec: float) -> tuple[bool, int]:
    timed_out = False

    def _kill_on_timeout() -> None:
        nonlocal timed_out
        timed_out = True
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()

    timer = threading.Timer(timeout_sec, _kill_on_timeout)
    timer.daemon = True
    timer.start()
    try:
        _, status, rusage = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
    finally:
        timer.cancel()
    raw_rss = int(getattr(rusage, "ru_maxrss", 0))
    peak_kb = max(1, raw_rss // 1024) if sys.platform == "darwin" else max(1, raw_rss)
    return timed_out, peak_kb


@jezz_callable
def reap_popen_with_wait4(
    proc: Annotated[subprocess.Popen[bytes], InstanceGuard(subprocess.Popen)],
    out_f: Annotated[IO[bytes], InstanceGuard(object)],
    err_f: Annotated[IO[bytes], InstanceGuard(object)],
    argv: Annotated[Sequence[BoundedText], Field(min_length=1, max_length=4096)],
    timeout_sec: Annotated[FiniteFloat, Field(gt=0.0, le=1800.0)],
) -> MeasuredSubprocessResult:
    """Reap ``proc`` via ``os.wait4`` under a watchdog timer and decode temp output streams."""
    timed_out, peak_kb = _wait4_proc_rusage(proc, timeout_sec)
    if timed_out:
        raise subprocess.TimeoutExpired(tuple(argv), timeout_sec)
    out_txt, err_txt = _read_decoded_temp_streams(out_f, err_f)
    return MeasuredSubprocessResult(
        returncode=int(proc.returncode or 0),
        stdout=out_txt,
        stderr=err_txt,
        peak_memory_kb=peak_kb,
    )


def _build_clean_worker_env() -> dict[str, str]:
    src_anchor = str(Path(__file__).resolve().parents[2])
    clean = {
        k: v
        for k, v in os.environ.items()
        if k not in SCRUBBED_OUTER_PYTEST_ENV and k != "JEZZ_FORCE_RSS_TRAMPOLINE"
    }
    prior_py = clean.get("PYTHONPATH", "")
    merged_py = f"{src_anchor}{os.pathsep}{prior_py}" if prior_py else src_anchor
    return {**clean, "PYTHONPATH": merged_py}


def _build_py_trampoline_argv(kind: str, args: tuple[str, ...]) -> tuple[str, ...]:
    if kind == "uv_pytest":
        base = ("uv", "run", "--no-sync", "pytest", "-q", "--tb=short", "--no-header")
        return (*base, "--", *args) if args else base
    if kind == "py_pytest":
        base_p = (sys.executable, "-m", "pytest", "-q", "--tb=short", "--no-header")
        return (*base_p, "--", *args) if args else base_p
    if kind == "uv_mypy":
        return (
            ("uv", "run", "--no-sync", "mypy", "--follow-imports=silent", "--", *args)
            if args
            else ("uv", "run", "--no-sync", "mypy", ".")
        )
    return (
        (sys.executable, "-m", "mypy", "--follow-imports=silent", "--", *args)
        if args
        else (sys.executable, "-m", "mypy", ".")
    )


def _build_ts_trampoline_argv(kind: str, args: tuple[str, ...]) -> tuple[str, ...]:
    if kind == "vitest":
        return ("vitest", "run", *args)
    if kind == "npm_test":
        return ("npm", "test", "--silent")
    if kind == "node_test":
        return ("node", "--test", "--", *args)
    return ("tsc", *args)


def _build_compiled_trampoline_argv(kind: str, arg: str) -> tuple[str, ...]:
    if kind == "cargo_test":
        return ("cargo", "test", "--quiet", "-p", arg) if arg else ("cargo", "test", "--quiet")
    if kind == "cargo_check":
        return (
            ("cargo", "check", "--all-targets", "--quiet", "-p", arg)
            if arg
            else ("cargo", "check", "--all-targets", "--quiet")
        )
    if kind == "go_test":
        if not arg:
            return ("go", "test", "-v", "./...")
        return ("go", "test", "-v", ".") if arg == "." else ("go", "test", "-v", f"./{arg}")
    if not arg:
        return ("go", "vet", "./...")
    return ("go", "vet", ".") if arg == "." else ("go", "vet", f"./{arg}")


def _to_trampoline_response(
    proc: subprocess.Popen[bytes], timeout_sec: float
) -> _RssTrampolineResponse:
    timed_out, peak_kb = _wait4_proc_rusage(proc, timeout_sec)
    if timed_out:
        return _RssTrampolineResponse(status="timeout", returncode=124, peak_memory_kb=1024)
    return _RssTrampolineResponse(
        status="ok",
        returncode=int(proc.returncode or 0),
        peak_memory_kb=peak_kb,
    )


def _kill_unreaped_child(proc: subprocess.Popen[bytes]) -> None:
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            proc.wait(timeout=1.0)


@dataclass(frozen=True)
class _SpawnIoSpec:
    cwd: Path | None = None
    stdout: IO[bytes] | None = None
    stderr: IO[bytes] | None = None


def _spawn_py_trampoline_child(
    kind: str,
    args: tuple[str, ...],
    env: dict[str, str] | None,
    timeout_sec: float,
    io_spec: _SpawnIoSpec,
) -> _RssTrampolineResponse:
    py_cmd = _build_py_trampoline_argv(kind, args)
    with subprocess.Popen(
        py_cmd,
        cwd=io_spec.cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=io_spec.stdout,
        stderr=io_spec.stderr,
    ) as proc:
        try:
            return _to_trampoline_response(proc, timeout_sec)
        finally:
            if proc.returncode is None:
                _kill_unreaped_child(proc)
                proc.wait(timeout=1.0)


def _spawn_ts_trampoline_child(
    kind: str,
    args: tuple[str, ...],
    env: dict[str, str] | None,
    timeout_sec: float,
    io_spec: _SpawnIoSpec,
) -> _RssTrampolineResponse:
    ts_cmd = _build_ts_trampoline_argv(kind, args)
    with subprocess.Popen(
        ts_cmd,
        cwd=io_spec.cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=io_spec.stdout,
        stderr=io_spec.stderr,
    ) as proc:
        try:
            return _to_trampoline_response(proc, timeout_sec)
        finally:
            if proc.returncode is None:
                _kill_unreaped_child(proc)
                proc.wait(timeout=1.0)


def _spawn_compiled_trampoline_child(
    kind: str,
    arg: str,
    env: dict[str, str] | None,
    timeout_sec: float,
    io_spec: _SpawnIoSpec,
) -> _RssTrampolineResponse:
    comp_cmd = _build_compiled_trampoline_argv(kind, arg)
    with subprocess.Popen(
        comp_cmd,
        cwd=io_spec.cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=io_spec.stdout,
        stderr=io_spec.stderr,
    ) as proc:
        try:
            return _to_trampoline_response(proc, timeout_sec)
        finally:
            if proc.returncode is None:
                _kill_unreaped_child(proc)
                proc.wait(timeout=1.0)


def _dispatch_gate_kind(
    kind: str,
    args: tuple[str, ...],
    child_env: dict[str, str] | None,
    timeout_sec: float,
    io_spec: _SpawnIoSpec,
) -> _RssTrampolineResponse:
    try:
        if kind in _PY_GATE_KINDS:
            return _spawn_py_trampoline_child(kind, args, child_env, timeout_sec, io_spec)
        if kind in _TS_GATE_KINDS:
            return _spawn_ts_trampoline_child(kind, args, child_env, timeout_sec, io_spec)
        first_arg = args[0] if args else ""
        return _spawn_compiled_trampoline_child(kind, first_arg, child_env, timeout_sec, io_spec)
    except FileNotFoundError:
        return _RssTrampolineResponse(status="not_found", returncode=127, peak_memory_kb=1024)


def _dispatch_trampoline_request(req: _RssTrampolineRequest) -> _RssTrampolineResponse:
    return _dispatch_gate_kind(
        req.kind, req.args, dict(req.env_pairs), req.timeout_sec, _SpawnIoSpec()
    )


def _exec_trampoline_subprocess(
    repo_root: Path,
    req_bytes: bytes,
    res_r: int,
    res_w: int,
    streams: tuple[IO[bytes], IO[bytes]],
) -> tuple[bytes, int]:
    out_f, err_f = streams
    w_open = True
    try:
        with subprocess.Popen(
            (
                sys.executable,
                "-W",
                "ignore::RuntimeWarning:runpy",
                "-m",
                "jezz.agents.overlay_staging",
            ),
            cwd=repo_root,
            env=_build_clean_worker_env(),
            stdin=subprocess.PIPE,
            stdout=out_f,
            stderr=err_f,
            pass_fds=(res_w,),
        ) as proc:
            try:
                os.close(res_w)
                w_open = False
                if proc.stdin is not None:
                    proc.stdin.write(req_bytes)
                    proc.stdin.close()
                proc.wait(timeout=1815.0)
                raw_resp = os.read(res_r, 32_768)
                return raw_resp, int(proc.returncode or 0)
            finally:
                if proc.returncode is None:
                    _kill_unreaped_child(proc)
                    proc.wait(timeout=1.0)
    finally:
        if w_open:
            with contextlib.suppress(OSError):
                os.close(res_w)


def _unwrap_trampoline_response(
    resp: _RssTrampolineResponse,
    kind: str,
    args: Sequence[str],
    timeout_sec: float,
    decoded: tuple[str, str],
) -> MeasuredSubprocessResult:
    if resp.status == "not_found":
        raise FileNotFoundError(kind)
    if resp.status == "timeout":
        raise subprocess.TimeoutExpired((kind, *args), timeout_sec)
    return MeasuredSubprocessResult(resp.returncode, decoded[0], decoded[1], resp.peak_memory_kb)


@jezz_callable
def run_trampoline_gate(
    kind: IdentifierStr,
    args: Annotated[Sequence[BoundedText], Field(max_length=4096)],
    repo_root: Path,
    env: Annotated[Mapping[BoundedText, BoundedText], Field(max_length=4096)] | None,
    timeout_sec: Annotated[FiniteFloat, Field(gt=0.0, le=1800.0)],
) -> MeasuredSubprocessResult:
    """Execute a gate tool directly on macOS or via a clean trampoline process on Linux."""
    arg_tup = tuple(args)
    if not should_use_rss_trampoline():
        direct_env = None if env is None else dict(env)
        with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
            io_spec = _SpawnIoSpec(cwd=repo_root, stdout=out_f, stderr=err_f)
            d_resp = _dispatch_gate_kind(kind, arg_tup, direct_env, timeout_sec, io_spec)
            decoded = _read_decoded_temp_streams(out_f, err_f)
        return _unwrap_trampoline_response(d_resp, kind, arg_tup, timeout_sec, decoded)
    src_env = os.environ if env is None else env
    pairs = tuple((k, v) for k, v in src_env.items() if 1 <= len(k) <= 256 and len(v) <= 65_536)[
        :4096
    ]
    res_r, res_w = os.pipe()
    try:
        req = _RssTrampolineRequest(
            result_fd=res_w,
            timeout_sec=timeout_sec,
            kind=kind,
            args=arg_tup,
            env_pairs=pairs,
        )
        with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
            try:
                raw_resp, exit_rc = _exec_trampoline_subprocess(
                    repo_root, req.model_dump_json().encode("utf-8"), res_r, res_w, (out_f, err_f)
                )
            except subprocess.TimeoutExpired as exc:
                raise subprocess.TimeoutExpired((kind, *arg_tup), timeout_sec) from exc
            decoded = _read_decoded_temp_streams(out_f, err_f)
    finally:
        with contextlib.suppress(OSError):
            os.close(res_r)
    if not raw_resp:
        return MeasuredSubprocessResult(exit_rc or 1, decoded[0], decoded[1], 1024)
    resp = _RssTrampolineResponse.model_validate_json(raw_resp)
    return _unwrap_trampoline_response(resp, kind, arg_tup, timeout_sec, decoded)


def _run_rss_trampoline_cli() -> int:
    raw_input = sys.stdin.buffer.read(2_097_152)
    req = _RssTrampolineRequest.model_validate_json(raw_input)
    try:
        resp = _dispatch_trampoline_request(req)
        os.write(req.result_fd, resp.model_dump_json().encode("utf-8"))
        return 0
    finally:
        with contextlib.suppress(OSError):
            os.close(req.result_fd)


type _FinderFactory = Callable[[Mapping[str, StagedOverlayEntry]], importlib.abc.MetaPathFinder]


def _format_worker_exc(
    exc: BaseException,
    rel_path: str,
    roots: Sequence[str],
    ignore_missing: bool,
) -> ShortText | None:
    if (
        ignore_missing
        and isinstance(exc, ModuleNotFoundError)
        and exc.name
        and exc.name.split(".", maxsplit=1)[0] in roots
    ):
        return None
    raw = str(exc).strip()
    detail = raw.splitlines()[0][:260] if raw else type(exc).__name__
    return f"Runtime import/schema error in '{rel_path}': {type(exc).__name__}: {detail}"[:1024]


def _import_and_rebuild_mod(mod_name: str, base_model_cls: type[BaseModel]) -> None:
    loaded = importlib.import_module(mod_name)
    for obj in list(vars(loaded).values()):
        if isinstance(obj, type) and issubclass(obj, base_model_cls) and obj is not base_model_cls:
            obj.model_rebuild(force=True)


def _evict_child_roots(roots: Sequence[str]) -> None:
    for name in list(sys.modules):
        if any(name == root or name.startswith(f"{root}.") for root in roots):
            sys.modules.pop(name, None)
    importlib.invalidate_caches()


def _execute_child_overlay_request(
    req: OverlayWorkerRequest,
    finder_factory: _FinderFactory,
) -> OverlayWorkerResponse:
    base_model_cls = BaseModel
    finder = finder_factory(req.entries)
    _ = finder.find_spec("__jezz_warmup__", None)
    _ = OverlayWorkerResponse(error="warmup").model_dump_json()
    for item in reversed(req.extra_sys_paths):
        if item not in sys.path:
            sys.path.insert(0, item)
    sys.meta_path.insert(0, finder)
    _evict_child_roots(req.roots)
    for rel_path, mod_name in req.mod_pairs:
        try:
            _import_and_rebuild_mod(mod_name, base_model_cls)
        except BaseException as exc:
            err = _format_worker_exc(exc, rel_path, req.roots, req.ignore_missing_local_imports)
            if err is not None:
                return OverlayWorkerResponse(error=err)
    return OverlayWorkerResponse(error=None)


def _parse_overlay_worker_stdout(
    stdout_text: str,
    stderr_text: str,
    returncode: int,
    first_rel_path: str,
) -> ShortText | None:
    for line in reversed(stdout_text.splitlines()):
        stripped = line.strip()
        if stripped.startswith(_OVERLAY_RESULT_MARKER):
            payload = stripped.removeprefix(_OVERLAY_RESULT_MARKER)
            try:
                parsed = OverlayWorkerResponse.model_validate_json(payload)
            except ValidationError:
                break
            return parsed.error
    if returncode == 0:
        return None
    diag = (stderr_text.strip() or stdout_text.strip() or "overlay worker exited")[-240:]
    return (
        f"Runtime import/schema error in '{first_rel_path}': SubprocessExit({returncode}): {diag}"
    )[:1024]


@jezz_callable
def run_isolated_overlay_import_check(
    repo_root: Path,
    request: Annotated[OverlayWorkerRequest, InstanceGuard(OverlayWorkerRequest)],
    *,
    timeout_sec: Annotated[FiniteFloat, Field(gt=0.0, le=120.0)] = 15.0,
) -> ShortText | None:
    """Run candidate Python module imports and Pydantic rebuilds in an isolated child process."""
    if not request.mod_pairs:
        return None
    first_rel = request.mod_pairs[0][0]
    worker_env = _build_clean_worker_env()
    try:
        proc = subprocess.run(
            (sys.executable, "-W", "ignore::RuntimeWarning:runpy", "-m", "jezz.agents.workspace"),
            input=request.model_dump_json(),
            cwd=repo_root,
            env=worker_env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired:
        return (
            f"Runtime import/schema error in '{first_rel}': "
            f"TimeoutError: Import exceeded {timeout_sec:.1f}s timeout."
        )[:1024]
    return _parse_overlay_worker_stdout(proc.stdout, proc.stderr, proc.returncode, first_rel)


@jezz_callable
def run_overlay_worker_cli(
    finder_factory: Annotated[object, InstanceGuard(object)],
) -> int:
    """Execute child-process overlay import check reading ``OverlayWorkerRequest`` on stdin."""
    if not callable(finder_factory):
        msg = "Overlay finder factory must be callable."
        raise TypeError(msg)
    typed_factory = cast(_FinderFactory, finder_factory)
    stdout_fd = os.dup(1)
    try:
        raw_input = sys.stdin.buffer.read(2_097_152)
        req = OverlayWorkerRequest.model_validate_json(raw_input)
        resp = _execute_child_overlay_request(req, typed_factory)
        framed = f"\n{_OVERLAY_RESULT_MARKER}{resp.model_dump_json()}\n".encode()
        os.write(stdout_fd, framed)
        return 0
    finally:
        os.close(stdout_fd)


def _collect_known_type_aliases(
    units: Sequence[SourceUnit],
) -> tuple[set[str], set[str]]:
    all_aliases: set[str] = set(_JEZZ_PEP695_ALIASES)
    nongeneric_aliases: set[str] = set(_JEZZ_PEP695_ALIASES)
    for unit in units:
        for stmt in ast.walk(unit.tree):
            if isinstance(stmt, ast.TypeAlias):
                name = stmt.name.id
                all_aliases.add(name)
                if not stmt.type_params:
                    nongeneric_aliases.add(name)
    return all_aliases, nongeneric_aliases


def _scan_unit_type_alias_misuse(
    unit: SourceUnit,
    all_aliases: AbstractSet[str],
    nongeneric_aliases: AbstractSet[str],
) -> str | None:
    shadowed = {c.name for c in unit.classes} | {fn.node.name for fn in unit.callables}
    for node in ast.walk(unit.tree):
        if isinstance(node, ast.Call):
            tail = dotted_expr_name(node.func).rsplit(".", maxsplit=1)[-1]
            if tail in all_aliases and tail not in shadowed:
                return (
                    f"'{unit.file_path}' (L{node.lineno}): PEP 695 type alias '{tail}' is a "
                    f"TypeAliasType and is not callable at runtime ('{tail}(...)' raises "
                    "TypeError). Pass a plain value literal instead."
                )
        if isinstance(node, ast.Subscript):
            tail = dotted_expr_name(node.value).rsplit(".", maxsplit=1)[-1]
            if tail in nongeneric_aliases and tail not in shadowed:
                return (
                    f"'{unit.file_path}' (L{node.lineno}): Non-generic PEP 695 type alias "
                    f"'{tail}' is not subscriptable ('{tail}[...]' raises TypeError). Use "
                    "Annotated[..., Field(...)] instead."
                )
    return None


@jezz_callable
def find_type_alias_misuse(
    candidate_units: Annotated[Sequence[InspectedUnit], Field(max_length=4096)],
    workspace_units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)] = (),
) -> ShortText | None:
    """Detect runtime-fatal calls or subscripts on Python PEP 695 TypeAliasType definitions."""
    py_candidates = [u for u in candidate_units if isinstance(u, SourceUnit)]
    if not py_candidates:
        return None
    py_workspace = [u for u in workspace_units if isinstance(u, SourceUnit)]
    all_aliases, nongeneric_aliases = _collect_known_type_aliases((*py_workspace, *py_candidates))
    for unit in py_candidates:
        issue = _scan_unit_type_alias_misuse(unit, all_aliases, nongeneric_aliases)
        if issue is not None:
            return issue
    return None


@jezz_callable
def preview_unit_smt_contracts(
    candidate_unit: GuardedInspectedUnit,
    other_units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)] = (),
) -> tuple[BoundedText | None, BoundedText]:
    """Run Z3 contract proof preview on ``candidate_unit`` returning ``(red_tag, summary)``."""
    smt_rep = prove_workspace_contracts((*other_units, candidate_unit))
    file_res = [r for r in smt_rep.results if r.file_path == candidate_unit.file_path]
    bad_statuses = {ContractProofStatus.COUNTEREXAMPLE_FOUND, ContractProofStatus.VACUOUS_CONTRACT}
    failures = [r for r in file_res if r.status in bad_statuses]
    if failures:
        msgs = [
            f"{r.symbol} (L{r.line}, {r.status.value}): {r.detail}"
            + (f" cex={r.counterexample}" if r.counterexample else "")
            for r in failures[:4]
        ]
        return ("RED_TAG (Z3 contract proof failure): " + " | ".join(msgs))[:65_536], ""
    ded = sum(1 for r in file_res if r.status == ContractProofStatus.PROVED_DEDUCTIVE)
    non_vac = sum(1 for r in file_res if r.status == ContractProofStatus.SCHEMA_NON_VACUOUS)
    opaque = sum(1 for r in file_res if r.status == ContractProofStatus.UNPROVED_OPAQUE)
    hint = (
        "; tip: factor core int/bool arithmetic into a pure scalar @icontract.ensure helper "
        "to earn PROVED_DEDUCTIVE Z3 credit"
        if smt_rep.proved_deductive_count == 0 and opaque > 0
        else ""
    )
    return None, f" (Z3 proofs: {ded} deductive, {non_vac} non-vacuous, {opaque} opaque{hint})"


if __name__ == "__main__":
    raise SystemExit(_run_rss_trampoline_cli())
