"""Canonical polyglot workspace source discovery, custom code TOML I/O, and rule onboarding."""

import functools
import re
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import date
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import Field

from jezz.codes.adapters import (
    evaluate_custom_code_spec,
    parse_any_source_unit,
    verify_custom_code_fixtures,
)
from jezz.codes.ast_utils import SourceUnit
from jezz.codes.inspector import (
    BuildingInspector,
    ManifestDependencies,
)
from jezz.codes.permits import CodePermit
from jezz.codes.polyglot_ir import (
    EcosystemManifest,
    InspectedUnit,
    PolyglotManifest,
    PolyglotUnit,
    SupportedLanguage,
    detect_language_for_path,
    is_supported_source_path,
)
from jezz.codes.taxonomy import (
    AstCallOrAttrMatcher,
    CallableContractMatcher,
    CodeOnboardingReport,
    CodeSeverity,
    CustomBuildingCodeSpec,
    CustomCodeDefinition,
    CustomCodeFixture,
    CustomCodeIdStr,
    ImportBoundaryMatcher,
    InspectionMethod,
    LexicalMatchScope,
    LexicalPatternMatcher,
    PinnedPythonPluginMatcher,
    load_workspace_custom_registry,
    parse_custom_code_toml,
)
from jezz.guards import (
    WIRE_FROZENSET_VALIDATOR,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    LoopBudget,
    SourceCodeText,
    jezz_callable,
    read_bounded_text,
)

_PRUNED_DIR_NAMES: Final[frozenset[str]] = frozenset(
    {
        "__pycache__",
        "__snapshots__",
        "venv",
        "env",
        "build",
        "dist",
        "node_modules",
        "site-packages",
        "target",
        "vendor",
        "coverage",
        "out",
        "testdata",
        "ui",
        "compile_fail",
    }
)

_PRIMARY_LAYOUT_DIRS: Final[tuple[str, ...]] = (
    "src",
    "crates",
    "packages",
    "apps",
    "cmd",
    "internal",
    "pkg",
)

_AUX_TEST_DIRS: Final[tuple[str, ...]] = ("tests", "test", "benches", "__tests__")

_TOML_CHAR_ESCAPES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "\\": "\\\\",
        '"': '\\"',
        "\n": "\\n",
        "\r": "\\r",
        "\t": "\\t",
    }
)
_BACKTICK_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"`([^`\n]{1,128})`")
_GLOB_HINT_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:`|\b)((?:src|packages|crates|apps|internal|cmd|pkg)/[A-Za-z0-9_.*?-]+(?:/[A-Za-z0-9_.*?-]+)*)(?:`|\b)"
)
_DOTTED_CALL_RE: Final[re.Pattern[str]] = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\s*(?:\(\))?"
)
_UPPER_MARKER_RE: Final[re.Pattern[str]] = re.compile(r"\b([A-Z][A-Z0-9_]{3,63})\b")
_BULLET_LINE_RE: Final[re.Pattern[str]] = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(.+?)\s*$")
_IMPORT_CLAUSE_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:never\s+import|forbid\s+import(?:ing)?|do\s+not\s+import|ban\s+import(?:ing)?|"
    r"must\s+not\s+import|shall\s+not\s+import)\s+(.+?)(?:[.;]|$)",
    re.IGNORECASE,
)
_IDENT_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"`?([A-Za-z_][A-Za-z0-9_./:-]{1,64})`?")
_STOP_WORDS: Final[frozenset[str]] = frozenset(
    {"or", "and", "in", "from", "into", "within", "inside", "outside", "modules", "files"}
)


def _is_pruned_relative_path(rel_parts: Sequence[str]) -> bool:
    for part in rel_parts[:-1]:
        if part == ".":
            continue
        if part.startswith(".") or part.endswith(".egg-info") or part in _PRUNED_DIR_NAMES:
            return True
    return False


def _resolve_scan_dirs(resolved_root: Path, target_dirs: Sequence[str]) -> tuple[str, ...]:
    if target_dirs:
        return tuple(target_dirs)
    present_primary = [
        rel
        for rel in _PRIMARY_LAYOUT_DIRS
        if ContainedPath.from_parts(resolved_root, rel).resolved_path.is_dir()
    ]
    if not present_primary:
        return (".",)
    present_aux = [
        rel
        for rel in _AUX_TEST_DIRS
        if ContainedPath.from_parts(resolved_root, rel).resolved_path.is_dir()
    ]
    root_polyglot_files = [
        entry.name
        for entry in sorted(resolved_root.iterdir())
        if entry.is_file()
        and entry.suffix.lower() in {".go", ".rs", ".ts", ".tsx"}
        and is_supported_source_path(entry.name)
    ]
    return tuple([*present_primary, *present_aux, *root_polyglot_files])


def _matches_language_filter(
    rel_posix: str,
    languages: AbstractSet[SupportedLanguage] | None,
) -> bool:
    if not is_supported_source_path(rel_posix):
        return False
    if languages is None:
        return True
    lang = detect_language_for_path(rel_posix)
    return lang is not None and lang in languages


def _is_pruned_dir_name(name: str) -> bool:
    return name.startswith(".") or name.endswith(".egg-info") or name in _PRUNED_DIR_NAMES


def _iter_dir_candidates(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    collected: list[Path] = []
    for root_p, dirnames, filenames in target.walk():
        dirnames[:] = sorted(d for d in dirnames if not _is_pruned_dir_name(d))
        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            cand = root_p.joinpath(fname)
            if cand.is_file():
                collected.append(cand)
    return collected


def _collect_source_files(
    resolved_root: Path,
    scan_dirs: Sequence[str],
    languages: AbstractSet[SupportedLanguage] | None,
) -> list[Path]:
    seen: set[Path] = set()
    ordered: list[Path] = []
    for rel_dir in scan_dirs:
        contained_dir = ContainedPath.from_parts(resolved_root, rel_dir)
        if not contained_dir.resolved_path.exists():
            continue
        for candidate in _iter_dir_candidates(contained_dir.resolved_path):
            if candidate in seen:
                continue
            rel_path = candidate.relative_to(resolved_root)
            rel_posix = rel_path.as_posix()
            if _is_pruned_relative_path(rel_path.parts):
                continue
            if _matches_language_filter(rel_posix, languages):
                seen.add(candidate)
                ordered.append(candidate)
    ordered.sort(key=lambda p: p.relative_to(resolved_root).as_posix())
    return ordered


@functools.lru_cache(maxsize=8192)
def _parse_cached_source_unit(file_path: str, source: str) -> InspectedUnit:
    return parse_any_source_unit(file_path, source)


@jezz_callable
def discover_workspace_units(
    repo_root: Path,
    *,
    target_dirs: Annotated[Sequence[IdentifierStr], Field(max_length=64)] = (),
    languages: Annotated[AbstractSet[SupportedLanguage], WIRE_FROZENSET_VALIDATOR] | None = None,
) -> tuple[InspectedUnit, ...]:
    """Discover and parse all supported source units (Python, TS, Rust, Go) under ``repo_root``."""
    resolved_root = repo_root.resolve()
    if not resolved_root.is_dir():
        msg = f"Workspace directory does not exist: '{repo_root}'."
        raise FileNotFoundError(msg)
    scan_dirs = _resolve_scan_dirs(resolved_root, target_dirs)
    units: list[InspectedUnit] = []
    for src_path in _collect_source_files(resolved_root, scan_dirs, languages):
        rel_posix = src_path.relative_to(resolved_root).as_posix()
        contained = ContainedPath.from_parts(resolved_root, rel_posix)
        source = read_bounded_text(contained)
        units.append(_parse_cached_source_unit(contained.relative_posix, source))
    return tuple(units)


@jezz_callable
def require_workspace_units(
    repo_path: Path,
    target_dirs: Annotated[Sequence[IdentifierStr], Field(max_length=64)] = (),
    *,
    languages: Annotated[AbstractSet[SupportedLanguage], WIRE_FROZENSET_VALIDATOR] | None = None,
) -> tuple[Path, tuple[InspectedUnit, ...]]:
    """Discover workspace units under ``repo_path`` or raise ``ValueError`` if empty."""
    resolved_repo = repo_path.resolve()
    units = discover_workspace_units(
        resolved_repo,
        target_dirs=target_dirs,
        languages=languages,
    )
    if not units:
        msg = (
            "Zero Python source files or polyglot units (.py, .ts, .tsx, .rs, .go) "
            f"discovered under '{repo_path}'."
        )
        raise ValueError(msg)
    return resolved_repo, units


def _extract_local_python_roots(units: Sequence[InspectedUnit]) -> set[str]:
    roots: set[str] = set()
    for unit in units:
        if not isinstance(unit, SourceUnit) or not unit.module_name or unit.is_test_file:
            continue
        top = unit.module_name.split(".", maxsplit=1)[0]
        if top.isidentifier():
            roots.add(top)
            continue
        stem = PurePosixPath(unit.file_path).stem
        if stem.isidentifier():
            roots.add(stem)
    return roots


def _extract_local_polyglot_roots(
    units: Sequence[InspectedUnit],
    language: SupportedLanguage,
) -> set[str]:
    roots: set[str] = set()
    for unit in units:
        if not isinstance(unit, PolyglotUnit) or unit.language != language or unit.is_test_file:
            continue
        if unit.module_name:
            top = unit.module_name.split(".", maxsplit=1)[0].split("/", maxsplit=1)[0]
            if top:
                roots.add(top[:256])
    return roots


def _enrich_eco(base_eco: EcosystemManifest, extra_roots: set[str]) -> EcosystemManifest:
    if not extra_roots:
        return base_eco
    return EcosystemManifest(
        runtime_roots=base_eco.runtime_roots,
        dev_roots=base_eco.dev_roots,
        workspace_roots=frozenset(base_eco.workspace_roots | extra_roots),
        module_prefix=base_eco.module_prefix,
    )


@jezz_callable
def build_workspace_inspector(
    resolved_repo: Path,
    units: Annotated[Sequence[InspectedUnit], Field(max_length=100_000)],
    *,
    allow_custom_plugins: bool | None = None,
) -> BuildingInspector:
    """Build a ``BuildingInspector`` enriched with local roots and ``.jezz/codes`` provisions."""
    base = BuildingInspector.from_workspace(
        resolved_repo,
        allow_custom_plugins=allow_custom_plugins,
    )
    local_py = _extract_local_python_roots(units)
    py_manifest = ManifestDependencies(
        runtime_roots=base.manifest.runtime_roots,
        dev_roots=base.manifest.dev_roots,
        workspace_roots=frozenset(base.manifest.workspace_roots | local_py),
        sec001_policy=base.manifest.sec001_policy,
    )
    poly_base = base.polyglot_manifest
    poly_manifest = PolyglotManifest(
        python=_enrich_eco(poly_base.python, local_py),
        typescript=_enrich_eco(
            poly_base.typescript,
            _extract_local_polyglot_roots(units, SupportedLanguage.TYPESCRIPT),
        ),
        rust=_enrich_eco(
            poly_base.rust,
            _extract_local_polyglot_roots(units, SupportedLanguage.RUST),
        ),
        go=_enrich_eco(
            poly_base.go,
            _extract_local_polyglot_roots(units, SupportedLanguage.GO),
        ),
    )
    return BuildingInspector(
        manifest=py_manifest,
        polyglot_manifest=poly_manifest,
        custom_registry=base.custom_registry,
        workspace_root=base.workspace_root,
    )


@jezz_callable
def read_contained_json(target: ContainedPath) -> SourceCodeText:
    """Read UTF-8 JSON text from ``target`` or raise ``FileNotFoundError`` if missing."""
    if not target.resolved_path.is_file():
        msg = f"File does not exist: '{target.relative_posix}'."
        raise FileNotFoundError(msg)
    return read_bounded_text(target)


@jezz_callable
def load_contained_permit(permit_target: ContainedPath | None) -> CodePermit | None:
    """Validate an optional ``CodePermit`` JSON file from ``permit_target``."""
    if permit_target is None:
        return None
    return CodePermit.model_validate_json(read_contained_json(permit_target))


@jezz_callable
def parse_optional_iso_date(raw_date: IdentifierStr | None) -> date | None:
    """Parse an optional ``YYYY-MM-DD`` ISO-8601 date string."""
    if raw_date is None:
        return None
    return date.fromisoformat(raw_date)


def _toml_quote_str(value: str) -> str:
    escaped: list[str] = []
    for ch in value:
        mapped = _TOML_CHAR_ESCAPES.get(ch)
        if mapped is not None:
            escaped.append(mapped)
            continue
        code = ord(ch)
        escaped.append(f"\\u{code:04x}" if (code < 0x20 or code == 0x7F) else ch)
    return '"' + "".join(escaped) + '"'


def _format_toml_value(raw: object) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return "true" if raw else "false"
    if isinstance(raw, int):
        return str(raw)
    if isinstance(raw, str):
        return _toml_quote_str(raw)
    if isinstance(raw, list | tuple | set | frozenset):
        items = sorted(raw, key=str) if isinstance(raw, set | frozenset) else list(raw)
        rendered = ", ".join(_toml_quote_str(str(item)) for item in items)
        return f"[{rendered}]"
    return _toml_quote_str(str(raw))


@jezz_callable
def render_custom_code_toml(spec: CustomBuildingCodeSpec) -> SourceCodeText:
    """Serialize a ``CustomBuildingCodeSpec`` into canonical, lossless TOML v1.0 text."""
    lines: list[str] = ["[definition]"]
    def_dump = spec.definition.model_dump(mode="python")
    for key, val in def_dump.items():
        formatted = _format_toml_value(val)
        if formatted is not None:
            lines.append(f"{key} = {formatted}")
    lines.extend(["", "[matcher]"])
    matcher_dump = spec.matcher.model_dump(mode="python")
    for key, val in matcher_dump.items():
        formatted = _format_toml_value(val)
        if formatted is not None:
            lines.append(f"{key} = {formatted}")
    for bad in spec.invalid_fixtures:
        lines.extend(
            [
                "",
                "[[invalid_fixtures]]",
                f"file_path = {_toml_quote_str(bad.file_path)}",
                f"source_code = {_toml_quote_str(bad.source_code)}",
            ]
        )
    for good in spec.valid_fixtures:
        lines.extend(
            [
                "",
                "[[valid_fixtures]]",
                f"file_path = {_toml_quote_str(good.file_path)}",
                f"source_code = {_toml_quote_str(good.source_code)}",
            ]
        )
    return "\n".join(lines) + "\n"


@jezz_callable
def save_custom_code_toml(
    repo_root: Path,
    spec: CustomBuildingCodeSpec,
    *,
    allow_custom_plugins: bool = False,
) -> Path:
    """Verify declarative/pinned fixtures and write ``spec`` to ``.jezz/codes/<code_id>.toml``."""
    resolved = repo_root.resolve()
    if not isinstance(spec.matcher, PinnedPythonPluginMatcher) or allow_custom_plugins:
        pins = (
            {
                p.module_relpath: p.sha256_digest
                for p in load_workspace_custom_registry(resolved).pinned_plugins
            }
            if isinstance(spec.matcher, PinnedPythonPluginMatcher)
            else None
        )
        verdict = verify_custom_code_fixtures(
            spec,
            workspace_root=resolved,
            opt_in_plugins=allow_custom_plugins,
            allowed_plugin_pins=pins,
        )
        if not verdict.passed:
            msg = (
                f"Cannot persist unverified custom code '{spec.definition.code_id}': "
                f"missed={verdict.missed_invalid_fixtures}, "
                f"false_positives={verdict.false_positives}."
            )
            raise ValueError(msg)
    slug = spec.definition.code_id.lower().replace("-", "_")
    contained = ContainedPath.from_parts(resolved, f".jezz/codes/{slug}.toml")
    contained.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    toml_payload = render_custom_code_toml(spec)
    with contained.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(toml_payload)
    return contained.resolved_path


def _extract_source_globs(prompt: str) -> tuple[str, ...]:
    globs: list[str] = []
    for m in _GLOB_HINT_RE.finditer(prompt):
        raw = m.group(1).rstrip(".,;:")
        normalized = raw if "*" in raw else f"{raw.rstrip('/')}/**"
        if normalized not in globs:
            globs.append(normalized)
    return tuple(globs)


def _sample_fixture_path_for_globs(globs: Sequence[str], suffix: str = ".py") -> str:
    if not globs:
        return f"src/app/sample{suffix}"
    first = globs[0]
    prefix = first.split("*", maxsplit=1)[0].rstrip("/") or "src/app"
    return f"{prefix}/sample{suffix}"


def _try_compile_import_rule(
    prompt: str,
    code_id: CustomCodeIdStr,
    severity: CodeSeverity,
    remediation: str | None,
) -> CustomBuildingCodeSpec | None:
    clause = _IMPORT_CLAUSE_RE.search(prompt)
    if clause is None:
        return None
    tail = clause.group(1)
    backticked = [t.strip() for t in _BACKTICK_TOKEN_RE.findall(tail) if "/" not in t]
    candidates = backticked or [
        m.group(1)
        for m in _IDENT_TOKEN_RE.finditer(tail)
        if m.group(1).lower() not in _STOP_WORDS and "/" not in m.group(1)
    ]
    forbidden = tuple(dict.fromkeys(c for c in candidates if c.replace(".", "_").isidentifier()))
    if not forbidden:
        return None
    globs = _extract_source_globs(prompt)
    bad_path = _sample_fixture_path_for_globs(globs)
    defn = CustomCodeDefinition(
        code_id=code_id,
        title=f"Forbid Import of {', '.join(forbidden[:3])}"[:160],
        normative_rule=(
            f"Governed modules SHALL NOT import forbidden dependencies ({', '.join(forbidden)})."
        )[:1024],
        hazard="Architectural boundary violation and unauthorized coupling.",
        pass_criteria=f"Zero imports of {', '.join(forbidden)} within governed scope.",
        remediation=(remediation or f"Remove {', '.join(forbidden)} imports and depend on ports.")[
            :512
        ],
        severity=severity,
        variance_permitted=(severity != CodeSeverity.LIFE_SAFETY),
        inspection_method=InspectionMethod.MODULE_GRAPH,
    )
    return CustomBuildingCodeSpec(
        definition=defn,
        matcher=ImportBoundaryMatcher(forbidden_imports=forbidden, source_globs=globs),
        invalid_fixtures=(
            CustomCodeFixture(file_path=bad_path, source_code=f"import {forbidden[0]}\n"),
        ),
        valid_fixtures=(CustomCodeFixture(file_path=bad_path, source_code="VALUE: int = 1\n"),),
    )


def _try_compile_comment_rule(
    prompt: str,
    code_id: CustomCodeIdStr,
    severity: CodeSeverity,
    remediation: str | None,
) -> CustomBuildingCodeSpec | None:
    if "comment" not in prompt.lower():
        return None
    tokens = [t.strip() for t in _BACKTICK_TOKEN_RE.findall(prompt) if len(t.strip()) >= 3]
    if not tokens:
        tokens = [
            m.group(1)
            for m in _UPPER_MARKER_RE.finditer(prompt)
            if m.group(1) not in {"SHALL", "NOT", "JBC", "PCE", "AST", "CST"}
        ]
    if not tokens:
        return None
    marker = tokens[0]
    globs = _extract_source_globs(prompt)
    fpath = _sample_fixture_path_for_globs(globs)
    defn = CustomCodeDefinition(
        code_id=code_id,
        title=f"Forbid '{marker}' Comment Markers"[:160],
        normative_rule=f"Source modules SHALL NOT retain '{marker}' markers in comments.",
        hazard="Stale migration shims or unresolved technical debt markers.",
        pass_criteria=f"Zero comment tokens matching '{marker}'.",
        remediation=(remediation or f"Resolve and delete '{marker}' comment annotations.")[:512],
        severity=severity,
        variance_permitted=(severity != CodeSeverity.LIFE_SAFETY),
        inspection_method=InspectionMethod.TOKEN_LEXICAL,
    )
    return CustomBuildingCodeSpec(
        definition=defn,
        matcher=LexicalPatternMatcher(
            pattern=re.escape(marker),
            match_scope=LexicalMatchScope.COMMENTS,
            source_globs=globs,
        ),
        invalid_fixtures=(
            CustomCodeFixture(file_path=fpath, source_code=f"# {marker} cleanup\nx: int = 1\n"),
        ),
        valid_fixtures=(CustomCodeFixture(file_path=fpath, source_code="x: int = 1\n"),),
    )


def _extract_banned_callees_from_prompt(prompt: str) -> tuple[str, ...]:
    dotted = [
        m.group(1)
        for m in _DOTTED_CALL_RE.finditer(prompt)
        if not m.group(1).endswith((".py", ".ts", ".rs", ".go", ".toml", ".json", ".md"))
    ]
    if dotted:
        return tuple(dict.fromkeys(dotted))
    lowered = prompt.lower()
    if any(k in lowered for k in ("call ", "calls ", "invoke ", "forbid ", "never use ", "ban ")):
        ticks = [
            t.strip().removesuffix("()")
            for t in _BACKTICK_TOKEN_RE.findall(prompt)
            if "/" not in t and "*" not in t
        ]
        valid = [t for t in ticks if t.replace(".", "_").isidentifier()]
        if valid:
            return tuple(dict.fromkeys(valid))
    plain_hits = [
        grp
        for m in re.finditer(
            r"(?:\bcalls?\s+to\s+([A-Za-z_][A-Za-z0-9_]*)\b|\b([A-Za-z_][A-Za-z0-9_]*)\(\))",
            prompt,
            re.IGNORECASE,
        )
        for grp in (m.group(1), m.group(2))
        if grp and grp.lower() not in _STOP_WORDS and grp.isidentifier()
    ]
    if plain_hits:
        return tuple(dict.fromkeys(plain_hits))
    return ()


def _build_callee_fixture_snippet(callee: str) -> str:
    if "." in callee:
        root = callee.split(".", maxsplit=1)[0]
        return f"import {root}\n\ndef run_bad() -> object:\n    return {callee}()\n"
    return f"def run_bad() -> object:\n    return {callee}()\n"


def _try_compile_call_rule(
    prompt: str,
    code_id: CustomCodeIdStr,
    severity: CodeSeverity,
    remediation: str | None,
) -> CustomBuildingCodeSpec | None:
    callees = _extract_banned_callees_from_prompt(prompt)
    if not callees:
        return None
    globs = _extract_source_globs(prompt)
    fpath = _sample_fixture_path_for_globs(globs)
    defn = CustomCodeDefinition(
        code_id=code_id,
        title=f"Forbid Direct '{callees[0]}' Calls"[:160],
        normative_rule=(f"Governed modules SHALL NOT invoke {', '.join(callees)} directly.")[:1024],
        hazard="Bypassed statutory gateway, timeout budget, or safety wrapper.",
        pass_criteria=f"Zero direct or aliased {', '.join(callees)} invocations.",
        remediation=(remediation or f"Replace {', '.join(callees)} with approved adapter.")[:512],
        severity=severity,
        variance_permitted=(severity != CodeSeverity.LIFE_SAFETY),
        inspection_method=InspectionMethod.AST_STATIC,
    )
    return CustomBuildingCodeSpec(
        definition=defn,
        matcher=AstCallOrAttrMatcher(banned_callees=callees, source_globs=globs),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path=fpath,
                source_code=_build_callee_fixture_snippet(callees[0]),
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(
                file_path=fpath,
                source_code="def run_good() -> int:\n    return 1\n",
            ),
        ),
    )


def _try_compile_decorator_rule(
    prompt: str,
    code_id: CustomCodeIdStr,
    severity: CodeSeverity,
    remediation: str | None,
) -> CustomBuildingCodeSpec | None:
    if "decorator" not in prompt.lower() and "@" not in prompt:
        return None
    ticks = [t.strip().lstrip("@") for t in _BACKTICK_TOKEN_RE.findall(prompt)]
    decs = tuple(d for d in ticks if d.replace(".", "_").isidentifier())
    if not decs:
        return None
    globs = _extract_source_globs(prompt)
    fpath = _sample_fixture_path_for_globs(globs)
    defn = CustomCodeDefinition(
        code_id=code_id,
        title=f"Require '@{decs[0]}' on Public Callables"[:160],
        normative_rule=f"Public callables SHALL carry the '@{decs[0]}' contract decorator.",
        hazard="Unvalidated runtime boundary parameters and outputs.",
        pass_criteria=f"Every matching public callable carries '@{decs[0]}'.",
        remediation=(remediation or f"Decorate public callables with @{decs[0]}.")[:512],
        severity=severity,
        variance_permitted=(severity != CodeSeverity.LIFE_SAFETY),
    )
    return CustomBuildingCodeSpec(
        definition=defn,
        matcher=CallableContractMatcher(
            required_decorators=decs,
            languages=frozenset({"python"}),
            source_globs=globs,
        ),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path=fpath, source_code="def pub_fn(x: int) -> int:\n    return x\n"
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(
                file_path=fpath,
                source_code=f"@{decs[0]}\ndef pub_fn(x: int) -> int:\n    return x\n",
            ),
        ),
    )


@jezz_callable
def compile_prompt_to_custom_code(
    prompt: BoundedText,
    *,
    code_id: CustomCodeIdStr = "LOC-GEN-001",
    severity: CodeSeverity = CodeSeverity.STRUCTURAL,
    remediation: BoundedText | None = None,
) -> CustomBuildingCodeSpec:
    """Compile a natural-language engineering rule prompt into a fixture-verified custom code."""
    cleaned = prompt.strip()
    compilers = (
        _try_compile_import_rule,
        _try_compile_comment_rule,
        _try_compile_decorator_rule,
        _try_compile_call_rule,
    )
    for compiler_fn in compilers:
        candidate = compiler_fn(cleaned, code_id, severity, remediation)
        if candidate is not None:
            verdict = verify_custom_code_fixtures(candidate)
            if verdict.passed:
                return candidate
    msg = (
        "Convention cannot be compiled into a deterministic AST/CST/lexical rule: "
        f"'{cleaned[:120]}'."
    )
    raise ValueError(msg)


def _normalize_onboard_prefix(raw_prefix: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", "", raw_prefix).upper()[:8]
    if not cleaned or cleaned == "JBC" or not cleaned[0].isalpha():
        return "LOC"
    return cleaned


@jezz_callable
def onboard_conventions_from_text(
    repo_root: Path,
    prose_text: SourceCodeText,
    *,
    prefix: IdentifierStr = "LOC",
    source_label: IdentifierStr = "AGENTS.md",
    write_to_workspace: bool = False,
) -> CodeOnboardingReport:
    """Extract, compile, fixture-verify, and optionally save enforceable rules from prose."""
    resolved_root = repo_root.resolve()
    clean_prefix = _normalize_onboard_prefix(prefix)
    units = discover_workspace_units(resolved_root) if resolved_root.is_dir() else ()
    compiled: list[CustomBuildingCodeSpec] = []
    written: list[str] = []
    non_mech: list[str] = []
    hit_counts: list[tuple[str, int]] = []
    seq = 1
    budget = LoopBudget(max_steps=512)
    for raw_line in prose_text.splitlines():
        match = _BULLET_LINE_RE.match(raw_line)
        if match is None:
            continue
        budget.tick()
        item_text = match.group(1).strip()
        if len(item_text) < 10:
            continue
        cid = f"{clean_prefix}-CUS-{seq:03d}"
        try:
            spec = compile_prompt_to_custom_code(item_text, code_id=cid)
        except ValueError:
            non_mech.append(item_text[:512])
            continue
        seq += 1
        compiled.append(spec)
        hits = sum(
            len(evaluate_custom_code_spec(spec, u, workspace_root=resolved_root)) for u in units
        )
        hit_counts.append((cid, hits))
        if write_to_workspace:
            saved = save_custom_code_toml(resolved_root, spec)
            written.append(saved.relative_to(resolved_root).as_posix())
    return CodeOnboardingReport(
        source_label=source_label,
        compiled_codes=tuple(compiled),
        written_paths=tuple(written),
        non_mechanical_items=tuple(non_mech),
        workspace_hit_counts=tuple(hit_counts),
    )


@jezz_callable
def onboard_conventions_from_file(
    repo_root: Path,
    conventions_relpath: IdentifierStr,
    *,
    prefix: IdentifierStr = "LOC",
    write_to_workspace: bool = False,
) -> CodeOnboardingReport:
    """Read a workspace Markdown/text conventions file and onboard mechanical rules."""
    resolved_root = repo_root.resolve()
    contained = ContainedPath.from_parts(resolved_root, conventions_relpath)
    text = read_bounded_text(contained, max_bytes=524_288)
    return onboard_conventions_from_text(
        resolved_root,
        text,
        prefix=prefix,
        source_label=contained.relative_posix,
        write_to_workspace=write_to_workspace,
    )


__all__ = [
    "build_workspace_inspector",
    "compile_prompt_to_custom_code",
    "discover_workspace_units",
    "load_contained_permit",
    "load_workspace_custom_registry",
    "onboard_conventions_from_file",
    "onboard_conventions_from_text",
    "parse_custom_code_toml",
    "parse_optional_iso_date",
    "read_contained_json",
    "render_custom_code_toml",
    "require_workspace_units",
    "save_custom_code_toml",
]
