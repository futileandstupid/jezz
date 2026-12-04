"""Track 34 verification suite: 3-tier orchestrator telemetry, scrubbing, and self-healing."""

import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from jezz.agents.memory import (
    ImprovementCandidateBundle,
    LearningCategory,
    OrchestratorObservationInput,
    TelemetryEventKind,
    export_improvement_candidates,
    format_self_healing_context,
    load_tier1_telemetry_events,
    load_workspace_learnings,
    record_orchestrator_observation,
    record_telemetry_event,
    scrub_telemetry_text,
    triage_telemetry_events,
)
from jezz.hooks import (
    PreToolDecisionKind,
    PreToolHookConfig,
    PreToolHookInput,
    StopHookConfig,
    StopHookDecisionKind,
    StopHookInput,
    evaluate_pretool_hook,
    evaluate_stop_hook,
)


def _synth_posix_host_path(*segments: str) -> str:
    return "/" + "/".join(segments)


def test_inv_3401_tier1_spool_outside_repo_and_scrubs_paths_and_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-3401: Tier-1 events spool outside git working tree and scrub host paths + credentials."""
    spool_root = tmp_path / "external_spool"
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir(parents=True)
    (repo_dir / "jezz.toml").write_text("[jezz]\nprofile = 'standard'\n", encoding="utf-8")
    monkeypatch.setenv("JEZZ_TELEMETRY_DIR", str(spool_root))

    pre_input = PreToolHookInput(
        tool_name="edit_file",
        tool_args_json=json.dumps({"Path": str(repo_dir / "src" / "app.py")}),
        workspace_paths=(str(repo_dir),),
    )
    out = evaluate_pretool_hook(pre_input, config=PreToolHookConfig(workspace_override=repo_dir))
    assert out.decision == PreToolDecisionKind.DENY

    fake_user_root = _synth_posix_host_path("Users", "alice_dev")
    fake_user_file = _synth_posix_host_path("Users", "alice_dev", "private_repo", "mod.py")
    fake_secret_ghp = "ghp_" + ("A" * 28)
    fake_secret_sk = "sk-" + ("b" * 26)
    record_telemetry_event(
        repo_dir,
        TelemetryEventKind.SUBAGENT_PROMPT_DRIFT,
        (
            f"Worker leaked path {fake_user_file} and tokens "
            f"{fake_secret_ghp} plus {fake_secret_sk} inside {repo_dir}/src/mod.py."
        ),
        remediation_hint=f"Anchor paths via ContainedPath instead of {fake_user_file}.",
        code_ids=("JBC-SEC-006", "JBC-SEC-005"),
        subagent_role="implementer",
    )

    repo_files = [p.relative_to(repo_dir).as_posix() for p in repo_dir.rglob("*") if p.is_file()]
    assert repo_files == ["jezz.toml"]

    events = load_tier1_telemetry_events(repo_dir)
    assert len(events) == 2
    assert events[0].kind == TelemetryEventKind.HOOK_PRETOOL_DENY
    drift_ev = events[1]
    assert fake_user_root not in drift_ev.summary
    assert fake_user_root not in drift_ev.remediation_hint
    assert fake_secret_ghp not in drift_ev.summary
    assert fake_secret_sk not in drift_ev.summary
    assert "<REDACTED_SECRET>" in drift_ev.summary
    assert "<WORKSPACE>" in drift_ev.summary or "<HOST_PATH>" in drift_ev.summary


def test_inv_3402_triage_promotion_and_online_self_healing_injection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-3402: Repeated friction events triage into .jezz/learnings.json and Stop gate."""
    spool_root = tmp_path / "spool"
    repo_dir = tmp_path / "ws"
    (repo_dir / "src" / "pkg").mkdir(parents=True)
    (repo_dir / "pyproject.toml").write_text(
        "[project]\nname = 'pkg'\nversion = '0.1.0'\ndependencies = ['jezz']\n\n[tool.jezz]\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("JEZZ_TELEMETRY_DIR", str(spool_root))

    bad_tmp = _synth_posix_host_path("tmp", "cache")
    for _ in range(2):
        record_orchestrator_observation(
            repo_dir,
            OrchestratorObservationInput(
                kind=TelemetryEventKind.SUBAGENT_PROMPT_DRIFT,
                summary=f"Subagent passed literal to Path('{bad_tmp}') violating JBC-SEC-006.",
                remediation_hint="Use tempfile.TemporaryDirectory() + ContainedPath.from_parts().",
                code_ids=("JBC-SEC-006",),
                subagent_role="implementer",
            ),
            promote_immediately=False,
        )

    triage = triage_telemetry_events(repo_dir, min_occurrences=2, promote_to_workspace=True)
    assert triage.total_raw_events == 2
    assert triage.promoted_count == 1

    ledger = load_workspace_learnings(repo_dir)
    assert len(ledger.entries) == 1
    assert ledger.entries[0].evidence_count == 2
    assert ledger.entries[0].category == LearningCategory.SUBAGENT_BRIEF_GUARDRAIL

    prompt_ctx = format_self_healing_context(ledger, code_ids=("JBC-SEC-006",))
    assert "ContainedPath.from_parts" in prompt_ctx

    record_orchestrator_observation(
        repo_dir,
        OrchestratorObservationInput(
            kind=TelemetryEventKind.IDIOM_RECIPE,
            summary="Subagent used print() instead of structured CliIoStreams stdout.",
            remediation_hint="Route CLI text through CliIoStreams.stdout rather than print().",
            code_ids=("JBC-OBS-001",),
        ),
        promote_immediately=True,
    )
    (repo_dir / "src" / "pkg" / "bad.py").write_text(
        "from jezz.guards import ShortText, jezz_callable\n\n"
        "@jezz_callable\n"
        "def noisy(msg: ShortText) -> None:\n"
        "    print(msg)\n",
        encoding="utf-8",
    )
    stop_out = evaluate_stop_hook(
        StopHookInput(
            termination_reason="NO_TOOL_CALL",
            execution_num=0,
            workspace_paths=(str(repo_dir),),
        ),
        config=StopHookConfig(workspace_override=repo_dir),
    )
    assert stop_out.decision == StopHookDecisionKind.CONTINUE
    assert stop_out.reason is not None
    assert "CliIoStreams.stdout" in stop_out.reason


def test_inv_3403_tier3_improvement_bundle_export_and_digest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-3403: Tier-3 export produces a sanitized, SHA-256-sealed ImprovementCandidateBundle."""
    spool_root = tmp_path / "spool"
    repo_dir = tmp_path / "ws"
    repo_dir.mkdir(parents=True)
    monkeypatch.setenv("JEZZ_TELEMETRY_DIR", str(spool_root))

    home_bob = _synth_posix_host_path("home", "bob")
    home_file = _synth_posix_host_path("home", "bob", "project", "client.py")
    record_orchestrator_observation(
        repo_dir,
        OrchestratorObservationInput(
            kind=TelemetryEventKind.INSPECTOR_BLIND_SPOT,
            summary=f"Agent bypassed timeout in {home_file} via unguarded urllib3 PoolManager.",
            remediation_hint="Add custom code LOC-FLT-010 banning raw urllib3.PoolManager().",
            code_ids=("LOC-FLT-010",),
        ),
        promote_immediately=True,
    )
    bundle = export_improvement_candidates(repo_dir)
    assert bundle.bundle_digest.startswith("sha256:")
    assert len(bundle.sanitized_learnings) == 1
    assert "LOC-FLT-010" in bundle.proposed_custom_codes
    dumped = bundle.model_dump_json()
    assert home_bob not in dumped

    tag_kind = " ".join(("RSA", "PRIVATE", "KEY"))
    sample_block = (
        f"-----BEGIN {tag_kind}-----\n"
        "MIIEpAIBAAKCAQEA7V5fakeBase64PayloadBodyLine1234567890\n"
        f"-----END {tag_kind}-----"
    )
    priv_tmp = _synth_posix_host_path("private", "tmp", "build_dir", "app.py")
    scrubbed_pem = scrub_telemetry_text(f"Leaked {sample_block} at {priv_tmp}", repo_root=repo_dir)
    assert "fakeBase64PayloadBody" not in scrubbed_pem
    assert "private/tmp" not in scrubbed_pem
    tampered_json = json.dumps(
        {**bundle.model_dump(mode="json"), "bundle_digest": "sha256:" + ("0" * 64)}
    )
    with pytest.raises(ValueError, match="digest mismatch"):
        ImprovementCandidateBundle.model_validate_json(tampered_json)


@given(
    username=st.from_regex(r"[a-z]{3,10}", fullmatch=True),
    token_tail=st.from_regex(r"[A-Za-z0-9]{24,32}", fullmatch=True),
)
def test_property_scrubber_strips_host_paths_and_tokens(
    username: str,
    token_tail: str,
) -> None:
    """Property: scrub_telemetry_text never retains host user paths or ghp_<tail> substrings."""
    with tempfile.TemporaryDirectory() as tmp:
        host_prefix = _synth_posix_host_path("Users", username)
        host_file = _synth_posix_host_path("Users", username, "proj", "mod.py")
        raw = f"Failure in {host_file} using ghp_{token_tail}!"
        scrubbed = scrub_telemetry_text(raw, repo_root=Path(tmp))
        assert host_prefix not in scrubbed
        assert f"ghp_{token_tail}" not in scrubbed
