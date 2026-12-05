"""Inspectors for Article VI (VRF — Anti-Theatre Verification, Grounding & Watchdogs)."""

import ast
import re
import sys
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from typing import Annotated, Final

from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    RawDiscrepancy,
    SourceSpan,
    SourceUnit,
    dotted_expr_name,
    is_abstract_or_overload,
    is_enum_class,
    is_node_visitor_class,
    is_pydantic_model_class,
)
from jezz.codes.complexity import (
    TRACKED_BARE_BUILTINS,
    TRACKED_MODULE_ROOTS,
    strip_leading_docstring,
)
from jezz.codes.permits import GateAttestation, GateKind
from jezz.codes.polyglot_cst import (
    CREDENTIAL_LITERAL_RE,
    HARDCODED_FS_PATH_RE,
    is_sensitive_identifier,
)
from jezz.codes.rules_dbc import extract_assign_pair
from jezz.guards import IdentifierStr, InstanceGuard, jezz_callable

type _GDiscList = Annotated[list[RawDiscrepancy], InstanceGuard(list)]
type _GRootSet = Annotated[AbstractSet[IdentifierStr], InstanceGuard(AbstractSet)]

UNANCHORED_PATH_CTORS: Final[frozenset[str]] = frozenset(
    {
        "Path",
        "pathlib.Path",
        "PosixPath",
        "pathlib.PosixPath",
        "WindowsPath",
        "pathlib.WindowsPath",
        "os.path.abspath",
        "os.path.realpath",
        "os.path.expanduser",
    }
)
_SAFE_ANCHOR_TYPES: Final[frozenset[str]] = frozenset(
    {"Path", "PurePath", "PurePosixPath", "ContainedPath", "HttpUrl", "AnyHttpUrl"}
)
_PATH_METHOD_SINKS: Final[frozenset[str]] = frozenset(
    {"open", "read_text", "read_bytes", "write_text", "write_bytes", "unlink", "rmdir"}
)
_RAW_PATH_SINKS: Final[frozenset[str]] = frozenset(
    {"open", "os.remove", "os.unlink", "shutil.rmtree"}
)
_RAW_URL_SINKS: Final[frozenset[str]] = frozenset(
    {"urllib.request.urlopen", "requests.get", "requests.post", "httpx.get", "httpx.post"}
)
_DEFERRED_COMMENT_RE: Final[re.Pattern[str]] = re.compile(
    r"^#\s*(?:"
    r"(?:TODO|FIXME|XXX|HACK)(?:\([^)]*\))?(?:\s*:|\s+(?!list\b|items?\b|panel\b|widget\b)|$)|"
    r"(?i:todo|fixme|xxx|hack|placeholder)(?:\([^)]*\))?\s*:"
    r")"
)
_SUPPRESSION_COMMENT_RE: Final[re.Pattern[str]] = re.compile(
    r"#\s*(?:noqa|type:\s*ignore|pyright:\s*ignore|pragma:\s*no\s*cover)\b",
    re.IGNORECASE,
)
_SKIP_MARKERS: Final[frozenset[str]] = frozenset({"pytest.mark.skip", "unittest.skip", "mark.skip"})


def _vacuous_assert_reason(test: ast.expr) -> str | None:
    if isinstance(test, ast.Tuple):
        return "Assertion expression is a tuple literal (always evaluates to True in Python)."
    if isinstance(test, ast.Constant | ast.List | ast.Dict | ast.Set):
        return "Assertion expression is a constant or collection literal."
    if isinstance(test, ast.Compare) and len(test.comparators) == 1:
        right = test.comparators[0]
        if isinstance(test.left, ast.Constant) and isinstance(right, ast.Constant):
            return "Assertion compares two constant literals."
        if ast.dump(test.left) == ast.dump(right):
            return "Assertion compares identical expressions (reflexive tautology)."
    return None


def _callable_has_real_verification(ctx: CallableContext) -> bool:
    for node in ctx.local_nodes:
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            tail = dotted_expr_name(node.func).rsplit(".", maxsplit=1)[-1].lstrip("_")
            if tail in {"raises", "warns", "fail", "assert"} or tail.startswith(
                ("assert_", "verify_", "validate_", "check_", "expect_")
            ):
                return True
    return False


@jezz_callable
def check_vrf_001(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect test ``unit`` for JBC-VRF-001 (anti-theatre & non-tautological assertions)."""
    if not unit.is_test_file:
        return []
    discrepancies: list[RawDiscrepancy] = []
    for ctx in unit.callables:
        if ctx.node.name.startswith("test_") and not _callable_has_real_verification(ctx):
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-VRF-001",
                    location=SourceSpan(
                        file_path=unit.file_path,
                        line=ctx.node.lineno,
                        column=ctx.node.col_offset,
                        symbol=ctx.qualname,
                    ),
                    message=f"Test '{ctx.qualname}' contains zero assertions or raises checks.",
                    remediation="Assert concrete postconditions or expected exceptions.",
                )
            )
    for node in unit.all_nodes:
        if isinstance(node, ast.Assert):
            reason = _vacuous_assert_reason(node.test)
            if reason is not None:
                discrepancies.append(
                    RawDiscrepancy(
                        code_id="JBC-VRF-001",
                        location=SourceSpan(
                            file_path=unit.file_path, line=node.lineno, column=node.col_offset
                        ),
                        message=reason,
                        remediation="Assert a falsifiable behavioral outcome on the target unit.",
                    )
                )
    return discrepancies


def _is_stub_body(stmts: Sequence[ast.stmt]) -> bool:
    if len(stmts) != 1:
        return False
    only = stmts[0]
    if isinstance(only, ast.Pass):
        return True
    if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant):
        return only.value.value is Ellipsis
    if isinstance(only, ast.Raise) and only.exc is not None:
        tail = dotted_expr_name(only.exc).rsplit(".", maxsplit=1)[-1]
        return tail == "NotImplementedError"
    return False


@jezz_callable
def check_vrf_002(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-VRF-002 (no hollow stubs or deferred TODO/FIXME comments)."""
    discrepancies: list[RawDiscrepancy] = []
    if not unit.is_test_file:
        for ctx in unit.callables:
            is_visitor_hook = (
                ctx.enclosing_class is not None
                and is_node_visitor_class(ctx.enclosing_class)
                and ctx.node.name.startswith("visit_")
            )
            if is_abstract_or_overload(ctx) or is_visitor_hook:
                continue
            if _is_stub_body(strip_leading_docstring(ctx.node.body)):
                discrepancies.append(
                    RawDiscrepancy(
                        code_id="JBC-VRF-002",
                        location=SourceSpan(
                            file_path=unit.file_path,
                            line=ctx.node.lineno,
                            column=ctx.node.col_offset,
                            symbol=ctx.qualname,
                        ),
                        message=f"Non-abstract callable '{ctx.qualname}' is an unimplemented stub.",
                        remediation="Implement callable contract or mark @abstractmethod.",
                    )
                )
    for comment in unit.comments:
        if _DEFERRED_COMMENT_RE.search(comment.text) is not None:
            preview = comment.text.strip()[:200]
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-VRF-002",
                    location=SourceSpan(
                        file_path=unit.file_path, line=comment.line, column=comment.column
                    ),
                    message=f"Deferred placeholder comment '{preview}' in source.",
                    remediation="Complete deferred work or track external scope via ELICIT/FRAME.",
                )
            )
    return discrepancies


def _iter_absolute_import_roots(nodes: Sequence[ast.AST]) -> list[tuple[str, int, int]]:
    roots: list[tuple[str, int, int]] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.append((alias.name.split(".", maxsplit=1)[0], node.lineno, node.col_offset))
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.append((node.module.split(".", maxsplit=1)[0], node.lineno, node.col_offset))
    return roots


def _scan_unit_vrf_003(
    unit: SourceUnit,
    prod_allowed: AbstractSet[str],
    test_allowed: AbstractSet[str],
    dev_roots: AbstractSet[str],
) -> list[RawDiscrepancy]:
    allowed = test_allowed if unit.is_test_file else prod_allowed
    discrepancies: list[RawDiscrepancy] = []
    for root_pkg, line, col in _iter_absolute_import_roots(unit.all_nodes):
        if root_pkg in allowed:
            continue
        if not unit.is_test_file and root_pkg in dev_roots:
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-VRF-003",
                    location=SourceSpan(file_path=unit.file_path, line=line, column=col),
                    message=f"Production module imports dev-only package '{root_pkg}'.",
                    remediation=f"Promote '{root_pkg}' to [project].dependencies or remove import.",
                )
            )
            continue
        discrepancies.append(
            RawDiscrepancy(
                code_id="JBC-VRF-003",
                location=SourceSpan(file_path=unit.file_path, line=line, column=col),
                message=(
                    f"Ungrounded or undeclared import '{root_pkg}' (absent from stdlib, "
                    "workspace, and pyproject.toml)."
                ),
                remediation="Provision declared dependency via 'uv add' or remove phantom API.",
            )
        )
    return discrepancies


@jezz_callable
def check_vrf_003(
    unit: GuardedSourceUnit,
    *,
    runtime_roots: AbstractSet[IdentifierStr],
    dev_roots: AbstractSet[IdentifierStr],
    workspace_roots: AbstractSet[IdentifierStr],
) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-VRF-003 (epistemic import & declared dependency grounding)."""
    prod_allowed = sys.stdlib_module_names | set(workspace_roots) | set(runtime_roots)
    test_allowed = prod_allowed | set(dev_roots)
    return _scan_unit_vrf_003(unit, prod_allowed, test_allowed, dev_roots)


@jezz_callable
def check_vrf_003_batch(
    units: Annotated[Sequence[SourceUnit], InstanceGuard(Sequence)],
    *,
    runtime_roots: _GRootSet,
    dev_roots: _GRootSet,
    workspace_roots: _GRootSet,
) -> _GDiscList:
    """Inspect a batch of Python ``units`` for JBC-VRF-003 with precomputed root sets."""
    prod_allowed = sys.stdlib_module_names | set(workspace_roots) | set(runtime_roots)
    test_allowed = prod_allowed | set(dev_roots)
    return [
        item
        for unit in units
        for item in _scan_unit_vrf_003(unit, prod_allowed, test_allowed, dev_roots)
    ]


@jezz_callable
def check_vrf_004(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-VRF-004 (unpermitted gate suppression comments & test skips)."""
    discrepancies: list[RawDiscrepancy] = []
    for comment in unit.comments:
        if _SUPPRESSION_COMMENT_RE.search(comment.text) is not None:
            preview = comment.text.strip()[:200]
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-VRF-004",
                    location=SourceSpan(
                        file_path=unit.file_path, line=comment.line, column=comment.column
                    ),
                    message=f"Gate-silencing directive '{preview}' requires variance.",
                    remediation="Fix underlying diagnostic or attach a signed CodeVariance.",
                )
            )
    for ctx in unit.callables:
        for dec in ctx.node.decorator_list:
            dec_name = dotted_expr_name(dec)
            if any(dec_name.endswith(marker) for marker in _SKIP_MARKERS):
                discrepancies.append(
                    RawDiscrepancy(
                        code_id="JBC-VRF-004",
                        location=SourceSpan(
                            file_path=unit.file_path,
                            line=dec.lineno,
                            column=dec.col_offset,
                            symbol=ctx.qualname,
                        ),
                        message=f"Skipped test '{ctx.qualname}' bypasses dynamic verification.",
                        remediation="Remove @skip or register a time-bounded CodeVariance.",
                    )
                )
    for node in unit.calls:
        if dotted_expr_name(node.func) == "pytest.skip":
            discrepancies.append(
                RawDiscrepancy(
                    code_id="JBC-VRF-004",
                    location=SourceSpan(
                        file_path=unit.file_path, line=node.lineno, column=node.col_offset
                    ),
                    message="Runtime pytest.skip() call bypasses dynamic verification.",
                    remediation="Fix test fixture/environment or attach a signed CodeVariance.",
                )
            )
    return discrepancies


def _first_failed_gate_detail(
    attestations: Sequence[GateAttestation],
    kind: GateKind,
) -> str:
    for att in attestations:
        is_bad = (
            not _dynamic_attestation_valid(att)
            if kind == GateKind.DYNAMIC_SUITE
            else (not att.passed or att.exit_code != 0)
        )
        if att.gate_kind == kind and is_bad and att.summary:
            return f"[{att.tool_name}] {att.summary.strip()}"[:400]
    return ""


@jezz_callable
def check_vrf_005(attestations: Sequence[GateAttestation]) -> list[RawDiscrepancy]:
    """Verify JBC-VRF-005 (all static type soundness gate attestations pass cleanly)."""
    static_atts = [a for a in attestations if a.gate_kind == GateKind.STATIC_TYPES]
    if static_atts and all(a.passed and a.exit_code == 0 for a in static_atts):
        return []
    detail = _first_failed_gate_detail(attestations, GateKind.STATIC_TYPES)
    message = (
        f"Static type-verification gate failed: {detail}"
        if detail
        else "Missing or failed static type-verification GateAttestation (mypy/tsc/cargo/go)."
    )
    return [
        RawDiscrepancy(
            code_id="JBC-VRF-005",
            location=SourceSpan(file_path="<gate:static_types>", line=1),
            message=message,
            remediation=(
                "Pass static type verification (mypy, tsc --noEmit, cargo check, go vet) "
                "and attach passing GateAttestation."
            ),
        )
    ]


def _dynamic_attestation_valid(att: GateAttestation) -> bool:
    return (
        att.gate_kind == GateKind.DYNAMIC_SUITE
        and att.passed
        and att.exit_code == 0
        and att.checks_executed >= 1
        and 0.0 < att.duration_ms <= att.max_duration_ms
        and 0 < att.peak_memory_kb <= att.max_memory_kb
    )


@jezz_callable
def check_vrf_006(attestations: Sequence[GateAttestation]) -> list[RawDiscrepancy]:
    """Verify JBC-VRF-006 (all dynamic suites pass within duration & memory watchdogs)."""
    dyn_atts = [a for a in attestations if a.gate_kind == GateKind.DYNAMIC_SUITE]
    if dyn_atts and all(_dynamic_attestation_valid(a) for a in dyn_atts):
        return []
    detail = _first_failed_gate_detail(attestations, GateKind.DYNAMIC_SUITE)
    message = (
        f"Dynamic verification gate failed: {detail}"
        if detail
        else "Missing, failed, zero-test, or watchdog-exceeding dynamic GateAttestation."
    )
    return [
        RawDiscrepancy(
            code_id="JBC-VRF-006",
            location=SourceSpan(file_path="<gate:dynamic_suite>", line=1),
            message=message,
            remediation=(
                "Pass dynamic suite (pytest, vitest/node --test, cargo test, go test) "
                "within duration/memory ceilings and attach GateAttestation."
            ),
        )
    ]


_DEBUG_TRAP_CALLS: Final[frozenset[str]] = frozenset(
    {"breakpoint", "pdb.set_trace", "ipdb.set_trace", "bdb.set_trace"}
)
_MUTABLE_DEFAULT_CALLS: Final[frozenset[str]] = frozenset(
    {"list", "dict", "set", "bytearray", "deque", "collections.deque"}
)
_GLOBAL_PRNG_CALLS: Final[frozenset[str]] = frozenset(
    {
        "random.random",
        "random.randint",
        "random.randrange",
        "random.choice",
        "random.choices",
        "random.shuffle",
        "random.sample",
        "random.uniform",
        "random.gauss",
    }
)


def _obs_hit(
    code_id: str,
    unit: SourceUnit,
    node: ast.AST,
    message: str,
    remediation: str,
    *,
    symbol: str = "",
) -> RawDiscrepancy:
    return RawDiscrepancy(
        code_id=code_id,
        location=SourceSpan(
            file_path=unit.file_path,
            line=getattr(node, "lineno", 1),
            column=getattr(node, "col_offset", 0),
            symbol=symbol,
        ),
        message=message,
        remediation=remediation,
    )


@jezz_callable
def check_obs_001(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-OBS-001 (structured telemetry & debug trap ban)."""
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.calls:
        callee = dotted_expr_name(node.func)
        if callee in _DEBUG_TRAP_CALLS:
            discrepancies.append(
                _obs_hit(
                    "JBC-OBS-001",
                    unit,
                    node,
                    f"Interactive debugger trap '{callee}()' left in source.",
                    "Remove debugger trap before certification.",
                )
            )
        if not unit.is_test_file and callee == "print":
            discrepancies.append(
                _obs_hit(
                    "JBC-OBS-001",
                    unit,
                    node,
                    "Unstructured print() call in production module.",
                    "Emit structured log records via logging or typed return models.",
                )
            )
    return discrepancies


def _is_mutable_default_expr(expr: ast.expr | None) -> bool:
    if expr is None:
        return False
    if isinstance(expr, ast.List | ast.Dict | ast.Set):
        return True
    return isinstance(expr, ast.Call) and dotted_expr_name(expr.func) in _MUTABLE_DEFAULT_CALLS


@jezz_callable
def check_obs_002(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-OBS-002 (no mutable default args & no global statement)."""
    discrepancies: list[RawDiscrepancy] = []
    for ctx in unit.callables:
        defaults: list[ast.expr | None] = [
            *ctx.node.args.defaults,
            *ctx.node.args.kw_defaults,
        ]
        for default_expr in defaults:
            if default_expr is not None and _is_mutable_default_expr(default_expr):
                discrepancies.append(
                    _obs_hit(
                        "JBC-OBS-002",
                        unit,
                        default_expr,
                        f"Callable '{ctx.qualname}' uses a mutable default argument.",
                        "Default to None or an immutable tuple/frozenset.",
                        symbol=ctx.qualname,
                    )
                )
    for node in unit.all_nodes:
        if isinstance(node, ast.Global):
            names_preview = ", ".join(node.names[:8])
            discrepancies.append(
                _obs_hit(
                    "JBC-OBS-002",
                    unit,
                    node,
                    f"'global {names_preview}' mutates module-level state.",
                    "Thread explicit state parameters or return immutable values.",
                )
            )
    return discrepancies


def _is_os_environ_mutation(node: ast.AST) -> bool:
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store | ast.Del):
        return dotted_expr_name(node.value) in {"os.environ", "environ"}
    if isinstance(node, ast.Call):
        callee = dotted_expr_name(node.func)
        if callee == "os.putenv":
            return True
        if callee.startswith(("os.environ.", "environ.")):
            method = callee.rsplit(".", maxsplit=1)[-1]
            return method in {"pop", "popitem", "clear", "update", "setdefault"}
    return False


@jezz_callable
def check_obs_003(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-OBS-003 (controlled nondeterminism & env isolation)."""
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        if isinstance(node, ast.Call):
            callee = dotted_expr_name(node.func)
            if callee in _GLOBAL_PRNG_CALLS:
                discrepancies.append(
                    _obs_hit(
                        "JBC-OBS-003",
                        unit,
                        node,
                        f"Unseeded global PRNG call '{callee}()' compromises determinism.",
                        "Inject an explicit random.Random(seed) instance or use secrets.",
                    )
                )
        if not unit.is_test_file and _is_os_environ_mutation(node):
            discrepancies.append(
                _obs_hit(
                    "JBC-OBS-003",
                    unit,
                    node,
                    "Direct mutation of process-global os.environ in production code.",
                    "Pass explicit configuration objects instead of mutating os.environ.",
                )
            )
    return discrepancies


def _names_in_expr(expr: ast.expr) -> set[str]:
    return {sub.id for sub in ast.walk(expr) if isinstance(sub, ast.Name)}


def _extract_assign_name_rhs(stmt: ast.AST) -> tuple[str, ast.expr | None]:
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
    ):
        return stmt.targets[0].id, stmt.value
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return stmt.target.id, stmt.value
    return "", None


def _is_sanitizer_call(expr: ast.expr) -> bool:
    if not isinstance(expr, ast.Call):
        return False
    callee = dotted_expr_name(expr.func)
    return callee.endswith(("ContainedPath.from_parts", "HttpUrl", "AnyHttpUrl"))


def _is_path_wrap_expr(expr: ast.expr) -> bool:
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        return True
    if not isinstance(expr, ast.Call):
        return False
    callee = dotted_expr_name(expr.func)
    return callee in UNANCHORED_PATH_CTORS or callee.endswith((".joinpath", ".resolve", "join"))


def _seed_untrusted_param_names(ctx: CallableContext) -> set[str]:
    args = [*ctx.node.args.posonlyargs, *ctx.node.args.args, *ctx.node.args.kwonlyargs]
    tainted: set[str] = set()
    for arg in args:
        if arg.arg in {"self", "cls"}:
            continue
        ann_names = _names_in_expr(arg.annotation) if arg.annotation is not None else set()
        if not (ann_names & _SAFE_ANCHOR_TYPES):
            tainted.add(arg.arg)
    return tainted


def _has_resolved_path_attr(expr: ast.expr) -> bool:
    return any(isinstance(s, ast.Attribute) and s.attr == "resolved_path" for s in ast.walk(expr))


def _collect_callable_path_taint(ctx: CallableContext) -> tuple[frozenset[str], frozenset[str]]:
    tainted_strs = _seed_untrusted_param_names(ctx)
    uncontained_paths: set[str] = set()
    assigns = [
        (lhs, _names_in_expr(rhs), _is_path_wrap_expr(rhs))
        for n in ctx.local_nodes
        if (rhs := (p := _extract_assign_name_rhs(n))[1]) is not None
        and (lhs := p[0])
        and not (_is_sanitizer_call(rhs) or _has_resolved_path_attr(rhs))
    ]
    for _ in range(4):
        for lhs, refs, is_wrap in assigns:
            if is_wrap and (refs & (tainted_strs | uncontained_paths)):
                uncontained_paths.add(lhs)
            elif refs & tainted_strs:
                tainted_strs.add(lhs)
    return frozenset(tainted_strs), frozenset(uncontained_paths)


def _body_checks_containment(ctx: CallableContext) -> bool:
    return any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "is_relative_to"
        for n in ctx.local_nodes
    )


def _check_callable_path_method_sink(
    unit: SourceUnit,
    ctx: CallableContext,
    call: ast.Call,
    tainted_strs: frozenset[str],
    uncontained_paths: frozenset[str],
) -> RawDiscrepancy | None:
    if not isinstance(call.func, ast.Attribute) or call.func.attr not in _PATH_METHOD_SINKS:
        return None
    recv = call.func.value
    if isinstance(recv, ast.Attribute) and recv.attr == "resolved_path":
        return None
    is_tainted_recv = (isinstance(recv, ast.Name) and recv.id in uncontained_paths) or (
        _is_path_wrap_expr(recv) and bool(_names_in_expr(recv) & (tainted_strs | uncontained_paths))
    )
    if not is_tainted_recv:
        return None
    return _obs_hit(
        "JBC-SEC-005",
        unit,
        call,
        (
            f"Filesystem sink '.{call.func.attr}()' invoked on uncontained Path derived from "
            "untrusted parameter."
        ),
        "Confine relative path via ContainedPath.from_parts(root, rel) before I/O.",
        symbol=ctx.qualname,
    )


def _check_callable_taint_aliases(unit: SourceUnit, ctx: CallableContext) -> list[RawDiscrepancy]:
    if ctx.qualname == "ContainedPath.from_parts" or _body_checks_containment(ctx):
        return []
    tainted_strs, uncontained_paths = _collect_callable_path_taint(ctx)
    if not tainted_strs and not uncontained_paths:
        return []
    out: list[RawDiscrepancy] = []
    for node in ctx.local_nodes:
        if not isinstance(node, ast.Call):
            continue
        method_hit = _check_callable_path_method_sink(
            unit, ctx, node, tainted_strs, uncontained_paths
        )
        if method_hit is not None:
            out.append(method_hit)
    return out


def _inspect_sec_005_raw_call(unit: SourceUnit, node: ast.Call) -> list[RawDiscrepancy]:
    if not node.args:
        return []
    callee = dotted_expr_name(node.func)
    if callee not in _RAW_PATH_SINKS and callee not in _RAW_URL_SINKS:
        return []
    first_arg = node.args[0]
    is_raw_expr = isinstance(first_arg, ast.Name | ast.Constant | ast.JoinedStr | ast.BinOp)
    out: list[RawDiscrepancy] = []
    if callee in _RAW_PATH_SINKS and (
        is_raw_expr or (not _has_resolved_path_attr(first_arg) and bool(_names_in_expr(first_arg)))
    ):
        out.append(
            _obs_hit(
                "JBC-SEC-005",
                unit,
                node,
                f"Filesystem sink '{callee}()' invoked with uncontained raw path.",
                "Anchor path via ContainedPath.from_parts() before sink access.",
            )
        )
    if callee in _RAW_URL_SINKS and is_raw_expr:
        out.append(
            _obs_hit(
                "JBC-SEC-005",
                unit,
                node,
                f"Network sink '{callee}()' invoked with unvalidated raw URL.",
                "Validate scheme/host via HttpUrl/AnyHttpUrl before request.",
            )
        )
    return out


@jezz_callable
def check_sec_005(unit: GuardedSourceUnit) -> list[RawDiscrepancy]:
    """Inspect ``unit`` for JBC-SEC-005 (taint separation & canonicalized path/URL sinks)."""
    if unit.is_test_file:
        return []
    discrepancies: list[RawDiscrepancy] = []
    for node in unit.calls:
        discrepancies.extend(_inspect_sec_005_raw_call(unit, node))
    for ctx in unit.callables:
        discrepancies.extend(_check_callable_taint_aliases(unit, ctx))
    return discrepancies


def _docstring_constant_ids(nodes: Sequence[ast.AST]) -> set[int]:
    doc_ids: set[int] = set()
    doc_scopes = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in nodes:
        if isinstance(node, doc_scopes) and node.body:
            first_stmt = node.body[0]
            if (
                isinstance(first_stmt, ast.Expr)
                and isinstance(first_stmt.value, ast.Constant)
                and isinstance(first_stmt.value.value, str)
            ):
                doc_ids.add(id(first_stmt.value))
    return doc_ids


def _extract_static_arg_prefix(expr: ast.expr) -> tuple[str | None, int | None]:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value, id(expr)
    if isinstance(expr, ast.JoinedStr) and expr.values:
        head = expr.values[0]
        if isinstance(head, ast.Constant) and isinstance(head.value, str):
            return head.value, id(head)
    return None, None


def _is_hardcoded_host_path_literal(val: str) -> bool:
    return "\n" not in val and "://" not in val and HARDCODED_FS_PATH_RE.search(val) is not None


def _inspect_sec_006_call(
    unit: SourceUnit,
    call: ast.Call,
) -> tuple[RawDiscrepancy | None, int | None]:
    callee = dotted_expr_name(call.func)
    if not call.args or callee not in UNANCHORED_PATH_CTORS:
        return None, None
    prefix, consumed_id = _extract_static_arg_prefix(call.args[0])
    if prefix is None:
        return None, None
    if unit.is_test_file and not (
        prefix.startswith(("/", "~")) or HARDCODED_FS_PATH_RE.search(prefix) is not None
    ):
        return None, None
    return (
        _obs_hit(
            "JBC-SEC-006",
            unit,
            call,
            (
                f"Path constructor '{callee}()' invoked with hardcoded literal '{prefix[:64]}' "
                "instead of a dynamic anchor."
            ),
            (
                "Derive paths from Path(__file__).resolve(), importlib.resources, Path.home(), "
                "Path.cwd(), tempfile, or ContainedPath.from_parts(anchor, rel)."
            ),
        ),
        consumed_id,
    )


@jezz_callable
def check_sec_006(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-SEC-006 (dynamic path anchoring & hardcoded path prohibition)."""
    skip_ids = _docstring_constant_ids(
        (unit.tree, *unit.classes, *(c.node for c in unit.callables))
    )
    discrepancies: list[RawDiscrepancy] = []
    for call_node in unit.calls:
        finding, consumed_id = _inspect_sec_006_call(unit, call_node)
        if consumed_id is not None:
            skip_ids.add(consumed_id)
        if finding is not None:
            discrepancies.append(finding)
    for node in unit.all_nodes:
        if (
            isinstance(node, ast.Constant)
            and id(node) not in skip_ids
            and isinstance(node.value, str)
            and _is_hardcoded_host_path_literal(node.value)
        ):
            discrepancies.append(
                _obs_hit(
                    "JBC-SEC-006",
                    unit,
                    node,
                    f"Hardcoded host/OS filesystem path literal '{node.value[:64]}'.",
                    (
                        "Calculate paths dynamically from Path(__file__).resolve(), "
                        "importlib.resources, tmp_path/tempfile, or ContainedPath.from_parts()."
                    ),
                )
            )
    return discrepancies


_LOG_METHODS: Final[frozenset[str]] = frozenset(
    {"debug", "info", "warning", "warn", "error", "critical", "exception"}
)


def _expr_references_sensitive_var(expr: ast.expr) -> str | None:
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Name) and is_sensitive_identifier(sub.id):
            return sub.id
        if isinstance(sub, ast.Attribute) and is_sensitive_identifier(sub.attr):
            return sub.attr
    return None


def _extract_assigned_str(node: ast.AST) -> tuple[str, str]:
    lhs, rhs = extract_assign_pair(node)
    return (
        (lhs, rhs.value)
        if (lhs and isinstance(rhs, ast.Constant) and isinstance(rhs.value, str))
        else ("", "")
    )


def _check_hardcoded_credentials(unit: SourceUnit) -> list[RawDiscrepancy]:
    enum_ids = {id(s) for c in unit.classes if is_enum_class(c) for s in ast.walk(c)}
    assign_t = (ast.Assign, ast.AnnAssign)
    out: list[RawDiscrepancy] = []
    for node in unit.all_nodes:
        if id(node) in enum_ids:
            continue
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and CREDENTIAL_LITERAL_RE.search(node.value)
        ):
            msg = "Source contains a hardcoded credential or private-key literal."
            rem = "Load secrets from a vault or injected SecretStr configuration."
            out.append(_obs_hit("JBC-SEC-002", unit, node, msg, rem))
            continue
        if not isinstance(node, assign_t):
            continue
        t_name, a_val = _extract_assigned_str(node)
        if t_name and a_val and is_sensitive_identifier(t_name) and a_val.lower() != t_name.lower():
            msg = f"Sensitive identifier '{t_name}' assigned a hardcoded literal."
            rem = "Inject credentials at runtime rather than embedding literals."
            out.append(_obs_hit("JBC-SEC-002", unit, node, msg, rem))
    return out


def _sink_args_for_node(node: ast.AST) -> list[ast.expr]:
    if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
        return list(node.exc.args)
    if not isinstance(node, ast.Call):
        return []
    fn = node.func
    if isinstance(fn, ast.Name):
        return list(node.args) if fn.id == "print" or fn.id in _LOG_METHODS else []
    if isinstance(fn, ast.Attribute):
        return list(node.args) if fn.attr in _LOG_METHODS else []
    callee = dotted_expr_name(fn)
    return (
        list(node.args)
        if callee == "print" or callee.rsplit(".", maxsplit=1)[-1] in _LOG_METHODS
        else []
    )


def _check_sensitive_sink_interpolation(unit: SourceUnit) -> list[RawDiscrepancy]:
    rem = "Redact sensitive values before logging or raising errors."
    sink_t = (ast.Call, ast.Raise)
    return [
        _obs_hit(
            "JBC-SEC-002", unit, n, f"Sensitive variable '{v}' leaked into log/error output.", rem
        )
        for n in unit.all_nodes
        if isinstance(n, sink_t)
        for a in _sink_args_for_node(n)
        if (v := _expr_references_sensitive_var(a)) is not None
    ]


def _field_is_redacted(stmt: ast.AnnAssign) -> bool:
    if any(
        isinstance(s, ast.Name) and s.id in {"SecretStr", "SecretBytes"}
        for s in ast.walk(stmt.annotation)
    ):
        return True
    if isinstance(stmt.value, ast.Call) and dotted_expr_name(stmt.value.func).endswith("Field"):
        return any(
            kw.arg == "repr" and isinstance(kw.value, ast.Constant) and kw.value.value is False
            for kw in stmt.value.keywords
        )
    return False


def _check_pydantic_sensitive_fields(unit: SourceUnit) -> list[RawDiscrepancy]:
    rem = "Type field as SecretStr or pass repr=False to Field()."
    out: list[RawDiscrepancy] = []
    for c in unit.classes:
        if not is_pydantic_model_class(c):
            continue
        for s in c.body:
            if (
                isinstance(s, ast.AnnAssign)
                and isinstance(s.target, ast.Name)
                and is_sensitive_identifier(s.target.id)
                and not _field_is_redacted(s)
            ):
                sym = f"{c.name}.{s.target.id}"
                m = f"Sensitive field '{sym}' lacks SecretStr or Field(repr=False)."
                out.append(_obs_hit("JBC-SEC-002", unit, s, m, rem, symbol=sym))
    return out


@jezz_callable
def check_sec_002(unit: GuardedSourceUnit) -> _GDiscList:
    """Inspect ``unit`` for JBC-SEC-002 (secret containment & redaction)."""
    return [
        *_check_hardcoded_credentials(unit),
        *_check_sensitive_sink_interpolation(unit),
        *_check_pydantic_sensitive_fields(unit),
    ]


@jezz_callable
def uninvoked_partial_ids(
    unit: GuardedSourceUnit,
) -> Annotated[frozenset[int], InstanceGuard(frozenset)]:
    """Return AST node IDs of ``functools.partial`` calls not directly invoked in ``unit``."""
    b = unit.bindings
    if not b.partial_calls:
        return frozenset()
    inv = {id(c.func) for c in unit.calls if isinstance(c.func, ast.Call)}
    bnd = {
        id(b.partial_vars[c.func.id])
        for c in unit.calls
        if isinstance(c.func, ast.Name) and c.func.id in b.partial_vars
    }
    return frozenset(
        cid for cid, spec in b.partial_calls.items() if cid not in inv and id(spec) not in bnd
    )


def _collect_callee_chain_ids(calls: Sequence[ast.Call]) -> set[int]:
    ids: set[int] = set()
    for c in calls:
        cur: ast.expr = c.func
        for _ in range(64):
            if not isinstance(cur, ast.Attribute):
                break
            ids.add(id(cur))
            cur = cur.value
        if isinstance(cur, ast.Name):
            ids.add(id(cur))
    return ids


@jezz_callable
def unit_has_non_call_sink_candidate(unit: GuardedSourceUnit) -> bool:
    """Return True iff ``unit`` may reference a tracked SEC-001 sink outside call position."""
    b = unit.bindings
    if b.partial_vars:
        return True
    chain_ids = _collect_callee_chain_ids(unit.calls)
    watch = TRACKED_BARE_BUILTINS | TRACKED_MODULE_ROOTS | set(b.sym_aliases)
    return any(
        isinstance(n, ast.Name)
        and isinstance(n.ctx, ast.Load)
        and id(n) not in chain_ids
        and n.id in watch
        for n in unit.all_nodes
    )
