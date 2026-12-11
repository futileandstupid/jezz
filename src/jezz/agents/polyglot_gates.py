"""Polyglot subprocess DynamicGatePort runners across Python, TypeScript, Rust, and Go."""

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import time
import tomllib
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Final

from pydantic import Field, TypeAdapter, ValidationError

from jezz.agents.overlay_staging import (
    MeasuredSubprocessResult,
    is_monkeypatched_subprocess_run,
    reap_popen_with_wait4,
    run_trampoline_gate,
)
from jezz.agents.polyglot_prompts import detect_workspace_languages, is_polyglot_test_path
from jezz.agents.workspace import (
    DynamicGatePort,
    GateTimeoutSec,
    UvSubprocessGateRunner,
    WorkspaceSandbox,
)
from jezz.codes.ast_utils import SourceUnit
from jezz.codes.permits import GateAttestation, GateKind
from jezz.codes.polyglot_ir import InspectedUnit, PolyglotUnit, SupportedLanguage
from jezz.guards import (
    BoundedText,
    ContainedPath,
    InstanceGuard,
    LoopBudget,
    jezz_callable,
    read_bounded_text,
)

_PKG_JSON_ADAPTER: Final[TypeAdapter[dict[BoundedText, object]]] = TypeAdapter(
    dict[BoundedText, object]
)
_PASSED_COUNT_RE: Final[re.Pattern[str]] = re.compile(r"(\d+)\s+passed|pass\s+(\d+)|---\s+PASS:")
_DEFAULT_NPM_PLACEHOLDER: Final[str] = "no test specified"


@dataclass(frozen=True)
class _SubprocessGateSpec:
    """Cohesive invocation specification for a single bounded subprocess gate."""

    gate_kind: GateKind
    tool_name: str
    fallback_checks: int
    extra_env: Mapping[str, str] | None = None


def _count_passed_checks(output: str, fallback: int) -> int:
    total = 0
    for match in _PASSED_COUNT_RE.finditer(output):
        g1, g2 = match.group(1), match.group(2)
        if g1 is not None:
            total += int(g1)
        elif g2 is not None:
            total += int(g2)
        else:
            total += 1
    return max(1, total) if total > 0 else max(1, fallback)


def _failed_attestation(
    gate_kind: GateKind,
    tool_name: str,
    exit_code: int,
    duration_ms: float,
    summary: str,
    max_duration_ms: float = 60_000.0,
) -> GateAttestation:
    return GateAttestation(
        gate_kind=gate_kind,
        tool_name=tool_name,
        passed=False,
        exit_code=exit_code,
        checks_executed=1,
        duration_ms=max(0.05, duration_ms),
        max_duration_ms=max(60_000.0, max_duration_ms),
        peak_memory_kb=1024,
        summary=summary[:512],
    )


def _argv_to_ts_trampoline(argv: tuple[str, ...]) -> tuple[str, tuple[str, ...]] | None:
    head = argv[0]
    if head == "vitest" and argv[1:2] == ("run",):
        return "vitest", argv[2:]
    if argv == ("npm", "test", "--silent"):
        return "npm_test", ()
    if head == "node" and argv[1:3] == ("--test", "--"):
        return "node_test", argv[3:]
    return ("tsc", argv[1:]) if head == "tsc" else None


def _go_target_to_args(tgt: str) -> tuple[str, ...]:
    if tgt == "./...":
        return ()
    return (".",) if tgt == "." else (tgt.removeprefix("./"),)


def _argv_to_compiled_trampoline(argv: tuple[str, ...]) -> tuple[str, tuple[str, ...]] | None:
    head, sub = argv[0], (argv[1] if len(argv) >= 2 else "")
    if head == "cargo" and sub in {"test", "check"}:
        c_kind = "cargo_test" if sub == "test" else "cargo_check"
        return c_kind, ((argv[-1],) if "-p" in argv else ())
    if head == "go" and len(argv) >= 3 and sub in {"test", "vet"}:
        g_kind = "go_test" if sub == "test" else "go_vet"
        return g_kind, _go_target_to_args(argv[-1])
    return None


def _argv_to_polyglot_trampoline(argv: tuple[str, ...]) -> tuple[str, tuple[str, ...]] | None:
    if not argv:
        return None
    return _argv_to_ts_trampoline(argv) or _argv_to_compiled_trampoline(argv)


def _exec_polyglot_cmd(
    argv: tuple[str, ...],
    repo_root: Path,
    merged_env: dict[str, str] | None,
    timeout_sec: float,
) -> MeasuredSubprocessResult:
    if is_monkeypatched_subprocess_run():
        cp = subprocess.run(
            argv,
            cwd=repo_root,
            env=merged_env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_sec,
        )
        return MeasuredSubprocessResult(cp.returncode, cp.stdout or "", cp.stderr or "", 1024)
    if (tspec := _argv_to_polyglot_trampoline(argv)) is not None:
        return run_trampoline_gate(tspec[0], tspec[1], repo_root, merged_env, timeout_sec)
    with (
        tempfile.TemporaryFile() as out_f,
        tempfile.TemporaryFile() as err_f,
        subprocess.Popen(
            argv,
            cwd=repo_root,
            env=merged_env,
            stdin=subprocess.DEVNULL,
            stdout=out_f,
            stderr=err_f,
        ) as proc,
    ):
        try:
            return reap_popen_with_wait4(proc, out_f, err_f, argv, timeout_sec)
        finally:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError, OSError):
                    proc.kill()
                with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                    proc.wait(timeout=1.0)


def _run_subprocess_gate(
    repo_root: Path,
    argv: tuple[str, ...],
    spec: _SubprocessGateSpec,
    timeout_sec: float,
) -> GateAttestation:
    ceil_ms = max(60_000.0, timeout_sec * 1000.0)
    merged_env = {**os.environ, **spec.extra_env} if spec.extra_env else None
    t0 = time.perf_counter()
    try:
        proc = _exec_polyglot_cmd(argv, repo_root, merged_env, timeout_sec)
    except FileNotFoundError:
        return _failed_attestation(
            spec.gate_kind,
            spec.tool_name,
            127,
            (time.perf_counter() - t0) * 1000.0,
            f"Required binary '{argv[0]}' not found on PATH.",
            ceil_ms,
        )
    except subprocess.TimeoutExpired:
        return _failed_attestation(
            spec.gate_kind,
            spec.tool_name,
            124,
            timeout_sec * 1000.0,
            f"Gate '{spec.tool_name}' exceeded {timeout_sec:.1f}s timeout.",
            ceil_ms,
        )
    elapsed_ms = max(0.05, (time.perf_counter() - t0) * 1000.0)
    combined = f"{proc.stdout}\n{proc.stderr}".strip()
    summary = (proc.stdout.strip() or proc.stderr.strip() or f"{spec.tool_name} completed")[:512]
    checks = (
        _count_passed_checks(combined, spec.fallback_checks)
        if spec.gate_kind == GateKind.DYNAMIC_SUITE
        else max(1, spec.fallback_checks)
    )
    return GateAttestation(
        gate_kind=spec.gate_kind,
        tool_name=spec.tool_name,
        passed=(proc.returncode == 0),
        exit_code=proc.returncode,
        checks_executed=checks,
        duration_ms=elapsed_ms,
        max_duration_ms=ceil_ms,
        peak_memory_kb=proc.peak_memory_kb,
        summary=summary,
    )


def _has_custom_npm_test_script(repo_root: Path) -> bool:
    pkg_json = ContainedPath.from_parts(repo_root, "package.json")
    if not pkg_json.resolved_path.is_file():
        return False
    try:
        data = _PKG_JSON_ADAPTER.validate_json(read_bounded_text(pkg_json, max_bytes=524_288))
    except ValidationError, OSError:
        return False
    scripts = data.get("scripts")
    if not isinstance(scripts, dict):
        return False
    test_cmd = scripts.get("test")
    return (
        isinstance(test_cmd, str)
        and bool(test_cmd.strip())
        and (_DEFAULT_NPM_PLACEHOLDER not in test_cmd.lower())
    )


def _resolve_local_node_bin_dir(
    pkg_root: Path,
    binary_name: str,
    workspace_root: Path | None = None,
) -> Path | None:
    bin_dir = ContainedPath.from_parts(pkg_root, "node_modules/.bin")
    candidate = ContainedPath.from_parts(pkg_root, f"node_modules/.bin/{binary_name}")
    if bin_dir.resolved_path.is_dir() and candidate.resolved_path.is_file():
        return bin_dir.resolved_path
    if workspace_root is not None and workspace_root.resolve() != pkg_root.resolve():
        ws_bin = ContainedPath.from_parts(workspace_root, "node_modules/.bin")
        hoisted = ContainedPath.from_parts(workspace_root, f"node_modules/.bin/{binary_name}")
        if ws_bin.resolved_path.is_dir() and hoisted.resolved_path.is_file():
            return ws_bin.resolved_path
    return None


def _node_bin_env(bin_dir: Path | None) -> Mapping[str, str] | None:
    if bin_dir is None:
        return None
    prior = os.environ.get("PATH", "")
    return {"PATH": f"{bin_dir}{os.pathsep}{prior}" if prior else str(bin_dir)}


def _find_nearest_ts_pkg_root(repo_root: Path, rel_ts_path: str) -> Path:
    resolved_root = repo_root.resolve()
    curr = ContainedPath.from_parts(resolved_root, rel_ts_path).resolved_path.parent
    budget = LoopBudget(max_steps=32)
    while curr != resolved_root and curr.is_relative_to(resolved_root):
        budget.tick()
        rel_pkg = (curr / "package.json").relative_to(resolved_root).as_posix()
        if ContainedPath.from_parts(resolved_root, rel_pkg).resolved_path.is_file():
            return curr
        curr = curr.parent
    return resolved_root


def _relativize_to_pkg_root(
    repo_root: Path,
    pkg_root: Path,
    rel_paths: Sequence[str],
) -> tuple[str, ...]:
    resolved_root = repo_root.resolve()
    out: list[str] = []
    for rel in rel_paths:
        abs_p = ContainedPath.from_parts(resolved_root, rel).resolved_path
        if abs_p.is_relative_to(pkg_root):
            out.append(abs_p.relative_to(pkg_root).as_posix())
    return tuple(out)


def _group_ts_package_roots(repo_root: Path, ts_files: Sequence[str]) -> tuple[Path, ...]:
    resolved_root = repo_root.resolve()
    if not ts_files:
        return (resolved_root,)
    roots = sorted({_find_nearest_ts_pkg_root(resolved_root, p) for p in ts_files})
    return tuple(roots)


def _build_tsc_argv(
    pkg_root: Path,
    ts_files: Sequence[str],
) -> tuple[str, ...]:
    has_tsconfig = ContainedPath.from_parts(pkg_root, "tsconfig.json").resolved_path.is_file()
    if has_tsconfig or not ts_files:
        return "tsc", "--noEmit", "--pretty", "false"
    return (
        "tsc",
        "--strict",
        "--noEmit",
        "--pretty",
        "false",
        "--target",
        "ES2023",
        "--module",
        "NodeNext",
        "--moduleResolution",
        "NodeNext",
        *ts_files,
    )


def _run_ts_dynamic_suite(
    pkg_root: Path,
    test_files: Sequence[str],
    timeout_sec: float,
    *,
    scoped_tests: Sequence[str] = (),
    workspace_root: Path | None = None,
) -> GateAttestation:
    vitest_dir = _resolve_local_node_bin_dir(pkg_root, "vitest", workspace_root)
    if vitest_dir is not None:
        spec = _SubprocessGateSpec(
            gate_kind=GateKind.DYNAMIC_SUITE,
            tool_name="vitest",
            fallback_checks=max(1, len(scoped_tests or test_files)),
            extra_env=_node_bin_env(vitest_dir),
        )
        return _run_subprocess_gate(pkg_root, ("vitest", "run", *scoped_tests), spec, timeout_sec)
    if _has_custom_npm_test_script(pkg_root) and not scoped_tests:
        spec = _SubprocessGateSpec(
            gate_kind=GateKind.DYNAMIC_SUITE,
            tool_name="npm-test",
            fallback_checks=max(1, len(test_files)),
        )
        return _run_subprocess_gate(pkg_root, ("npm", "test", "--silent"), spec, timeout_sec)
    active_tests = tuple(scoped_tests) if scoped_tests else tuple(test_files)
    if not active_tests:
        return _failed_attestation(
            GateKind.DYNAMIC_SUITE,
            "node-test",
            1,
            0.05,
            "Zero TypeScript test files present in workspace.",
            timeout_sec * 1000.0,
        )
    spec = _SubprocessGateSpec(
        gate_kind=GateKind.DYNAMIC_SUITE,
        tool_name="node-test",
        fallback_checks=len(active_tests),
    )
    return _run_subprocess_gate(
        pkg_root, ("node", "--test", "--", *active_tests), spec, timeout_sec
    )


def _run_ts_package_gates(
    workspace_root: Path,
    pkg_root: Path,
    ts_files: Sequence[str],
    scoped_ts: Sequence[str],
    timeout_sec: float,
) -> tuple[GateAttestation, GateAttestation]:
    pkg_ts = _relativize_to_pkg_root(workspace_root, pkg_root, ts_files)
    pkg_tests = tuple(p for p in pkg_ts if is_polyglot_test_path(p))
    pkg_scoped = _relativize_to_pkg_root(workspace_root, pkg_root, scoped_ts)
    pkg_scoped_tests = tuple(p for p in pkg_scoped if is_polyglot_test_path(p))
    dyn_att = _run_ts_dynamic_suite(
        pkg_root,
        pkg_tests,
        timeout_sec,
        scoped_tests=pkg_scoped_tests,
        workspace_root=workspace_root,
    )
    static_targets = pkg_scoped or pkg_ts
    tsc_dir = _resolve_local_node_bin_dir(pkg_root, "tsc", workspace_root)
    if tsc_dir is None and shutil.which("tsc") is None:
        static_att = _failed_attestation(
            GateKind.STATIC_TYPES,
            "tsc",
            127,
            0.05,
            "Required TypeScript compiler 'tsc' not found on PATH or node_modules/.bin.",
            timeout_sec * 1000.0,
        )
        return dyn_att, static_att
    static_spec = _SubprocessGateSpec(
        gate_kind=GateKind.STATIC_TYPES,
        tool_name="tsc",
        fallback_checks=max(1, len(static_targets or pkg_ts)),
        extra_env=_node_bin_env(tsc_dir),
    )
    static_att = _run_subprocess_gate(
        pkg_root, _build_tsc_argv(pkg_root, static_targets), static_spec, timeout_sec
    )
    return dyn_att, static_att


def _polyglot_units_for_lang(
    units: Sequence[InspectedUnit],
    language: SupportedLanguage,
) -> list[PolyglotUnit]:
    matched: list[PolyglotUnit] = []
    for unit in units:
        if isinstance(unit, PolyglotUnit) and unit.language == language:
            matched.append(unit)
    return matched


class TypeScriptSubprocessGateRunner:
    """Subprocess dynamic and static-type gate runner for TypeScript (``.ts`` / ``.tsx``)."""

    @jezz_callable
    def __init__(
        self,
        timeout_sec: GateTimeoutSec = 45.0,
        *,
        ratchet_to_scope: bool = False,
    ) -> None:
        self._timeout_sec = timeout_sec
        self._ratchet_to_scope = ratchet_to_scope

    @jezz_callable
    def run_gates(
        self,
        sandbox: Annotated[WorkspaceSandbox, InstanceGuard(WorkspaceSandbox)],
        units: Sequence[InspectedUnit],
    ) -> tuple[GateAttestation, ...]:
        """Run TypeScript dynamic test suite and ``tsc --noEmit`` static verification."""
        ts_units = _polyglot_units_for_lang(units, SupportedLanguage.TYPESCRIPT)
        ts_files = tuple(u.file_path for u in ts_units)
        scoped_ts = (
            tuple(
                sorted(
                    p
                    for p in sandbox.authorized_files
                    if p.endswith((".ts", ".tsx"))
                    and ContainedPath.from_parts(sandbox.repo_root, p).resolved_path.is_file()
                )
            )
            if self._ratchet_to_scope
            else ()
        )
        active_for_roots = scoped_ts if scoped_ts else ts_files
        pkg_roots = _group_ts_package_roots(sandbox.repo_root, active_for_roots)
        attestations: list[GateAttestation] = []
        for pkg_root in pkg_roots:
            dyn_att, static_att = _run_ts_package_gates(
                sandbox.repo_root,
                pkg_root,
                ts_files,
                scoped_ts,
                self._timeout_sec,
            )
            attestations.extend((dyn_att, static_att))
        return tuple(attestations)


def _extract_member_crate_name(repo_root: Path, rel_rs_path: str) -> str | None:
    resolved_root = repo_root.resolve()
    curr = ContainedPath.from_parts(resolved_root, rel_rs_path).resolved_path.parent
    budget = LoopBudget(max_steps=32)
    while curr != resolved_root and curr.is_relative_to(resolved_root):
        budget.tick()
        rel_toml = (curr / "Cargo.toml").relative_to(resolved_root).as_posix()
        manifest = ContainedPath.from_parts(resolved_root, rel_toml)
        if manifest.resolved_path.is_file():
            try:
                data = tomllib.loads(read_bounded_text(manifest, max_bytes=262_144))
            except tomllib.TOMLDecodeError, OSError:
                return None
            pkg = data.get("package")
            name = pkg.get("name") if isinstance(pkg, dict) else None
            return name.strip() if isinstance(name, str) and name.strip() else None
        curr = curr.parent
    return None


def _discover_scoped_cargo_packages(
    repo_root: Path,
    authorized_files: AbstractSet[str],
) -> tuple[str, ...]:
    names: set[str] = set()
    for rel in sorted(authorized_files):
        if not rel.endswith(".rs"):
            continue
        if not ContainedPath.from_parts(repo_root, rel).resolved_path.is_file():
            continue
        crate_name = _extract_member_crate_name(repo_root, rel)
        if crate_name is None:
            return ()
        names.add(crate_name)
    return tuple(sorted(names))


def _run_cargo_test_crates(
    repo_root: Path, scoped_crates: Sequence[str], spec: _SubprocessGateSpec, timeout_sec: float
) -> GateAttestation:
    if not scoped_crates:
        return _run_subprocess_gate(repo_root, ("cargo", "test", "--quiet"), spec, timeout_sec)
    last = _run_subprocess_gate(
        repo_root, ("cargo", "test", "--quiet", "-p", scoped_crates[0]), spec, timeout_sec
    )
    for crate in scoped_crates[1:]:
        if not last.passed:
            return last
        last = _run_subprocess_gate(
            repo_root, ("cargo", "test", "--quiet", "-p", crate), spec, timeout_sec
        )
    return last


def _run_cargo_check_crates(
    repo_root: Path, scoped_crates: Sequence[str], spec: _SubprocessGateSpec, timeout_sec: float
) -> GateAttestation:
    base = ("cargo", "check", "--all-targets", "--quiet")
    if not scoped_crates:
        return _run_subprocess_gate(repo_root, base, spec, timeout_sec)
    last = _run_subprocess_gate(
        repo_root,
        ("cargo", "check", "--all-targets", "--quiet", "-p", scoped_crates[0]),
        spec,
        timeout_sec,
    )
    for crate in scoped_crates[1:]:
        if not last.passed:
            return last
        last = _run_subprocess_gate(
            repo_root,
            ("cargo", "check", "--all-targets", "--quiet", "-p", crate),
            spec,
            timeout_sec,
        )
    return last


class CargoSubprocessGateRunner:
    """Subprocess dynamic and static-type gate runner for Rust Cargo workspaces."""

    @jezz_callable
    def __init__(
        self,
        timeout_sec: GateTimeoutSec = 60.0,
        *,
        ratchet_to_scope: bool = False,
    ) -> None:
        self._timeout_sec = timeout_sec
        self._ratchet_to_scope = ratchet_to_scope

    @jezz_callable
    def run_gates(
        self,
        sandbox: Annotated[WorkspaceSandbox, InstanceGuard(WorkspaceSandbox)],
        units: Sequence[InspectedUnit],
    ) -> tuple[GateAttestation, ...]:
        """Run ``cargo test`` and ``cargo check --all-targets`` within timeout watchdogs."""
        rs_units = _polyglot_units_for_lang(units, SupportedLanguage.RUST)
        has_tests = any(
            u.is_test_file
            or is_polyglot_test_path(u.file_path)
            or any(fn.is_test_callable for fn in u.callables)
            for u in rs_units
        )
        scoped_crates = (
            _discover_scoped_cargo_packages(sandbox.repo_root, sandbox.authorized_files)
            if self._ratchet_to_scope
            else ()
        )
        env = {"CARGO_TERM_COLOR": "never"}
        dyn_spec = _SubprocessGateSpec(
            gate_kind=GateKind.DYNAMIC_SUITE,
            tool_name="cargo-test",
            fallback_checks=max(1, len(rs_units)),
            extra_env=env,
        )
        dyn_att = (
            _run_cargo_test_crates(sandbox.repo_root, scoped_crates, dyn_spec, self._timeout_sec)
            if has_tests
            else _failed_attestation(
                GateKind.DYNAMIC_SUITE,
                "cargo-test",
                1,
                0.05,
                "Zero Rust #[test] functions or integration test files present in workspace.",
                self._timeout_sec * 1000.0,
            )
        )
        static_spec = _SubprocessGateSpec(
            gate_kind=GateKind.STATIC_TYPES,
            tool_name="cargo-check",
            fallback_checks=max(1, len(rs_units)),
            extra_env=env,
        )
        static_att = _run_cargo_check_crates(
            sandbox.repo_root, scoped_crates, static_spec, self._timeout_sec
        )
        return dyn_att, static_att


def _discover_scoped_go_packages(
    repo_root: Path,
    authorized_files: AbstractSet[str],
) -> tuple[str, ...]:
    pkgs: set[str] = set()
    for rel in sorted(authorized_files):
        if not rel.endswith(".go"):
            continue
        if not ContainedPath.from_parts(repo_root, rel).resolved_path.is_file():
            continue
        parent = rel.rsplit("/", maxsplit=1)[0] if "/" in rel else ""
        pkgs.add(f"./{parent}" if parent else ".")
    return tuple(sorted(pkgs))


def _scoped_go_pkgs_have_tests(repo_root: Path, pkgs: Sequence[str]) -> bool:
    for pkg in pkgs:
        rel_dir = "." if pkg == "." else pkg[2:]
        pkg_dir = ContainedPath.from_parts(repo_root, rel_dir).resolved_path
        if pkg_dir.is_dir() and any(pkg_dir.glob("*_test.go")):
            return True
    return False


def _run_go_test_pkgs(
    repo_root: Path, scoped_pkgs: Sequence[str], spec: _SubprocessGateSpec, timeout_sec: float
) -> GateAttestation:
    if not scoped_pkgs:
        return _run_subprocess_gate(repo_root, ("go", "test", "-v", "./..."), spec, timeout_sec)
    last: GateAttestation | None = None
    for pkg in scoped_pkgs:
        if last is not None and not last.passed:
            return last
        rel = pkg.removeprefix("./")
        cmd = ("go", "test", "-v", ".") if pkg == "." else ("go", "test", "-v", f"./{rel}")
        last = _run_subprocess_gate(repo_root, cmd, spec, timeout_sec)
    assert last is not None
    return last


def _run_go_vet_pkgs(
    repo_root: Path, scoped_pkgs: Sequence[str], spec: _SubprocessGateSpec, timeout_sec: float
) -> GateAttestation:
    if not scoped_pkgs:
        return _run_subprocess_gate(repo_root, ("go", "vet", "./..."), spec, timeout_sec)
    last: GateAttestation | None = None
    for pkg in scoped_pkgs:
        if last is not None and not last.passed:
            return last
        rel = pkg.removeprefix("./")
        cmd = ("go", "vet", ".") if pkg == "." else ("go", "vet", f"./{rel}")
        last = _run_subprocess_gate(repo_root, cmd, spec, timeout_sec)
    assert last is not None
    return last


class GoSubprocessGateRunner:
    """Subprocess dynamic and static-type gate runner for Go module workspaces."""

    @jezz_callable
    def __init__(
        self,
        timeout_sec: GateTimeoutSec = 45.0,
        *,
        ratchet_to_scope: bool = False,
    ) -> None:
        self._timeout_sec = timeout_sec
        self._ratchet_to_scope = ratchet_to_scope

    @jezz_callable
    def run_gates(
        self,
        sandbox: Annotated[WorkspaceSandbox, InstanceGuard(WorkspaceSandbox)],
        units: Sequence[InspectedUnit],
    ) -> tuple[GateAttestation, ...]:
        """Run ``go test`` and ``go vet`` within timeout watchdogs."""
        go_units = _polyglot_units_for_lang(units, SupportedLanguage.GO)
        go_tests = [u for u in go_units if u.is_test_file or is_polyglot_test_path(u.file_path)]
        scoped_pkgs = (
            _discover_scoped_go_packages(sandbox.repo_root, sandbox.authorized_files)
            if self._ratchet_to_scope
            else ()
        )
        test_pkgs = (
            scoped_pkgs
            if (scoped_pkgs and _scoped_go_pkgs_have_tests(sandbox.repo_root, scoped_pkgs))
            else ()
        )
        dyn_spec = _SubprocessGateSpec(
            gate_kind=GateKind.DYNAMIC_SUITE,
            tool_name="go-test",
            fallback_checks=max(1, len(go_tests)),
        )
        dyn_att = (
            _run_go_test_pkgs(sandbox.repo_root, test_pkgs, dyn_spec, self._timeout_sec)
            if go_tests
            else _failed_attestation(
                GateKind.DYNAMIC_SUITE,
                "go-test",
                1,
                0.05,
                "Zero Go *_test.go files present in workspace.",
                self._timeout_sec * 1000.0,
            )
        )
        static_spec = _SubprocessGateSpec(
            gate_kind=GateKind.STATIC_TYPES,
            tool_name="go-vet",
            fallback_checks=max(1, len(go_units)),
        )
        static_att = _run_go_vet_pkgs(
            sandbox.repo_root, scoped_pkgs, static_spec, self._timeout_sec
        )
        return dyn_att, static_att


def _units_for_language(
    units: Sequence[InspectedUnit],
    language: SupportedLanguage,
) -> tuple[InspectedUnit, ...]:
    if language == SupportedLanguage.PYTHON:
        return tuple(u for u in units if isinstance(u, SourceUnit))
    return tuple(u for u in units if isinstance(u, PolyglotUnit) and u.language == language)


class PolyglotSubprocessGateRunner:
    """Composite subprocess ``DynamicGatePort`` dispatching Python, TS, Rust, and Go gates."""

    @jezz_callable
    def __init__(
        self,
        timeout_sec: GateTimeoutSec = 45.0,
        *,
        ratchet_to_scope: bool = False,
        max_memory_kb: Annotated[int, Field(ge=64, le=16_777_216)] = 524_288,
    ) -> None:
        self._timeout_sec = timeout_sec
        self._ratchet_to_scope = ratchet_to_scope
        self._max_memory_kb = max_memory_kb

    @jezz_callable
    def run_gates(
        self,
        sandbox: Annotated[WorkspaceSandbox, InstanceGuard(WorkspaceSandbox)],
        units: Sequence[InspectedUnit],
    ) -> tuple[GateAttestation, ...]:
        """Execute static-type and dynamic test gates for every active workspace language."""
        languages = detect_workspace_languages(
            sandbox.repo_root,
            units=units,
            authorized_files=sandbox.authorized_files,
        )
        runners: dict[SupportedLanguage, DynamicGatePort] = {
            SupportedLanguage.PYTHON: UvSubprocessGateRunner(
                timeout_sec=self._timeout_sec,
                ratchet_to_scope=self._ratchet_to_scope,
            ),
            SupportedLanguage.TYPESCRIPT: TypeScriptSubprocessGateRunner(
                timeout_sec=self._timeout_sec,
                ratchet_to_scope=self._ratchet_to_scope,
            ),
            SupportedLanguage.RUST: CargoSubprocessGateRunner(
                timeout_sec=self._timeout_sec,
                ratchet_to_scope=self._ratchet_to_scope,
            ),
            SupportedLanguage.GO: GoSubprocessGateRunner(
                timeout_sec=self._timeout_sec,
                ratchet_to_scope=self._ratchet_to_scope,
            ),
        }
        attestations: list[GateAttestation] = []
        for lang in languages:
            scoped_units = _units_for_language(units, lang)
            attestations.extend(runners[lang].run_gates(sandbox, scoped_units))
        if self._max_memory_kb == 524_288:
            return tuple(attestations)
        return tuple(
            att.model_copy(update={"max_memory_kb": self._max_memory_kb}) for att in attestations
        )
