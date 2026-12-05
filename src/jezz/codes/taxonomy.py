"""Pillar 2: Statutory schema, hazard triggers, custom building codes, and standards lineage."""

import functools
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import tomllib
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from types import ModuleType
from typing import Annotated, Final, Literal, Self

import tree_sitter as ts
import tree_sitter_go
import tree_sitter_rust
import tree_sitter_typescript
from pydantic import AfterValidator, BaseModel, Field, model_validator

from jezz.behaviors.taxonomy import BehaviorKind
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_FROZENSET_VALIDATOR,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    BudgetExceededError,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    NonNegativeInt,
    SourceCodeText,
    jezz_callable,
    read_bounded_text,
)

_MAX_PLUGIN_BYTES: Final[int] = 262_144

_NORMATIVE_MODAL_PATTERN: Final[re.Pattern[str]] = re.compile(r"\bSHALL(?:\s+NOT)?\b")
CUSTOM_CODE_ID_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^(?!JBC-)[A-Z][A-Z0-9]{1,9}-[A-Z0-9]{2,8}-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2})\Z"
)


def _reject_jbc_prefix(raw_id: str) -> str:
    if raw_id.startswith("JBC-"):
        msg = f"Custom building code ID '{raw_id}' must not shadow statutory 'JBC-' prefix."
        raise ValueError(msg)
    return raw_id


_REJECT_JBC_VALIDATOR: Final[AfterValidator] = AfterValidator(_reject_jbc_prefix)

type CustomCodeIdStr = Annotated[
    str,
    Field(
        min_length=7,
        max_length=24,
        pattern=r"^[A-Z][A-Z0-9]{1,9}-[A-Z0-9]{2,8}-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2})$",
    ),
    _REJECT_JBC_VALIDATOR,
]
type CustomLanguageName = Literal["python", "typescript", "rust", "go"]
type CstLanguageName = Literal["typescript", "rust", "go"]
type CustomDigestStr = Annotated[
    str,
    Field(min_length=71, max_length=71, pattern=r"^sha256:[0-9a-f]{64}$"),
]

ALL_CUSTOM_LANGUAGES: Final[frozenset[CustomLanguageName]] = frozenset(
    {"python", "typescript", "rust", "go"}
)

ALLOWED_ENFORCEMENT_BEHAVIORS: Final[frozenset[BehaviorKind]] = frozenset(
    {
        BehaviorKind.VERIFY_STATIC,
        BehaviorKind.VERIFY_DYNAMIC,
        BehaviorKind.CERTIFY,
    }
)


@jezz_callable
def is_valid_custom_code_id(code_id: IdentifierStr) -> bool:
    """Return True iff ``code_id`` matches a non-``JBC-*`` custom building code identifier."""
    return CUSTOM_CODE_ID_PATTERN.match(code_id) is not None


_NESTED_QUANTIFIER_RE: Final[re.Pattern[str]] = re.compile(r"\([^()]*[+*?][^()]*\)[+*?{]")


def _compile_checked_regex(raw_pattern: str, field_label: str) -> re.Pattern[str]:
    if _NESTED_QUANTIFIER_RE.search(raw_pattern) is not None:
        msg = f"Nested quantifier (ReDoS hazard) disallowed in {field_label}: '{raw_pattern}'."
        raise ValueError(msg)
    try:
        return re.compile(raw_pattern)
    except re.error as exc:
        msg = f"Invalid regular expression in {field_label}: {exc}"
        raise ValueError(msg) from exc


class CodeArticle(StrEnum):
    """Top-level statutory divisions (Articles) of the Jezz Software Building Code (JBC)."""

    DBC = "DBC"  # Article I: Design by Contract, Signature Breakers & Bounded Domains
    FLT = "FLT"  # Article II: Fault Isolation, Termination & Resource Envelopes
    SEC = "SEC"  # Article III: Trust Boundaries, Ingress/Egress & Sink Containment
    COG = "COG"  # Article IV: Complexity, Dispatch Tables & Class Duty Isolation
    OBS = "OBS"  # Article V: Observability, State Hygiene & Determinism
    VRF = "VRF"  # Article VI: Anti-Theatre Verification, Grounding & Watchdog Attestation


class CodeSeverity(StrEnum):
    """Statutory hazard classification for a BuildingCode provision.

    Every severity blocks issuance of a Certificate of Occupancy unless waived by an
    authority-signed CodeVariance; ``LIFE_SAFETY`` provisions forbid variances entirely.
    """

    LIFE_SAFETY = "life_safety"
    STRUCTURAL = "structural"
    WORKMANSHIP = "workmanship"


class CodeTrigger(StrEnum):
    """Occupancy and hazard conditions that bind BuildingCodes to a work scope."""

    UNIVERSAL = "universal"
    CONSTRAINED_DOMAIN = "constrained_domain"
    EXTERNAL_BOUNDARY = "external_boundary"
    SENSITIVE_CONTEXT = "sensitive_context"
    VERIFICATION_SUITE = "verification_suite"


class InspectionMethod(StrEnum):
    """Deterministic verification mechanism used by the BuildingInspector."""

    AST_STATIC = "ast_static"
    MODULE_GRAPH = "module_graph"
    TOKEN_LEXICAL = "token_lexical"
    GATE_ATTESTATION = "gate_attestation"


class CodeOrigin(StrEnum):
    """Provenance distinguishing established human-era standards from net-new agentic codes."""

    ESTABLISHED_STANDARD = "established_standard"
    EXTENDED_HYBRID = "extended_hybrid"
    NET_NEW_AGENTIC = "net_new_agentic"


class StandardBody(StrEnum):
    """External engineering standards bodies and canonical software safety lineages."""

    ISO_IEC_25010 = "ISO/IEC 25010"
    IEEE_1016 = "IEEE 1016"
    IEEE_29148 = "IEEE 29148"
    MEYER_DBC = "Design by Contract (Meyer)"
    NASA_JPL_P10 = "NASA JPL Power of 10"
    MITRE_CWE = "MITRE CWE"
    SEI_CERT = "SEI CERT"
    OWASP_ASVS = "OWASP ASVS"
    OWASP_API_TOP_10 = "OWASP API Security Top 10"
    SONAR_COMPLEXITY = "Sonar Cognitive Complexity"
    PARNAS_MODULARITY = "Parnas Modularity"
    MCCONNELL_DISPATCH = "McConnell Table-Driven Methods"
    CHIDAMBER_KEMERER = "Chidamber & Kemerer OO Metrics"
    HITZ_MONTAZERI_LCOM4 = "Hitz & Montazeri LCOM4"
    JEZZ_AGENTIC = "Jezz Agentic Safety"


class StandardReference(BaseModel):
    """Explicit normative lineage anchor with optional verified verbatim primary-source quote."""

    model_config = STRICT_FROZEN_CONFIG

    body: StandardBody
    clause: Annotated[str, Field(min_length=2, max_length=128)]
    summary: Annotated[str, Field(min_length=10, max_length=512)]
    quote: Annotated[str, Field(min_length=10, max_length=2048)] | None = None
    source_url: Annotated[str, Field(min_length=8, max_length=512)] | None = None


def _validate_origin_references(
    code_id: str,
    origin: CodeOrigin,
    refs: tuple[StandardReference, ...],
) -> None:
    """Verify that standard_refs match the declared CodeOrigin provenance."""
    bodies = {ref.body for ref in refs}
    if origin == CodeOrigin.NET_NEW_AGENTIC and StandardBody.JEZZ_AGENTIC not in bodies:
        msg = f"{code_id} is NET_NEW_AGENTIC and must include a JEZZ_AGENTIC reference."
        raise ValueError(msg)
    if origin != CodeOrigin.NET_NEW_AGENTIC and bodies == {StandardBody.JEZZ_AGENTIC}:
        msg = f"{code_id} ({origin}) must cite at least one external standard body."
        raise ValueError(msg)


class BuildingCode(BaseModel):
    """A single enforceable provision in the Jezz Software Building Code (JBC)."""

    model_config = STRICT_FROZEN_CONFIG

    code_id: Annotated[
        str,
        Field(
            min_length=11,
            max_length=11,
            pattern=r"^JBC-(?:DBC|FLT|SEC|COG|OBS|VRF)-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2})$",
        ),
    ]
    article: CodeArticle
    title: Annotated[str, Field(min_length=10, max_length=160)]
    normative_rule: Annotated[str, Field(min_length=30, max_length=1024)]
    hazard: Annotated[str, Field(min_length=20, max_length=1024)]
    pass_criteria: Annotated[str, Field(min_length=20, max_length=1024)]
    severity: CodeSeverity
    variance_permitted: bool
    triggers: Annotated[frozenset[CodeTrigger], Field(min_length=1, max_length=5)]
    enforced_at: Annotated[frozenset[BehaviorKind], Field(min_length=1, max_length=3)]
    inspection_method: InspectionMethod
    origin: CodeOrigin
    standard_refs: Annotated[tuple[StandardReference, ...], Field(min_length=1, max_length=8)]

    @model_validator(mode="after")
    def _enforce_statutory_invariants(self) -> Self:
        article_prefix = self.code_id.split("-")[1]
        if article_prefix != self.article.value:
            msg = f"Code ID '{self.code_id}' prefix mismatches article '{self.article}'."
            raise ValueError(msg)

        if _NORMATIVE_MODAL_PATTERN.search(self.normative_rule) is None:
            msg = f"{self.code_id} normative_rule must use statutory 'SHALL' or 'SHALL NOT'."
            raise ValueError(msg)

        if not (self.enforced_at <= ALLOWED_ENFORCEMENT_BEHAVIORS):
            msg = (
                f"{self.code_id} enforced_at must be a subset of "
                f"{sorted(ALLOWED_ENFORCEMENT_BEHAVIORS)}."
            )
            raise ValueError(msg)

        if self.severity == CodeSeverity.LIFE_SAFETY and self.variance_permitted:
            msg = f"{self.code_id} is LIFE_SAFETY; variances are strictly prohibited."
            raise ValueError(msg)

        _validate_origin_references(self.code_id, self.origin, self.standard_refs)
        return self


class LexicalMatchScope(StrEnum):
    """Lexical region scanned by ``LexicalPatternMatcher``."""

    SOURCE = "source"
    COMMENTS = "comments"
    STRING_LITERALS = "string_literals"


class CustomCodeDefinition(BaseModel):
    """Statutory metadata for a user-defined workspace building code (``.jezz/codes/*.toml``)."""

    model_config = STRICT_FROZEN_CONFIG

    code_id: CustomCodeIdStr
    title: Annotated[str, Field(min_length=8, max_length=160)]
    normative_rule: Annotated[str, Field(min_length=20, max_length=1024)]
    hazard: Annotated[str, Field(min_length=12, max_length=1024)]
    pass_criteria: Annotated[str, Field(min_length=12, max_length=1024)]
    remediation: Annotated[str, Field(min_length=8, max_length=512)]
    severity: CodeSeverity = CodeSeverity.STRUCTURAL
    variance_permitted: bool = True
    triggers: Annotated[
        frozenset[CodeTrigger],
        WIRE_FROZENSET_VALIDATOR,
        Field(min_length=1, max_length=5),
    ] = frozenset({CodeTrigger.UNIVERSAL})
    inspection_method: InspectionMethod = InspectionMethod.AST_STATIC

    @model_validator(mode="after")
    def _validate_custom_definition(self) -> Self:
        if _NORMATIVE_MODAL_PATTERN.search(self.normative_rule) is None:
            msg = f"{self.code_id} normative_rule must use statutory 'SHALL' or 'SHALL NOT'."
            raise ValueError(msg)
        if self.severity == CodeSeverity.LIFE_SAFETY and self.variance_permitted:
            msg = f"{self.code_id} is LIFE_SAFETY; variances are strictly prohibited."
            raise ValueError(msg)
        if self.inspection_method == InspectionMethod.GATE_ATTESTATION:
            msg = f"{self.code_id} custom codes must use static AST, graph, or lexical inspection."
            raise ValueError(msg)
        return self


class AstCallOrAttrMatcher(BaseModel):
    """Declarative matcher forbidding specified callees, member attributes, or type annotations."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["ast_call_or_attr"] = "ast_call_or_attr"
    banned_callees: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    banned_attributes: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    banned_type_names: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    languages: Annotated[
        frozenset[CustomLanguageName],
        WIRE_FROZENSET_VALIDATOR,
        Field(min_length=1, max_length=4),
    ] = ALL_CUSTOM_LANGUAGES
    source_globs: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    skip_tests: bool = True

    @model_validator(mode="after")
    def _require_non_empty_targets(self) -> Self:
        if not (self.banned_callees or self.banned_attributes or self.banned_type_names):
            msg = (
                "AstCallOrAttrMatcher requires banned_callees, banned_attributes, "
                "or banned_type_names."
            )
            raise ValueError(msg)
        return self


class CstQueryMatcher(BaseModel):
    """Declarative ``tree-sitter`` S-expression query matcher over TypeScript, Rust, or Go."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["cst_query"] = "cst_query"
    language: CstLanguageName
    query_sexp: Annotated[str, Field(min_length=3, max_length=4096)]
    capture_name: Annotated[
        str,
        Field(min_length=1, max_length=64, pattern=r"^[A-Za-z_][A-Za-z0-9_.]*$"),
    ]
    must_match_regex: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    must_not_match_regex: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    source_globs: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    skip_tests: bool = True

    @model_validator(mode="after")
    def _validate_capture_regexes(self) -> Self:
        if self.must_match_regex is not None:
            _compile_checked_regex(self.must_match_regex, "must_match_regex")
        if self.must_not_match_regex is not None:
            _compile_checked_regex(self.must_not_match_regex, "must_not_match_regex")
        grammar = (
            ts.Language(tree_sitter_typescript.language_tsx())
            if self.language == "typescript"
            else (
                ts.Language(tree_sitter_rust.language())
                if self.language == "rust"
                else ts.Language(tree_sitter_go.language())
            )
        )
        try:
            compiled_query = ts.Query(grammar, self.query_sexp)
        except ts.QueryError as exc:
            msg = f"Invalid tree-sitter query_sexp for '{self.language}': {exc}"
            raise ValueError(msg) from exc
        present_captures = tuple(
            compiled_query.capture_name(idx) for idx in range(compiled_query.capture_count)
        )
        if self.capture_name not in present_captures:
            msg = (
                f"CstQueryMatcher capture_name '@{self.capture_name}' is absent from query_sexp "
                f"(captures: {present_captures})."
            )
            raise ValueError(msg)
        return self


class ImportBoundaryMatcher(BaseModel):
    """Declarative architectural layer matcher forbidding imports within matching source globs."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["import_boundary"] = "import_boundary"
    forbidden_imports: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=128),
    ]
    source_globs: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    languages: Annotated[
        frozenset[CustomLanguageName],
        WIRE_FROZENSET_VALIDATOR,
        Field(min_length=1, max_length=4),
    ] = ALL_CUSTOM_LANGUAGES
    skip_tests: bool = True


class CallableContractMatcher(BaseModel):
    """Declarative signature/decorator matcher across public or regex-matched callables."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["callable_contract"] = "callable_contract"
    name_regex: Annotated[str, Field(min_length=1, max_length=256)] = ".*"
    public_only: bool = True
    required_decorators: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    required_params: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    forbidden_param_types: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    source_globs: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    languages: Annotated[
        frozenset[CustomLanguageName],
        WIRE_FROZENSET_VALIDATOR,
        Field(min_length=1, max_length=4),
    ] = ALL_CUSTOM_LANGUAGES
    skip_tests: bool = True

    @model_validator(mode="after")
    def _validate_callable_constraints(self) -> Self:
        _compile_checked_regex(self.name_regex, "name_regex")
        if not (self.required_decorators or self.required_params or self.forbidden_param_types):
            msg = (
                "CallableContractMatcher requires required_decorators, required_params, "
                "or forbidden_param_types."
            )
            raise ValueError(msg)
        return self


class LexicalPatternMatcher(BaseModel):
    """Declarative regular-expression matcher scoped to source text, comments, or literals."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["lexical_pattern"] = "lexical_pattern"
    pattern: Annotated[str, Field(min_length=1, max_length=512)]
    match_scope: LexicalMatchScope = LexicalMatchScope.SOURCE
    source_globs: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    languages: Annotated[
        frozenset[CustomLanguageName],
        WIRE_FROZENSET_VALIDATOR,
        Field(min_length=1, max_length=4),
    ] = ALL_CUSTOM_LANGUAGES
    skip_tests: bool = True

    @model_validator(mode="after")
    def _validate_non_empty_pattern(self) -> Self:
        compiled = _compile_checked_regex(self.pattern, "pattern")
        if compiled.search("") is not None:
            msg = f"LexicalPatternMatcher pattern '{self.pattern}' must not match empty strings."
            raise ValueError(msg)
        return self


class PinnedPythonPluginMatcher(BaseModel):
    """Opt-in SHA-256-pinned Python rule plugin matcher."""

    model_config = STRICT_FROZEN_CONFIG

    kind: Literal["pinned_python_plugin"] = "pinned_python_plugin"
    module_relpath: IdentifierStr
    callable_name: Annotated[
        str,
        Field(min_length=1, max_length=128, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$"),
    ]
    sha256_digest: CustomDigestStr
    skip_tests: bool = True

    @model_validator(mode="after")
    def _validate_plugin_relpath(self) -> Self:
        norm = self.module_relpath.replace("\\", "/")
        if norm.startswith("/") or ".." in norm.split("/") or not norm.endswith(".py"):
            msg = (
                f"PinnedPythonPluginMatcher module_relpath '{self.module_relpath}' must be a "
                "workspace-relative '.py' path without '..' segments."
            )
            raise ValueError(msg)
        return self


type CustomRuleMatcher = Annotated[
    AstCallOrAttrMatcher
    | CstQueryMatcher
    | ImportBoundaryMatcher
    | CallableContractMatcher
    | LexicalPatternMatcher
    | PinnedPythonPluginMatcher,
    Field(discriminator="kind"),
]


class CustomCodeFixture(BaseModel):
    """Embedded invalid or valid source snippet proving custom code non-vacuity."""

    model_config = STRICT_FROZEN_CONFIG

    file_path: IdentifierStr
    source_code: SourceCodeText


class CustomBuildingCodeSpec(BaseModel):
    """Complete user-defined building code specification with mandatory test fixtures."""

    model_config = STRICT_FROZEN_CONFIG

    definition: CustomCodeDefinition
    matcher: CustomRuleMatcher
    invalid_fixtures: Annotated[
        tuple[CustomCodeFixture, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]
    valid_fixtures: Annotated[
        tuple[CustomCodeFixture, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]


class PinnedPluginAllowEntry(BaseModel):
    """Workspace allowlist entry pinning a custom Python rule plugin to its SHA-256 digest."""

    model_config = STRICT_FROZEN_CONFIG

    module_relpath: IdentifierStr
    sha256_digest: CustomDigestStr

    @model_validator(mode="after")
    def _validate_allow_relpath(self) -> Self:
        norm = self.module_relpath.replace("\\", "/")
        if norm.startswith("/") or ".." in norm.split("/") or not norm.endswith(".py"):
            msg = (
                f"PinnedPluginAllowEntry module_relpath '{self.module_relpath}' must be a "
                "workspace-relative '.py' path without '..' segments."
            )
            raise ValueError(msg)
        return self


class WorkspaceCustomCodeRegistry(BaseModel):
    """Validated collection of workspace custom codes and SHA-256 plugin pins."""

    model_config = STRICT_FROZEN_CONFIG

    codes: Annotated[
        tuple[CustomBuildingCodeSpec, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=256),
    ] = ()
    opt_in_plugins_enabled: bool = False
    pinned_plugins: Annotated[
        tuple[PinnedPluginAllowEntry, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()

    @model_validator(mode="after")
    def _enforce_unique_code_ids(self) -> Self:
        seen: set[str] = set()
        for spec in self.codes:
            cid = spec.definition.code_id
            if cid in seen:
                msg = f"Duplicate custom building code ID '{cid}' in WorkspaceCustomCodeRegistry."
                raise ValueError(msg)
            seen.add(cid)
        return self


class CustomCodeVerificationReport(BaseModel):
    """Fixture verification verdict proving custom code non-vacuity and zero false positives."""

    model_config = STRICT_FROZEN_CONFIG

    code_id: CustomCodeIdStr
    passed: bool
    invalid_fixtures_checked: NonNegativeInt
    valid_fixtures_checked: NonNegativeInt
    missed_invalid_fixtures: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    false_positives: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()


class CodeOnboardingReport(BaseModel):
    """Summary of prose convention onboarding into verified ``.jezz/codes/*.toml`` provisions."""

    model_config = STRICT_FROZEN_CONFIG

    source_label: IdentifierStr
    compiled_codes: Annotated[
        tuple[CustomBuildingCodeSpec, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    written_paths: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    non_mechanical_items: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=256),
    ] = ()
    workspace_hit_counts: Annotated[
        tuple[tuple[CustomCodeIdStr, NonNegativeInt], ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()


def _read_bounded_plugin_bytes(plugin_path: Path) -> bytes:
    resolved = plugin_path.resolve()
    contained = ContainedPath.from_parts(resolved.parent, resolved.name)
    with contained.resolved_path.open("rb") as fh:
        raw = fh.read(_MAX_PLUGIN_BYTES + 1)
    if len(raw) > _MAX_PLUGIN_BYTES:
        msg = f"Plugin '{contained.relative_posix}' exceeds {_MAX_PLUGIN_BYTES}-byte limit."
        raise BudgetExceededError(msg)
    return raw


@jezz_callable
def compute_plugin_sha256(plugin_path: Path) -> CustomDigestStr:
    """Compute canonical ``sha256:<hex>`` digest over a bounded custom plugin Python file."""
    raw = _read_bounded_plugin_bytes(plugin_path)
    return "sha256:" + hashlib.sha256(raw).hexdigest()


class _VerifiedBytesLoader(importlib.machinery.SourceFileLoader):
    """In-memory SourceFileLoader preventing TOCTOU re-reads after SHA-256 verification."""

    def __init__(self, fullname: str, path: str, verified_bytes: bytes) -> None:
        super().__init__(fullname, path)
        self._verified_bytes = verified_bytes

    @jezz_callable
    def get_data(self, path: BoundedText) -> bytes:
        _ = path
        return self._verified_bytes


@functools.lru_cache(maxsize=64)
def _load_cached_plugin_module(
    resolved_file_str: str,
    verified_digest: str,
    raw_bytes: bytes,
) -> ModuleType:
    mod_name = f"_jezz_custom_plugin_{verified_digest[-16:]}"
    loader = _VerifiedBytesLoader(mod_name, resolved_file_str, raw_bytes)
    spec_obj = importlib.util.spec_from_loader(mod_name, loader)
    if spec_obj is None or spec_obj.loader is None:
        msg = f"Unable to create import spec for pinned plugin '{resolved_file_str}'."
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec_obj)
    spec_obj.loader.exec_module(module)
    return module


@jezz_callable
def load_verified_plugin_module(
    plugin_path: Path,
    verified_digest: CustomDigestStr,
) -> Annotated[ModuleType, InstanceGuard(ModuleType)]:
    """Import a verified custom plugin Python module from SHA-256-checked memory bytes."""
    raw_bytes = _read_bounded_plugin_bytes(plugin_path)
    actual_digest = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    if actual_digest != verified_digest:
        msg = (
            f"Pinned Python plugin '{plugin_path.name}' SHA256 mismatch on load "
            f"(actual {actual_digest}, expected {verified_digest})."
        )
        raise ValueError(msg)
    return _load_cached_plugin_module(str(plugin_path.resolve()), verified_digest, raw_bytes)


@jezz_callable
def verify_pinned_plugin_gate(
    matcher: PinnedPythonPluginMatcher,
    workspace_root: Path | None,
    opt_in_enabled: bool,
    allowed_pins: Annotated[Mapping[IdentifierStr, CustomDigestStr], Field(max_length=128)],
) -> tuple[ContainedPath | None, BoundedText | None]:
    """Validate opt-in status, path containment, and dual SHA-256 pin before plugin import."""
    if not opt_in_enabled:
        return None, (
            f"Pinned Python plugin '{matcher.module_relpath}' blocked: custom plugins require "
            "explicit opt-in (--allow-custom-plugins or JEZZ_ALLOW_CUSTOM_PLUGINS=1)."
        )
    if workspace_root is None:
        return None, f"Pinned Python plugin '{matcher.module_relpath}' requires a workspace_root."
    contained = ContainedPath.from_parts(workspace_root, matcher.module_relpath)
    if not contained.resolved_path.is_file():
        return None, f"Pinned Python plugin '{contained.relative_posix}' does not exist."
    pinned_digest = allowed_pins.get(contained.relative_posix)
    if pinned_digest is None:
        return None, (
            f"Pinned Python plugin '{contained.relative_posix}' is not listed in "
            "[tool.jezz.custom_plugins.pins]."
        )
    actual_digest = compute_plugin_sha256(contained.resolved_path)
    if actual_digest != matcher.sha256_digest or actual_digest != pinned_digest:
        return None, (
            f"Pinned Python plugin '{contained.relative_posix}' SHA256 mismatch "
            f"(actual {actual_digest}, expected {matcher.sha256_digest})."
        )
    return contained, None


@jezz_callable
def parse_custom_code_toml(toml_text: SourceCodeText) -> CustomBuildingCodeSpec:
    """Parse a TOML-encoded ``CustomBuildingCodeSpec`` document."""
    return CustomBuildingCodeSpec.model_validate_json(json.dumps(tomllib.loads(toml_text)))


def _extract_plugin_pins_table(raw_data: dict[str, object]) -> list[PinnedPluginAllowEntry]:
    tool = raw_data.get("tool")
    jezz_tbl = tool.get("jezz") if isinstance(tool, dict) else None
    plug_tbl = (
        jezz_tbl.get("custom_plugins")
        if isinstance(jezz_tbl, dict)
        else raw_data.get("custom_plugins")
    )
    pins_tbl = plug_tbl.get("pins") if isinstance(plug_tbl, dict) else None
    if not isinstance(pins_tbl, dict):
        return []
    return [
        PinnedPluginAllowEntry(module_relpath=k, sha256_digest=v)
        for k, v in sorted(pins_tbl.items())
        if isinstance(k, str) and isinstance(v, str)
    ]


def _load_workspace_plugin_pins(resolved_root: Path) -> tuple[PinnedPluginAllowEntry, ...]:
    entries: list[PinnedPluginAllowEntry] = []
    for cfg_name in ("pyproject.toml", "jezz.toml"):
        cfg_contained = ContainedPath.from_parts(resolved_root, cfg_name)
        if cfg_contained.resolved_path.is_file():
            data = tomllib.loads(read_bounded_text(cfg_contained, max_bytes=524_288))
            entries.extend(_extract_plugin_pins_table(data))
    return tuple(entries)


@jezz_callable
def load_workspace_custom_registry(
    repo_root: Path,
    *,
    allow_custom_plugins: bool | None = None,
) -> WorkspaceCustomCodeRegistry:
    """Load user-defined ``.jezz/codes/*.toml`` (and ``*.json``) provisions under ``repo_root``."""
    resolved_root = repo_root.resolve()
    opt_in = (
        allow_custom_plugins
        if allow_custom_plugins is not None
        else os.environ.get("JEZZ_ALLOW_CUSTOM_PLUGINS", "").strip().lower() in {"1", "true", "yes"}
    )
    pins = _load_workspace_plugin_pins(resolved_root)
    codes_dir = ContainedPath.from_parts(resolved_root, ".jezz/codes")
    if not codes_dir.resolved_path.is_dir():
        return WorkspaceCustomCodeRegistry(opt_in_plugins_enabled=opt_in, pinned_plugins=pins)
    specs: list[CustomBuildingCodeSpec] = []
    for entry in sorted(codes_dir.resolved_path.iterdir()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        rel_posix = entry.relative_to(resolved_root).as_posix()
        contained = ContainedPath.from_parts(resolved_root, rel_posix)
        text = read_bounded_text(contained, max_bytes=524_288)
        if entry.suffix.lower() == ".toml":
            specs.append(parse_custom_code_toml(text))
        elif entry.suffix.lower() == ".json":
            specs.append(CustomBuildingCodeSpec.model_validate_json(text))
    return WorkspaceCustomCodeRegistry(
        codes=tuple(specs),
        opt_in_plugins_enabled=opt_in,
        pinned_plugins=pins,
    )
