"""Argument parser construction for the ``jezz`` CLI subcommands."""

import argparse
from pathlib import Path
from typing import Annotated

from jezz.agents import PromptCacheMode, TelemetryEventKind
from jezz.cli_blueprint import register_blueprint_parser, register_prove_parser
from jezz.cli_interactive import (
    register_charter_parser,
    register_hook_parser,
    register_init_parser,
    register_interactive_workflow_flags,
)
from jezz.codes.complexity import PermitProfile
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.codes.taxonomy import CodeSeverity
from jezz.guards import InstanceGuard, jezz_callable

type GuardedArgParser = Annotated[
    argparse.ArgumentParser,
    InstanceGuard(argparse.ArgumentParser),
]


def _add_repo_and_format_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "repo_path",
        nargs="?",
        type=Path,
        default=None,
        help="Target workspace root directory (defaults to current directory).",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("markdown", "json"),
        default="markdown",
    )


def _register_model_routing_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--model",
        default=None,
        help="Default Pydantic AI model ID (overrides [tool.jezz.models] when passed).",
    )
    parser.add_argument(
        "--architect-model",
        dest="architect_model",
        default=None,
        help="Model override for FRAME, DECOMPOSE, SPECIFY, and HYPOTHESIZE specialists.",
    )
    parser.add_argument(
        "--builder-model",
        dest="builder_model",
        default=None,
        help="Model override for PROVISION, INSTRUMENT, SYNTHESIZE, and REFACTOR specialists.",
    )
    parser.add_argument(
        "--inspector-model",
        dest="inspector_model",
        default=None,
        help="Model override for INSPECT_CODE, INSPECT_ENV, CONSULT, and CURATE_MEMORY.",
    )
    parser.add_argument(
        "--prompt-cache",
        dest="prompt_cache",
        choices=tuple(m.value for m in PromptCacheMode),
        default=None,
        help="Prompt-caching policy across specialist turns (default: auto).",
    )


def _register_secret_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--secret-uri",
        "--api-key-uri",
        "--pass-uri",
        dest="secret_uri",
        default=None,
        help=(
            "Secret URI (env://VAR, pass://vault/item/field, op://vault/item/field, "
            "or keychain://service/account) for model API key."
        ),
    )
    parser.add_argument(
        "--agent-reason",
        dest="agent_reason",
        default=None,
        help="Audit reason propagated to secret providers (e.g. PROTON_PASS_AGENT_REASON).",
    )


def _register_workflow_subparser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
    *,
    name: str,
    help_text: str,
) -> None:
    p_wf = sub.add_parser(name, help=help_text)
    p_wf.add_argument("repo_path", type=Path, help="Target workspace root directory.")
    _register_model_routing_flags(p_wf)
    src_grp = p_wf.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--prompt", default=None, help="Raw engineering task prompt.")
    src_grp.add_argument("--mandate", type=Path, default=None, help="EngineeringMandate JSON file.")
    src_grp.add_argument(
        "--resume-elicitation",
        type=Path,
        default=None,
        help="Path to halted ElicitationTicket JSON to resume via ELICIT -> FRAME.",
    )
    p_wf.add_argument(
        "--clarification",
        dest="clarifications",
        action="append",
        default=None,
        help="Authoritative answer resolving open ambiguity (repeatable).",
    )
    p_wf.add_argument(
        "--write-elicitation",
        type=Path,
        default=None,
        help="File path to save ElicitationTicket JSON if halted at BHV-02 ELICIT.",
    )
    p_wf.add_argument("--permit", type=Path, default=None, help="Optional CodePermit JSON file.")
    p_wf.add_argument(
        "--profile",
        choices=tuple(p.value for p in PermitProfile),
        default=None,
        help="Optional JBC threshold profile ('standard' or 'strict_internal').",
    )
    p_wf.add_argument(
        "--ratchet",
        action="store_true",
        default=False,
        help="Enforce Differential Occupancy Ratchet scoped to authorized/modified files.",
    )
    p_wf.add_argument("--gate-runner", choices=("subprocess", "in-process"), default="subprocess")
    p_wf.add_argument(
        "--gate-timeout",
        dest="gate_timeout",
        type=float,
        default=None,
        help="Per-subprocess gate timeout in seconds ((0, 1800], overrides [tool.jezz.gates]).",
    )
    p_wf.add_argument("--timeout-sec", type=float, default=600.0)
    p_wf.add_argument("--write-dossier", default=None, help="Relative path to save dossier JSON.")
    register_interactive_workflow_flags(p_wf)
    _register_secret_flags(p_wf)
    p_wf.add_argument(
        "--format", dest="output_format", choices=("markdown", "json"), default="markdown"
    )


def _register_benchmark_subparser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p_bmk = sub.add_parser(
        "benchmark",
        help="Run Track 4/7/35 pydantic-evals A/B & testing-matrix benchmark.",
    )
    p_bmk.add_argument("work_dir", type=Path, help="Scratch directory for isolated workspaces.")
    _register_model_routing_flags(p_bmk)
    p_bmk.add_argument(
        "--suite",
        dest="suites",
        action="append",
        default=None,
        help="Repeatable matrix suite (<label>=<provider:model>[@<cache>] or arch:...,build:...).",
    )
    p_bmk.add_argument("--max-concurrency", type=int, default=2)
    p_bmk.add_argument(
        "--language",
        dest="benchmark_language",
        choices=(*(lang.value for lang in SupportedLanguage), "all"),
        default=None,
        help="Target benchmark language ('python', 'typescript', 'rust', 'go', or 'all').",
    )
    p_bmk.add_argument("--case-id", dest="case_ids", action="append", default=None)
    p_bmk.add_argument(
        "--matrix",
        dest="use_testing_matrix",
        action="store_true",
        default=False,
        help="Execute the 5-archetype Agent Testing Matrix dataset (Track 35).",
    )
    p_bmk.add_argument(
        "--matrix-catalog",
        dest="matrix_catalog",
        action="store_true",
        default=False,
        help="Emit 5-archetype Agent Testing Matrix catalog and rubric weights without LLM runs.",
    )
    p_bmk.add_argument(
        "--rubric",
        dest="emit_rubric",
        action="store_true",
        default=False,
        help="Append weighted rubric grade cards (45/30/15/10 + hard veto) to Markdown output.",
    )
    p_bmk.add_argument("--trials", type=int, default=1, help="Independent trials per case (1..16).")
    p_bmk.add_argument(
        "--seed", type=int, default=20261202, help="Base deterministic seed for property oracles."
    )
    p_bmk.add_argument(
        "--no-sdd-verify-tool",
        dest="no_sdd_verify_tool",
        action="store_true",
        default=False,
        help="Disable symmetric compiler/test verify tool in Stage 4 SDD Control arm.",
    )
    p_bmk.add_argument(
        "--sdd-require-verify",
        dest="sdd_require_verify",
        action="store_true",
        default=False,
        help="Require Stage 4 SDD Control arm to call verify_workspace_draft at least once.",
    )
    p_bmk.add_argument(
        "--write-artifacts-dir",
        dest="write_artifacts_dir",
        default=None,
        help="Relative directory inside work_dir (or path) to persist workspaces and transcripts.",
    )
    p_bmk.add_argument("--gate-runner", choices=("subprocess", "in-process"), default="subprocess")
    p_bmk.add_argument("--timeout-sec", type=float, default=3600.0)
    p_bmk.add_argument("--write-json", default=None, help="Relative path inside work_dir for JSON.")
    _register_secret_flags(p_bmk)
    p_bmk.add_argument(
        "--format", dest="output_format", choices=("markdown", "json"), default="markdown"
    )


def _register_inspect_subparser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p_ins = sub.add_parser(
        "inspect",
        help="Run polyglot JBC v1.3 Rough-In or --final inspection (.py, .ts, .tsx, .rs, .go).",
    )
    p_ins.add_argument("repo_path", type=Path, help="Target repository root directory.")
    p_ins.add_argument("--target-dir", dest="target_dirs", action="append", default=None)
    p_ins.add_argument(
        "--language",
        dest="languages",
        action="append",
        choices=tuple(lang.value for lang in SupportedLanguage),
        default=None,
        help="Restrict inspection to specific language(s) (repeatable).",
    )
    p_ins.add_argument("--permit", type=Path, default=None, help="Optional CodePermit JSON file.")
    p_ins.add_argument(
        "--profile",
        choices=tuple(p.value for p in PermitProfile),
        default=None,
        help="Optional JBC threshold profile ('standard' or 'strict_internal').",
    )
    p_ins.add_argument(
        "--allow-custom-plugins",
        dest="allow_custom_plugins",
        action="store_true",
        default=False,
        help="Opt into executing SHA-256-pinned custom Python rule plugins (.jezz/plugins/*.py).",
    )
    p_ins.add_argument(
        "--final",
        dest="final",
        action="store_true",
        default=False,
        help=(
            "Execute ecosystem static-type and dynamic test-suite gates to enforce all 32 "
            "JBC v1.3 provisions (including JBC-VRF-005 and JBC-VRF-006)."
        ),
    )
    p_ins.add_argument(
        "--gate-timeout",
        dest="gate_timeout",
        type=float,
        default=None,
        help="Per-subprocess gate timeout in seconds ((0, 1800], overrides [tool.jezz.gates]).",
    )
    diff_grp = p_ins.add_mutually_exclusive_group()
    diff_grp.add_argument(
        "--changed-since",
        dest="changed_since",
        default=None,
        help="Git ref (e.g. origin/main, HEAD~1) for Differential Occupancy Ratchet.",
    )
    diff_grp.add_argument(
        "--staged",
        dest="staged",
        action="store_true",
        default=False,
        help="Ratchet only Git-staged source files in the index.",
    )
    p_ins.add_argument(
        "--as-of",
        dest="as_of",
        default=None,
        help="ISO-8601 date (YYYY-MM-DD) for evaluating CodeVariance sunset expiration.",
    )
    p_ins.add_argument(
        "--format", dest="output_format", choices=("markdown", "json"), default="markdown"
    )


def _register_mcp_subparser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    p_mcp = sub.add_parser(
        "mcp",
        help="Run the JBC v1.3 & PCE statutory MCP server over stdio.",
    )
    p_mcp.add_argument(
        "--root",
        dest="workspace_root",
        type=Path,
        default=None,
        help="Workspace root directory confining MCP operations (defaults to current directory).",
    )


def _register_permit_subparser(p_permit: argparse.ArgumentParser) -> None:
    sub = p_permit.add_subparsers(dest="permit_action", required=True)
    _add_repo_and_format_flags(
        sub.add_parser("status", help="Inspect active .jezz/active_permit.json lease.")
    )
    p_open = sub.add_parser(
        "open", help="Open an integrity-hashed ActiveWorkPermit lease from a Mandate."
    )
    _add_repo_and_format_flags(p_open)
    p_open.add_argument("--mandate", type=Path, required=True, help="EngineeringMandate JSON file.")
    p_open.add_argument("--no-red-first", dest="no_red_first", action="store_true", default=False)
    p_open.add_argument("--permit-id", dest="permit_id", default=None)

    p_red = sub.add_parser("verify-red", help="Verify failing RED baseline test to unlock src/.")
    _add_repo_and_format_flags(p_red)
    p_red.add_argument("--timeout-sec", dest="timeout_sec", type=int, default=120)

    p_seal = sub.add_parser("seal", help="Verify GREEN gates, JBC, & Z3 to seal WorkPermit.")
    _add_repo_and_format_flags(p_seal)
    p_seal.add_argument("--timeout-sec", dest="timeout_sec", type=int, default=120)
    p_seal.add_argument("--permit", type=Path, default=None, help="Optional CodePermit JSON file.")


def _register_codes_subparser(p_codes: argparse.ArgumentParser) -> None:
    sub = p_codes.add_subparsers(dest="codes_action", required=True)
    p_list = sub.add_parser("list", help="List workspace custom building codes (.jezz/codes).")
    _add_repo_and_format_flags(p_list)
    p_list.add_argument(
        "--allow-custom-plugins", dest="allow_custom_plugins", action="store_true", default=False
    )

    p_ver = sub.add_parser("verify", help="Verify a custom code TOML/JSON file against fixtures.")
    _add_repo_and_format_flags(p_ver)
    p_ver.add_argument("--code", dest="code_path", type=Path, required=True)

    p_crt = sub.add_parser("create", help="Compile & verify a custom building code from a prompt.")
    _add_repo_and_format_flags(p_crt)
    p_crt.add_argument("--code-id", dest="code_id", default="LOC-GEN-001")
    p_crt.add_argument("--prompt", required=True, help="Natural-language rule description.")
    p_crt.add_argument(
        "--severity",
        choices=tuple(s.value for s in CodeSeverity),
        default=CodeSeverity.STRUCTURAL.value,
    )
    p_crt.add_argument("--remediation", default=None)
    p_crt.add_argument("--write", action="store_true", default=False)

    p_onb = sub.add_parser("onboard", help="Onboard enforceable rules from AGENTS.md or prose.")
    _add_repo_and_format_flags(p_onb)
    grp = p_onb.add_mutually_exclusive_group(required=True)
    grp.add_argument("--from-file", dest="from_file", default=None)
    grp.add_argument("--text", dest="prose_text", default=None)
    p_onb.add_argument("--prefix", default="LOC")
    p_onb.add_argument("--write", action="store_true", default=False)


def _register_learn_subparser(p_learn: argparse.ArgumentParser) -> None:
    sub = p_learn.add_subparsers(dest="learn_action", required=True)
    p_rec = sub.add_parser("record", help="Record an orchestrator subagent/runtime observation.")
    _add_repo_and_format_flags(p_rec)
    p_rec.add_argument(
        "--kind",
        choices=tuple(k.value for k in TelemetryEventKind),
        required=True,
    )
    p_rec.add_argument("--summary", required=True)
    p_rec.add_argument("--remediation", default="")
    p_rec.add_argument("--code-id", dest="code_ids", action="append", default=None)
    p_rec.add_argument("--subagent-role", dest="subagent_role", default=None)
    p_rec.add_argument("--promote", action="store_true", default=False)

    p_tri = sub.add_parser("triage", help="Cluster Tier-1 telemetry and promote recurring recipes.")
    _add_repo_and_format_flags(p_tri)
    p_tri.add_argument("--min-occurrences", dest="min_occurrences", type=int, default=2)
    p_tri.add_argument("--promote", action="store_true", default=False)

    p_pro = sub.add_parser(
        "promote", help="Promote clustered Tier-1 telemetry into .jezz/learnings.json."
    )
    _add_repo_and_format_flags(p_pro)
    p_pro.add_argument("--min-occurrences", dest="min_occurrences", type=int, default=2)
    p_pro.set_defaults(promote=True)

    p_exp = sub.add_parser("export", help="Export sanitized SHA-256 ImprovementCandidateBundle.")
    _add_repo_and_format_flags(p_exp)
    p_exp.add_argument("--output", dest="output_path", type=Path, default=None)


@jezz_callable
def build_cli_parser() -> GuardedArgParser:
    """Construct the top-level ``argparse.ArgumentParser`` for all ``jezz`` subcommands."""
    parser = argparse.ArgumentParser(
        prog="jezz",
        description="Jezz Software Building Code (JBC v1.3) & PCE runtime CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    _register_inspect_subparser(sub)

    p_aud = sub.add_parser("audit", help="Audit a 5-phase PCE EngineeringDossier JSON file.")
    p_aud.add_argument("dossier_json", type=Path, help="Path to EngineeringDossier JSON.")
    p_aud.add_argument("--repo", type=Path, default=None, help="Workspace root for AST grounding.")
    p_aud.add_argument("--target-dir", dest="target_dirs", action="append", default=None)
    p_aud.add_argument(
        "--format", dest="output_format", choices=("markdown", "json"), default="markdown"
    )

    _register_workflow_subparser(
        sub,
        name="run",
        help_text="Execute a greenfield PCE mandate or prompt via PceWorkflowOrchestrator.",
    )
    _register_workflow_subparser(
        sub,
        name="renovate",
        help_text="Renovate a brownfield workspace via BHV-17 REFACTOR to JBC v1.3 occupancy.",
    )
    _register_benchmark_subparser(sub)
    _register_mcp_subparser(sub)
    register_init_parser(
        sub.add_parser(
            "init",
            help="Install the Antigravity jezz plugin (MCP + hooks + PCE skill) and config.",
        )
    )
    register_hook_parser(
        sub.add_parser("hook", help="Execute an Antigravity lifecycle hook handler over stdio.")
    )
    register_charter_parser(
        sub.add_parser(
            "charter",
            help="Execute Phase 0/I reality probe, 3-axis elicitation, and ProjectCharter sealing.",
        )
    )
    register_blueprint_parser(
        sub.add_parser(
            "blueprint",
            help="Extract BlueprintGraph IR, render Sheet A-1/E-1 CAD viewer, or verify LVS.",
        )
    )
    register_prove_parser(
        sub.add_parser(
            "prove",
            help="Verify polyglot contract non-vacuity and deductive WP obligations via Z3 SMT.",
        )
    )
    _register_permit_subparser(
        sub.add_parser("permit", help="Manage stateful PCE WorkPermit leases and RED->GREEN locks.")
    )
    _register_codes_subparser(
        sub.add_parser("codes", help="Manage, create, verify, and onboard custom building codes.")
    )
    _register_learn_subparser(
        sub.add_parser("learn", help="Record, triage, promote, and export orchestrator learnings.")
    )
    return parser
