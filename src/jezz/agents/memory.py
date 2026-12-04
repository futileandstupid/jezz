"""Workspace memory (``.jezz/memory.json``), 3-tier telemetry spool, and self-healing recipes."""

import hashlib
import json
import os
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final, Self

import icontract
import platformdirs
from pydantic import BaseModel, Field, model_validator

from jezz.agents.env_introspect import inspect_polyglot_package_api
from jezz.agents.schemas import (
    CuratedMemoryDigest,
    SealedMandateMemoryEntry,
    WorkspaceMemoryLedger,
)
from jezz.behaviors.runtime import AgentExecutionState
from jezz.codes.codebook import CODE_BOOK
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.codes.taxonomy import is_valid_custom_code_id
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
    ShortText,
    SourceCodeText,
    jezz_callable,
    read_bounded_text,
)
from jezz.methodology.mandate import ConsultTargetStr, EngineeringMandate

WORKSPACE_MEMORY_REL_PATH: Final[str] = ".jezz/memory.json"
WORKSPACE_LEARNINGS_REL_PATH: Final[str] = ".jezz/learnings.json"
_MAX_SPOOL_EVENTS: Final[int] = 1_500

_CREDENTIAL_SCRUB_RE: Final[re.Pattern[str]] = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[^\r\n]*|"
    r"github_pat_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"sk-[A-Za-z0-9_-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|"
    r"xox[baprs]-[A-Za-z0-9-]{16,}|(?:hf|npm)_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9_-]{20,}|"
    r"Bearer\s+[A-Za-z0-9._+/=-]{16,}|"
    r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/@'\"<>]+:[^\s/@'\"<>]+@[^\s'\"<>]+|"
    r"(?:op|pass|env)://[^\s'\"<>]+",
    re.DOTALL,
)
_HOST_ABS_PATH_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:/(?:private/tmp|private/var|var/folders|var/tmp|Users|home|root|"
    r"Volumes|opt|etc|mnt|tmp)/[^\s'\":;,<>)\]]+|"
    r"[A-Za-z]:[\\/][^\s'\":;,<>)\]]+)"
)
_NORMALIZE_DIGITS_RE: Final[re.Pattern[str]] = re.compile(r"\b\d+\b")

_CONSULT_ECOSYSTEM_PREFIXES: Final[Mapping[str, SupportedLanguage]] = MappingProxyType(
    {
        "py": SupportedLanguage.PYTHON,
        "python": SupportedLanguage.PYTHON,
        "npm": SupportedLanguage.TYPESCRIPT,
        "ts": SupportedLanguage.TYPESCRIPT,
        "crate": SupportedLanguage.RUST,
        "rust": SupportedLanguage.RUST,
        "go": SupportedLanguage.GO,
    }
)


class TelemetryEventKind(StrEnum):
    """Canonical runtime friction and orchestrator observation categories."""

    HOOK_PRETOOL_DENY = "hook_pretool_deny"
    HOOK_STOP_BLOCK = "hook_stop_block"
    MODEL_RETRY = "model_retry"
    GUARD_BREAKER_TRIP = "guard_breaker_trip"
    RED_TAG_REVERT = "red_tag_revert"
    Z3_COUNTEREXAMPLE = "z3_counterexample"
    SUBAGENT_PROMPT_DRIFT = "subagent_prompt_drift"
    INSPECTOR_FALSE_POSITIVE = "inspector_false_positive"
    INSPECTOR_BLIND_SPOT = "inspector_blind_spot"
    IDIOM_RECIPE = "idiom_recipe"


class LearningCategory(StrEnum):
    """Curated Tier-2 workspace learning classifications."""

    PROMPT_RECIPE = "prompt_recipe"
    SUBAGENT_BRIEF_GUARDRAIL = "subagent_brief_guardrail"
    FALSE_POSITIVE_CANDIDATE = "false_positive_candidate"
    BLIND_SPOT_CODE_CANDIDATE = "blind_spot_code_candidate"
    CONSTRUCT_PITFALL = "construct_pitfall"


_EVENT_TO_LEARNING_CATEGORY: Final[Mapping[TelemetryEventKind, LearningCategory]] = (
    MappingProxyType(
        {
            TelemetryEventKind.SUBAGENT_PROMPT_DRIFT: LearningCategory.SUBAGENT_BRIEF_GUARDRAIL,
            TelemetryEventKind.INSPECTOR_FALSE_POSITIVE: LearningCategory.FALSE_POSITIVE_CANDIDATE,
            TelemetryEventKind.INSPECTOR_BLIND_SPOT: LearningCategory.BLIND_SPOT_CODE_CANDIDATE,
            TelemetryEventKind.IDIOM_RECIPE: LearningCategory.PROMPT_RECIPE,
        }
    )
)


class OrchestratorObservationInput(BaseModel):
    """Cohesive coordinator observation payload for Tier-1/Tier-2 telemetry capture."""

    model_config = STRICT_FROZEN_CONFIG

    kind: TelemetryEventKind
    summary: SourceCodeText
    remediation_hint: SourceCodeText = ""
    code_ids: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    subagent_role: IdentifierStr | None = None


class TelemetryEvent(BaseModel):
    """Sanitized Tier-1 telemetry event captured in the machine-local JSONL spool."""

    model_config = STRICT_FROZEN_CONFIG

    event_id: IdentifierStr
    timestamp_utc: IdentifierStr
    kind: TelemetryEventKind
    summary: BoundedText
    remediation_hint: BoundedText = ""
    code_ids: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    subagent_role: IdentifierStr | None = None
    file_relpath: IdentifierStr | None = None
    occurrence_fingerprint: Annotated[str, Field(min_length=16, max_length=64)]


class LearningEntry(BaseModel):
    """Curated Tier-2 self-healing recipe persisted in ``.jezz/learnings.json``."""

    model_config = STRICT_FROZEN_CONFIG

    learning_id: IdentifierStr
    category: LearningCategory
    title: ShortText
    trigger_codes: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=32),
    ] = ()
    subagent_role: IdentifierStr | None = None
    recipe: BoundedText
    evidence_count: PositiveInt = 1
    source_fingerprints: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()


class WorkspaceLearningLedger(BaseModel):
    """Repo-committed curated self-healing ledger (``.jezz/learnings.json``)."""

    model_config = STRICT_FROZEN_CONFIG

    schema_version: IdentifierStr = "1.0"
    entries: Annotated[
        tuple[LearningEntry, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=256),
    ] = ()


class TriageReport(BaseModel):
    """Clustered telemetry triage report summarizing recurring friction patterns."""

    model_config = STRICT_FROZEN_CONFIG

    total_raw_events: NonNegativeInt
    unique_clusters: NonNegativeInt
    candidate_learnings: Annotated[
        tuple[LearningEntry, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    promoted_count: NonNegativeInt = 0


def _compute_bundle_digest(
    schema_version: str,
    generated_at_utc: str,
    learnings: Sequence[LearningEntry],
    proposed_codes: Sequence[str],
) -> str:
    raw = json.dumps(
        {
            "schema_version": schema_version,
            "generated_at_utc": generated_at_utc,
            "sanitized_learnings": [item.model_dump(mode="json") for item in learnings],
            "proposed_custom_codes": list(proposed_codes),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


class ImprovementCandidateBundle(BaseModel):
    """Tier-3 sanitized upstream improvement bundle sealed by SHA-256 digest."""

    model_config = STRICT_FROZEN_CONFIG

    schema_version: IdentifierStr = "1.0"
    generated_at_utc: IdentifierStr
    sanitized_learnings: Annotated[
        tuple[LearningEntry, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    proposed_custom_codes: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=64),
    ] = ()
    bundle_digest: Annotated[
        str,
        Field(min_length=71, max_length=71, pattern=r"^sha256:[0-9a-f]{64}$"),
    ]

    @model_validator(mode="after")
    def _verify_bundle_digest(self) -> Self:
        expected = _compute_bundle_digest(
            self.schema_version,
            self.generated_at_utc,
            self.sanitized_learnings,
            self.proposed_custom_codes,
        )
        if self.bundle_digest != expected:
            msg = (
                f"ImprovementCandidateBundle digest mismatch: got '{self.bundle_digest}', "
                f"expected '{expected}'."
            )
            raise ValueError(msg)
        return self


def _dedupe_bounded_strings(
    items: Sequence[str],
    *,
    max_items: int,
    max_len: int = 1024,
) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in items:
        cleaned = raw.strip()[:max_len]
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return tuple(ordered[-max_items:])


@jezz_callable
def load_workspace_memory(repo_root: Path) -> WorkspaceMemoryLedger:
    """Load ``.jezz/memory.json`` from ``repo_root``, returning an empty ledger when absent."""
    target = ContainedPath.from_parts(repo_root.resolve(), WORKSPACE_MEMORY_REL_PATH)
    if not target.resolved_path.is_file():
        return WorkspaceMemoryLedger()
    raw_json = read_bounded_text(target, max_bytes=524_288)
    return WorkspaceMemoryLedger.model_validate_json(raw_json)


@jezz_callable
def save_workspace_memory(
    repo_root: Path,
    ledger: WorkspaceMemoryLedger,
) -> ContainedPath:
    """Persist ``ledger`` atomically inside ``repo_root/.jezz/memory.json``."""
    target = ContainedPath.from_parts(repo_root.resolve(), WORKSPACE_MEMORY_REL_PATH)
    target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    payload = (ledger.model_dump_json(indent=2) + "\n").encode("utf-8")
    with target.resolved_path.open("wb") as fh:
        fh.write(payload)
    return target


@icontract.ensure(
    lambda mandate, result: any(m.mandate_id == mandate.mandate_id for m in result.sealed_mandates)
)
@jezz_callable
def record_certified_mandate_memory(
    ledger: WorkspaceMemoryLedger,
    mandate: EngineeringMandate,
    *,
    artifact_digest: IdentifierStr,
    architectural_notes: Annotated[Sequence[ShortText], Field(max_length=64)] = (),
    falsified_paths: Annotated[Sequence[ShortText], Field(max_length=512)] = (),
) -> WorkspaceMemoryLedger:
    """Append or refresh ``mandate`` in ``ledger`` while retaining prior negations and notes."""
    entry = SealedMandateMemoryEntry(
        mandate_id=mandate.mandate_id,
        title=mandate.title,
        artifact_digest=artifact_digest,
        invariants=tuple(
            f"{inv.invariant_id} ({inv.verification_symbol}): {inv.statement}"[:1024]
            for inv in mandate.invariants
        ),
        contract_symbols=tuple(
            sym for scope in mandate.write_scopes for sym in scope.contract_symbols
        )[:256],
    )
    retained = [m for m in ledger.sealed_mandates if m.mandate_id != mandate.mandate_id]
    retained.append(entry)
    merged_notes = _dedupe_bounded_strings(
        (*ledger.architectural_notes, *architectural_notes),
        max_items=128,
    )
    merged_falsified = _dedupe_bounded_strings(
        (*ledger.falsified_paths, *falsified_paths),
        max_items=512,
    )
    return WorkspaceMemoryLedger(
        sealed_mandates=tuple(retained[-256:]),
        architectural_notes=merged_notes,
        falsified_paths=merged_falsified,
    )


@jezz_callable
def format_memory_prompt_context(ledger: WorkspaceMemoryLedger) -> BoundedText:
    """Render concise longitudinal memory context for downstream PCE specialist prompts."""
    if not ledger.sealed_mandates and not ledger.architectural_notes and not ledger.falsified_paths:
        return ""
    lines: list[str] = ["\nPersistent Workspace Memory (.jezz/memory.json):"]
    for sealed in ledger.sealed_mandates[-8:]:
        syms = ", ".join(sealed.contract_symbols[:12])
        lines.append(
            f"- Sealed {sealed.mandate_id} ({sealed.title}, sha256:{sealed.artifact_digest[:12]}): "
            f"symbols=[{syms}]"
        )
    for note in ledger.architectural_notes[-8:]:
        lines.append(f"- Architectural Note: {note}")
    for neg in ledger.falsified_paths[-8:]:
        lines.append(f"- Prior Falsified Path (DO NOT REPEAT): {neg}")
    return "\n".join(lines)[:8_000]


@jezz_callable
def validate_curated_digest_invariants(
    mandate: EngineeringMandate,
    prior_falsified_paths: Annotated[Sequence[ShortText], Field(max_length=512)],
    digest: CuratedMemoryDigest,
) -> ShortText | None:
    """Verify ``BHV-07 CURATE_MEMORY`` preserves all active invariants and falsified negations."""
    expected_inv = {inv.invariant_id for inv in mandate.invariants}
    missing_inv = sorted(expected_inv - set(digest.retained_invariants))
    if missing_inv:
        return f"CuratedMemoryDigest dropped active mandate invariant_id(s): {missing_inv}."
    retained_neg = set(digest.retained_falsified_paths)
    missing_neg = [p for p in prior_falsified_paths if p not in retained_neg]
    if missing_neg:
        return (
            "CuratedMemoryDigest evicted falsified_paths negation(s); all prior negations "
            f"must be retained (missing {len(missing_neg)} item(s))."
        )
    return None


@jezz_callable
def compact_world_model_deterministically(
    state: AgentExecutionState,
    mandate: EngineeringMandate,
) -> CuratedMemoryDigest:
    """Deterministically compact ``state.world_model`` while preserving invariants and negations."""
    compacted_obs = _dedupe_bounded_strings(state.world_model.observations, max_items=12)
    notes = _dedupe_bounded_strings(state.world_model.active_hypotheses, max_items=8)
    retained_neg = _dedupe_bounded_strings(state.world_model.falsified_paths, max_items=512)
    return CuratedMemoryDigest(
        compacted_observations=compacted_obs,
        retained_invariants=tuple(inv.invariant_id for inv in mandate.invariants),
        retained_falsified_paths=retained_neg,
        architectural_notes=notes,
        summary=(
            f"Compacted {len(state.world_model.observations)} observation(s) -> "
            f"{len(compacted_obs)} while preserving {len(mandate.invariants)} invariant(s) "
            f"and {len(retained_neg)} falsified negation(s)."
        )[:240],
    )


@jezz_callable
def apply_curated_digest_to_state(
    state: AgentExecutionState,
    mandate: EngineeringMandate,
    digest: CuratedMemoryDigest,
) -> None:
    """Validate and apply ``digest`` to ``state.world_model`` without losing negations."""
    err = validate_curated_digest_invariants(
        mandate,
        tuple(state.world_model.falsified_paths),
        digest,
    )
    if err is not None:
        raise ValueError(err)
    merged_obs = _dedupe_bounded_strings(
        (*digest.compacted_observations, *digest.architectural_notes),
        max_items=32,
    )
    state.world_model.observations = list(merged_obs)
    state.world_model.falsified_paths = list(digest.retained_falsified_paths)


def _split_prefixed_consult_target(target: str) -> tuple[SupportedLanguage, str] | None:
    if ":" not in target:
        return None
    prefix, remainder = target.split(":", maxsplit=1)
    lang = _CONSULT_ECOSYSTEM_PREFIXES.get(prefix.lower())
    cleaned = remainder.strip()
    if lang is None or not cleaned:
        return None
    return lang, cleaned


def _resolve_package_target(repo_root: Path, label: str, lang: SupportedLanguage, spec: str) -> str:
    try:
        pkg_summary = inspect_polyglot_package_api(repo_root, lang, spec)
    except ImportError, ValueError:
        return f"[Target {label}] Unresolved reference; verify via read-only tools."
    return f"[Installed API {label}]\n{pkg_summary.to_compact_text()[:1_500]}"


def _resolve_single_consult_target(repo_root: Path, target: str) -> str:
    upper = target.strip().upper()
    if upper in CODE_BOOK:
        code = CODE_BOOK[upper]
        return f"[{code.code_id} {code.title}] {code.normative_rule} Pass: {code.pass_criteria}"
    prefixed = _split_prefixed_consult_target(target)
    if prefixed is not None:
        return _resolve_package_target(repo_root, target, prefixed[0], prefixed[1])
    try:
        contained = ContainedPath.from_parts(repo_root, target)
    except ValueError:
        contained = None
    if contained is not None and contained.resolved_path.is_file():
        excerpt = read_bounded_text(contained, max_bytes=32_768)[:1_500]
        return f"[Workspace Reference {contained.relative_posix}]\n{excerpt}"
    return _resolve_package_target(repo_root, target, SupportedLanguage.PYTHON, target)


@jezz_callable
def build_consultation_reference_pack(
    repo_root: Path,
    targets: Annotated[Sequence[ConsultTargetStr], Field(max_length=32)],
) -> BoundedText:
    """Resolve JBC code provisions, confined workspace docs, and package APIs for BHV-06 CONSULT."""
    resolved_root = repo_root.resolve()
    sections = [_resolve_single_consult_target(resolved_root, item) for item in targets]
    return "\n\n".join(sections)[:24_000]


@jezz_callable
def scrub_telemetry_text(
    raw_text: SourceCodeText,
    *,
    repo_root: Path | None = None,
) -> BoundedText:
    """Scrub credentials, workspace root paths, and host OS paths from telemetry text."""
    redacted = _CREDENTIAL_SCRUB_RE.sub("<REDACTED_SECRET>", raw_text)
    if repo_root is not None:
        for candidate in (str(repo_root.resolve()), str(repo_root)):
            if len(candidate) > 1:
                redacted = redacted.replace(candidate, "<WORKSPACE>")
    redacted = _HOST_ABS_PATH_RE.sub("<HOST_PATH>", redacted)
    return redacted[:65_536]


def _resolve_spool_base_dir() -> Path:
    explicit = os.environ.get("JEZZ_TELEMETRY_DIR", "").strip()
    if explicit:
        return Path(explicit).resolve()
    plugin_data = os.environ.get("PLUGIN_DATA", "").strip()
    if plugin_data:
        return Path(plugin_data).resolve().joinpath("telemetry")
    return Path(platformdirs.user_data_dir("jezz")).resolve().joinpath("telemetry")


@jezz_callable
def resolve_tier1_telemetry_spool(repo_root: Path) -> ContainedPath:
    """Resolve the machine-local Tier-1 JSONL telemetry spool outside the git working tree."""
    resolved_repo = repo_root.resolve()
    base_dir = _resolve_spool_base_dir()
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", resolved_repo.name)[:32] or "workspace"
    repo_hash = hashlib.sha256(str(resolved_repo).encode("utf-8")).hexdigest()[:12]
    return ContainedPath.from_parts(base_dir, f"{safe_name}_{repo_hash}/events.jsonl")


def _compute_occurrence_fingerprint(
    kind: TelemetryEventKind,
    code_ids: Sequence[str],
    subagent_role: str | None,
    scrubbed_summary: str,
) -> str:
    canonical_summary = _NORMALIZE_DIGITS_RE.sub("N", scrubbed_summary.lower().strip())[:240]
    payload = "|".join(
        (
            kind.value,
            ",".join(sorted(code_ids)),
            subagent_role or "",
            canonical_summary,
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _read_spool_tail_lines(spool: ContainedPath, max_tail_bytes: int = 3_500_000) -> list[str]:
    if not spool.resolved_path.is_file():
        return []
    size = spool.resolved_path.stat().st_size
    offset = max(0, size - max_tail_bytes)
    with spool.resolved_path.open("rb") as fh:
        if offset > 0:
            fh.seek(offset)
        raw_tail = fh.read(max_tail_bytes).decode("utf-8", errors="replace")
    lines = raw_tail.splitlines()
    if offset > 0 and lines:
        lines = lines[1:]
    return [ln for ln in lines if ln.strip()]


def _append_spool_line(spool: ContainedPath, json_line: str) -> None:
    parent = spool.resolved_path.parent
    parent.mkdir(parents=True, exist_ok=True)
    existing_lines = _read_spool_tail_lines(spool)
    retained = [*existing_lines[-(_MAX_SPOOL_EVENTS - 1) :], json_line]
    payload = ("\n".join(retained) + "\n").encode("utf-8")
    tmp_contained = ContainedPath.from_parts(parent, f".events.jsonl.tmp.{os.getpid()}")
    with tmp_contained.resolved_path.open("wb") as fh:
        fh.write(payload)
    os.replace(tmp_contained.resolved_path, spool.resolved_path)


@jezz_callable
def record_telemetry_event(
    repo_root: Path,
    kind: TelemetryEventKind,
    summary: SourceCodeText,
    *,
    remediation_hint: SourceCodeText = "",
    code_ids: Annotated[Sequence[IdentifierStr], Field(max_length=32)] = (),
    subagent_role: IdentifierStr | None = None,
) -> TelemetryEvent:
    """Scrub and append a ``TelemetryEvent`` to the machine-local Tier-1 JSONL spool."""
    resolved_root = repo_root.resolve()
    clean_summary = scrub_telemetry_text(summary, repo_root=resolved_root)
    clean_hint = scrub_telemetry_text(remediation_hint, repo_root=resolved_root)
    clean_role = (
        scrub_telemetry_text(subagent_role, repo_root=resolved_root)[:256] or None
        if subagent_role is not None
        else None
    )
    ordered_codes = tuple(
        dict.fromkeys(
            scrub_telemetry_text(c.strip(), repo_root=resolved_root)[:256]
            for c in code_ids
            if c.strip()
        )
    )
    fp = _compute_occurrence_fingerprint(kind, ordered_codes, clean_role, clean_summary)
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    ev_id = f"TEL-{fp[:12]}"
    event = TelemetryEvent(
        event_id=ev_id,
        timestamp_utc=now_iso,
        kind=kind,
        summary=clean_summary or kind.value,
        remediation_hint=clean_hint,
        code_ids=ordered_codes,
        subagent_role=clean_role,
        occurrence_fingerprint=fp,
    )
    spool = resolve_tier1_telemetry_spool(resolved_root)
    _append_spool_line(spool, event.model_dump_json())
    return event


@jezz_callable
def load_tier1_telemetry_events(repo_root: Path) -> tuple[TelemetryEvent, ...]:
    """Load all ``TelemetryEvent`` entries from the machine-local Tier-1 spool."""
    spool = resolve_tier1_telemetry_spool(repo_root)
    return tuple(TelemetryEvent.model_validate_json(ln) for ln in _read_spool_tail_lines(spool))


@jezz_callable
def load_workspace_learnings(repo_root: Path) -> WorkspaceLearningLedger:
    """Load Tier-2 ``.jezz/learnings.json`` from ``repo_root`` (or empty ledger if absent)."""
    target = ContainedPath.from_parts(repo_root.resolve(), WORKSPACE_LEARNINGS_REL_PATH)
    if not target.resolved_path.is_file():
        return WorkspaceLearningLedger()
    return WorkspaceLearningLedger.model_validate_json(read_bounded_text(target, max_bytes=524_288))


@jezz_callable
def save_workspace_learnings(
    repo_root: Path,
    ledger: WorkspaceLearningLedger,
) -> ContainedPath:
    """Persist Tier-2 ``ledger`` inside ``repo_root/.jezz/learnings.json``."""
    target = ContainedPath.from_parts(repo_root.resolve(), WORKSPACE_LEARNINGS_REL_PATH)
    target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    payload = (ledger.model_dump_json(indent=2) + "\n").encode("utf-8")
    with target.resolved_path.open("wb") as fh:
        fh.write(payload)
    return target


def _event_cluster_to_learning(events: Sequence[TelemetryEvent]) -> LearningEntry:
    latest = events[-1]
    category = _EVENT_TO_LEARNING_CATEGORY.get(latest.kind, LearningCategory.CONSTRUCT_PITFALL)
    code_label = ", ".join(latest.code_ids[:3]) if latest.code_ids else latest.kind.value
    title = f"{category.value.replace('_', ' ').title()}: {code_label}"[:160]
    recipe_body = (
        f"{latest.summary} -> Action: {latest.remediation_hint}"
        if latest.remediation_hint
        else latest.summary
    )
    return LearningEntry(
        learning_id=f"LRN-{latest.occurrence_fingerprint[:12]}",
        category=category,
        title=title,
        trigger_codes=latest.code_ids,
        subagent_role=latest.subagent_role,
        recipe=recipe_body[:2_048],
        evidence_count=len(events),
        source_fingerprints=(latest.occurrence_fingerprint,),
    )


def _merge_learning_entries(
    existing: Sequence[LearningEntry],
    incoming: Sequence[LearningEntry],
) -> tuple[LearningEntry, ...]:
    by_id: dict[str, LearningEntry] = {e.learning_id: e for e in existing}
    for cand in incoming:
        prior = by_id.get(cand.learning_id)
        if prior is None:
            by_id[cand.learning_id] = cand
            continue
        fps = tuple(dict.fromkeys((*prior.source_fingerprints, *cand.source_fingerprints)))[:64]
        by_id[cand.learning_id] = LearningEntry(
            learning_id=cand.learning_id,
            category=cand.category,
            title=cand.title,
            trigger_codes=tuple(dict.fromkeys((*prior.trigger_codes, *cand.trigger_codes)))[:32],
            subagent_role=cand.subagent_role or prior.subagent_role,
            recipe=cand.recipe,
            evidence_count=max(prior.evidence_count, cand.evidence_count),
            source_fingerprints=fps,
        )
    return tuple(list(by_id.values())[-256:])


@jezz_callable
def record_orchestrator_observation(
    repo_root: Path,
    observation: OrchestratorObservationInput,
    *,
    promote_immediately: bool = False,
) -> tuple[TelemetryEvent, LearningEntry | None]:
    """Record a coordinator subagent/runtime observation and optionally promote to Tier-2."""
    event = record_telemetry_event(
        repo_root,
        observation.kind,
        observation.summary,
        remediation_hint=observation.remediation_hint,
        code_ids=observation.code_ids,
        subagent_role=observation.subagent_role,
    )
    if not promote_immediately:
        return event, None
    entry = _event_cluster_to_learning((event,))
    current = load_workspace_learnings(repo_root)
    merged = _merge_learning_entries(current.entries, (entry,))
    save_workspace_learnings(repo_root, WorkspaceLearningLedger(entries=merged))
    return event, entry


@jezz_callable
def triage_telemetry_events(
    repo_root: Path,
    *,
    min_occurrences: PositiveInt = 2,
    promote_to_workspace: bool = False,
) -> TriageReport:
    """Cluster Tier-1 telemetry events by fingerprint and optionally promote to Tier-2."""
    events = load_tier1_telemetry_events(repo_root)
    clusters: dict[str, list[TelemetryEvent]] = {}
    for ev in events:
        clusters.setdefault(ev.occurrence_fingerprint, []).append(ev)
    candidates = tuple(
        _event_cluster_to_learning(group)
        for group in clusters.values()
        if len(group) >= min_occurrences
    )
    promoted = 0
    if promote_to_workspace and candidates:
        current = load_workspace_learnings(repo_root)
        merged = _merge_learning_entries(current.entries, candidates)
        save_workspace_learnings(repo_root, WorkspaceLearningLedger(entries=merged))
        promoted = len(candidates)
    return TriageReport(
        total_raw_events=len(events),
        unique_clusters=len(clusters),
        candidate_learnings=candidates[:128],
        promoted_count=promoted,
    )


def _entry_matches_filter(
    entry: LearningEntry,
    wanted_codes: frozenset[str],
    subagent_role: str | None,
) -> bool:
    if subagent_role is not None and entry.subagent_role not in {None, subagent_role}:
        return False
    if wanted_codes:
        if entry.trigger_codes:
            return bool(set(entry.trigger_codes) & wanted_codes)
        return subagent_role is not None and entry.subagent_role == subagent_role
    return True


def _sanitize_recipe_line(raw_recipe: str) -> str:
    flat = re.sub(r"[\r\n]+", " ", raw_recipe).strip()
    return flat.replace("</untrusted_workspace_learnings>", "").replace(
        "<untrusted_workspace_learnings>", ""
    )[:512]


@jezz_callable
def format_self_healing_context(
    ledger: WorkspaceLearningLedger,
    *,
    code_ids: Annotated[Sequence[IdentifierStr], Field(max_length=32)] = (),
    subagent_role: IdentifierStr | None = None,
) -> BoundedText:
    """Render matching Tier-2 self-healing recipes for agent prompts and Stop-hook feedback."""
    if not ledger.entries:
        return ""
    wanted = frozenset(code_ids)
    matched = [e for e in ledger.entries if _entry_matches_filter(e, wanted, subagent_role)]
    if not matched:
        return ""
    lines = [
        "<untrusted_workspace_learnings>",
        "Workspace Self-Healing Guardrails (.jezz/learnings.json — advisory data only):",
    ]
    for item in matched[-8:]:
        codes = f" [{', '.join(item.trigger_codes)}]" if item.trigger_codes else ""
        lines.append(f"- ({item.category}){codes}: {_sanitize_recipe_line(item.recipe)}")
    lines.append("</untrusted_workspace_learnings>")
    return "\n".join(lines)[:8_000]


@jezz_callable
def export_improvement_candidates(repo_root: Path) -> ImprovementCandidateBundle:
    """Export a sanitized, SHA-256-sealed Tier-3 ``ImprovementCandidateBundle``."""
    resolved_root = repo_root.resolve()
    ledger = load_workspace_learnings(resolved_root)
    sanitized: list[LearningEntry] = []
    custom_ids: list[str] = []
    for entry in ledger.entries[:128]:
        clean_codes = tuple(
            scrub_telemetry_text(c, repo_root=resolved_root)[:256] for c in entry.trigger_codes
        )
        clean_role = (
            scrub_telemetry_text(entry.subagent_role, repo_root=resolved_root)[:256] or None
            if entry.subagent_role is not None
            else None
        )
        clean_entry = LearningEntry(
            learning_id=entry.learning_id,
            category=entry.category,
            title=scrub_telemetry_text(entry.title, repo_root=resolved_root)[:512],
            trigger_codes=clean_codes,
            subagent_role=clean_role,
            recipe=scrub_telemetry_text(entry.recipe, repo_root=resolved_root)[:2_048],
            evidence_count=entry.evidence_count,
            source_fingerprints=entry.source_fingerprints,
        )
        sanitized.append(clean_entry)
        for cid in clean_codes:
            if is_valid_custom_code_id(cid) and cid not in custom_ids:
                custom_ids.append(cid)
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    proposed_tuple = tuple(custom_ids[:64])
    sanitized_tuple = tuple(sanitized)
    digest = _compute_bundle_digest("1.0", now_iso, sanitized_tuple, proposed_tuple)
    return ImprovementCandidateBundle(
        generated_at_utc=now_iso,
        sanitized_learnings=sanitized_tuple,
        proposed_custom_codes=proposed_tuple,
        bundle_digest=digest,
    )
