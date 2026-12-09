"""Hexagonal LanguageAdapterPort registry and polyglot custom building code evaluators."""

import ast
import fnmatch
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final, Protocol, runtime_checkable

import tree_sitter as ts
import tree_sitter_go
import tree_sitter_rust
import tree_sitter_typescript
from pydantic import Field

from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    RawDiscrepancy,
    SourceSpan,
    SourceUnit,
    dotted_expr_name,
    parse_source_unit,
    resolve_aliased_dotted_name,
)
from jezz.codes.polyglot.cst import extract_cst_comments, iter_cst_nodes, node_span, node_text
from jezz.codes.polyglot.go import parse_go_unit
from jezz.codes.polyglot.rust import parse_rust_unit
from jezz.codes.polyglot_ir import (
    GuardedPolyglotUnit,
    InspectedUnit,
    PolyglotUnit,
    SupportedLanguage,
    detect_language_for_path,
    is_supported_source_path,
    parse_cst_root,
)
from jezz.codes.polyglot_ts import parse_typescript_unit
from jezz.codes.taxonomy import (
    AstCallOrAttrMatcher,
    CallableContractMatcher,
    CodeTrigger,
    CstQueryMatcher,
    CustomBuildingCodeSpec,
    CustomCodeVerificationReport,
    CustomDigestStr,
    ImportBoundaryMatcher,
    LexicalMatchScope,
    LexicalPatternMatcher,
    PinnedPythonPluginMatcher,
    WorkspaceCustomCodeRegistry,
    load_verified_plugin_module,
    verify_pinned_plugin_gate,
)
from jezz.guards import (
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    SourceCodeText,
    jezz_callable,
)

type _PolyglotParserFn = Callable[[IdentifierStr, SourceCodeText], PolyglotUnit]

_MAX_CUSTOM_MATCHES: Final[int] = 4_096

_TS_GRAMMAR: Final[ts.Language] = ts.Language(tree_sitter_typescript.language_typescript())
_TSX_GRAMMAR: Final[ts.Language] = ts.Language(tree_sitter_typescript.language_tsx())
_RS_GRAMMAR: Final[ts.Language] = ts.Language(tree_sitter_rust.language())
_GO_GRAMMAR: Final[ts.Language] = ts.Language(tree_sitter_go.language())

_COMMENT_NODE_TYPES: Final[frozenset[str]] = frozenset({"comment", "line_comment", "block_comment"})
_STRING_NODE_TYPES: Final[frozenset[str]] = frozenset(
    {
        "string",
        "template_string",
        "string_literal",
        "raw_string_literal",
        "interpreted_string_literal",
    }
)
_POLYGLOT_ATTR_NODE_TYPES: Final[frozenset[str]] = frozenset(
    {"member_expression", "field_expression", "scoped_identifier", "selector_expression"}
)


@dataclass(frozen=True)
class _TreeSitterSpec:
    """Cohesive adapter configuration binding language, extensions, and CST parser."""

    language: SupportedLanguage
    extensions: frozenset[str]
    parser_fn: _PolyglotParserFn


@dataclass(frozen=True)
class _CallableSigTarget:
    """Normalized callable signature view for ``CallableContractMatcher`` evaluation."""

    file_path: str
    qualname: str
    line: int
    decorator_names: frozenset[str]
    param_pairs: tuple[tuple[str, str], ...]


@runtime_checkable
class LanguageAdapterPort(Protocol):
    """Language-agnostic port for parsing source units and detecting JBC hazard triggers."""

    @property
    def language(self) -> SupportedLanguage:
        """Return canonical language identifier."""

    @property
    def extensions(self) -> frozenset[str]:
        """Return lowercase file extensions governed by this adapter."""

    def parse_unit(self, file_path: IdentifierStr, source: SourceCodeText) -> InspectedUnit:
        """Parse ``source`` into a ``SourceUnit`` or ``PolyglotUnit`` (or raise ``SyntaxError``)."""

    def detect_triggers(self, unit: InspectedUnit) -> frozenset[CodeTrigger]:
        """Detect statutory ``CodeTrigger`` categories present in ``unit``."""


type GuardedLanguageAdapterPort = Annotated[
    LanguageAdapterPort,
    InstanceGuard(LanguageAdapterPort),
]


def _detect_python_unit_triggers(unit: SourceUnit) -> frozenset[CodeTrigger]:
    triggers: set[CodeTrigger] = {CodeTrigger.UNIVERSAL}
    if unit.is_test_file:
        triggers.add(CodeTrigger.VERIFICATION_SUITE)
    if unit.calls:
        triggers.add(CodeTrigger.EXTERNAL_BOUNDARY)
    if unit.classes or any(
        isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div | ast.FloorDiv | ast.Mod)
        for n in unit.all_nodes
    ):
        triggers.add(CodeTrigger.CONSTRAINED_DOMAIN)
    return frozenset(triggers)


def _detect_polyglot_unit_triggers(unit: PolyglotUnit) -> frozenset[CodeTrigger]:
    triggers: set[CodeTrigger] = {CodeTrigger.UNIVERSAL}
    if unit.is_test_file or any(fn.is_test_callable for fn in unit.callables):
        triggers.add(CodeTrigger.VERIFICATION_SUITE)
    if unit.types or unit.has_arithmetic_div:
        triggers.add(CodeTrigger.CONSTRAINED_DOMAIN)
    if unit.has_external_calls or unit.imports:
        triggers.add(CodeTrigger.EXTERNAL_BOUNDARY)
    return frozenset(triggers)


class PythonLanguageAdapter:
    """Stdlib ``ast`` + ``tokenize`` language adapter for Python ``.py`` units."""

    @jezz_callable
    def __init__(self) -> None:
        self._extensions: tuple[SupportedLanguage, frozenset[str]] = (
            SupportedLanguage.PYTHON,
            frozenset({".py"}),
        )

    @property
    def language(self) -> SupportedLanguage:
        """Return ``SupportedLanguage.PYTHON``."""
        return self._extensions[0]

    @property
    def extensions(self) -> frozenset[str]:
        """Return ``{'.py'}``."""
        return self._extensions[1]

    @jezz_callable
    def parse_unit(self, file_path: IdentifierStr, source: SourceCodeText) -> GuardedSourceUnit:
        """Parse Python ``source`` via stdlib ``ast`` + ``tokenize``."""
        if self._extensions[0] != SupportedLanguage.PYTHON:
            msg = f"Unexpected adapter state: {self._extensions[0]}"
            raise ValueError(msg)
        return parse_source_unit(file_path, source)

    @jezz_callable
    def detect_triggers(self, unit: InspectedUnit) -> frozenset[CodeTrigger]:
        """Detect statutory hazard triggers for ``unit``."""
        if not isinstance(unit, SourceUnit):
            msg = f"{self._extensions[0]} adapter requires a Python SourceUnit."
            raise TypeError(msg)
        return _detect_python_unit_triggers(unit)


class TreeSitterLanguageAdapter:
    """``tree-sitter`` CST language adapter for TypeScript, Rust, or Go units."""

    @jezz_callable
    def __init__(
        self,
        language: SupportedLanguage,
        extensions: Annotated[frozenset[IdentifierStr], Field(min_length=1, max_length=8)],
        parser_fn: _PolyglotParserFn,
    ) -> None:
        self._spec = _TreeSitterSpec(
            language=language,
            extensions=extensions,
            parser_fn=parser_fn,
        )

    @property
    def language(self) -> SupportedLanguage:
        """Return canonical ``SupportedLanguage``."""
        return self._spec.language

    @property
    def extensions(self) -> frozenset[str]:
        """Return supported file extensions."""
        return self._spec.extensions

    @jezz_callable
    def parse_unit(self, file_path: IdentifierStr, source: SourceCodeText) -> GuardedPolyglotUnit:
        """Parse ``source`` into a normalized ``PolyglotUnit``."""
        return self._spec.parser_fn(file_path, source)

    @jezz_callable
    def detect_triggers(self, unit: InspectedUnit) -> frozenset[CodeTrigger]:
        """Detect statutory hazard triggers for ``unit``."""
        if not isinstance(unit, PolyglotUnit) or unit.language != self._spec.language:
            msg = f"Expected PolyglotUnit({self._spec.language}), received {type(unit).__name__}."
            raise TypeError(msg)
        return _detect_polyglot_unit_triggers(unit)


def _build_adapter_registry() -> Mapping[SupportedLanguage, LanguageAdapterPort]:
    registry: dict[SupportedLanguage, LanguageAdapterPort] = {
        SupportedLanguage.PYTHON: PythonLanguageAdapter(),
        SupportedLanguage.TYPESCRIPT: TreeSitterLanguageAdapter(
            SupportedLanguage.TYPESCRIPT,
            frozenset({".ts", ".tsx"}),
            parse_typescript_unit,
        ),
        SupportedLanguage.RUST: TreeSitterLanguageAdapter(
            SupportedLanguage.RUST,
            frozenset({".rs"}),
            parse_rust_unit,
        ),
        SupportedLanguage.GO: TreeSitterLanguageAdapter(
            SupportedLanguage.GO,
            frozenset({".go"}),
            parse_go_unit,
        ),
    }
    return MappingProxyType(registry)


LANGUAGE_ADAPTERS: Final[Mapping[SupportedLanguage, LanguageAdapterPort]] = (
    _build_adapter_registry()
)


@jezz_callable
def get_language_adapter(language: SupportedLanguage) -> GuardedLanguageAdapterPort:
    """Return the registered ``LanguageAdapterPort`` for ``language``."""
    return LANGUAGE_ADAPTERS[language]


@jezz_callable
def adapter_for_path(
    file_path: IdentifierStr,
    *,
    include_ambient_dts: bool = False,
) -> GuardedLanguageAdapterPort | None:
    """Return the ``LanguageAdapterPort`` matching ``file_path``'s extension, or ``None``."""
    if not is_supported_source_path(file_path, include_ambient_dts=include_ambient_dts):
        return None
    lang = detect_language_for_path(file_path)
    if lang is None:
        return None
    return LANGUAGE_ADAPTERS[lang]


@jezz_callable
def parse_any_source_unit(file_path: IdentifierStr, source: SourceCodeText) -> InspectedUnit:
    """Dispatch ``file_path`` to its registered language adapter and return an ``InspectedUnit``."""
    adapter = adapter_for_path(file_path, include_ambient_dts=True)
    if adapter is None:
        msg = (
            f"Unsupported source extension for '{file_path}'; expected '.py', '.ts', '.tsx', "
            "'.rs', or '.go'."
        )
        raise ValueError(msg)
    return adapter.parse_unit(file_path, source)


@jezz_callable
def detect_unit_triggers(
    unit: InspectedUnit,
) -> Annotated[frozenset[CodeTrigger], InstanceGuard(frozenset)]:
    """Detect statutory ``CodeTrigger`` categories across any ``InspectedUnit``."""
    if isinstance(unit, SourceUnit):
        return _detect_python_unit_triggers(unit)
    return _detect_polyglot_unit_triggers(unit)


def _unit_language_name(unit: InspectedUnit) -> str:
    return SupportedLanguage.PYTHON.value if isinstance(unit, SourceUnit) else unit.language.value


def _glob_matches_path(file_path: str, globs: Sequence[str]) -> bool:
    if not globs:
        return True
    posix = PurePosixPath(file_path)
    return any(posix.full_match(pat) or fnmatch.fnmatchcase(file_path, pat) for pat in globs)


def _unit_in_scope(
    unit: InspectedUnit,
    languages: frozenset[str],
    globs: Sequence[str],
    skip_tests: bool,
) -> bool:
    if skip_tests and unit.is_test_file:
        return False
    if _unit_language_name(unit) not in languages:
        return False
    return _glob_matches_path(unit.file_path, globs)


def _make_discrepancy(
    spec: CustomBuildingCodeSpec,
    file_path: str,
    line: int,
    column: int,
    symbol: str,
    detail: str,
) -> RawDiscrepancy:
    return RawDiscrepancy(
        code_id=spec.definition.code_id,
        location=SourceSpan(
            file_path=file_path,
            line=max(1, line),
            column=max(0, column),
            symbol=(symbol or "<module>")[:256],
        ),
        message=f"[{spec.definition.title}] {detail}"[:512],
        remediation=spec.definition.remediation[:512],
    )


def _matches_dotted_target(raw_name: str, aliased_name: str, patterns: Sequence[str]) -> str | None:
    if not raw_name and not aliased_name:
        return None
    raw_tail = raw_name.rsplit(".", maxsplit=1)[-1].rsplit("::", maxsplit=1)[-1]
    for pat in patterns:
        if "." in pat or "::" in pat:
            if raw_name == pat or aliased_name == pat:
                return pat
        elif raw_name == pat or aliased_name == pat or raw_tail == pat:
            return pat
    return None


def _all_py_args(fn_args: ast.arguments) -> list[ast.arg]:
    extras = [a for a in (fn_args.vararg, fn_args.kwarg) if a is not None]
    return [*fn_args.posonlyargs, *fn_args.args, *fn_args.kwonlyargs, *extras]


def _iter_callable_type_nodes(ctx: CallableContext) -> Iterator[ast.Name | ast.Attribute]:
    ann_roots = [*(a.annotation for a in _all_py_args(ctx.node.args)), ctx.node.returns]
    for ann in ann_roots:
        if ann is None:
            continue
        for sub in ast.walk(ann):
            if isinstance(sub, ast.Name | ast.Attribute):
                yield sub


def _eval_py_banned_types(
    spec: CustomBuildingCodeSpec,
    banned_types: Sequence[str],
    unit: SourceUnit,
) -> list[RawDiscrepancy]:
    if not banned_types:
        return []
    out: list[RawDiscrepancy] = []
    aliases = unit.bindings.sym_aliases
    for ctx in unit.callables:
        for sub in _iter_callable_type_nodes(ctx):
            raw_t = dotted_expr_name(sub)
            hit = _matches_dotted_target(
                raw_t, resolve_aliased_dotted_name(sub, aliases), banned_types
            )
            if hit is not None:
                out.append(
                    _make_discrepancy(
                        spec,
                        unit.file_path,
                        sub.lineno,
                        sub.col_offset,
                        ctx.qualname,
                        f"Forbidden type annotation '{hit}' in '{ctx.qualname}'.",
                    )
                )
    return out


def _eval_py_call_or_attr(
    spec: CustomBuildingCodeSpec,
    matcher: AstCallOrAttrMatcher,
    unit: SourceUnit,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    aliases = unit.bindings.sym_aliases
    for node in ast.walk(unit.tree):
        if isinstance(node, ast.Call) and matcher.banned_callees:
            raw_c = dotted_expr_name(node.func)
            hit = _matches_dotted_target(
                raw_c, resolve_aliased_dotted_name(node.func, aliases), matcher.banned_callees
            )
            if hit is not None:
                out.append(
                    _make_discrepancy(
                        spec,
                        unit.file_path,
                        node.lineno,
                        node.col_offset,
                        raw_c,
                        f"Forbidden call '{hit}' invoked.",
                    )
                )
        elif isinstance(node, ast.Attribute) and matcher.banned_attributes:
            raw_a = dotted_expr_name(node)
            hit = _matches_dotted_target(
                raw_a, resolve_aliased_dotted_name(node, aliases), matcher.banned_attributes
            )
            if hit is not None:
                out.append(
                    _make_discrepancy(
                        spec,
                        unit.file_path,
                        node.lineno,
                        node.col_offset,
                        raw_a,
                        f"Forbidden attribute '{hit}' accessed.",
                    )
                )
    out.extend(_eval_py_banned_types(spec, matcher.banned_type_names, unit))
    return out


def _ts_grammar_for_unit(unit: PolyglotUnit) -> ts.Language:
    if unit.language == SupportedLanguage.TYPESCRIPT:
        return _TSX_GRAMMAR if unit.file_path.lower().endswith(".tsx") else _TS_GRAMMAR
    if unit.language == SupportedLanguage.RUST:
        return _RS_GRAMMAR
    return _GO_GRAMMAR


def _inspect_single_poly_cst_node(
    spec: CustomBuildingCodeSpec,
    matcher: AstCallOrAttrMatcher,
    file_path: str,
    node: ts.Node,
) -> RawDiscrepancy | None:
    if node.type in {"call_expression", "macro_invocation"} and matcher.banned_callees:
        fn_node = node.child_by_field_name("function") or node.child_by_field_name("macro")
        callee = node_text(fn_node) if fn_node is not None else ""
        hit = _matches_dotted_target(callee, callee, matcher.banned_callees)
        if hit is not None:
            span = node_span(file_path, node, callee)
            return _make_discrepancy(
                spec,
                file_path,
                span.line,
                span.column,
                callee,
                f"Forbidden call '{hit}' invoked.",
            )
    if node.type in _POLYGLOT_ATTR_NODE_TYPES and matcher.banned_attributes:
        attr_txt = node_text(node)
        hit = _matches_dotted_target(attr_txt, attr_txt, matcher.banned_attributes)
        if hit is not None:
            span = node_span(file_path, node, attr_txt)
            return _make_discrepancy(
                spec,
                file_path,
                span.line,
                span.column,
                attr_txt,
                f"Forbidden attribute '{hit}' accessed.",
            )
    return None


def _scan_polyglot_cst_calls_attrs(
    spec: CustomBuildingCodeSpec,
    matcher: AstCallOrAttrMatcher,
    unit: PolyglotUnit,
) -> list[RawDiscrepancy]:
    if not (matcher.banned_callees or matcher.banned_attributes):
        return []
    root = parse_cst_root(_ts_grammar_for_unit(unit), unit.language, unit.file_path, unit.source)
    out: list[RawDiscrepancy] = []
    for node in iter_cst_nodes(root):
        found = _inspect_single_poly_cst_node(spec, matcher, unit.file_path, node)
        if found is not None:
            out.append(found)
    return out


def _eval_poly_call_or_attr(
    spec: CustomBuildingCodeSpec,
    matcher: AstCallOrAttrMatcher,
    unit: PolyglotUnit,
) -> list[RawDiscrepancy]:
    out = _scan_polyglot_cst_calls_attrs(spec, matcher, unit)
    if not matcher.banned_type_names:
        return out
    banned_re = re.compile(
        r"\b(?:" + "|".join(re.escape(t) for t in matcher.banned_type_names) + r")\b"
    )
    for fn in unit.callables:
        type_texts = [*(p.type_text for p in fn.params), fn.return_type_text]
        for t_str in type_texts:
            matched = banned_re.search(t_str)
            if matched is not None:
                out.append(
                    _make_discrepancy(
                        spec,
                        unit.file_path,
                        fn.start_line,
                        fn.column,
                        fn.qualname,
                        f"Forbidden type '{matched.group(0)}' in '{fn.qualname}'.",
                    )
                )
    return out


def _capture_violates_regex(
    text: str,
    must_match: re.Pattern[str] | None,
    must_not_match: re.Pattern[str] | None,
) -> bool:
    if must_match is None and must_not_match is None:
        return True
    if must_not_match is not None and must_not_match.search(text) is not None:
        return True
    return must_match is not None and must_match.search(text) is None


def _eval_cst_query_matcher(
    spec: CustomBuildingCodeSpec,
    matcher: CstQueryMatcher,
    unit: InspectedUnit,
) -> list[RawDiscrepancy]:
    if not isinstance(unit, PolyglotUnit):
        return []
    if not _unit_in_scope(
        unit, frozenset({matcher.language}), matcher.source_globs, matcher.skip_tests
    ):
        return []
    ts_lang = _ts_grammar_for_unit(unit)
    root = parse_cst_root(ts_lang, unit.language, unit.file_path, unit.source)
    query = ts.Query(ts_lang, matcher.query_sexp)
    captures = ts.QueryCursor(query, match_limit=_MAX_CUSTOM_MATCHES).captures(root)
    nodes = captures.get(matcher.capture_name, [])
    must_re = re.compile(matcher.must_match_regex) if matcher.must_match_regex else None
    not_re = re.compile(matcher.must_not_match_regex) if matcher.must_not_match_regex else None
    out: list[RawDiscrepancy] = []
    for captured in nodes[:_MAX_CUSTOM_MATCHES]:
        snippet = node_text(captured)
        if _capture_violates_regex(snippet, must_re, not_re):
            span = node_span(unit.file_path, captured, matcher.capture_name)
            out.append(
                _make_discrepancy(
                    spec,
                    unit.file_path,
                    span.line,
                    span.column,
                    matcher.capture_name,
                    f"CST '@{matcher.capture_name}' matched forbidden syntax '{snippet[:80]}'.",
                )
            )
    return out


def _import_matches_forbidden(module_str: str, forbidden_list: Sequence[str]) -> str | None:
    clean = module_str.strip().strip("'\"")
    for banned in forbidden_list:
        if (
            clean == banned
            or clean.startswith(f"{banned}.")
            or clean.startswith(f"{banned}/")
            or clean.startswith(f"{banned}::")
        ):
            return banned
    return None


def _extract_py_imports(unit: SourceUnit) -> list[tuple[str, int, int]]:
    collected: list[tuple[str, int, int]] = []
    for node in ast.walk(unit.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                collected.append((alias.name, node.lineno, node.col_offset))
        elif isinstance(node, ast.ImportFrom) and node.module:
            collected.append((node.module, node.lineno, node.col_offset))
            for alias in node.names:
                collected.append((f"{node.module}.{alias.name}", node.lineno, node.col_offset))
    return collected


def _eval_import_boundary(
    spec: CustomBuildingCodeSpec,
    matcher: ImportBoundaryMatcher,
    unit: InspectedUnit,
) -> list[RawDiscrepancy]:
    if not _unit_in_scope(unit, matcher.languages, matcher.source_globs, matcher.skip_tests):
        return []
    out: list[RawDiscrepancy] = []
    if isinstance(unit, SourceUnit):
        seen_lines: set[tuple[int, str]] = set()
        for mod_name, line, col in _extract_py_imports(unit):
            hit = _import_matches_forbidden(mod_name, matcher.forbidden_imports)
            if hit is not None and (line, hit) not in seen_lines:
                seen_lines.add((line, hit))
                out.append(
                    _make_discrepancy(
                        spec,
                        unit.file_path,
                        line,
                        col,
                        mod_name,
                        f"Forbidden dependency '{hit}' imported in '{unit.file_path}'.",
                    )
                )
        return out
    for imp in unit.imports:
        hit = (
            _import_matches_forbidden(imp.raw_target, matcher.forbidden_imports)
            or _import_matches_forbidden(imp.root_pkg, matcher.forbidden_imports)
            or _import_matches_forbidden(imp.resolved_module, matcher.forbidden_imports)
        )
        if hit is not None:
            out.append(
                _make_discrepancy(
                    spec,
                    unit.file_path,
                    imp.line,
                    imp.column,
                    imp.raw_target,
                    f"Forbidden dependency '{hit}' imported in '{unit.file_path}'.",
                )
            )
    return out


def _check_callable_contract_lists(
    spec: CustomBuildingCodeSpec,
    matcher: CallableContractMatcher,
    sig: _CallableSigTarget,
) -> list[RawDiscrepancy]:
    reasons: list[str] = [
        f"Callable '{sig.qualname}' omits required decorator '{req_dec}'."
        for req_dec in matcher.required_decorators
        if req_dec not in sig.decorator_names
    ]
    present_params = {p[0] for p in sig.param_pairs}
    reasons.extend(
        f"Callable '{sig.qualname}' omits required parameter '{req_param}'."
        for req_param in matcher.required_params
        if req_param not in present_params
    )
    banned_types = set(matcher.forbidden_param_types)
    reasons.extend(
        f"Parameter '{p_name}' in '{sig.qualname}' uses forbidden type '{p_type}'."
        for p_name, p_type in sig.param_pairs
        if p_type in banned_types
    )
    return [_make_discrepancy(spec, sig.file_path, sig.line, 0, sig.qualname, r) for r in reasons]


def _annotation_type_tokens(ann: ast.expr | None) -> tuple[str, ...]:
    if ann is None:
        return ("",)
    tokens = {
        tok
        for sub in ast.walk(ann)
        if isinstance(sub, ast.Name | ast.Attribute) and (tok := dotted_expr_name(sub))
    }
    return tuple(sorted(tokens)) or (dotted_expr_name(ann),)


def _eval_py_callable_contracts(
    spec: CustomBuildingCodeSpec,
    matcher: CallableContractMatcher,
    unit: SourceUnit,
    name_re: re.Pattern[str],
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    aliases = unit.bindings.sym_aliases
    for ctx in unit.callables:
        if matcher.public_only and ctx.node.name.startswith("_"):
            continue
        if name_re.search(ctx.node.name) is None and name_re.search(ctx.qualname) is None:
            continue
        decs: set[str] = set()
        for dec in ctx.node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            raw_d = dotted_expr_name(target)
            res_d = resolve_aliased_dotted_name(target, aliases)
            decs.update({raw_d, res_d, raw_d.rsplit(".", maxsplit=1)[-1]})
        params = tuple(
            (arg.arg, t_tok)
            for arg in _all_py_args(ctx.node.args)
            if arg.arg not in {"self", "cls"}
            for t_tok in _annotation_type_tokens(arg.annotation)
        )
        sig = _CallableSigTarget(
            file_path=unit.file_path,
            qualname=ctx.qualname,
            line=ctx.node.lineno,
            decorator_names=frozenset(decs),
            param_pairs=params,
        )
        out.extend(_check_callable_contract_lists(spec, matcher, sig))
    return out


def _eval_callable_contract(
    spec: CustomBuildingCodeSpec,
    matcher: CallableContractMatcher,
    unit: InspectedUnit,
) -> list[RawDiscrepancy]:
    if not _unit_in_scope(unit, matcher.languages, matcher.source_globs, matcher.skip_tests):
        return []
    name_re = re.compile(matcher.name_regex)
    if isinstance(unit, SourceUnit):
        return _eval_py_callable_contracts(spec, matcher, unit, name_re)
    out: list[RawDiscrepancy] = []
    for fn in unit.callables:
        if matcher.public_only and not fn.is_public:
            continue
        if name_re.search(fn.name) is None and name_re.search(fn.qualname) is None:
            continue
        sig = _CallableSigTarget(
            file_path=unit.file_path,
            qualname=fn.qualname,
            line=fn.start_line,
            decorator_names=frozenset(),
            param_pairs=tuple((p.name, p.type_text) for p in fn.params),
        )
        out.extend(_check_callable_contract_lists(spec, matcher, sig))
    return out


def _collect_docstring_node_ids(tree: ast.Module) -> set[int]:
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }


def _extract_lexical_segments(
    unit: InspectedUnit, scope: LexicalMatchScope
) -> list[tuple[int, int, str]]:
    if scope == LexicalMatchScope.COMMENTS:
        if isinstance(unit, SourceUnit):
            return [(c.line, c.column, c.text) for c in unit.comments]
        root = parse_cst_root(
            _ts_grammar_for_unit(unit), unit.language, unit.file_path, unit.source
        )
        return [(c.line, c.column, c.text) for c in extract_cst_comments(root, _COMMENT_NODE_TYPES)]
    if scope == LexicalMatchScope.STRING_LITERALS:
        if isinstance(unit, SourceUnit):
            doc_ids = _collect_docstring_node_ids(unit.tree)
            return [
                (n.lineno, n.col_offset, n.value)
                for n in ast.walk(unit.tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_ids
            ]
        root = parse_cst_root(
            _ts_grammar_for_unit(unit), unit.language, unit.file_path, unit.source
        )
        return [
            (max(1, n.start_point.row + 1), max(0, n.start_point.column), node_text(n))
            for n in iter_cst_nodes(root)
            if n.type in _STRING_NODE_TYPES
        ]
    return []


def _eval_lexical_pattern(
    spec: CustomBuildingCodeSpec,
    matcher: LexicalPatternMatcher,
    unit: InspectedUnit,
) -> list[RawDiscrepancy]:
    if not _unit_in_scope(unit, matcher.languages, matcher.source_globs, matcher.skip_tests):
        return []
    compiled = re.compile(matcher.pattern)
    out: list[RawDiscrepancy] = []
    budget = LoopBudget(max_steps=_MAX_CUSTOM_MATCHES)
    if matcher.match_scope == LexicalMatchScope.SOURCE:
        for match in compiled.finditer(unit.source):
            budget.tick()
            line = unit.source.count("\n", 0, match.start()) + 1
            line_start = unit.source.rfind("\n", 0, match.start())
            col = match.start() if line_start < 0 else match.start() - line_start - 1
            out.append(
                _make_discrepancy(
                    spec,
                    unit.file_path,
                    line,
                    col,
                    "<lexical>",
                    f"Lexical pattern '{matcher.pattern}' matched '{match.group(0)[:64]}'.",
                )
            )
        return out
    for line, col, text in _extract_lexical_segments(unit, matcher.match_scope):
        found = compiled.search(text)
        if found is not None:
            budget.tick()
            out.append(
                _make_discrepancy(
                    spec,
                    unit.file_path,
                    line,
                    col,
                    f"<{matcher.match_scope.value}>",
                    f"Lexical pattern '{matcher.pattern}' matched '{found.group(0)[:64]}'.",
                )
            )
    return out


def _eval_pinned_plugin(
    spec: CustomBuildingCodeSpec,
    matcher: PinnedPythonPluginMatcher,
    unit: InspectedUnit,
    workspace_root: Path | None,
    opt_in_enabled: bool,
    allowed_pins: Mapping[str, str],
) -> list[RawDiscrepancy]:
    contained, err_reason = verify_pinned_plugin_gate(
        matcher, workspace_root, opt_in_enabled, allowed_pins
    )
    if contained is None or err_reason is not None:
        detail = err_reason or "Pinned plugin verification failed."
        return [_make_discrepancy(spec, unit.file_path, 1, 0, "<plugin-gate>", detail)]
    if matcher.skip_tests and unit.is_test_file:
        return []
    module = load_verified_plugin_module(contained.resolved_path, matcher.sha256_digest)
    fn = getattr(module, matcher.callable_name, None)
    if not callable(fn):
        detail = f"Callable '{matcher.callable_name}' missing in '{contained.relative_posix}'."
        return [_make_discrepancy(spec, unit.file_path, 1, 0, "<plugin-gate>", detail)]
    try:
        raw_items = fn(unit)
    except (
        RuntimeError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        ArithmeticError,
        OSError,
    ) as exc:
        detail = f"Pinned plugin '{contained.relative_posix}' raised {type(exc).__name__}: {exc}"
        return [_make_discrepancy(spec, unit.file_path, 1, 0, "<plugin-error>", detail)]
    if not isinstance(raw_items, Sequence):
        return []
    return [
        RawDiscrepancy(
            code_id=spec.definition.code_id,
            location=item.location,
            message=item.message,
            remediation=item.remediation or spec.definition.remediation,
        )
        for item in raw_items[:_MAX_CUSTOM_MATCHES]
        if isinstance(item, RawDiscrepancy)
    ]


@jezz_callable
def evaluate_custom_code_spec(
    spec: CustomBuildingCodeSpec,
    unit: InspectedUnit,
    *,
    workspace_root: Path | None = None,
    opt_in_plugins: bool = False,
    allowed_plugin_pins: Annotated[Mapping[IdentifierStr, CustomDigestStr], Field(max_length=128)]
    | None = None,
) -> list[RawDiscrepancy]:
    """Evaluate a single ``CustomBuildingCodeSpec`` against ``unit``."""
    matcher = spec.matcher
    if isinstance(matcher, AstCallOrAttrMatcher):
        if not _unit_in_scope(unit, matcher.languages, matcher.source_globs, matcher.skip_tests):
            return []
        if isinstance(unit, SourceUnit):
            return _eval_py_call_or_attr(spec, matcher, unit)
        return _eval_poly_call_or_attr(spec, matcher, unit)
    if isinstance(matcher, CstQueryMatcher):
        return _eval_cst_query_matcher(spec, matcher, unit)
    if isinstance(matcher, ImportBoundaryMatcher):
        return _eval_import_boundary(spec, matcher, unit)
    if isinstance(matcher, CallableContractMatcher):
        return _eval_callable_contract(spec, matcher, unit)
    if isinstance(matcher, LexicalPatternMatcher):
        return _eval_lexical_pattern(spec, matcher, unit)
    return _eval_pinned_plugin(
        spec,
        matcher,
        unit,
        workspace_root,
        opt_in_plugins,
        allowed_plugin_pins or {},
    )


@jezz_callable
def evaluate_custom_registry(
    registry: Annotated[WorkspaceCustomCodeRegistry, InstanceGuard(WorkspaceCustomCodeRegistry)],
    units: Annotated[Sequence[InspectedUnit], InstanceGuard(Sequence)],
    active_code_ids: Annotated[frozenset[IdentifierStr], InstanceGuard(frozenset)],
    *,
    workspace_root: Path | None = None,
) -> Annotated[list[RawDiscrepancy], InstanceGuard(list)]:
    """Evaluate all active custom codes in ``registry`` across ``units``."""
    if not registry.codes or not units:
        return []
    pin_map: dict[str, str] = {
        entry.module_relpath.replace("\\", "/"): entry.sha256_digest
        for entry in registry.pinned_plugins
    }
    by_id = {spec.definition.code_id: spec for spec in registry.codes}
    discrepancies: list[RawDiscrepancy] = []
    for cid in sorted(active_code_ids):
        spec = by_id.get(cid)
        if spec is None:
            continue
        for unit in units:
            discrepancies.extend(
                evaluate_custom_code_spec(
                    spec,
                    unit,
                    workspace_root=workspace_root,
                    opt_in_plugins=registry.opt_in_plugins_enabled,
                    allowed_plugin_pins=pin_map,
                )
            )
    return discrepancies


@jezz_callable
def verify_custom_code_fixtures(
    spec: CustomBuildingCodeSpec,
    *,
    workspace_root: Path | None = None,
    opt_in_plugins: bool = False,
    allowed_plugin_pins: Annotated[Mapping[IdentifierStr, CustomDigestStr], Field(max_length=128)]
    | None = None,
) -> CustomCodeVerificationReport:
    """Verify every invalid fixture triggers ``spec`` and every valid fixture passes cleanly."""

    def _run_fix(file_path: str, code: str) -> list[RawDiscrepancy]:
        return evaluate_custom_code_spec(
            spec,
            parse_any_source_unit(file_path, code),
            workspace_root=workspace_root,
            opt_in_plugins=opt_in_plugins,
            allowed_plugin_pins=allowed_plugin_pins,
        )

    missed_invalid = [
        bad.file_path
        for bad in spec.invalid_fixtures
        if not _run_fix(bad.file_path, bad.source_code)
    ]
    false_positives = [
        f"{good.file_path}:{hits[0].location.line}:{hits[0].message}"
        for good in spec.valid_fixtures
        if (hits := _run_fix(good.file_path, good.source_code))
    ]
    return CustomCodeVerificationReport(
        code_id=spec.definition.code_id,
        passed=(not missed_invalid and not false_positives),
        invalid_fixtures_checked=len(spec.invalid_fixtures),
        valid_fixtures_checked=len(spec.valid_fixtures),
        missed_invalid_fixtures=tuple(missed_invalid),
        false_positives=tuple(false_positives),
    )
