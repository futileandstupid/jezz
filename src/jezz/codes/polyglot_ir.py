"""Language-agnostic AST/CST intermediate representation for polyglot JBC v1.3 inspection."""

import ast
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

import tree_sitter as ts
from pydantic import BaseModel, Field

from jezz.codes.ast_utils import (
    CommentToken,
    GuardedSourceUnit,
    RawDiscrepancy,
    SourceUnit,
    dotted_expr_name,
    extract_icontract_cond_lambda,
    resolve_aliased_dotted_name,
)
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_FROZENSET_VALIDATOR,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    ColumnOffset,
    IdentifierStr,
    InstanceGuard,
    LineNumber,
    LoopBudget,
    NonNegativeInt,
    SourceCodeText,
    jezz_callable,
)

_MAX_CST_ERROR_SCAN_NODES: Final[int] = 250_000
_TS_INLINE_VARIANCE_RE: Final[re.Pattern[str]] = re.compile(
    r"([<,][ \t]*)(in[ \t]+out|out|in)(?=[ \t]+[A-Za-z_$][A-Za-z0-9_$]*\s*(?:extends\b|=|,|>))"
)
_TS_LINE_VARIANCE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?m)^([ \t]*)(in[ \t]+out|out|in)(?=[ \t]+[A-Za-z_$][A-Za-z0-9_$]*\s*(?:extends\b|=|,|>))"
)
_TS_EXPORT_TYPE_STAR_RE: Final[re.Pattern[str]] = re.compile(
    r"\bexport[ \t]+type[ \t]+\*([ \t]+(?:as[ \t]+\w+[ \t]+)?from\b)"
)
_TS_ASI_NEXT_GENERIC_RE: Final[re.Pattern[str]] = re.compile(
    r"([^\s;,{(\[|&?:=/])((?:\n[ \t]*(?://[^\n]*|/\*[^\n]*\*/)?){0,6}\n[ \t]*<\s*[A-Za-z_$])"
)

type GuardedTsLanguage = Annotated[ts.Language, InstanceGuard(ts.Language)]
type GuardedTsNode = Annotated[ts.Node, InstanceGuard(ts.Node)]


class SupportedLanguage(StrEnum):
    """Canonical source languages governed by the Polyglot JBC Inspector."""

    PYTHON = "python"
    TYPESCRIPT = "typescript"
    RUST = "rust"
    GO = "go"


SUPPORTED_SOURCE_EXTENSIONS: Final[Mapping[str, SupportedLanguage]] = MappingProxyType(
    {
        ".py": SupportedLanguage.PYTHON,
        ".ts": SupportedLanguage.TYPESCRIPT,
        ".tsx": SupportedLanguage.TYPESCRIPT,
        ".rs": SupportedLanguage.RUST,
        ".go": SupportedLanguage.GO,
    }
)

LANGUAGE_DISPLAY_NAMES: Final[Mapping[SupportedLanguage, str]] = MappingProxyType(
    {
        SupportedLanguage.PYTHON: "Python",
        SupportedLanguage.TYPESCRIPT: "TypeScript",
        SupportedLanguage.RUST: "Rust",
        SupportedLanguage.GO: "Go",
    }
)


@jezz_callable
def detect_language_for_path(file_path: IdentifierStr) -> SupportedLanguage | None:
    """Return the ``SupportedLanguage`` for ``file_path``, or ``None`` if unsupported."""
    suffix = PurePosixPath(file_path).suffix.lower()
    return SUPPORTED_SOURCE_EXTENSIONS.get(suffix)


@jezz_callable
def is_supported_source_path(
    file_path: IdentifierStr,
    *,
    include_ambient_dts: bool = False,
) -> bool:
    """Return True iff ``file_path`` is an inspectable source module in a supported language."""
    lowered = file_path.lower()
    if not include_ambient_dts and lowered.endswith(".d.ts"):
        return False
    return detect_language_for_path(file_path) is not None


class EcosystemManifest(BaseModel):
    """Declared runtime, dev, and internal workspace roots for one language ecosystem."""

    model_config = STRICT_FROZEN_CONFIG

    runtime_roots: Annotated[
        frozenset[IdentifierStr],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=4096),
    ] = frozenset()
    dev_roots: Annotated[
        frozenset[IdentifierStr],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=4096),
    ] = frozenset()
    workspace_roots: Annotated[
        frozenset[IdentifierStr],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=1024),
    ] = frozenset()
    module_prefix: BoundedText = ""


class PolyglotManifest(BaseModel):
    """Multi-ecosystem dependency manifest spanning Python, TypeScript, Rust, and Go."""

    model_config = STRICT_FROZEN_CONFIG

    python: EcosystemManifest = EcosystemManifest()
    typescript: EcosystemManifest = EcosystemManifest()
    rust: EcosystemManifest = EcosystemManifest()
    go: EcosystemManifest = EcosystemManifest()

    @jezz_callable
    def for_language(self, language: SupportedLanguage) -> EcosystemManifest:
        """Return the ``EcosystemManifest`` corresponding to ``language``."""
        table: dict[SupportedLanguage, EcosystemManifest] = {
            SupportedLanguage.PYTHON: self.python,
            SupportedLanguage.TYPESCRIPT: self.typescript,
            SupportedLanguage.RUST: self.rust,
            SupportedLanguage.GO: self.go,
        }
        return table[language]


class PolyglotParam(BaseModel):
    """Normalized parameter descriptor extracted from a TypeScript, Rust, or Go callable."""

    model_config = STRICT_FROZEN_CONFIG

    name: IdentifierStr
    has_type: bool = True
    type_text: BoundedText = ""
    has_mutable_default: bool = False
    is_unbounded_primitive: bool = False
    is_untyped_bag: bool = False
    has_any_erasure: bool = False
    line: LineNumber = 1
    column: ColumnOffset = 0


class PolyglotCallable(BaseModel):
    """Normalized callable descriptor supporting Articles I, II, IV, and VI checks."""

    model_config = STRICT_FROZEN_CONFIG

    name: IdentifierStr
    qualname: IdentifierStr
    enclosing_type: BoundedText = ""
    is_public: bool = False
    is_method: bool = False
    is_receiver_used: bool = True
    is_abstract_or_stub: bool = False
    is_test_callable: bool = False
    params: Annotated[
        tuple[PolyglotParam, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    has_return_type: bool = True
    return_type_text: BoundedText = ""
    return_has_any_erasure: bool = False
    return_is_untyped_bag: bool = False
    has_boundary_contract: bool = True
    cognitive_complexity: NonNegativeInt = 0
    max_nesting_depth: NonNegativeInt = 0
    statement_count: NonNegativeInt = 0
    start_line: LineNumber = 1
    end_line: LineNumber = 1
    column: ColumnOffset = 0
    signature_summary: BoundedText = ""
    calls: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=256),
    ] = ()
    accessed_fields: Annotated[
        frozenset[IdentifierStr],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=128),
    ] = frozenset()
    performs_io: bool = False
    is_recursive_unguarded: bool = False
    has_mixed_or_missing_return: bool = False
    unguarded_divisors: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    vacuous_contracts: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    has_test_assertion: bool = True


class PolyglotTypeDecl(BaseModel):
    """Normalized class, struct, interface, enum, or schema declaration."""

    model_config = STRICT_FROZEN_CONFIG

    name: IdentifierStr
    kind: IdentifierStr
    is_public: bool = False
    is_schema_or_value: bool = False
    is_strict_schema: bool = True
    fields: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=256),
    ] = ()
    sensitive_unredacted_fields: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    unbounded_fields: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    has_any_erasure_field: bool = False
    line: LineNumber = 1
    end_line: LineNumber = 1
    column: ColumnOffset = 0
    signature_summary: BoundedText = ""


class PolyglotImport(BaseModel):
    """Normalized import/use declaration supporting JBC-COG-003 and JBC-VRF-003."""

    model_config = STRICT_FROZEN_CONFIG

    raw_target: BoundedText
    root_pkg: BoundedText = ""
    resolved_module: BoundedText = ""
    is_internal: bool = False
    is_wildcard: bool = False
    private_symbols: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    line: LineNumber = 1
    column: ColumnOffset = 0


@dataclass(frozen=True)
class PolyglotUnit:
    """Parsed TypeScript, Rust, or Go source module ready for JBC inspection."""

    language: SupportedLanguage
    file_path: str
    module_name: str
    source: str
    comments: tuple[CommentToken, ...]
    is_test_file: bool
    callables: tuple[PolyglotCallable, ...]
    types: tuple[PolyglotTypeDecl, ...]
    imports: tuple[PolyglotImport, ...]
    hazards: tuple[RawDiscrepancy, ...]
    has_external_calls: bool = False
    has_arithmetic_div: bool = False


type GuardedPolyglotUnit = Annotated[PolyglotUnit, InstanceGuard(PolyglotUnit)]
type InspectedUnit = Annotated[
    SourceUnit | PolyglotUnit,
    InstanceGuard((SourceUnit, PolyglotUnit)),
]

__all__ = [
    "LANGUAGE_DISPLAY_NAMES",
    "SUPPORTED_SOURCE_EXTENSIONS",
    "EcosystemManifest",
    "GuardedPolyglotUnit",
    "GuardedSourceUnit",
    "GuardedTsLanguage",
    "GuardedTsNode",
    "InspectedUnit",
    "PolyglotCallable",
    "PolyglotImport",
    "PolyglotManifest",
    "PolyglotParam",
    "PolyglotTypeDecl",
    "PolyglotUnit",
    "SupportedLanguage",
    "detect_language_for_path",
    "is_supported_source_path",
    "parse_cst_root",
]


def _normalize_modern_ts_for_cst(source: str) -> str:
    bridged = _TS_EXPORT_TYPE_STAR_RE.sub(r"export      *\1", source)
    bridged = _TS_INLINE_VARIANCE_RE.sub(lambda m: m.group(1) + (" " * len(m.group(2))), bridged)
    bridged = _TS_LINE_VARIANCE_RE.sub(lambda m: m.group(1) + (" " * len(m.group(2))), bridged)
    budget = LoopBudget(max_steps=8)
    for _ in range(8):
        budget.tick()
        nxt = _TS_ASI_NEXT_GENERIC_RE.sub(r"\1;\2", bridged)
        if nxt == bridged:
            break
        bridged = nxt
    return bridged


def _first_syntax_error_node(root: ts.Node) -> ts.Node | None:
    stack: list[ts.Node] = [root]
    budget = LoopBudget(max_steps=_MAX_CST_ERROR_SCAN_NODES)
    while stack:
        budget.tick()
        current = stack.pop()
        if current.is_error or current.is_missing:
            return current
        if current.has_error:
            stack.extend(reversed(current.children))
    return None


@jezz_callable
def parse_cst_root(
    ts_language: GuardedTsLanguage,
    language_kind: SupportedLanguage,
    file_path: IdentifierStr,
    source: SourceCodeText,
) -> GuardedTsNode:
    """Parse ``source`` via ``tree_sitter`` and fail closed with ``SyntaxError`` on CST errors."""
    parser = ts.Parser(ts_language)
    tree = parser.parse(source.encode("utf-8"))
    root = tree.root_node
    if not root.has_error:
        return root
    if language_kind == SupportedLanguage.TYPESCRIPT:
        bridged = _normalize_modern_ts_for_cst(source)
        if bridged != source:
            bridged_root = parser.parse(bridged.encode("utf-8")).root_node
            if not bridged_root.has_error:
                return bridged_root
    err_node = _first_syntax_error_node(root) or root
    line_no = err_node.start_point.row + 1
    col_no = err_node.start_point.column + 1
    lines = source.splitlines()
    line_text = lines[line_no - 1] if 1 <= line_no <= len(lines) else ""
    lang_label = LANGUAGE_DISPLAY_NAMES[language_kind]
    snippet = (err_node.text or b"").decode("utf-8", "replace")[:32]
    detail = f"invalid {lang_label} syntax near '{snippet}'"
    raise SyntaxError(detail, (file_path, line_no, col_no, line_text))


_PLANE2_BASE: Final[int] = 0x20000
_Z3_MAX_CP: Final[int] = 0x2FFFF
_UNICODE_MAX_CP: Final[int] = 0x10FFFF
_Z3_SMTLIB_ESC_RE: Final[re.Pattern[str]] = re.compile(r"\\u\{([0-9a-fA-F]{1,6})\}")
_HEX_ESC_WIDTHS: Final[Mapping[str, int]] = MappingProxyType({"x": 2, "u": 4, "U": 8})
_REGEX_SIMPLE_ESCAPES: Final[Mapping[str, str]] = MappingProxyType(
    {"n": "\n", "r": "\r", "t": "\t", "v": "\x0b", "f": "\x0c"}
    | {ch: ch for ch in r"\-[].+*?^$/~_"}
)


@jezz_callable
def read_regex_escaped_char(
    body: BoundedText, pos: NonNegativeInt
) -> tuple[BoundedText, NonNegativeInt]:
    """Decode one literal or ``\\x``/``\\u``/``\\U`` escaped character at ``body[pos]``."""
    ch = body[pos]
    if ch != "\\":
        return ch, pos + 1
    if pos + 1 >= len(body):
        raise ValueError("Trailing backslash in regex pattern.")
    esc = body[pos + 1]
    width = _HEX_ESC_WIDTHS.get(esc)
    if width is not None and pos + 2 + width <= len(body):
        cp = int(body[pos + 2 : pos + 2 + width], 16)
        if cp > _UNICODE_MAX_CP:
            raise ValueError("Unicode escape exceeds U+10FFFF.")
        return chr(cp), pos + 2 + width
    mapped = _REGEX_SIMPLE_ESCAPES.get(esc)
    if mapped is None:
        raise ValueError(f"Unsupported regex escape '\\{esc}'.")
    return mapped, pos + 2


@dataclass(frozen=True)
class UnicodeAlphabetMap:
    """Order-preserving bijection from astral landmarks in U+20000..U+10FFFF onto Z3 Plane 2."""

    fwd: Mapping[int, int]
    rev: Mapping[int, int]


@jezz_callable
def encode_unicode_for_z3(
    val: BoundedText,
    umap: Annotated[UnicodeAlphabetMap, InstanceGuard(UnicodeAlphabetMap)],
) -> BoundedText:
    """Map astral characters >= U+20000 in ``val`` into Z3's Plane-2 StringSort range."""
    if all(ord(c) < _PLANE2_BASE for c in val):
        return val
    return "".join(chr(c if (c := ord(ch)) < _PLANE2_BASE else umap.fwd[c]) for ch in val)


@jezz_callable
def decode_z3_smtlib_str(
    smtlib_str: BoundedText,
    umap: Annotated[UnicodeAlphabetMap, InstanceGuard(UnicodeAlphabetMap)],
) -> BoundedText:
    """Unescape Z3 ``\\u{HEX}`` tokens and invert Plane-2 landmarks back to U+0000..U+10FFFF."""
    raw = _Z3_SMTLIB_ESC_RE.sub(lambda m: chr(int(m.group(1), 16)), smtlib_str)
    return "".join(chr(c if (c := ord(ch)) < _PLANE2_BASE else umap.rev.get(c, c)) for ch in raw)


def _collect_pattern_landmarks(pattern: str, pts: set[int]) -> None:
    pos = 0
    budget = LoopBudget(max_steps=520)
    while pos < len(pattern) and pos < 512:
        budget.tick()
        if pattern[pos] == "\\":
            try:
                ch, pos = read_regex_escaped_char(pattern, pos)
            except ValueError:
                pos += 1
                continue
        else:
            ch, pos = pattern[pos], pos + 1
        cp = ord(ch)
        if cp >= _PLANE2_BASE:
            pts.update((max(_PLANE2_BASE, cp - 1), cp, min(_UNICODE_MAX_CP, cp + 1)))


def _allocate_plane2_gaps(ordered: Sequence[int]) -> list[int]:
    m = len(ordered)
    total_slots = (_Z3_MAX_CP - _PLANE2_BASE + 1) - m
    if total_slots < 0:
        raise ValueError("Astral landmark count exceeds Z3 Plane-2 alphabet capacity.")
    gaps = [ordered[i + 1] - ordered[i] - 1 for i in range(m - 1)]
    base_cap = max(1, total_slots // max(1, m - 1))
    allocs = [min(g, base_cap) for g in gaps]
    rem = total_slots - sum(allocs)
    for i, g in enumerate(gaps):
        if rem <= 0:
            break
        add = min(rem, g - allocs[i])
        allocs[i] += add
        rem -= add
    return allocs


@jezz_callable
def build_unicode_alphabet_map(
    literals: Annotated[Sequence[BoundedText], Field(max_length=10_000)],
    patterns: Annotated[Sequence[BoundedText], Field(max_length=10_000)],
) -> Annotated[UnicodeAlphabetMap, InstanceGuard(UnicodeAlphabetMap)]:
    """Build an order-preserving U+0000..U+10FFFF -> U+0000..U+2FFFF alphabet map."""
    pts: set[int] = {_PLANE2_BASE, _Z3_MAX_CP, 0x30000, _UNICODE_MAX_CP}
    for lit in literals:
        pts.update(ord(c) for c in lit if ord(c) >= _PLANE2_BASE)
    for pat in patterns:
        _collect_pattern_landmarks(pat, pts)
    ordered = sorted(pts)
    allocs = _allocate_plane2_gaps(ordered)
    fwd: dict[int, int] = {}
    rev: dict[int, int] = {}
    cursor = _PLANE2_BASE
    for i, cp in enumerate(ordered):
        fwd[cp] = cursor
        rev[cursor] = cp
        cursor += 1
        if i < len(allocs):
            for k in range(min(allocs[i], 64)):
                rev[cursor + k] = cp + 1 + k
            cursor += allocs[i]
    return UnicodeAlphabetMap(fwd=MappingProxyType(fwd), rev=MappingProxyType(rev))


type SharedContractSpec = tuple[str, ast.Lambda | None]

TRANSPARENT_PY_DECORATORS: Final[frozenset[str]] = frozenset(
    {
        "jezz_callable",
        "jezz.guards.jezz_callable",
        "jezz_generator",
        "jezz.guards.jezz_generator",
        "validate_call",
        "pydantic.validate_call",
        "property",
        "builtins.property",
        "cached_property",
        "functools.cached_property",
        "classmethod",
        "builtins.classmethod",
        "staticmethod",
        "builtins.staticmethod",
        "abstractmethod",
        "abc.abstractmethod",
        "overload",
        "typing.overload",
        "typing_extensions.overload",
        "override",
        "typing.override",
        "typing_extensions.override",
        "final",
        "typing.final",
        "typing_extensions.final",
        "dataclass",
        "dataclasses.dataclass",
        "runtime_checkable",
        "typing.runtime_checkable",
        "typing_extensions.runtime_checkable",
        "lru_cache",
        "functools.lru_cache",
        "wraps",
        "functools.wraps",
        "contextmanager",
        "contextlib.contextmanager",
        "asynccontextmanager",
        "contextlib.asynccontextmanager",
        "total_ordering",
        "functools.total_ordering",
    }
)


def _extract_rhs_contract_spec(rhs: ast.expr, unit: SourceUnit) -> SharedContractSpec | None:
    if not isinstance(rhs, ast.Call):
        return None
    callee = unit.bindings.call_callees.get(id(rhs), "") or resolve_aliased_dotted_name(
        rhs.func, unit.bindings.sym_aliases
    )
    if callee in {"icontract.require", "require", "icontract.ensure", "ensure"}:
        kind = "require" if callee.endswith("require") else "ensure"
        return kind, extract_icontract_cond_lambda(rhs, unit.bindings.dict_vars)
    if callee in {"icontract.invariant", "invariant"}:
        return "invariant", extract_icontract_cond_lambda(rhs, unit.bindings.dict_vars)
    if callee in {"icontract.snapshot", "snapshot"}:
        return "opaque", None
    return None


def _extract_wrapper_fn_contract(
    fn_stmt: ast.FunctionDef, unit: SourceUnit
) -> SharedContractSpec | None:
    if (
        len(fn_stmt.args.args) == 1
        and len(fn_stmt.body) == 1
        and isinstance(fn_stmt.body[0], ast.Return)
        and isinstance(fn_stmt.body[0].value, ast.Call)
    ):
        outer = fn_stmt.body[0].value
        if (
            len(outer.args) == 1
            and not outer.keywords
            and isinstance(outer.args[0], ast.Name)
            and outer.args[0].id == fn_stmt.args.args[0].arg
        ):
            spec = _extract_rhs_contract_spec(outer.func, unit)
            if spec is not None:
                return spec
    has_ic = any(
        isinstance(n, ast.Name)
        and resolve_aliased_dotted_name(n, unit.bindings.sym_aliases).startswith("icontract")
        for n in ast.walk(fn_stmt)
    )
    return ("opaque", None) if has_ic else None


def _store_shared_spec(
    out: dict[str, SharedContractSpec], unit: SourceUnit, name: str, spec: SharedContractSpec
) -> None:
    out[f"{unit.file_path}::{name}"] = spec
    if unit.module_name:
        out[f"{unit.module_name}.{name}"] = spec


def _extract_top_assign_pair(stmt: ast.stmt) -> tuple[str, ast.expr] | None:
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
    ):
        return stmt.targets[0].id, stmt.value
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value:
        return stmt.target.id, stmt.value
    return None


@jezz_callable
def collect_unit_shared_contracts(
    unit: GuardedSourceUnit,
) -> Mapping[BoundedText, SharedContractSpec]:
    """Extract reusable module-level ``icontract`` decorator bindings from ``unit``."""
    out: dict[str, SharedContractSpec] = {}
    rebinds: list[tuple[str, str]] = []
    for stmt in unit.tree.body:
        if isinstance(stmt, ast.FunctionDef):
            fspec = _extract_wrapper_fn_contract(stmt, unit)
            if fspec is not None:
                _store_shared_spec(out, unit, stmt.name, fspec)
            continue
        pair = _extract_top_assign_pair(stmt)
        if pair is None:
            continue
        spec = _extract_rhs_contract_spec(pair[1], unit)
        if spec is not None:
            _store_shared_spec(out, unit, pair[0], spec)
        elif isinstance(pair[1], ast.Name):
            rebinds.append((pair[0], pair[1].id))
    for lhs, src in (*rebinds, *rebinds):
        key = f"{unit.file_path}::{src}"
        if key in out:
            _store_shared_spec(out, unit, lhs, out[key])
    return MappingProxyType(out)


@jezz_callable
def build_workspace_shared_contracts(
    units: Annotated[Sequence[GuardedSourceUnit], Field(max_length=100_000)],
) -> Mapping[BoundedText, SharedContractSpec]:
    """Merge module-level shared ``icontract`` decorator bindings across ``units``."""
    merged: dict[str, SharedContractSpec] = {}
    for unit in units:
        if not unit.is_test_file:
            merged.update(collect_unit_shared_contracts(unit))
    return MappingProxyType(merged)


def _classify_single_py_decorator(
    dec: ast.expr,
    unit: SourceUnit,
    shared_contracts: Mapping[str, SharedContractSpec],
) -> SharedContractSpec | None:
    target = dec.func if isinstance(dec, ast.Call) else dec
    raw_name = dotted_expr_name(target)
    dname = resolve_aliased_dotted_name(target, unit.bindings.sym_aliases)
    dict_vars = unit.bindings.dict_vars
    if dname in {"icontract.require", "require", "icontract.ensure", "ensure"}:
        kind = "require" if dname.endswith("require") else "ensure"
        return kind, extract_icontract_cond_lambda(dec, dict_vars)
    if dname in {"icontract.invariant", "invariant"}:
        return "invariant", extract_icontract_cond_lambda(dec, dict_vars)
    if dname in {"icontract.snapshot", "snapshot"}:
        return "opaque", None
    shared = shared_contracts.get(dname) or shared_contracts.get(f"{unit.file_path}::{raw_name}")
    if shared is not None:
        return shared if not isinstance(dec, ast.Call) else ("opaque", None)
    is_prop = isinstance(target, ast.Attribute) and target.attr in {"setter", "deleter", "getter"}
    if is_prop or dname in TRANSPARENT_PY_DECORATORS:
        return None
    if raw_name in TRANSPARENT_PY_DECORATORS and "." not in dname:
        return None
    return "opaque", None


@jezz_callable
def classify_py_decorators(
    decorators: Annotated[
        Sequence[Annotated[ast.expr, InstanceGuard(ast.expr)]], Field(max_length=128)
    ],
    unit: GuardedSourceUnit,
    shared_contracts: Annotated[
        Mapping[BoundedText, SharedContractSpec], Field(max_length=100_000)
    ] = MappingProxyType({}),
) -> tuple[SharedContractSpec, ...]:
    """Classify Python decorators into ``('require'|'ensure'|'invariant'|'opaque', lambda)``."""
    return tuple(
        spec
        for dec in decorators
        if (spec := _classify_single_py_decorator(dec, unit, shared_contracts)) is not None
    )


def _extract_self_attr_assign(stmt: ast.stmt, recv_id: str) -> tuple[str, ast.expr] | None:
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
        tgt = stmt.targets[0]
        if (
            isinstance(tgt, ast.Attribute)
            and isinstance(tgt.value, ast.Name)
            and tgt.value.id == recv_id
        ):
            return tgt.attr, stmt.value
    if isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        tgt = stmt.target
        if (
            isinstance(tgt, ast.Attribute)
            and isinstance(tgt.value, ast.Name)
            and tgt.value.id == recv_id
        ):
            return tgt.attr, stmt.value
    return None


@jezz_callable
def extract_init_self_assigns(
    fn_node: Annotated[
        ast.FunctionDef | ast.AsyncFunctionDef,
        InstanceGuard((ast.FunctionDef, ast.AsyncFunctionDef)),
    ],
) -> tuple[tuple[IdentifierStr, ast.expr], ...] | None:
    """Extract straight-line ``self.<attr> = <rhs>`` assignments after leading raise guards."""
    if not fn_node.args.args:
        return None
    recv_id = fn_node.args.args[0].arg
    pairs: list[tuple[str, ast.expr]] = []
    past_guards = False
    for stmt in fn_node.body:
        if (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        ):
            continue
        if (
            not past_guards
            and isinstance(stmt, ast.If)
            and not stmt.orelse
            and stmt.body
            and isinstance(stmt.body[-1], ast.Raise)
        ):
            continue
        past_guards = True
        hit = _extract_self_attr_assign(stmt, recv_id)
        if hit is None:
            return None
        pairs.append(hit)
    return tuple(pairs) if pairs else None


def _node_mutates_recv(sub: ast.AST, recv: str) -> bool:
    targets: Sequence[ast.expr] = ()
    if isinstance(sub, ast.Assign):
        targets = sub.targets
    elif isinstance(sub, ast.AugAssign | ast.AnnAssign):
        targets = (sub.target,)
    return any(
        isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == recv
        for t in targets
    )


@jezz_callable
def class_has_self_mutator(
    cls_node: Annotated[ast.ClassDef, InstanceGuard(ast.ClassDef)],
) -> bool:
    """Return True iff any non-``__init__`` method on ``cls_node`` mutates ``self.<attr>``."""
    for item in cls_node.body:
        if not isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) or item.name == "__init__":
            continue
        recv = item.args.args[0].arg if item.args.args else "self"
        if any(_node_mutates_recv(sub, recv) for sub in ast.walk(item)):
            return True
    return False
