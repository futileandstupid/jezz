"""Deterministic auditor recomputing published metrics from raw telemetry (INV-029-02)."""

import argparse
import hashlib
import io
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.agents.caching import compute_effective_billed_input_tokens
from jezz.evals.cross_provider import ProviderMatrixComparison
from jezz.evals.runner import summarize_arm_outcomes
from jezz.evals.schemas import AbBenchmarkComparison, ArmRunOutcome, BenchmarkArm
from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    ContainedPath,
    FiniteFloat,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
    read_bounded_text,
)

_BENCHMARKS_DIR: Final[Path] = Path(__file__).resolve().parent
_DEFAULT_METRICS_FILE: Final[Path] = ContainedPath.from_parts(
    _BENCHMARKS_DIR, "published_metrics.json"
).resolved_path
_RESULTS_DIR_NAME: Final[str] = "results"
_PYTHON_DATASET_PREFIX: Final[str] = "jezz_track4_sdd_vs_pce"
_WAVE_21C_STEM_PREFIX: Final[str] = "wave_21c_"
_WAVE_21D_STEM_PREFIX: Final[str] = "wave_21d_"
_WAVE_21E_STEM_PREFIX: Final[str] = "wave_21e_"
_TRANSCRIPT_FILE_NAME: Final[str] = "transcript.json"
_WORKSPACE_SUBDIR_NAME: Final[str] = "workspace"
_SHA256_HEX_LEN: Final[int] = 64
_PERCENT_SCALE: Final[float] = 100.0
_CACHE_READ_UNBILLED_WEIGHT: Final[float] = 0.9
_ROUNDING_SLACK_TOKENS: Final[int] = 2
_TOLERANCE: Final[float] = 0.15


class PolyglotWaveCell(BaseModel):
    """Single Ecosystem x Suite A/B cell from Track 21 (archived Wave 21A)."""

    model_config = STRICT_FROZEN_CONFIG

    ecosystem: IdentifierStr
    suite: IdentifierStr
    cases: PositiveInt
    sdd_occupiable: NonNegativeInt
    pce_occupiable: NonNegativeInt
    sdd_violations: NonNegativeInt
    pce_violations: NonNegativeInt
    sdd_oracle_passed: NonNegativeInt
    pce_oracle_passed: NonNegativeInt
    sdd_spec_lines_total: NonNegativeInt
    pce_spec_lines_total: PositiveInt
    sdd_gross_input_tokens: PositiveInt
    sdd_cache_read_tokens: NonNegativeInt
    sdd_billed_input_tokens: PositiveInt
    sdd_output_tokens: PositiveInt
    sdd_mean_latency_sec: Annotated[FiniteFloat, Field(gt=0.0)]
    pce_gross_input_tokens: PositiveInt
    pce_cache_read_tokens: NonNegativeInt
    pce_billed_input_tokens: PositiveInt
    pce_output_tokens: PositiveInt
    pce_mean_latency_sec: Annotated[FiniteFloat, Field(gt=0.0)]


class PythonWave4Summary(BaseModel):
    """Summary telemetry from Track 4 (Waves 4B/4D) and Track 7 prompt caching."""

    model_config = STRICT_FROZEN_CONFIG

    wave_4b_sdd_violations: PositiveInt
    wave_4d_sdd_violations: PositiveInt
    wave_4b_sdd_life_safety: PositiveInt
    wave_4d_sdd_life_safety: PositiveInt
    wave_4b_pce_latency_sec: Annotated[FiniteFloat, Field(gt=0.0)]
    wave_4d_pce_latency_sec: Annotated[FiniteFloat, Field(gt=0.0)]
    wave_4b_pce_tokens: PositiveInt
    wave_4d_pce_tokens: PositiveInt
    wave_7_gross_input_tokens: PositiveInt
    wave_7_billed_input_tokens: PositiveInt


class OssRatchetProbeRecord(BaseModel):
    """Track 11 surgical brownfield renovation probe record."""

    model_config = STRICT_FROZEN_CONFIG

    probe_id: IdentifierStr
    baseline_scope_violations: PositiveInt
    post_unwaived_violations: NonNegativeInt
    is_occupancy_sealed: bool
    gross_input_tokens: PositiveInt
    cache_read_tokens: NonNegativeInt


class PublishedMetricsBundle(BaseModel):
    """Top-level schema for ``benchmarks/published_metrics.json``."""

    model_config = STRICT_FROZEN_CONFIG

    schema_version: IdentifierStr
    description: BoundedText
    audit_errata: BoundedText = ""
    wave_21b_raw_files: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    wave_21c_raw_files: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    wave_21c_artifacts_dir: BoundedText = ""
    wave_21d_raw_files: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    wave_21d_artifacts_dir: BoundedText = ""
    wave_21e_raw_files: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=16),
    ] = ()
    wave_21e_artifacts_dir: BoundedText = ""
    wave_21a_polyglot_ab: Annotated[
        tuple[PolyglotWaveCell, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=32),
    ]
    python_wave_4_summary: PythonWave4Summary
    track_11_oss_ratchet_probes: Annotated[
        tuple[OssRatchetProbeRecord, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]
    headline_claims: Annotated[
        dict[IdentifierStr, FiniteFloat],
        Field(min_length=1, max_length=512),
    ]


class ClaimCheckVerdict(BaseModel):
    """Comparison between a published headline number and its recomputed value."""

    model_config = STRICT_FROZEN_CONFIG

    claim_key: IdentifierStr
    published: FiniteFloat
    recomputed: FiniteFloat
    abs_diff: Annotated[FiniteFloat, Field(ge=0.0)]
    passed: bool


class ClaimVerificationReport(BaseModel):
    """Complete deterministic audit report over all published whitepaper claims."""

    model_config = STRICT_FROZEN_CONFIG

    verdicts: Annotated[
        tuple[ClaimCheckVerdict, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=512),
    ]
    billed_accounting_consistent: bool
    raw_wave_21b_consistent: bool = True
    raw_wave_21c_consistent: bool = True
    raw_wave_21d_consistent: bool = True
    raw_wave_21e_consistent: bool = True
    wave_21c_transcripts_verified: NonNegativeInt = 0
    wave_21d_transcripts_verified: NonNegativeInt = 0
    wave_21e_transcripts_verified: NonNegativeInt = 0
    audit_errata: BoundedText = ""

    @property
    def all_passed(self) -> bool:
        """Return True iff every headline claim, cache billing, and raw JSON audit passed."""
        return (
            self.billed_accounting_consistent
            and self.raw_wave_21b_consistent
            and self.raw_wave_21c_consistent
            and self.raw_wave_21d_consistent
            and self.raw_wave_21e_consistent
            and all(v.passed for v in self.verdicts)
        )

    @jezz_callable
    def to_markdown(self) -> BoundedText:
        """Render Markdown ledger of verified whitepaper statistics."""
        banner = "VERIFIED" if self.all_passed else "FAILED"
        lines = [
            f"# Jezz Empirical Telemetry Audit (`{banner}`)",
            f"- **0.1x Cache Billing Consistent:** `{self.billed_accounting_consistent}`",
            f"- **Raw Wave 21B Outcome/Summary Integrity:** `{self.raw_wave_21b_consistent}`",
            f"- **Raw Wave 21C Outcome & SHA-256 Transcript Integrity:** "
            f"`{self.raw_wave_21c_consistent}` (`{self.wave_21c_transcripts_verified}` bundles)",
            f"- **Raw Wave 21D Outcome & SHA-256 Transcript Integrity:** "
            f"`{self.raw_wave_21d_consistent}` (`{self.wave_21d_transcripts_verified}` bundles)",
            f"- **Raw Wave 21E Outcome & SHA-256 Transcript Integrity:** "
            f"`{self.raw_wave_21e_consistent}` (`{self.wave_21e_transcripts_verified}` bundles)",
        ]
        if self.audit_errata:
            lines.append(f"- **Audit Qualification:** {self.audit_errata}")
        lines.extend(
            [
                "",
                "| Claim Key | Published | Recomputed | `|Δ|` | Status |",
                "| :--- | ---: | ---: | ---: | :---: |",
            ]
        )
        for v in self.verdicts:
            tag = "PASS" if v.passed else "FAIL"
            lines.append(
                f"| `{v.claim_key}` | `{v.published:.2f}` | `{v.recomputed:.2f}` | "
                f"`{v.abs_diff:.3f}` | **{tag}** |"
            )
        return "\n".join(lines)[:500_000]


def _pct_delta(new_val: float, base_val: float) -> float:
    if base_val == 0.0:
        msg = "base_val must be non-zero when computing percentage delta."
        raise ValueError(msg)
    return ((new_val - base_val) / base_val) * _PERCENT_SCALE


def _sum_billed_tokens(outcomes: Sequence[ArmRunOutcome]) -> float:
    return sum(
        compute_effective_billed_input_tokens(
            o.input_tokens, o.cache_read_tokens, o.cache_write_tokens
        )
        for o in outcomes
    )


def _mean_weighted_latency(
    comparisons: Sequence[AbBenchmarkComparison],
    *,
    treatment: bool,
) -> float:
    total_n = max(
        1,
        sum(
            (c.treatment_summary if treatment else c.control_summary).cases_total
            for c in comparisons
        ),
    )
    weighted = sum(
        (c.treatment_summary if treatment else c.control_summary).mean_wall_clock_sec
        * (c.treatment_summary if treatment else c.control_summary).cases_total
        for c in comparisons
    )
    return weighted / total_n


def _compute_polyglot_claims(cells: Sequence[PolyglotWaveCell]) -> dict[str, float]:
    total_cases = max(1, sum(c.cases for c in cells))
    sdd_occ = sum(c.sdd_occupiable for c in cells)
    pce_occ = sum(c.pce_occupiable for c in cells)
    sdd_viol = sum(c.sdd_violations for c in cells)
    pce_viol = sum(c.pce_violations for c in cells)
    sdd_oracle_fail = total_cases - sum(c.sdd_oracle_passed for c in cells)
    sdd_spec = sum(c.sdd_spec_lines_total for c in cells)
    pce_spec = max(1, sum(c.pce_spec_lines_total for c in cells))
    pce_gross = max(1, sum(c.pce_gross_input_tokens for c in cells))
    pce_cache = sum(c.pce_cache_read_tokens for c in cells)
    sdd_billed = sum(c.sdd_billed_input_tokens for c in cells)
    pce_billed = sum(c.pce_billed_input_tokens for c in cells)
    sdd_out = sum(c.sdd_output_tokens for c in cells)
    pce_out = sum(c.pce_output_tokens for c in cells)
    sdd_lat = sum(c.sdd_mean_latency_sec * c.cases for c in cells) / total_cases
    pce_lat = sum(c.pce_mean_latency_sec * c.cases for c in cells) / total_cases
    return {
        "polyglot_pce_occupancy_pct": (pce_occ / total_cases) * _PERCENT_SCALE,
        "polyglot_sdd_occupancy_pct": (sdd_occ / total_cases) * _PERCENT_SCALE,
        "polyglot_sdd_total_violations": float(sdd_viol),
        "polyglot_pce_total_violations": float(pce_viol),
        "polyglot_sdd_oracle_escape_pct": (sdd_oracle_fail / total_cases) * _PERCENT_SCALE,
        "polyglot_spec_compression_x": sdd_spec / pce_spec,
        "polyglot_pce_cache_hit_pct": (pce_cache / pce_gross) * _PERCENT_SCALE,
        "polyglot_billed_input_delta_pct": _pct_delta(pce_billed, sdd_billed),
        "polyglot_output_token_delta_pct": _pct_delta(pce_out, sdd_out),
        "polyglot_latency_delta_pct": _pct_delta(pce_lat, sdd_lat),
    }


def _load_and_audit_raw_comparisons(
    rel_files: Sequence[str],
    anchor_dir: Path,
) -> tuple[tuple[AbBenchmarkComparison, ...], bool]:
    comparisons: list[AbBenchmarkComparison] = []
    consistent = True
    budget = LoopBudget(max_steps=64)
    for rel in rel_files:
        budget.tick()
        cpath = ContainedPath.from_parts(anchor_dir, rel)
        matrix = ProviderMatrixComparison.model_validate_json(read_bounded_text(cpath))
        for comp in matrix.comparisons:
            re_ctrl = summarize_arm_outcomes(BenchmarkArm.SDD_PROSE, comp.control_outcomes)
            re_treat = summarize_arm_outcomes(BenchmarkArm.JEZZ_PCE, comp.treatment_outcomes)
            if (
                re_ctrl != comp.control_summary
                or re_treat != comp.treatment_summary
                or re_ctrl.cases_total != re_treat.cases_total
            ):
                consistent = False
            comparisons.append(comp)
    return tuple(comparisons), consistent


def _verify_single_outcome_bundle(lang_art_root: Path, outcome: ArmRunOutcome) -> bool:
    if len(outcome.transcript_sha256) != _SHA256_HEX_LEN or not outcome.artifact_rel_dir:
        return False
    bundle_dir = ContainedPath.from_parts(lang_art_root, outcome.artifact_rel_dir).resolved_path
    ws_dir = ContainedPath.from_parts(bundle_dir, _WORKSPACE_SUBDIR_NAME).resolved_path
    if not ws_dir.is_dir():
        return False
    transcript_cpath = ContainedPath.from_parts(bundle_dir, _TRANSCRIPT_FILE_NAME)
    if not transcript_cpath.resolved_path.is_file():
        return False
    digest = hashlib.sha256(read_bounded_text(transcript_cpath).encode("utf-8")).hexdigest()
    return digest == outcome.transcript_sha256


def _audit_wave_bundles(
    rel_files: Sequence[str],
    artifacts_rel_dir: str,
    anchor_dir: Path,
    stem_prefix: str,
) -> tuple[int, bool]:
    if not rel_files or not artifacts_rel_dir.strip():
        return 0, True
    art_base = ContainedPath.from_parts(anchor_dir, artifacts_rel_dir.strip()).resolved_path
    verified = 0
    budget = LoopBudget(max_steps=1024)
    for rel in rel_files:
        lang_slug = Path(rel).stem.removeprefix(stem_prefix)
        lang_root = ContainedPath.from_parts(art_base, lang_slug).resolved_path
        matrix = ProviderMatrixComparison.model_validate_json(
            read_bounded_text(ContainedPath.from_parts(anchor_dir, rel))
        )
        for comp in matrix.comparisons:
            for outcome in (*comp.control_outcomes, *comp.treatment_outcomes):
                budget.tick()
                if not _verify_single_outcome_bundle(lang_root, outcome):
                    return verified, False
                verified += 1
    return verified, True


def _compute_cost_delta_claims(
    prefix: str,
    ctrl_outs: Sequence[ArmRunOutcome],
    treat_outs: Sequence[ArmRunOutcome],
    tiered_comps: Sequence[AbBenchmarkComparison],
    uniform_comps: Sequence[AbBenchmarkComparison],
) -> dict[str, float]:
    t_ctrl = [o for c in tiered_comps for o in c.control_outcomes]
    t_treat = [o for c in tiered_comps for o in c.treatment_outcomes]
    u_ctrl = [o for c in uniform_comps for o in c.control_outcomes]
    u_treat = [o for c in uniform_comps for o in c.treatment_outcomes]
    claims = {
        f"{prefix}_gross_input_delta_pct": _pct_delta(
            sum(o.input_tokens for o in treat_outs),
            sum(o.input_tokens for o in ctrl_outs),
        ),
        f"{prefix}_billed_input_delta_pct": _pct_delta(
            _sum_billed_tokens(treat_outs),
            _sum_billed_tokens(ctrl_outs),
        ),
        f"{prefix}_output_token_delta_pct": _pct_delta(
            sum(o.output_tokens for o in treat_outs),
            sum(o.output_tokens for o in ctrl_outs),
        ),
    }
    if t_ctrl:
        claims[f"{prefix}_tiered_billed_input_delta_pct"] = _pct_delta(
            _sum_billed_tokens(t_treat), _sum_billed_tokens(t_ctrl)
        )
        claims[f"{prefix}_tiered_output_token_delta_pct"] = _pct_delta(
            sum(o.output_tokens for o in t_treat), sum(o.output_tokens for o in t_ctrl)
        )
    if u_ctrl:
        claims[f"{prefix}_uniform_billed_input_delta_pct"] = _pct_delta(
            _sum_billed_tokens(u_treat), _sum_billed_tokens(u_ctrl)
        )
    return claims


def _compute_comparison_slice_claims(
    prefix: str,
    comparisons: Sequence[AbBenchmarkComparison],
) -> dict[str, float]:
    if not comparisons:
        return {}
    ctrl_outs = [o for c in comparisons for o in c.control_outcomes]
    treat_outs = [o for c in comparisons for o in c.treatment_outcomes]
    tiered = [c for c in comparisons if "tiered" in c.model_label]
    uniform = [c for c in comparisons if "tiered" not in c.model_label]
    t_ctrl = [o for c in tiered for o in c.control_outcomes]
    t_treat = [o for c in tiered for o in c.treatment_outcomes]

    n_all = max(1, len(ctrl_outs))
    n_tier = max(1, len(t_ctrl))
    pce_gross = max(1, sum(o.input_tokens for o in treat_outs))
    pce_cache = sum(o.cache_read_tokens for o in treat_outs)
    sdd_lat = _mean_weighted_latency(comparisons, treatment=False)
    pce_lat = _mean_weighted_latency(comparisons, treatment=True)
    t_sdd_lat = _mean_weighted_latency(tiered, treatment=False)
    t_pce_lat = _mean_weighted_latency(tiered, treatment=True)
    treat_spec = max(1, sum(o.spec_review_lines for o in treat_outs))
    t_treat_spec = max(1, sum(o.spec_review_lines for o in t_treat))

    return {
        f"{prefix}_sdd_oracle_pass_pct": (
            sum(1 for o in ctrl_outs if o.oracle_verdict.passed) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_sdd_mypy_pass_pct": (
            sum(1 for o in ctrl_outs if o.oracle_verdict.mypy_strict_passed) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_sdd_src_typecheck_pass_pct": (
            sum(1 for o in ctrl_outs if o.oracle_verdict.src_typecheck_passed) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_pce_mypy_pass_pct": (
            sum(1 for o in treat_outs if o.oracle_verdict.mypy_strict_passed) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_pce_src_typecheck_pass_pct": (
            sum(1 for o in treat_outs if o.oracle_verdict.src_typecheck_passed) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_sdd_verify_tool_invoked_pct": (
            sum(1 for o in ctrl_outs if o.tool_calls > 0) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_sdd_self_tests_pass_pct": (
            sum(1 for o in ctrl_outs if o.oracle_verdict.self_tests_passed) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_pce_overall_oracle_pass_pct": (
            sum(1 for o in treat_outs if o.oracle_verdict.passed) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_pce_tiered_oracle_pass_pct": (
            sum(1 for o in t_treat if o.oracle_verdict.passed) / n_tier
        )
        * _PERCENT_SCALE,
        f"{prefix}_pce_overall_occupancy_pct": (
            sum(1 for o in treat_outs if o.jbc_occupiable) / n_all
        )
        * _PERCENT_SCALE,
        f"{prefix}_pce_tiered_occupancy_pct": (sum(1 for o in t_treat if o.jbc_occupiable) / n_tier)
        * _PERCENT_SCALE,
        f"{prefix}_sdd_occupancy_pct": (sum(1 for o in ctrl_outs if o.jbc_occupiable) / n_all)
        * _PERCENT_SCALE,
        f"{prefix}_sdd_total_violations": float(sum(o.total_jbc_violations for o in ctrl_outs)),
        f"{prefix}_pce_total_violations": float(sum(o.total_jbc_violations for o in treat_outs)),
        f"{prefix}_spec_compression_x": sum(o.spec_review_lines for o in ctrl_outs) / treat_spec,
        f"{prefix}_tiered_spec_compression_x": sum(o.spec_review_lines for o in t_ctrl)
        / t_treat_spec,
        f"{prefix}_pce_cache_hit_pct": (pce_cache / pce_gross) * _PERCENT_SCALE,
        f"{prefix}_latency_delta_pct": _pct_delta(pce_lat, sdd_lat),
        f"{prefix}_tiered_latency_delta_pct": _pct_delta(t_pce_lat, t_sdd_lat),
        **_compute_cost_delta_claims(prefix, ctrl_outs, treat_outs, tiered, uniform),
    }


def _compute_wave_raw_claims(
    wave_tag: str,
    comparisons: Sequence[AbBenchmarkComparison],
) -> dict[str, float]:
    py_comps = [c for c in comparisons if c.dataset_name.startswith(_PYTHON_DATASET_PREFIX)]
    poly_comps = [c for c in comparisons if not c.dataset_name.startswith(_PYTHON_DATASET_PREFIX)]
    return {
        **_compute_comparison_slice_claims(wave_tag, poly_comps),
        **_compute_comparison_slice_claims(f"{wave_tag}_py", py_comps),
        **_compute_comparison_slice_claims(f"{wave_tag}_4lang", comparisons),
    }


def _verify_billed_input_formula(cells: Sequence[PolyglotWaveCell]) -> bool:
    for c in cells:
        exp_sdd = round(
            c.sdd_gross_input_tokens - _CACHE_READ_UNBILLED_WEIGHT * c.sdd_cache_read_tokens
        )
        exp_pce = round(
            c.pce_gross_input_tokens - _CACHE_READ_UNBILLED_WEIGHT * c.pce_cache_read_tokens
        )
        if (
            abs(exp_sdd - c.sdd_billed_input_tokens) > _ROUNDING_SLACK_TOKENS
            or abs(exp_pce - c.pce_billed_input_tokens) > _ROUNDING_SLACK_TOKENS
        ):
            return False
    return True


def _build_claim_verdicts(
    published_claims: dict[str, float],
    recomputed: dict[str, float],
) -> tuple[tuple[ClaimCheckVerdict, ...], bool]:
    verdicts: list[ClaimCheckVerdict] = []
    all_present = True
    for key, pub_val in sorted(published_claims.items()):
        if key not in recomputed:
            all_present = False
            continue
        rec_val = recomputed[key]
        diff = abs(pub_val - rec_val)
        verdicts.append(
            ClaimCheckVerdict(
                claim_key=key,
                published=round(pub_val, 4),
                recomputed=round(rec_val, 4),
                abs_diff=round(diff, 4),
                passed=(diff <= _TOLERANCE),
            )
        )
    return tuple(verdicts), all_present


@jezz_callable
def verify_published_bundle(
    bundle: PublishedMetricsBundle,
    *,
    raw_anchor_dir: Annotated[Path, InstanceGuard(Path)] = _BENCHMARKS_DIR,
) -> ClaimVerificationReport:
    """Recompute all headline whitepaper ratios and verify exact parity within ``0.15``."""
    w4 = bundle.python_wave_4_summary
    probes = bundle.track_11_oss_ratchet_probes
    n_probes = max(1, len(probes))
    w21b_comps, raw_21b_ok = _load_and_audit_raw_comparisons(
        bundle.wave_21b_raw_files, raw_anchor_dir
    )
    w21c_comps, raw_21c_ok = _load_and_audit_raw_comparisons(
        bundle.wave_21c_raw_files, raw_anchor_dir
    )
    w21d_comps, raw_21d_ok = _load_and_audit_raw_comparisons(
        bundle.wave_21d_raw_files, raw_anchor_dir
    )
    w21e_comps, raw_21e_ok = _load_and_audit_raw_comparisons(
        bundle.wave_21e_raw_files, raw_anchor_dir
    )
    verified_21c, bundles_21c_ok = _audit_wave_bundles(
        bundle.wave_21c_raw_files,
        bundle.wave_21c_artifacts_dir,
        raw_anchor_dir,
        _WAVE_21C_STEM_PREFIX,
    )
    verified_21d, bundles_21d_ok = _audit_wave_bundles(
        bundle.wave_21d_raw_files,
        bundle.wave_21d_artifacts_dir,
        raw_anchor_dir,
        _WAVE_21D_STEM_PREFIX,
    )
    verified_21e, bundles_21e_ok = _audit_wave_bundles(
        bundle.wave_21e_raw_files,
        bundle.wave_21e_artifacts_dir,
        raw_anchor_dir,
        _WAVE_21E_STEM_PREFIX,
    )
    recomputed = {
        **_compute_polyglot_claims(bundle.wave_21a_polyglot_ab),
        **_compute_wave_raw_claims("wave_21b", w21b_comps),
        **_compute_wave_raw_claims("wave_21c", w21c_comps),
        **_compute_wave_raw_claims("wave_21d", w21d_comps),
        **_compute_wave_raw_claims("wave_21e", w21e_comps),
        "wave_4d_sdd_violation_delta_pct": _pct_delta(
            w4.wave_4d_sdd_violations, w4.wave_4b_sdd_violations
        ),
        "wave_4d_pce_latency_delta_pct": _pct_delta(
            w4.wave_4d_pce_latency_sec, w4.wave_4b_pce_latency_sec
        ),
        "wave_7_cache_compression_pct": _pct_delta(
            w4.wave_7_billed_input_tokens, w4.wave_7_gross_input_tokens
        ),
        "track_11_seal_rate_pct": (
            sum(1 for p in probes if p.is_occupancy_sealed and p.post_unwaived_violations == 0)
            / n_probes
        )
        * _PERCENT_SCALE,
    }
    verdicts, keys_ok = _build_claim_verdicts(bundle.headline_claims, recomputed)
    return ClaimVerificationReport(
        verdicts=verdicts,
        billed_accounting_consistent=_verify_billed_input_formula(bundle.wave_21a_polyglot_ab),
        raw_wave_21b_consistent=(raw_21b_ok and keys_ok),
        raw_wave_21c_consistent=(raw_21c_ok and bundles_21c_ok and keys_ok),
        raw_wave_21d_consistent=(raw_21d_ok and bundles_21d_ok and keys_ok),
        raw_wave_21e_consistent=(raw_21e_ok and bundles_21e_ok and keys_ok),
        wave_21c_transcripts_verified=verified_21c,
        wave_21d_transcripts_verified=verified_21d,
        wave_21e_transcripts_verified=verified_21e,
        audit_errata=bundle.audit_errata,
    )


@jezz_callable
def run_claims_cli(
    argv: Sequence[BoundedText] | None = None,
    *,
    stdout: Annotated[io.TextIOBase, InstanceGuard(io.TextIOBase)] | None = None,
) -> Annotated[int, Field(ge=0, le=2)]:
    """CLI entrypoint for ``python benchmarks/verify_published_claims.py``."""
    out = stdout if stdout is not None else sys.stdout
    parser = argparse.ArgumentParser(description="Verify published whitepaper telemetry claims.")
    parser.add_argument("--metrics-file", type=Path, default=_DEFAULT_METRICS_FILE)
    parser.add_argument("--format", dest="fmt", choices=("markdown", "json"), default="markdown")
    ns = parser.parse_args(list(argv) if argv is not None else None)

    resolved = Path(ns.metrics_file).resolve()
    contained = ContainedPath.from_parts(resolved.parent, resolved.name)
    bundle = PublishedMetricsBundle.model_validate_json(read_bounded_text(contained))
    candidate_res = ContainedPath.from_parts(resolved.parent, _RESULTS_DIR_NAME).resolved_path
    anchor = resolved.parent if candidate_res.is_dir() else _BENCHMARKS_DIR
    report = verify_published_bundle(bundle, raw_anchor_dir=anchor)
    rendered = report.model_dump_json(indent=2) if ns.fmt == "json" else report.to_markdown()
    out.write(f"{rendered}\n")
    out.flush()
    return 0 if report.all_passed else 1


if __name__ == "__main__":
    raise SystemExit(run_claims_cli())
