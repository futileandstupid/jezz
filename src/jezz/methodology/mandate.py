"""Pillar 3 (PCE): Anti-Agile, anti-theatre engineering mandates and disjoint write scopes."""

import hashlib
import hmac
import json
import os
import re
import subprocess
from collections.abc import Iterable, Sequence
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Final, Self

import icontract
from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    TypeAdapter,
    field_serializer,
    model_validator,
)

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_FROZENSET_VALIDATOR,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    NonNegativeInt,
    ShortText,
    SupportedLanguage,
    is_supported_source_path,
    jezz_callable,
    read_bounded_text,
)

METHODOLOGY_NAME: Final[str] = "Permit-and-Contract Engineering"
METHODOLOGY_ACRONYM: Final[str] = "PCE"
PERMIT_HMAC_ENV_VAR: Final[str] = "JEZZ_PERMIT_HMAC_KEY"
SUPERVISOR_LOCK_ENV_VAR: Final[str] = "JEZZ_PERMIT_SUPERVISOR_LOCK"
CHARTER_RELPATH: Final[str] = ".jezz/charter.json"

_USER_STORY_THEATRE_RE: Final[re.Pattern[str]] = re.compile(
    r"\bas\s+an?\s+[^,\n]{1,60},\s*i\s+want\b",
    re.IGNORECASE,
)
_CHECKBOX_THEATRE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:^|\n)\s*[-*]\s*\[[ xX]]",
)
_AGILE_CEREMONY_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:story\s+points?|sprint\s+velocity|scrum\s+ceremony|backlog\s+grooming|"
    r"spec-driven\s+development)\b",
    re.IGNORECASE,
)
_WEASEL_MODAL_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:should|ideally|maybe|might|nice\s+to\s+have|try\s+to)\b",
    re.IGNORECASE,
)
_PYTHON_SYMBOL_RE: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:(?:\.|::)[A-Za-z_][A-Za-z0-9_]*)*$"
)
_SAFE_PACKAGE_NAME_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:"
    r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?|"
    r"@[A-Za-z0-9][A-Za-z0-9._-]{0,60}/[A-Za-z0-9][A-Za-z0-9._-]{0,60}|"
    r"[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,24}(?:/[A-Za-z0-9._-]+)+"
    r")$"
)
_SAFE_VERSION_CONSTRAINT_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:\s*(?:===|==|~=|!=|<=|>=|<|>|\^|~)?\s*[A-Za-z0-9][A-Za-z0-9._*+-]{0,63}"
    r"(?:\s*,\s*(?:===|==|~=|!=|<=|>=|<|>|\^|~)?\s*[A-Za-z0-9][A-Za-z0-9._*+-]{0,63})*\s*)?$"
)
_WINDOWS_DRIVE_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z]:")
_PEP440_OPERATOR_PREFIXES: Final[tuple[str, ...]] = ("===", "==", "~=", "!=", "<=", ">=", "<", ">")
_AUTHORIZED_MANIFEST_FILES: Final[frozenset[str]] = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "Cargo.toml",
        "Cargo.lock",
        "go.mod",
        "go.sum",
    }
)


def _validate_consult_target(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        msg = "Consultation target must be a non-empty printable string."
        raise ValueError(msg)
    low = cleaned.lower()
    if "://" in low or low.startswith(("http:", "https:", "file:", "git+")):
        msg = (
            f"Remote or URL consultation target '{cleaned}' is prohibited; "
            "BHV-06 CONSULT resolves offline local specs, docs, and package APIs."
        )
        raise ValueError(msg)
    if cleaned.startswith(("/", "\\", "~")) or _WINDOWS_DRIVE_RE.match(cleaned) is not None:
        msg = f"Consultation target '{cleaned}' must not be an absolute or host-anchored path."
        raise ValueError(msg)
    segments = cleaned.replace("\\", "/").split("/")
    if ".." in segments:
        msg = f"Path traversal blocked in consultation target '{cleaned}'."
        raise ValueError(msg)
    return cleaned


type ConsultTargetStr = Annotated[
    str,
    Field(min_length=1, max_length=256),
    AfterValidator(_validate_consult_target),
]


def _is_safe_package_token(token: str) -> bool:
    if ".." in token or token.lower().startswith(("git+", "http:", "https:", "file:", "path:")):
        return False
    return _SAFE_PACKAGE_NAME_RE.fullmatch(token) is not None


def _is_valid_import_root(import_root: str) -> bool:
    if import_root.isidentifier():
        return True
    if import_root.startswith("@") or "/" in import_root:
        return _is_safe_package_token(import_root)
    return False


def _validate_python_symbol_ref(symbol: str, *, field_label: str) -> None:
    if _PYTHON_SYMBOL_RE.fullmatch(symbol) is None:
        msg = (
            f"{field_label} '{symbol}' must be a valid Python identifier or polyglot qualified "
            "symbol (e.g. 'test_quota', 'pkg.mod.ClassName', or 'ledger::Escrow::settle'), "
            "never a file path or 'file.py:symbol'."
        )
        raise ValueError(msg)


class PcePhase(StrEnum):
    """Five statutory phases of Permit-and-Contract Engineering (PCE)."""

    MANDATE = "mandate"
    PERMIT = "permit"
    CONTRACT = "contract"
    CONSTRUCTION = "construction"
    OCCUPANCY = "occupancy"


class DependencyScope(StrEnum):
    """Manifest dependency group targeted by ``BHV-13 PROVISION``."""

    RUNTIME = "runtime"
    DEV = "dev"


class DependencyRequirement(BaseModel):
    """Permit-checked polyglot dependency declaration authorized for ``BHV-13 PROVISION``."""

    model_config = STRICT_FROZEN_CONFIG

    package: Annotated[str, Field(min_length=1, max_length=128)]
    version_constraint: Annotated[str, Field(max_length=128)] = ""
    scope: DependencyScope = DependencyScope.RUNTIME
    import_root: Annotated[str, Field(max_length=128)] = ""
    ecosystem: SupportedLanguage | None = None

    @model_validator(mode="after")
    def _validate_requirement_spec(self) -> Self:
        if not _is_safe_package_token(self.package):
            msg = (
                f"Invalid package name '{self.package}'; must be a pure PEP 508, npm, Cargo, or "
                "Go module identifier without flags, traversal, URLs, or shell metacharacters."
            )
            raise ValueError(msg)
        if _SAFE_VERSION_CONSTRAINT_RE.fullmatch(self.version_constraint) is None:
            msg = (
                f"Invalid version_constraint '{self.version_constraint}' for '{self.package}'; "
                "use safe PEP 440 or semver constraints (e.g. '>=2.0,<3.0', '^3.23.0', 'v5.1.0')."
            )
            raise ValueError(msg)
        if self.import_root and not _is_valid_import_root(self.import_root):
            msg = f"import_root '{self.import_root}' must be a valid module or package root."
            raise ValueError(msg)
        return self

    @jezz_callable
    def infer_ecosystem(
        self,
        fallback: SupportedLanguage = SupportedLanguage.PYTHON,
    ) -> SupportedLanguage:
        """Return explicit ``ecosystem`` or infer Go/npm from unambiguous package syntax."""
        if self.ecosystem is not None:
            return self.ecosystem
        if self.package.startswith("@"):
            return SupportedLanguage.TYPESCRIPT
        if "/" in self.package and "." in self.package.split("/", maxsplit=1)[0]:
            return SupportedLanguage.GO
        return fallback

    @jezz_callable
    def pep508_spec(self) -> IdentifierStr:
        """Render the normalized dependency specifier string."""
        compact_ver = "".join(self.version_constraint.split())
        if not compact_ver:
            return self.package
        if compact_ver.startswith(_PEP440_OPERATOR_PREFIXES):
            return f"{self.package}{compact_ver}"
        return f"{self.package}@{compact_ver}"

    @jezz_callable
    def ecosystem_spec(self, ecosystem: IdentifierStr = "python") -> IdentifierStr:
        """Render ecosystem-native CLI install specifier for Python, TypeScript, Rust, or Go."""
        compact_ver = "".join(self.version_constraint.split())
        eco = (str(self.ecosystem) if self.ecosystem is not None else ecosystem).strip().lower()
        if eco == "python":
            if not compact_ver or compact_ver.startswith(_PEP440_OPERATOR_PREFIXES):
                return f"{self.package}{compact_ver}"
            cleaned = compact_ver.lstrip("^~v")
            return f"{self.package}>={cleaned}"
        if eco == "go":
            ver_tag = compact_ver.lstrip("=^~") if compact_ver else "latest"
            if ver_tag != "latest" and not ver_tag.startswith("v"):
                ver_tag = f"v{ver_tag}"
            return f"{self.package}@{ver_tag}"
        if not compact_ver:
            return self.package
        return f"{self.package}@{compact_ver.lstrip('=')}"

    @jezz_callable
    def effective_import_root(self) -> IdentifierStr:
        """Return explicit ``import_root`` or normalized ecosystem import root."""
        if self.import_root:
            return self.import_root
        if self.package.startswith("@types/"):
            return self.package.removeprefix("@types/")
        if self.package.startswith("@") or "/" in self.package:
            return self.package
        return re.sub(r"[-.]+", "_", self.package).lower()


@jezz_callable
def validate_engineering_prose(text: ShortText, *, field_label: IdentifierStr) -> None:
    """Reject Agile persona user stories, ceremony jargon, and Markdown checkbox theatre."""
    if _USER_STORY_THEATRE_RE.search(text) is not None:
        msg = (
            f"{field_label} contains Agile persona user-story theatre ('As a ..., I want ...'); "
            "state an objective system constraint instead."
        )
        raise ValueError(msg)
    if _CHECKBOX_THEATRE_RE.search(text) is not None:
        msg = (
            f"{field_label} contains Markdown checkbox theatre ('- [ ]'); "
            "task topology belongs in a verified BehaviorGraph."
        )
        raise ValueError(msg)
    if _AGILE_CEREMONY_RE.search(text) is not None:
        msg = f"{field_label} references prohibited Agile/SDD ceremony terminology."
        raise ValueError(msg)


class DomainInvariant(BaseModel):
    """Falsifiable domain obligation bound directly to a compiled AST verification symbol."""

    model_config = STRICT_FROZEN_CONFIG

    invariant_id: Annotated[
        str,
        Field(min_length=7, max_length=16, pattern=r"^INV-[0-9]{3,6}$"),
    ]
    statement: ShortText
    verification_symbol: IdentifierStr

    @model_validator(mode="after")
    def _enforce_falsifiable_wording(self) -> Self:
        validate_engineering_prose(self.statement, field_label=f"Invariant {self.invariant_id}")
        _validate_python_symbol_ref(
            self.verification_symbol,
            field_label=f"Invariant {self.invariant_id} verification_symbol",
        )
        if _WEASEL_MODAL_RE.search(self.statement) is not None:
            msg = (
                f"Invariant '{self.invariant_id}' uses non-normative weasel wording "
                "(should/might/ideally); state a strict falsifiable condition."
            )
            raise ValueError(msg)
        return self


class ModuleWriteScope(BaseModel):
    """Disjoint file-ownership envelope, contract surface, and upstream DAG dependencies."""

    model_config = STRICT_FROZEN_CONFIG

    scope_id: IdentifierStr
    owned_files: Annotated[
        frozenset[IdentifierStr],
        WIRE_FROZENSET_VALIDATOR,
        Field(min_length=1, max_length=256),
    ]
    contract_symbols: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=128),
    ]
    depends_on: Annotated[
        frozenset[IdentifierStr],
        WIRE_FROZENSET_VALIDATOR,
        Field(max_length=64),
    ] = frozenset()

    @field_serializer("owned_files", "depends_on", when_used="json")
    def _serialize_sorted_scope_sets(self, value: frozenset[str]) -> list[str]:
        return sorted(value)

    @model_validator(mode="after")
    def _enforce_valid_contract_symbols(self) -> Self:
        if self.scope_id in self.depends_on:
            msg = f"ModuleWriteScope '{self.scope_id}' cannot declare self-dependency."
            raise ValueError(msg)
        for sym in self.contract_symbols:
            _validate_python_symbol_ref(
                sym,
                field_label=f"ModuleWriteScope '{self.scope_id}' contract_symbol",
            )
        return self


def _verify_disjoint_scopes(scopes: tuple[ModuleWriteScope, ...]) -> None:
    seen_ids: set[str] = set()
    claimed_files: dict[str, str] = {}
    for scope in scopes:
        if scope.scope_id in seen_ids:
            msg = f"Duplicate ModuleWriteScope id '{scope.scope_id}'."
            raise ValueError(msg)
        seen_ids.add(scope.scope_id)
        for file_path in sorted(scope.owned_files):
            prior_owner = claimed_files.get(file_path)
            if prior_owner is not None:
                msg = (
                    f"Write-scope collision on '{file_path}' between '{prior_owner}' "
                    f"and '{scope.scope_id}'."
                )
                raise ValueError(msg)
            claimed_files[file_path] = scope.scope_id


def _verify_scope_dependency_targets(scopes: tuple[ModuleWriteScope, ...]) -> None:
    known_ids = {s.scope_id for s in scopes}
    for scope in scopes:
        missing = sorted(scope.depends_on - known_ids)
        if missing:
            msg = f"ModuleWriteScope '{scope.scope_id}' depends_on unknown scope_id(s): {missing}."
            raise ValueError(msg)


@icontract.ensure(lambda scopes, result: sum(len(wave) for wave in result) == len(scopes))
@jezz_callable
def compute_scope_execution_waves(
    scopes: Annotated[Sequence[ModuleWriteScope], Field(min_length=1, max_length=64)],
) -> Annotated[tuple[tuple[ModuleWriteScope, ...], ...], Field(min_length=1, max_length=64)]:
    """Partition ``scopes`` into acyclic topological execution waves via Kahn peeling."""
    scope_tuple = tuple(scopes)
    _verify_disjoint_scopes(scope_tuple)
    _verify_scope_dependency_targets(scope_tuple)

    completed: set[str] = set()
    remaining: list[ModuleWriteScope] = list(scope_tuple)
    waves: list[tuple[ModuleWriteScope, ...]] = []
    budget = LoopBudget(max_steps=len(scope_tuple) + 2)

    while remaining:
        budget.tick()
        ready = tuple(s for s in remaining if s.depends_on <= completed)
        if not ready:
            stalled = [s.scope_id for s in remaining]
            msg = f"Cyclic ModuleWriteScope dependency graph detected across scopes: {stalled}."
            raise ValueError(msg)
        waves.append(ready)
        completed |= {s.scope_id for s in ready}
        remaining = [s for s in remaining if s.scope_id not in completed]

    return tuple(waves)


def _verify_unique_dependencies(deps: Sequence[DependencyRequirement], mandate_id: str) -> None:
    seen: set[tuple[SupportedLanguage | None, str, DependencyScope]] = set()
    for dep in deps:
        key = (dep.ecosystem, dep.package.lower(), dep.scope)
        if key in seen:
            msg = (
                f"Duplicate DependencyRequirement '{dep.package}' ({dep.scope}) in '{mandate_id}'."
            )
            raise ValueError(msg)
        seen.add(key)


class EngineeringMandate(BaseModel):
    """Phase I PCE artifact replacing prose PRDs, user stories, and tasks.md checklists."""

    model_config = STRICT_FROZEN_CONFIG

    mandate_id: Annotated[
        str,
        Field(min_length=5, max_length=64, pattern=r"^MND-[A-Za-z0-9_-]+$"),
    ]
    title: ShortText
    objective: ShortText
    invariants: Annotated[
        tuple[DomainInvariant, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=128),
    ]
    write_scopes: Annotated[
        tuple[ModuleWriteScope, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=64),
    ]
    required_dependencies: Annotated[
        tuple[DependencyRequirement, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    consultation_targets: Annotated[
        tuple[ConsultTargetStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    out_of_scope: Annotated[
        tuple[ShortText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    open_ambiguities: Annotated[
        tuple[ShortText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()

    @model_validator(mode="after")
    def _enforce_mandate_integrity(self) -> Self:
        validate_engineering_prose(self.title, field_label="Mandate.title")
        validate_engineering_prose(self.objective, field_label="Mandate.objective")

        seen_invariants: set[str] = set()
        for inv in self.invariants:
            if inv.invariant_id in seen_invariants:
                msg = f"Duplicate invariant_id '{inv.invariant_id}' in '{self.mandate_id}'."
                raise ValueError(msg)
            seen_invariants.add(inv.invariant_id)

        _verify_unique_dependencies(self.required_dependencies, self.mandate_id)
        compute_scope_execution_waves(self.write_scopes)
        return self

    @property
    def requires_elicitation(self) -> bool:
        """Return True iff unresolved ambiguities require halting at BHV-02 ELICIT."""
        return len(self.open_ambiguities) > 0

    @jezz_callable
    def authorized_files(self) -> frozenset[IdentifierStr]:
        """Return the union of all file paths authorized for mutation across write scopes."""
        combined: set[str] = set()
        for scope in self.write_scopes:
            combined |= set(scope.owned_files)
        return frozenset(combined)

    @jezz_callable
    def authorized_manifest_files(self) -> frozenset[IdentifierStr]:
        """Return manifest/lockfile paths authorized when ``required_dependencies`` is non-empty."""
        if not self.required_dependencies:
            return frozenset()
        return _AUTHORIZED_MANIFEST_FILES

    @jezz_callable
    def execution_waves(
        self,
    ) -> Annotated[tuple[tuple[ModuleWriteScope, ...], ...], Field(min_length=1, max_length=64)]:
        """Return the validated topological execution waves across ``self.write_scopes``."""
        return compute_scope_execution_waves(self.write_scopes)


ACTIVE_WORK_PERMIT_RELPATH: Final[str] = ".jezz/active_permit.json"
_HEX40_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{40}$")

type ImplDigestPair = Annotated[
    tuple[IdentifierStr, IdentifierStr],
    WIRE_TUPLE_VALIDATOR,
]
type ImplDigestPairs = Annotated[
    tuple[ImplDigestPair, ...],
    WIRE_TUPLE_VALIDATOR,
    Field(max_length=256),
]
type Sha256DigestStr = Annotated[
    str,
    Field(min_length=71, max_length=71, pattern=r"^sha256:[0-9a-f]{64}$"),
]
type PermitSealStr = Annotated[
    str,
    Field(min_length=71, max_length=76, pattern=r"^(?:hmac-)?sha256:[0-9a-f]{64}$"),
]
type HookWireJson = Annotated[str, Field(min_length=2, max_length=4_194_304)]

_RAW_HOOK_MAP_ADAPTER: Final[TypeAdapter[dict[BoundedText, object]]] = TypeAdapter(
    dict[BoundedText, object]
)


class StopHookDecisionKind(StrEnum):
    """Statutory decision emitted by an Antigravity ``Stop`` lifecycle hook."""

    ALLOW = "allow"
    CONTINUE = "continue"


class PreToolDecisionKind(StrEnum):
    """Statutory decision emitted by an Antigravity ``PreToolUse`` lifecycle hook."""

    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"
    FORCE_ASK = "force_ask"


class PreToolEnforcementMode(StrEnum):
    """Configured failure disposition when ``PreToolUse`` detects an unpermitted edit."""

    DENY = "deny"
    ASK = "ask"


class StopHookInput(BaseModel):
    """Canonical JBC-verified representation of an Antigravity ``Stop`` hook payload."""

    model_config = STRICT_FROZEN_CONFIG

    termination_reason: Annotated[str, Field(max_length=128)] = "NO_TOOL_CALL"
    execution_num: NonNegativeInt = 0
    continuation_active: bool = False
    workspace_paths: Annotated[
        tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=64)
    ] = ()
    cwd: BoundedText | None = None


@jezz_callable
def parse_stop_hook_json(raw_json: HookWireJson) -> StopHookInput:
    """Project an Antigravity camelCase ``Stop`` JSON payload into a strict ``StopHookInput``."""
    decoded = _RAW_HOOK_MAP_ADAPTER.validate_json(raw_json)
    projected: dict[str, object] = {}
    key_map = (
        ("terminationReason", "termination_reason"),
        ("termination_reason", "termination_reason"),
        ("executionNum", "execution_num"),
        ("execution_num", "execution_num"),
        ("continuationActive", "continuation_active"),
        ("continuation_active", "continuation_active"),
        ("workspacePaths", "workspace_paths"),
        ("workspace_paths", "workspace_paths"),
        ("cwd", "cwd"),
    )
    for wire_key, field_name in key_map:
        if wire_key in decoded and field_name not in projected:
            projected[field_name] = decoded[wire_key]
    return StopHookInput.model_validate(projected)


class StopHookConfig(BaseModel):
    """Configuration governing ``jezz hook stop`` statutory enforcement."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_override: Path | None = None
    max_continuations: Annotated[int, Field(ge=1, le=10)] = 3
    require_jezz_marker: bool = False
    permit_path: Path | None = None
    as_of: IdentifierStr | None = None


class StopHookOutput(BaseModel):
    """Antigravity ``Stop`` hook stdout payload."""

    model_config = STRICT_FROZEN_CONFIG

    decision: StopHookDecisionKind
    reason: BoundedText | None = None

    @model_validator(mode="after")
    def _enforce_continue_reason(self) -> Self:
        if self.decision == StopHookDecisionKind.CONTINUE and not (
            self.reason and self.reason.strip()
        ):
            msg = "StopHookOutput with decision='continue' requires a non-empty reason."
            raise ValueError(msg)
        return self

    @jezz_callable
    def to_wire_json(self) -> BoundedText:
        """Serialize the hook decision to Antigravity's expected stdout JSON contract."""
        if self.reason is None:
            return json.dumps({"decision": str(self.decision)})
        return json.dumps({"decision": str(self.decision), "reason": self.reason})


class PreToolHookInput(BaseModel):
    """Canonical representation of an Antigravity ``PreToolUse`` hook stdin payload."""

    model_config = STRICT_FROZEN_CONFIG

    tool_name: IdentifierStr
    tool_args_json: BoundedText = "{}"
    extracted_targets: Annotated[
        tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=256)
    ] = ()
    command_line: BoundedText = ""
    args_truncated: bool = False
    conversation_id: BoundedText = ""
    step_idx: NonNegativeInt = 0
    workspace_paths: Annotated[
        tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=64)
    ] = ()
    cwd: BoundedText | None = None


class PreToolHookConfig(BaseModel):
    """Configuration governing ``jezz hook pre-tool`` PCE WorkPermit enforcement."""

    model_config = STRICT_FROZEN_CONFIG

    workspace_override: Path | None = None
    mode: PreToolEnforcementMode = PreToolEnforcementMode.DENY
    require_jezz_marker: bool = True
    permit_open_decision: PreToolDecisionKind | None = None


class PreToolHookOutput(BaseModel):
    """Antigravity ``PreToolUse`` hook stdout payload."""

    model_config = STRICT_FROZEN_CONFIG

    decision: PreToolDecisionKind
    reason: BoundedText | None = None

    @jezz_callable
    def to_wire_json(self) -> BoundedText:
        """Serialize the ``PreToolUse`` decision to Antigravity's stdout JSON contract."""
        if self.reason is None:
            return json.dumps({"decision": str(self.decision)})
        return json.dumps({"decision": str(self.decision), "reason": self.reason})


class WorkPermitPhase(StrEnum):
    """Stateful execution phase of an active workspace ``ActiveWorkPermit``."""

    INSTRUMENT_RED = "instrument_red"
    SYNTHESIZE_GREEN = "synthesize_green"


def _canonical_sha256(payload: object) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def _canonical_permit_seal(payload: object) -> PermitSealStr:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    hmac_key = os.environ.get(PERMIT_HMAC_ENV_VAR, "").strip()
    if hmac_key:
        digest = hmac.new(hmac_key.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        return f"hmac-sha256:{digest}"
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def _is_test_relpath(rel_path: str) -> bool:
    posix = PurePosixPath(rel_path.strip("/"))
    dir_parts = tuple(s.lower() for s in posix.parts[:-1])
    if any(seg in {"tests", "__tests__"} for seg in dir_parts):
        return True
    if dir_parts and dir_parts[0] in {"test", "benches"}:
        return True
    if dir_parts and dir_parts[0] in {"src", "cmd", "internal", "pkg"}:
        return False
    low = posix.name.lower()
    if low.startswith("test_") or low.endswith(("_test.py", "_test.go", "_test.rs")):
        return True
    return ".test." in low or ".spec." in low


@jezz_callable
def partition_permit_paths(
    paths: Annotated[Iterable[IdentifierStr], InstanceGuard(Iterable)],
) -> tuple[frozenset[IdentifierStr], frozenset[IdentifierStr]]:
    """Partition repository-relative paths into disjoint ``(test_files, impl_files)`` sets."""
    tests: set[str] = set()
    impls: set[str] = set()
    for raw in paths:
        norm = raw.strip().strip("/")
        if norm:
            (tests if _is_test_relpath(norm) else impls).add(norm)
    return frozenset(tests), frozenset(impls)


class WorkPermitSealSpec(BaseModel):
    """Canonical field bundle hashed by ``compute_work_permit_seal``."""

    model_config = STRICT_FROZEN_CONFIG

    permit_id: IdentifierStr
    mandate: EngineeringMandate
    head_sha: IdentifierStr
    conversation_id: BoundedText = ""
    phase: WorkPermitPhase = WorkPermitPhase.INSTRUMENT_RED
    require_red_first: bool = True
    test_files: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=256)
    ] = frozenset()
    impl_files: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=256)
    ] = frozenset()
    preexisting_dirty_paths: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=512)
    ] = frozenset()
    baseline_impl_digests: ImplDigestPairs = ()
    red_attestation_digest: BoundedText = ""
    lot_line_disposition: IdentifierStr = "in_package"


def _canonical_mandate_json(mandate: EngineeringMandate) -> dict[str, object]:
    raw = mandate.model_dump(mode="json")
    scopes = raw.get("write_scopes")
    if isinstance(scopes, list):
        for sc in scopes:
            if isinstance(sc, dict):
                if isinstance(sc.get("owned_files"), list):
                    sc["owned_files"] = sorted(str(x) for x in sc["owned_files"])
                if isinstance(sc.get("depends_on"), list):
                    sc["depends_on"] = sorted(str(x) for x in sc["depends_on"])
    return raw


@jezz_callable
def compute_work_permit_seal(spec: WorkPermitSealSpec) -> PermitSealStr:
    """Compute SHA-256 integrity hash (or HMAC-SHA256 seal when JEZZ_PERMIT_HMAC_KEY is set)."""
    return _canonical_permit_seal(
        {
            "permit_id": spec.permit_id,
            "mandate": _canonical_mandate_json(spec.mandate),
            "head_sha": spec.head_sha,
            "conversation_id": spec.conversation_id,
            "phase": str(spec.phase),
            "require_red_first": spec.require_red_first,
            "test_files": sorted(spec.test_files),
            "impl_files": sorted(spec.impl_files),
            "preexisting_dirty_paths": sorted(spec.preexisting_dirty_paths),
            "baseline_impl_digests": [list(item) for item in sorted(spec.baseline_impl_digests)],
            "red_attestation_digest": spec.red_attestation_digest,
            "lot_line_disposition": spec.lot_line_disposition,
        }
    )


def _validate_red_first_constraints(
    require_red_first: bool,
    phase: WorkPermitPhase,
    test_files: frozenset[str],
    impl_files: frozenset[str],
    red_digest: str,
) -> None:
    prod_impls = sorted(rel for rel in impl_files if is_supported_source_path(rel))
    if not require_red_first and prod_impls:
        msg = (
            "ActiveWorkPermit forbids require_red_first=False when impl_files contains "
            f"production source modules {prod_impls[:5]}; RED test attestation is mandatory."
        )
        raise ValueError(msg)
    if require_red_first and not test_files:
        msg = "ActiveWorkPermit with require_red_first=True requires non-empty test_files."
        raise ValueError(msg)
    if (
        require_red_first
        and phase == WorkPermitPhase.SYNTHESIZE_GREEN
        and not red_digest.startswith("sha256:")
    ):
        msg = (
            "ActiveWorkPermit cannot enter SYNTHESIZE_GREEN with require_red_first=True "
            "without a sha256 red_attestation_digest."
        )
        raise ValueError(msg)


class ActiveWorkPermit(BaseModel):
    """Integrity-hashed (or HMAC-sealed) Phase II-IV permit governing workspace mutations."""

    model_config = STRICT_FROZEN_CONFIG

    permit_id: Annotated[str, Field(min_length=5, max_length=80, pattern=r"^PRM-[A-Za-z0-9_-]+$")]
    mandate: EngineeringMandate
    head_sha: IdentifierStr
    conversation_id: BoundedText = ""
    phase: WorkPermitPhase = WorkPermitPhase.INSTRUMENT_RED
    require_red_first: bool = True
    test_files: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=256)
    ] = frozenset()
    impl_files: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=256)
    ] = frozenset()
    preexisting_dirty_paths: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=512)
    ] = frozenset()
    baseline_impl_digests: ImplDigestPairs = ()
    red_attestation_digest: BoundedText = ""
    lot_line_disposition: IdentifierStr = "in_package"
    permit_seal: PermitSealStr

    @model_validator(mode="after")
    def _verify_permit_invariants(self) -> Self:
        if self.test_files & self.impl_files:
            msg = "ActiveWorkPermit test_files and impl_files must be pairwise disjoint."
            raise ValueError(msg)
        exp_tests, exp_impls = partition_permit_paths(self.mandate.authorized_files())
        if self.test_files != exp_tests or self.impl_files != exp_impls:
            msg = "ActiveWorkPermit (test_files, impl_files) does not match mandate write_scopes."
            raise ValueError(msg)
        _validate_red_first_constraints(
            self.require_red_first,
            self.phase,
            self.test_files,
            self.impl_files,
            self.red_attestation_digest,
        )
        expected = compute_work_permit_seal(
            WorkPermitSealSpec(
                permit_id=self.permit_id,
                mandate=self.mandate,
                head_sha=self.head_sha,
                conversation_id=self.conversation_id,
                phase=self.phase,
                require_red_first=self.require_red_first,
                test_files=self.test_files,
                impl_files=self.impl_files,
                preexisting_dirty_paths=self.preexisting_dirty_paths,
                baseline_impl_digests=self.baseline_impl_digests,
                red_attestation_digest=self.red_attestation_digest,
                lot_line_disposition=self.lot_line_disposition,
            )
        )
        if not hmac.compare_digest(self.permit_seal, expected):
            msg = (
                f"ActiveWorkPermit seal mismatch: got '{self.permit_seal}', expected '{expected}'."
            )
            raise ValueError(msg)
        return self

    @jezz_callable
    def all_authorized_paths(self) -> frozenset[IdentifierStr]:
        """Return all repository-relative paths authorized by this permit."""
        return (
            self.test_files
            | self.impl_files
            | self.mandate.authorized_files()
            | self.mandate.authorized_manifest_files()
        )


class PermitStatusReport(BaseModel):
    """Snapshot of the workspace's active ``ActiveWorkPermit`` and Git ``HEAD`` alignment."""

    model_config = STRICT_FROZEN_CONFIG

    has_active_permit: bool
    current_head_sha: IdentifierStr
    head_matches: bool
    permit: ActiveWorkPermit | None = None


@jezz_callable
def compute_permit_receipt_seal(
    permit_id: IdentifierStr,
    mandate_id: IdentifierStr,
    head_sha: IdentifierStr,
    red_digest: BoundedText,
    green_digest: IdentifierStr,
    artifact_digest: IdentifierStr,
) -> Sha256DigestStr:
    """Compute canonical SHA-256 tamper-evidence seal for a ``PermitSealReceipt``."""
    return _canonical_sha256(
        {
            "permit_id": permit_id,
            "mandate_id": mandate_id,
            "head_sha": head_sha,
            "red": red_digest,
            "green": green_digest,
            "art": artifact_digest,
        }
    )


class PermitSealReceipt(BaseModel):
    """Tamper-evident Phase V receipt archived to ``.jezz/dossiers/<permit_id>.json``."""

    model_config = STRICT_FROZEN_CONFIG

    permit_id: IdentifierStr
    mandate_id: IdentifierStr
    head_sha: IdentifierStr
    red_attestation_digest: BoundedText
    green_test_digest: Sha256DigestStr
    artifact_digest: Sha256DigestStr
    dossier_relpath: IdentifierStr
    contract_obligations_checked: NonNegativeInt
    sealed_at_iso: IdentifierStr
    receipt_seal: Sha256DigestStr

    @model_validator(mode="after")
    def _verify_receipt_seal(self) -> Self:
        expected = compute_permit_receipt_seal(
            self.permit_id,
            self.mandate_id,
            self.head_sha,
            self.red_attestation_digest,
            self.green_test_digest,
            self.artifact_digest,
        )
        if self.receipt_seal != expected:
            msg = (
                f"PermitSealReceipt seal mismatch: got '{self.receipt_seal}', "
                f"expected '{expected}'."
            )
            raise ValueError(msg)
        return self


@jezz_callable
def resolve_git_head_sha(repo_root: Path) -> IdentifierStr:
    """Resolve 40-char Git ``HEAD`` SHA for ``repo_root``, or ``'UNBORN_HEAD'`` when absent."""
    proc = subprocess.run(
        ("git", "-C", str(repo_root.resolve()), "rev-parse", "--verify", "HEAD"),
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    candidate = proc.stdout.strip().lower()
    if proc.returncode == 0 and _HEX40_RE.fullmatch(candidate) is not None:
        return candidate
    return "UNBORN_HEAD"


@jezz_callable
def load_active_work_permit(repo_root: Path) -> ActiveWorkPermit | None:
    """Load and verify the integrity seal of ``.jezz/active_permit.json`` if present."""
    target = ContainedPath.from_parts(repo_root.resolve(), ACTIVE_WORK_PERMIT_RELPATH)
    if not target.resolved_path.is_file():
        return None
    return ActiveWorkPermit.model_validate_json(read_bounded_text(target, max_bytes=524_288))


@jezz_callable
def save_active_work_permit(repo_root: Path, permit: ActiveWorkPermit) -> ContainedPath:
    """Persist ``permit`` atomically to ``.jezz/active_permit.json``."""
    resolved = repo_root.resolve()
    target = ContainedPath.from_parts(resolved, ACTIVE_WORK_PERMIT_RELPATH)
    target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_target = ContainedPath.from_parts(
        resolved, f"{ACTIVE_WORK_PERMIT_RELPATH}.tmp.{os.getpid()}"
    )
    payload = (permit.model_dump_json(indent=2) + "\n").encode("utf-8")
    with tmp_target.resolved_path.open("wb") as fh:
        fh.write(payload)
    os.replace(tmp_target.resolved_path, target.resolved_path)
    return target


@jezz_callable
def clear_active_work_permit(repo_root: Path) -> bool:
    """Remove ``.jezz/active_permit.json`` when present, returning True iff removed."""
    target = ContainedPath.from_parts(repo_root.resolve(), ACTIVE_WORK_PERMIT_RELPATH)
    if not target.resolved_path.is_file():
        return False
    target.resolved_path.unlink()
    return True
