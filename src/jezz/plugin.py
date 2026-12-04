"""Portable Antigravity plugin generator and workspace bootstrapper for ``jezz init``."""

import importlib.resources
import json
import shutil
import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    LoopBudget,
    jezz_callable,
    read_bounded_text,
)

JEZZ_REPO_URL: Final[str] = "https://github.com/futileandstupid/jezz"
PRETOOL_HOOK_MATCHER: Final[str] = (
    "edit_file|write_file|multi_edit|replace_file_content|create_file|delete_file|"
    "run_command|execute_terminal_command|bash|call_mcp_tool|"
    ".*apply_patch.*|.*rename.*|.*reformat_file.*|.*optimize_imports.*|.*onboard_custom_code.*"
)

_SCAFFOLD_SKIP_DIRS: Final[frozenset[str]] = frozenset(
    {
        "node_modules",
        "target",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        "dist",
        ".git",
    }
)

_RULES_AGENTS_MD: Final[str] = """# Jezz Statutory Engineering Rules (JBC v1.3 & PCE)

## Methodology & Mechanical Permit Enforcement
- Govern engineering work via **Permit-and-Contract Engineering (`PCE`)**.
- Never frame deliverables around Agile ceremonies, persona user stories (`As a ..., I want ...`),
  or Markdown task checklists (`- [ ]`). Express requirements as falsifiable `DomainInvariant`s
  and disjoint `ModuleWriteScope`s.
- **Mandatory PreToolUse Permit Lease:** Governed source mutations are mechanically gated by
  `jezz-pce-pretool-gate`. Before editing governed files, open a signed `ActiveWorkPermit` via
  `pce_open_permit` (after `pce_start_intake` + `pce_seal_charter` on greenfield/multi-slice
  visions), author failing reproduction/property tests in `test_files`, attest failure via
  `pce_verify_red_test` to unlock `SYNTHESIZE_GREEN`, and seal via `pce_seal_permit`.
- Never hardcode filesystem paths (`JBC-SEC-006`). Calculate every path dynamically from known
  file, package, or injected root anchors (`Path(__file__).resolve()`, `importlib.resources`,
  `tmp_path` / `tempfile`, or `ContainedPath.from_parts(anchor, rel)`).

## Statutory Verification Workflow
- Before writing or editing non-trivial source modules (`.py`, `.ts`, `.tsx`, `.rs`, `.go`),
  dry-run candidate source buffers in memory via MCP tool `jbc_preview_source` (`0` unwaived
  `RED_TAG` violations, including whole-workspace `JBC-COG-003` / `JBC-COG-006` topology,
  encapsulation, custom codes, and inter-procedural call-flow checks) and verify contract
  non-vacuity and deductive postconditions via `jbc_prove_contracts`.
- Use `jbc_get_code`, `jbc_list_codes`, `jbc_verify_custom_code`, `jbc_onboard_custom_code`,
  `jbc_assess_lot_line`, `jbc_extract_blueprint`, `jbc_verify_blueprint_lvs`, `jbc_prove_contracts`,
  `pce_record_observation`, or `jbc_query_ast_graph` to inspect normative and custom building
  codes, lot-line shear, blueprint `LVS` equivalence, Z3 contract proofs, and orchestrator
  learnings.
- Before ending any turn that modifies governed source files, seal the active permit via
  `pce_seal_permit`, verify clean occupancy via `jbc_inspect_differential`, and run workspace
  dynamic gates (`uv run pytest`, `uv run mypy .`, `uv run ruff check .` for Python;
  `tsc`/`vitest`, `cargo test`, or `go test` for polyglot modules).
"""

_PCE_SKILL_MD: Final[str] = """---
name: pce
description: >-
  Executes the 5-phase Permit-and-Contract Engineering (PCE) workflow and enforces Jezz Software
  Building Code (JBC Edition 1.3 + custom codes) occupancy gates across Python, TypeScript, Rust,
  and Go. Activate when eliciting project charters, opening work permits, authoring custom codes,
  writing or renovating code under JBC governance, or auditing PCE engineering dossiers.
---

# Permit-and-Contract Engineering (`PCE`) Runbook

Execute engineering tasks through the five statutory `PCE` phases rather than unverified prose
specifications.

## Mode 1: Interactive Co-Engineering via `jezz` MCP Tools

1. **Phase 0/I — Charter & Mandate (`BHV-05` / `BHV-01 FRAME` / `BHV-02 ELICIT`):**
   - For greenfield or multi-slice project visions, run `pce_start_intake` to capture workspace,
     CLI, and package reality (`RealityProbeEvidence`), interview the user across all three
     mandatory axes (`domain_ontology`, `hazard_mutation_policy`, `scope_and_exclusions`), and
     seal a topologically ordered permit queue via `pce_seal_charter` before mutating code.
   - Establish falsifiable invariants (`INV-001`, ...) mapped to concrete AST/CST verification
     symbols and pairwise-disjoint `ModuleWriteScope`s; evaluate package/compartment placement
     with `jbc_assess_lot_line` when introducing new capabilities.
2. **Phase II — WorkPermit Lease (`BHV-03 BIND_CODES` / `BHV-04 INSPECT_CODE`):**
   - Open an `ActiveWorkPermit` via `pce_open_permit` (`jezz permit open`) to unlock `test_files`
     under `PreToolUse` enforcement. Inspect baseline compliance with `jbc_inspect_workspace`,
     `jbc_inspect_differential`, `jbc_extract_blueprint`, or `jbc_query_ast_graph`.
3. **Phase III — Contract & `RED` Instrumentation (`BHV-14 SPECIFY` / `BHV-15 INSTRUMENT`):**
   - Follow archetype bifurcation (`build_abductive_bugfix_graph` reproduction-first `RED` proof on
     defects vs. `build_greenfield_contract_first_graph` contract + property-suite synthesis).
   - Author deterministic reproduction or property tests inside permitted `test_files` and call
     `pce_verify_red_test` (`jezz permit verify-red`) to attest `RED` failure against unmodified
     `HEAD` prior to mutating implementation files (`impl_files`).
   - Validate candidate `.py`, `.ts`, `.tsx`, `.rs`, and `.go` buffers in memory with
     `jbc_preview_source` and verify Z3 contract non-vacuity via `jbc_prove_contracts`.
4. **Phase IV — Scoped Construction (`BHV-16 SYNTHESIZE` / `BHV-17 REFACTOR`):**
   - Implement or refactor strictly within authorized `ModuleWriteScope`s; record orchestrator
     observations or subagent prompt drift via `pce_record_observation`.
5. **Phase V — Occupancy Seal (`BHV-18` / `BHV-19` / `BHV-21`):**
   - Seal the active permit via `pce_seal_permit` (`jezz permit seal`), confirm zero unwaived
     `JBC` + custom code violations via `jbc_inspect_differential`, deductive Z3 contract proofs
     via `jbc_prove_contracts`, and dynamic ecosystem gates.

## Mode 2: Autonomous `jezz` CLI Delegation

- **Workspace Bootstrap & Polyglot Starter Scaffolds:**
  `uv run jezz init <repo> [--scaffold python|typescript|rust|go] [--pre-commit]`
- **Stateful WorkPermit Lifecycle:**
  `uv run jezz permit status|open|verify-red|seal <repo>`
- **Custom Building Codes (Authoring, Verification, & Onboarding):**
  `uv run jezz codes list|verify|create|onboard <repo>`
- **Orchestrator Telemetry & Self-Healing Learnings:**
  `uv run jezz learn record|triage|promote|export <repo>`
- **Polyglot Z3 Symbolic Contract Discharge:**
  `uv run jezz prove <repo> [--target-dir <subpath>] [--symbol <name>] [--require-deductive]`
- **Blueprint CAD Viewer & Coarse-Grained LVS Gate:**
  `uv run jezz blueprint <repo> [--write-html blueprint.html] [--write-json blueprint.json]`
- **Controlled Benchmark & Weighted Rubric Matrix:**
  `uv run jezz benchmark <work_dir> [--language python|typescript|rust|go|all] [--rubric]`
"""


class PluginInstallScope(StrEnum):
    """Target installation scope for the Antigravity ``jezz`` plugin bundle."""

    WORKSPACE = "workspace"
    GLOBAL = "global"
    NONE = "none"


class ScaffoldTemplate(StrEnum):
    """Canonical turnkey polyglot starter templates shipped with ``jezz init --scaffold``."""

    PYTHON = "python"
    TYPESCRIPT = "typescript"
    RUST = "rust"
    GO = "go"


class PluginInstallSpec(BaseModel):
    """Declarative specification for ``initialize_jezz_workspace``."""

    model_config = STRICT_FROZEN_CONFIG

    repo_root: Path
    scope: PluginInstallScope = PluginInstallScope.WORKSPACE
    scaffold: ScaffoldTemplate | None = None
    global_config_dir: Path | None = None
    jezz_executable: Path | None = None
    default_model: IdentifierStr = "google:gemini-3.8-flash"
    overwrite: bool = False
    install_pre_commit: bool = False
    bootstrap_pyproject: bool = True


class WorkspaceInitReport(BaseModel):
    """Structured ledger of artifacts created or preserved by ``jezz init``."""

    model_config = STRICT_FROZEN_CONFIG

    repo_root: Path
    plugin_scope: PluginInstallScope
    scaffold_applied: ScaffoldTemplate | None = None
    plugin_dir: Path | None = None
    jezz_executable: Path
    written_files: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    skipped_files: Annotated[
        tuple[BoundedText, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=128),
    ] = ()
    pyproject_updated: bool = False
    pre_commit_installed: bool = False

    @jezz_callable
    def to_markdown(self) -> BoundedText:
        """Render a concise Markdown summary of ``jezz init`` actions."""
        lines = [
            f"# Jezz Workspace Initialization — `{self.repo_root.name}`",
            f"- **Workspace Root:** `{self.repo_root}`",
            f"- **Plugin Scope:** `{self.plugin_scope}`",
        ]
        if self.scaffold_applied is not None:
            lines.append(f"- **Scaffold Template:** `{self.scaffold_applied}`")
        lines.extend(
            [
                f"- **Jezz Executable:** `{self.jezz_executable}`",
                f"- **`pyproject.toml` Updated:** `{self.pyproject_updated}`",
                f"- **Git Pre-Commit Installed:** `{self.pre_commit_installed}`",
            ]
        )
        if self.plugin_dir is not None:
            lines.append(f"- **Plugin Directory:** `{self.plugin_dir}`")
        if self.written_files:
            lines.extend(["", "## Written Artifacts"])
            lines.extend(f"- `{item}`" for item in self.written_files)
        if self.skipped_files:
            lines.extend(["", "## Preserved Existing Artifacts (Use `--overwrite` to Replace)"])
            lines.extend(f"- `{item}`" for item in self.skipped_files)
        return "\n".join(lines)


@jezz_callable
def resolve_scaffold_template_dir(template: ScaffoldTemplate) -> Path:
    """Resolve the bundled or editable-checkout starter template directory dynamically."""
    pkg_root = Path(str(importlib.resources.files("jezz"))).resolve()
    bundled = ContainedPath.from_parts(pkg_root, f"_templates/{template.value}")
    if bundled.resolved_path.is_dir():
        return bundled.resolved_path
    checkout_root = Path(__file__).resolve().parents[2]
    checkout_tpl = ContainedPath.from_parts(checkout_root, f"templates/{template.value}")
    if checkout_tpl.resolved_path.is_dir():
        return checkout_tpl.resolved_path
    msg = f"Bundled starter template '{template.value}' could not be located."
    raise FileNotFoundError(msg)


@jezz_callable
def resolve_jezz_executable(preferred_repo: Path | None = None) -> Path:
    """Locate the canonical ``jezz`` CLI executable for MCP and lifecycle hook commands."""
    if preferred_repo is not None:
        local_venv_bin = preferred_repo.resolve() / ".venv" / "bin" / "jezz"
        if local_venv_bin.is_file():
            return local_venv_bin
    sibling_bin = Path(sys.executable).resolve().parent / "jezz"
    if sibling_bin.is_file():
        return sibling_bin
    found = shutil.which("jezz")
    if found is not None:
        return Path(found).resolve()
    return sibling_bin


_DYNAMIC_PLUGIN_WORKSPACE_PREFIX: Final[str] = (
    'REPO_ROOT="$(CDPATH= cd -- "${PLUGIN_ROOT:-.}/../../.." && pwd)"; '
    'JEZZ_BIN="$REPO_ROOT/.venv/bin/jezz"; '
    '[ -x "$JEZZ_BIN" ] || JEZZ_BIN=jezz; '
)


def _build_mcp_config_json(scope: PluginInstallScope) -> str:
    if scope == PluginInstallScope.WORKSPACE:
        entry = {
            "command": "sh",
            "args": [
                "-c",
                f'{_DYNAMIC_PLUGIN_WORKSPACE_PREFIX}exec "$JEZZ_BIN" mcp --root "$REPO_ROOT"',
            ],
        }
    else:
        entry = {
            "command": "jezz",
            "args": ["mcp"],
        }
    return json.dumps({"mcpServers": {"jezz": entry}}, indent=2) + "\n"


def _build_hooks_json(scope: PluginInstallScope) -> str:
    stop_cmd = (
        f'{_DYNAMIC_PLUGIN_WORKSPACE_PREFIX}exec "$JEZZ_BIN" hook stop --root "$REPO_ROOT"'
        if scope == PluginInstallScope.WORKSPACE
        else "exec jezz hook stop --require-marker"
    )
    pretool_cmd = (
        f'{_DYNAMIC_PLUGIN_WORKSPACE_PREFIX}exec "$JEZZ_BIN" hook pre-tool --root "$REPO_ROOT"'
        if scope == PluginInstallScope.WORKSPACE
        else "exec jezz hook pre-tool --require-marker"
    )
    payload = {
        "jezz-pce-pretool-gate": {
            "PreToolUse": [
                {
                    "matcher": PRETOOL_HOOK_MATCHER,
                    "hooks": [
                        {
                            "type": "command",
                            "command": pretool_cmd,
                            "timeout": 10,
                        }
                    ],
                }
            ]
        },
        "jezz-jbc-stop-gate": {
            "Stop": [
                {
                    "type": "command",
                    "command": stop_cmd,
                    "timeout": 15,
                }
            ]
        },
    }
    return json.dumps(payload, indent=2) + "\n"


def _build_plugin_manifest_json() -> str:
    payload = {
        "name": "jezz",
        "repository": JEZZ_REPO_URL,
    }
    return json.dumps(payload, indent=2) + "\n"


def _write_or_skip_contained(
    anchor_dir: Path,
    rel_path: str,
    content: str,
    *,
    overwrite: bool,
    executable: bool = False,
) -> tuple[bool, str]:
    target = ContainedPath.from_parts(anchor_dir, rel_path)
    display = str(target.resolved_path)
    if target.resolved_path.exists() and not overwrite:
        return False, display
    target.resolved_path.parent.mkdir(parents=True, exist_ok=True)
    with target.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(content)
    if executable:
        target.resolved_path.chmod(0o755)
    return True, display


def _materialize_scaffold_template(
    template_dir: Path,
    resolved_repo: Path,
    *,
    overwrite: bool,
) -> tuple[list[str], list[str]]:
    written: list[str] = []
    skipped: list[str] = []
    budget = LoopBudget(max_steps=4096)
    for src_path in sorted(template_dir.rglob("*")):
        budget.tick()
        if not src_path.is_file():
            continue
        rel_parts = src_path.relative_to(template_dir).parts
        if any(part in _SCAFFOLD_SKIP_DIRS for part in rel_parts):
            continue
        rel_posix = "/".join(rel_parts)
        content = read_bounded_text(ContainedPath.from_parts(template_dir, rel_posix))
        did_write, full_str = _write_or_skip_contained(
            resolved_repo,
            rel_posix,
            content,
            overwrite=overwrite,
        )
        (written if did_write else skipped).append(full_str)
    return written, skipped


def _resolve_plugin_target_dir(spec: PluginInstallSpec, resolved_repo: Path) -> Path | None:
    if spec.scope == PluginInstallScope.NONE:
        return None
    if spec.scope == PluginInstallScope.WORKSPACE:
        return ContainedPath.from_parts(resolved_repo, ".agents/plugins/jezz").resolved_path
    base_global = (
        spec.global_config_dir.resolve()
        if spec.global_config_dir is not None
        else (Path.home() / ".gemini" / "config").resolve()
    )
    base_global.mkdir(parents=True, exist_ok=True)
    return ContainedPath.from_parts(base_global, "plugins/jezz").resolved_path


def _install_plugin_bundle(
    plugin_dir: Path,
    spec: PluginInstallSpec,
) -> tuple[list[str], list[str]]:
    plugin_dir.mkdir(parents=True, exist_ok=True)
    files = (
        ("plugin.json", _build_plugin_manifest_json()),
        ("mcp_config.json", _build_mcp_config_json(spec.scope)),
        ("hooks.json", _build_hooks_json(spec.scope)),
        ("rules/AGENTS.md", _RULES_AGENTS_MD),
        ("skills/pce/SKILL.md", _PCE_SKILL_MD),
    )
    written: list[str] = []
    skipped: list[str] = []
    for rel_name, text in files:
        did_write, full_str = _write_or_skip_contained(
            plugin_dir,
            rel_name,
            text,
            overwrite=spec.overwrite,
        )
        (written if did_write else skipped).append(full_str)
    return written, skipped


def _maybe_bootstrap_pyproject(
    resolved_repo: Path,
    default_model: str,
) -> tuple[bool, str | None]:
    if ContainedPath.from_parts(resolved_repo, "jezz.toml").resolved_path.is_file():
        return False, None
    pyproject = ContainedPath.from_parts(resolved_repo, "pyproject.toml")
    if not pyproject.resolved_path.is_file():
        return False, None
    existing = read_bounded_text(pyproject)
    if "[tool.jezz" in existing:
        return False, None
    sep = "" if existing.endswith("\n") else "\n"
    stanza = f'{sep}\n[tool.jezz.models]\ndefault = "{default_model}"\n'
    with pyproject.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(existing + stanza)
    return True, str(pyproject.resolved_path)


def _maybe_install_pre_commit(
    resolved_repo: Path,
    *,
    overwrite: bool,
) -> tuple[bool, str | None, str | None]:
    git_dir = ContainedPath.from_parts(resolved_repo, ".git")
    if not git_dir.resolved_path.is_dir():
        return False, None, None
    script = (
        "#!/bin/sh\n"
        "# Statutory JBC Differential Occupancy Ratchet (dynamically anchored to repo root)\n"
        'HOOK_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n'
        'REPO_ROOT="$(CDPATH= cd -- "$HOOK_DIR/../.." && pwd)"\n'
        'JEZZ_BIN="$REPO_ROOT/.venv/bin/jezz"\n'
        '[ -x "$JEZZ_BIN" ] || JEZZ_BIN=jezz\n'
        'exec "$JEZZ_BIN" inspect "$REPO_ROOT" --staged\n'
    )
    did_write, path_str = _write_or_skip_contained(
        resolved_repo,
        ".git/hooks/pre-commit",
        script,
        overwrite=overwrite,
        executable=True,
    )
    if did_write:
        return True, path_str, None
    return False, None, path_str


def _ensure_target_workspace_dir(spec: PluginInstallSpec) -> Path:
    resolved_repo = spec.repo_root.resolve()
    if spec.scaffold is not None:
        resolved_repo.mkdir(parents=True, exist_ok=True)
    if not resolved_repo.is_dir():
        msg = f"Target workspace directory does not exist: '{spec.repo_root}'."
        raise FileNotFoundError(msg)
    return resolved_repo


@jezz_callable
def initialize_jezz_workspace(spec: PluginInstallSpec) -> WorkspaceInitReport:
    """Install the Antigravity ``jezz`` plugin bundle and optional workspace config hooks."""
    resolved_repo = _ensure_target_workspace_dir(spec)
    jezz_exe = (
        spec.jezz_executable.resolve()
        if spec.jezz_executable is not None
        else resolve_jezz_executable(resolved_repo)
    )
    written: list[str] = []
    skipped: list[str] = []

    if spec.scaffold is not None:
        tpl_dir = resolve_scaffold_template_dir(spec.scaffold)
        s_written, s_skipped = _materialize_scaffold_template(
            tpl_dir, resolved_repo, overwrite=spec.overwrite
        )
        written.extend(s_written)
        skipped.extend(s_skipped)

    plugin_dir = _resolve_plugin_target_dir(spec, resolved_repo)
    if plugin_dir is not None:
        p_written, p_skipped = _install_plugin_bundle(plugin_dir, spec)
        written.extend(p_written)
        skipped.extend(p_skipped)

    pyproject_updated, updated_path = (
        _maybe_bootstrap_pyproject(resolved_repo, spec.default_model)
        if spec.bootstrap_pyproject
        else (False, None)
    )
    if updated_path is not None:
        written.append(updated_path)

    pre_commit_installed, hook_written, hook_skipped = (
        _maybe_install_pre_commit(resolved_repo, overwrite=spec.overwrite)
        if spec.install_pre_commit
        else (False, None, None)
    )
    if hook_written is not None:
        written.append(hook_written)
    if hook_skipped is not None:
        skipped.append(hook_skipped)

    return WorkspaceInitReport(
        repo_root=resolved_repo,
        plugin_scope=spec.scope,
        scaffold_applied=spec.scaffold,
        plugin_dir=plugin_dir,
        jezz_executable=jezz_exe,
        written_files=tuple(written),
        skipped_files=tuple(skipped),
        pyproject_updated=pyproject_updated,
        pre_commit_installed=pre_commit_installed,
    )
