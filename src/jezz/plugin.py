"""Portable Antigravity plugin generator, PreToolUse allowlists, and ``jezz init`` bootstrapper."""

import importlib.resources
import itertools
import json
import shlex
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import MappingProxyType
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
PRETOOL_HOOK_MATCHER: Final[str] = ".*"


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


READONLY_TOOL_ALLOWLIST: Final[frozenset[str]] = _words(
    "read_file view_file view_file_outline view_code_item grep_search find_by_name "
    "list_dir list_directory glob read_resource list_resources search_web read_url_content "
    "update_steps ask_question invoke_subagent define_subagent manage_subagents "
    "send_message manage_task schedule "
    "jbc_list_codes jbc_get_code jbc_verify_behavior_graph jbc_inspect_workspace "
    "jbc_inspect_differential jbc_preview_source jbc_audit_dossier jbc_query_ast_graph "
    "jbc_assess_lot_line jbc_extract_blueprint jbc_verify_blueprint_lvs jbc_prove_contracts "
    "jbc_verify_custom_code pce_permit_status pce_start_intake pce_seal_charter "
    "pce_open_permit pce_verify_red_test pce_seal_permit pce_record_observation "
    "get_file_problems lint_files get_all_open_file_paths list_directory_tree "
    "open_file_in_editor search_file search_regex search_symbol search_text "
    "get_symbol_info analyze_calls get_project_dependencies get_project_modules "
    "get_repositories git_status get_run_configurations get_python_environment "
    "read_notebook read_notebook_cell get_notebook_state"
)
FILE_MUTATION_TOOLS: Final[frozenset[str]] = _words(
    "edit_file write_file multi_edit replace_file_content create_file delete_file "
    "apply_patch rename_refactoring reformat_file optimize_imports notebook_edit edit_notebook"
)
FILE_MUTATION_SUFFIXES: Final[tuple[str, ...]] = tuple(
    sorted(_words("apply_patch rename_refactoring reformat_file optimize_imports"))
)
COMMAND_TOOLS: Final[frozenset[str]] = _words("run_command execute_terminal_command bash")

_PURE_READONLY_BINS: Final[frozenset[str]] = _words(
    "pwd ls cat head tail wc stat file du df which uname whoami id date true false "
    "echo printf basename dirname realpath readlink diff cmp comm cut tr jq "
    "sha256sum shasum md5 md5sum hexdump strings"
)
_DANGEROUS_ENV_VARS: Final[frozenset[str]] = _words(
    "PATH CDPATH IFS LD_PRELOAD LD_LIBRARY_PATH DYLD_INSERT_LIBRARIES DYLD_LIBRARY_PATH "
    "PYTHONPATH PYTHONSTARTUP PYTHONHOME PYTEST_ADDOPTS PYTEST_PLUGINS MYPY_CACHE_DIR "
    "RUFF_CACHE_DIR NODE_OPTIONS RUSTC RUSTC_WRAPPER RUSTC_WORKSPACE_WRAPPER RUSTDOC "
    "CARGO_TARGET_DIR CARGO_HOME GOFLAGS GOPATH GOBIN GOCACHE GIT_SSH_COMMAND GIT_EXEC_PATH "
    "GIT_EXTERNAL_DIFF GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY "
    "GIT_COMMON_DIR GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM GIT_CONFIG_PARAMETERS "
    "BASH_ENV ENV ZDOTDIR RUBYOPT PERL5OPT TMPDIR"
)
_UV_RUN_SAFE_FLAGS: Final[frozenset[str]] = _words(
    "--quiet -q --no-sync --frozen --offline --no-config"
)
_RUFF_GLOBAL_FLAGS: Final[frozenset[str]] = _words(
    "-q --quiet -v --verbose --isolated --no-cache --preview --no-preview"
)
_FIND_MUTATING_PRIMARIES: Final[frozenset[str]] = _words(
    "-delete -exec -execdir -ok -okdir -fprint -fprint0 -fprintf -fls"
)
_GIT_PURE_READONLY_SUBS: Final[frozenset[str]] = _words(
    "status diff log show rev-parse ls-files ls-tree blame shortlog describe "
    "cat-file merge-base rev-list for-each-ref check-ignore"
)
_GIT_BRANCH_RO_FLAGS: Final[frozenset[str]] = _words(
    "-a -r -v -vv --list --show-current --all --remotes"
)
_PERMIT_SUBCOMMANDS: Final[frozenset[str]] = _words("status open verify-red seal")
_SEGMENT_SEPARATORS: Final[frozenset[str]] = frozenset({";", "|", "||", "&&", "|&"})
_INPUT_REDIRECTS: Final[frozenset[str]] = frozenset({"<", "<<", "<<<", "<&"})
_OUTPUT_REDIRECTS: Final[frozenset[str]] = frozenset({">", ">>", ">|", "&>", "&>>", "<>", ">&"})

_SCAFFOLD_SKIP_DIRS: Final[frozenset[str]] = _words(
    "node_modules target .venv __pycache__ .pytest_cache .mypy_cache .ruff_cache "
    ".hypothesis dist .git"
)

_RULES_AGENTS_MD: Final[str] = """# Jezz Statutory Engineering Rules (JBC v1.3 & PCE)

## Methodology & Mechanical Permit Enforcement
- Govern engineering work via **Permit-and-Contract Engineering (`PCE`)**.
- Never frame deliverables around Agile ceremonies, persona user stories (`As a ..., I want ...`),
  or Markdown task checklists (`- [ ]`). Express requirements as falsifiable `DomainInvariant`s
  and disjoint `ModuleWriteScope`s.
- **Mandatory PreToolUse Permit Lease:** Governed source mutations are mechanically gated by
  `jezz-pce-pretool-gate`. Before editing governed files, open an integrity-hashed
  `ActiveWorkPermit` via `pce_open_permit` (`pce_permit_status` checks active state; after
  `pce_start_intake` + `pce_seal_charter` on greenfield/multi-slice visions), author failing
  reproduction/property tests in `test_files`, attest failure via `pce_verify_red_test` to
  unlock `SYNTHESIZE_GREEN`, and seal via `pce_seal_permit`.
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
  `jbc_assess_lot_line`, `jbc_extract_blueprint`, `jbc_verify_blueprint_lvs`,
  `jbc_prove_contracts`, `jbc_verify_behavior_graph`, `jbc_audit_dossier`,
  `pce_record_observation`, or `jbc_query_ast_graph` to inspect normative/custom codes,
  lot-line shear, `LVS` blueprints, Z3 proofs, behavior graphs, dossiers, and learnings.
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
   - Open an `ActiveWorkPermit` via `pce_open_permit` (`jezz permit open`; query state with
     `pce_permit_status`) to unlock `test_files` under `PreToolUse` enforcement. Inspect
     baseline compliance with `jbc_inspect_workspace`, `jbc_inspect_differential`,
     `jbc_extract_blueprint`, or `jbc_query_ast_graph`.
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
     via `jbc_prove_contracts`, and audit full 5-phase dossiers/graphs via `jbc_audit_dossier`
     and `jbc_verify_behavior_graph` alongside dynamic ecosystem gates.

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


def _advance_quote_state(
    ch: str,
    nxt: str,
    in_s: bool,
    in_d: bool,
) -> tuple[bool, bool, bool, bool]:
    if in_s:
        return (ch != "'"), False, False, False
    if in_d:
        if ch == "\\":
            return False, True, True, False
        bad_d = ch == "`" or (ch == "$" and bool(nxt) and nxt != '"' and not nxt.isspace())
        return False, (ch != '"'), False, bad_d
    if ch == "\\":
        return False, False, True, False
    if ch == "'":
        return True, False, False, False
    if ch == '"':
        return False, True, False, False
    bad = (
        ch == "`" or (ch == "$" and bool(nxt) and not nxt.isspace()) or (ch in "<>" and nxt == "(")
    )
    return False, False, False, bad


def _step_unquoted_comment_or_nl(cmd: str, idx: int, out: list[str]) -> int:
    ch = cmd[idx]
    if ch == "#" and (idx == 0 or cmd[idx - 1].isspace()):
        nl = cmd.find("\n", idx)
        if nl == -1:
            return len(cmd)
        out.append(" ; ")
        return nl + 1
    if ch in "\r\n":
        out.append(" ; ")
        return idx + 1
    return idx


def _normalize_unquoted_punct(ch: str, out: list[str]) -> bool:
    if ch == "!" and out and out[-1] == ">":
        out.append(" ")
        return True
    if ch in "<>" and out and (out[-1] in ";|()" or out[-2:] == ["&", "&"]):
        out.append(" ")
    return False


def _step_shell_char(
    cmd: str,
    idx: int,
    in_s: bool,
    in_d: bool,
    out: list[str],
) -> tuple[int, bool, bool, bool]:
    if not in_s and not in_d:
        jumped = _step_unquoted_comment_or_nl(cmd, idx, out)
        if jumped != idx:
            return jumped, False, False, False
        if _normalize_unquoted_punct(cmd[idx], out):
            return idx + 1, False, False, False
    ch = cmd[idx]
    nxt = cmd[idx + 1] if idx + 1 < len(cmd) else ""
    next_s, next_d, skip_next, blocked = _advance_quote_state(ch, nxt, in_s, in_d)
    if blocked or (skip_next and idx + 1 >= len(cmd)):
        return idx, next_s, next_d, True
    if skip_next:
        out.extend((ch, nxt))
        return idx + 2, next_s, next_d, False
    out.append(ch)
    return idx + 1, next_s, next_d, False


def _normalize_shell_newlines_or_fail(cmd: str) -> str | None:
    out: list[str] = []
    in_s, in_d, idx, length = False, False, 0, len(cmd)
    budget = LoopBudget(max_steps=length + 4)
    while idx < length:
        budget.tick()
        idx, in_s, in_d, failed = _step_shell_char(cmd, idx, in_s, in_d, out)
        if failed:
            return None
    return None if (in_s or in_d) else "".join(out)


def _consume_redirect(
    op: str,
    nxt: str | None,
    cur_seg: list[str],
    redirects: list[str],
) -> tuple[int, bool]:
    if cur_seg and cur_seg[-1] in {"1", "2"}:
        cur_seg.pop()
    if nxt is None or nxt in _SEGMENT_SEPARATORS or nxt in _OUTPUT_REDIRECTS:
        return 1, True
    if op in _INPUT_REDIRECTS:
        return 2, False
    if (op in {">&", "&>"} and nxt in {"1", "2", "-"}) or nxt == "/dev/null":
        return 2, False
    redirects.append(nxt)
    return 2, False


def _step_lex_token(
    raw_tokens: Sequence[str],
    idx: int,
    cur: list[str],
    segments: list[list[str]],
    redirects: list[str],
) -> tuple[int, bool]:
    tok = raw_tokens[idx]
    if tok in _SEGMENT_SEPARATORS:
        if cur:
            segments.append(list(cur))
            cur.clear()
        return idx + 1, False
    if tok in _INPUT_REDIRECTS or tok in _OUTPUT_REDIRECTS:
        nxt = raw_tokens[idx + 1] if idx + 1 < len(raw_tokens) else None
        step, bad = _consume_redirect(tok, nxt, cur, redirects)
        return idx + step, bad
    if tok in {"&", "(", ")"} or (len(tok) >= 2 and all(c in "();<>|&" for c in tok)):
        return idx + 1, True
    cur.append(tok)
    return idx + 1, False


def _lex_pipeline_segments(normalized: str) -> tuple[list[list[str]], list[str], bool]:
    lexer = shlex.shlex(normalized, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        raw_tokens = list(lexer)
    except ValueError:
        return [], [], True

    segments, cur, redirects = list[list[str]](), list[str](), list[str]()
    idx, total, unscoped = 0, len(raw_tokens), False
    budget = LoopBudget(max_steps=total + 4)
    while idx < total:
        budget.tick()
        idx, bad = _step_lex_token(raw_tokens, idx, cur, segments, redirects)
        unscoped = unscoped or bad
    if cur:
        segments.append(cur)
    return segments, redirects, unscoped


def _strip_env_and_uv_run(tokens: Sequence[str]) -> tuple[Sequence[str], bool]:
    env_prefix = list(itertools.takewhile(lambda t: "=" in t and not t.startswith("-"), tokens))
    if any(tok.split("=", maxsplit=1)[0] in _DANGEROUS_ENV_VARS for tok in env_prefix):
        return (), True
    rem = tokens[len(env_prefix) :]
    if len(rem) >= 2 and PurePosixPath(rem[0]).name == "uv" and rem[1] == "run":
        after_flags = list(itertools.dropwhile(lambda t: t in _UV_RUN_SAFE_FLAGS, rem[2:]))
        if after_flags and not after_flags[0].startswith("-"):
            return after_flags, False
        return (), True
    return rem, False


def _extract_flag_vals(tail: Sequence[str], flags: frozenset[str]) -> list[str]:
    vals: list[str] = []
    take_next = False
    for tok in tail:
        if take_next:
            vals.append(tok)
            take_next = False
            continue
        if tok in flags:
            take_next = True
            continue
        for flg in flags:
            if tok.startswith(f"{flg}="):
                vals.append(tok.split("=", maxsplit=1)[1])
    return vals


def _clean_arg_token(tok: str) -> str | None:
    if tok.startswith("--output="):
        return tok.split("=", maxsplit=1)[1]
    if tok.startswith("of="):
        return tok.removeprefix("of=")
    return None if tok.startswith("-") else tok


def _non_flag_args(tail: Sequence[str]) -> tuple[str, ...]:
    return tuple(val for tok in tail[:64] if (val := _clean_arg_token(tok)) is not None)


def _git_push_is_safe(sub_tail: Sequence[str]) -> bool:
    bad_exact = _words("-f --force -d --delete --mirror --prune --all --no-verify main master")
    bad_pref = ("--force", "--receive-pack", "--exec", "--repo", "+", ":")
    bad_suf = (":main", ":master", "/main", "/master")
    return not any(
        t in bad_exact or t.startswith(bad_pref) or t.endswith(bad_suf) for t in sub_tail
    )


_GIT_ADD_BAD: Final[frozenset[str]] = _words("-e --edit -i --interactive -p --patch")
_GIT_COMMIT_BAD: Final[frozenset[str]] = _words("--amend -n --no-verify --allow-empty")
_GIT_FETCH_BAD: Final[frozenset[str]] = _words("-u --update-head-ok --upload-pack")
_GIT_NEW_BR_BAD: Final[frozenset[str]] = _words(
    "-f --force -C --force-create -B --discard-changes -d --detach -m --merge -p --patch "
    "--ours --theirs --"
)
_GIT_SUB_PREDICATES: Final[Mapping[str, Callable[[Sequence[str]], bool]]] = MappingProxyType(
    {
        "branch": lambda t: all(x in _GIT_BRANCH_RO_FLAGS for x in t),
        "tag": lambda t: not t or t[0] in {"-l", "--list"},
        "remote": lambda t: not t or list(t) == ["-v"] or list(t[:1]) in (["show"], ["get-url"]),
        "fetch": lambda t: not any(x in _GIT_FETCH_BAD or x.startswith("--upload-pack") for x in t),
        "switch": lambda t: ("-c" in t or "--create" in t) and _GIT_NEW_BR_BAD.isdisjoint(t),
        "checkout": lambda t: "-b" in t and _GIT_NEW_BR_BAD.isdisjoint(t),
        "add": lambda t: not any(x in _GIT_ADD_BAD or x.startswith("--chmod") for x in t),
        "commit": lambda t: not any(x in _GIT_COMMIT_BAD or x.startswith("--output") for x in t),
        "push": _git_push_is_safe,
    }
)


def _classify_git_sub(sub: str, sub_tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    pred = _GIT_SUB_PREDICATES.get(sub)
    if (sub in _GIT_PURE_READONLY_SUBS and not any(t.startswith("--output") for t in sub_tail)) or (
        pred is not None and pred(sub_tail)
    ):
        return False, (), False
    return True, _non_flag_args(sub_tail), True


def _classify_git(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    idx = 0
    budget = LoopBudget(max_steps=len(tail) + 2)
    while idx < len(tail):
        budget.tick()
        tok = tail[idx]
        if tok in {"-P", "--no-pager"} or (tok == "-C" and idx + 1 < len(tail)):
            idx += 2 if tok == "-C" else 1
            continue
        break
    if idx >= len(tail) or tail[idx].startswith("-"):
        return True, _non_flag_args(tail), True
    return _classify_git_sub(tail[idx], list(tail[idx + 1 :]))


_GH_REL_FLAGS: Final[frozenset[str]] = _words("--target --title -t --notes -n --notes-file -F")


def _gh_rel_ok(action: str, rest: Sequence[str]) -> bool:
    fvals = set(_extract_flag_vals(rest[1:], _GH_REL_FLAGS))
    return action in {"list", "view"} or (
        action == "create"
        and bool(rest)
        and rest[0].startswith("v")
        and all(p in fvals for p in _non_flag_args(rest[1:]))
    )


def _classify_gh(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    g, a, rest = (tail[0], tail[1], tail[2:]) if len(tail) >= 2 else ("", "", ())
    bad_m = _words("--admin -d --delete-branch --merge -m --rebase -r -F --body-file")
    is_sq = (
        (g, a) == ("pr", "merge")
        and any(t in {"--squash", "-s"} for t in rest)
        and not any(t in bad_m or t.startswith("--body-file=") for t in rest)
    )
    is_ro = (
        is_sq
        or (g == "pr" and a in _words("list view status checks diff create"))
        or (g == "run" and a in _words("list view watch"))
        or (g == "release" and _gh_rel_ok(a, rest))
        or (g, a) in {("repo", "view"), ("auth", "status")}
    )
    return _ro_unless(not is_ro, tail)


def _classify_codes_learn(sub: str, rest: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    action = rest[0] if rest else ""
    if sub == "codes":
        is_ro = action in {"list", "verify"} or (
            action in {"create", "onboard"} and "--write" not in rest
        )
        return (False, (), False) if is_ro else (True, (".jezz/codes/onboarded.toml",), True)
    if action == "triage" and "--promote" not in rest:
        return False, (), False
    if action == "export":
        outs = tuple(_extract_flag_vals(rest[1:], frozenset({"--output"})))
        return (True, outs, False) if outs else (False, (), False)
    return True, (".jezz/learnings.json",), True


def _classify_jezz(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if not tail or tail[0] in {"-h", "--help", "--version"}:
        return False, (), False
    sub, rest = tail[0], tail[1:]
    if sub in {"inspect", "prove", "audit"}:
        return False, (), False
    if sub == "blueprint":
        outs = tuple(_extract_flag_vals(rest, frozenset({"--write-html", "--write-json"})))
        return (True, outs, False) if outs else (False, (), False)
    if sub in {"codes", "learn"}:
        return _classify_codes_learn(sub, rest)
    if sub == "benchmark":
        if "--matrix-catalog" in rest:
            return False, (), False
        pos = _non_flag_args(rest)
        bmk_outs = _extract_flag_vals(rest, frozenset({"--output", "--write-json"}))
        return (True, (*pos[:1], *bmk_outs), not pos)
    return True, _non_flag_args(rest), True


_PYTEST_BAD_PREF: Final[tuple[str, ...]] = tuple(
    _words(
        "--junitxml --junit-xml --result-log --resultlog --basetemp "
        "--log-file --override-ini --rootdir --confcutdir"
    )
)


def _classify_pytest(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    has_short = any(t.startswith(("-c", "-p", "-o")) and not t.startswith("--") for t in tail)
    cov = _extract_flag_vals(tail, frozenset({"--cov-report"}))
    bad = (
        has_short
        or any(t.startswith(_PYTEST_BAD_PREF) for t in tail)
        or any(not r.startswith("term") for r in cov)
    )
    return _ro_unless(bad, tail)


def _classify_mypy(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    bad = ("--install-types", "--html-report", "--xml-report", "--txt-report", "--junit-xml")
    return _ro_unless(any(t == "--install-types" or t.startswith(bad) for t in tail), tail)


def _classify_ruff(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(itertools.dropwhile(lambda t: t in _RUFF_GLOBAL_FLAGS, tail))
    if not rem or rem[0] in {"version", "--version", "-h", "--help"}:
        return False, (), False
    sub, rest = rem[0], rem[1:]
    has_out = any(
        t in {"-o", "--output-file"} or t.startswith(("-o", "--output-file=")) for t in rest
    )
    bad_chk = {"--fix", "--fix-only", "--unsafe-fixes", "--add-noqa"}
    if sub == "check" and not has_out and not any(t in bad_chk for t in rest):
        return False, (), False
    if sub == "format" and not has_out and ("--check" in rest or "--diff" in rest):
        return False, (), False
    if sub in {"format", "check"} and not has_out:
        pos = _non_flag_args(rest)
        return True, pos, not pos
    return True, _non_flag_args(rem), True


def _classify_npm(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(tail[2:]) if len(tail) >= 2 and tail[0] == "--prefix" else list(tail)
    is_ro = rem[:1] == ["test"] or (
        len(rem) >= 2 and rem[0] == "run" and rem[1] in _words("test check typecheck lint")
    )
    return _ro_unless(not is_ro, rem)


def _is_safe_tsc_or_vitest(verb: str, tail: Sequence[str]) -> bool:
    if verb == "tsc" and "--noEmit" in tail:
        idx = list(tail).index("--noEmit")
        no_emit_false = idx + 1 < len(tail) and tail[idx + 1].lower() == "false"
        has_emit = any(t.startswith(("--outFile", "--outDir", "--tsBuildInfoFile")) for t in tail)
        return not (no_emit_false or has_emit)
    return (
        verb == "vitest"
        and ("run" in tail or "--run" in tail)
        and not any(t.startswith(("--outputFile", "-o")) for t in tail)
    )


def _is_safe_go_gate(tail: Sequence[str]) -> bool:
    if not tail:
        return False
    sub, rest = tail[0], tail[1:]
    if sub in {"version", "env"}:
        return (not rest) if sub == "version" else not any(t.startswith(("-w", "-u")) for t in rest)
    return sub in {"test", "vet"} and not any(
        t in {"-c", "-i"} or t.startswith(("-o", "--o", "-exec", "--exec")) for t in rest
    )


def _classify_polyglot_gate(verb: str, tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if _is_safe_tsc_or_vitest(verb, tail) or (verb == "go" and _is_safe_go_gate(tail)):
        return False, (), False
    bad_c = ("--config", "--out-dir", "--target-dir", "-Z")
    if (
        verb == "cargo"
        and list(tail[:1]) in (["test"], ["check"], ["clippy"])
        and not any(t == "--fix" or t.startswith(bad_c) for t in tail)
    ):
        return False, (), False
    return True, _non_flag_args(tail), True


def _classify_scoped_file_op(verb: str, tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    t_dirs = [
        *_extract_flag_vals(tail, frozenset({"-t", "--target-directory"})),
        *(t[2:] for t in tail if t.startswith("-t") and len(t) > 2 and not t.startswith("--")),
    ]
    pos = [t for t in _non_flag_args(tail) if t not in t_dirs]
    overflow = len(tail) > 64
    if verb == "rm":
        return True, tuple(pos), (not pos or bool(t_dirs) or overflow)
    if verb == "mv":
        return True, (*t_dirs, *pos), (bool(t_dirs) or len(pos) < 2 or overflow)
    if t_dirs:
        joined = [f"{d.rstrip('/')}/{PurePosixPath(p).name}" for d in t_dirs for p in pos]
        return True, (*t_dirs, *joined), True
    if len(pos) >= 2 and not overflow:
        return True, (pos[-1],), False
    return True, tuple(pos), True


def _ro_unless(bad: bool, tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    return (True, _non_flag_args(tail), True) if bad else (False, (), False)


def _grep_seg(t: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    return _ro_unless(any(x == "--pre" or x.startswith(("--pre=", "--pre-glob")) for x in t), t)


type _SegFn = Callable[[Sequence[str]], tuple[bool, tuple[str, ...], bool]]
_SEGMENT_DISPATCH: Final[Mapping[str, _SegFn]] = MappingProxyType(
    {
        "git": _classify_git,
        "gh": _classify_gh,
        "jezz": _classify_jezz,
        "pytest": _classify_pytest,
        "mypy": _classify_mypy,
        "ruff": _classify_ruff,
        "npm": _classify_npm,
        "rg": _grep_seg,
        "grep": _grep_seg,
        "egrep": _grep_seg,
        "fgrep": _grep_seg,
        "sort": lambda t: _ro_unless(any(x.startswith(("-o", "--output")) for x in t), t),
        "find": lambda t: _ro_unless(any(x in _FIND_MUTATING_PRIMARIES for x in t), t),
    }
)


def _classify_single_segment(tokens: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem, blocked_env = _strip_env_and_uv_run(tokens)
    if blocked_env or not rem:
        return (True, _non_flag_args(tokens), True) if blocked_env else (False, (), False)
    verb, tail = PurePosixPath(rem[0]).name, rem[1:]
    if verb in _PURE_READONLY_BINS:
        return False, (), False
    if (handler := _SEGMENT_DISPATCH.get(verb)) is not None:
        return handler(tail)
    if verb in {"tsc", "vitest", "cargo", "go"}:
        return _classify_polyglot_gate(verb, tail)
    if verb in {"cp", "mv", "rm"}:
        return _classify_scoped_file_op(verb, tail)
    return True, _non_flag_args(tail), True


def _is_standalone_permit_segment(
    segments: Sequence[Sequence[str]], redirects: Sequence[str]
) -> bool:
    if len(segments) != 1 or redirects:
        return False
    rem, bad = _strip_env_and_uv_run(segments[0])
    return (
        not bad
        and len(rem) >= 3
        and (PurePosixPath(rem[0]).name, rem[1]) == ("jezz", "permit")
        and rem[2] in _PERMIT_SUBCOMMANDS
    )


@jezz_callable
def classify_shell_command(cmd_line: BoundedText) -> tuple[bool, tuple[BoundedText, ...], bool]:
    """Classify a shell command via quote-aware lexing and a default-deny read-only allowlist."""
    stripped = cmd_line.strip()
    if not stripped:
        return False, (), False
    normalized = None if "\x00" in stripped else _normalize_shell_newlines_or_fail(stripped)
    if normalized is None:
        return True, (), True
    segments, redirects, lex_unscoped = _lex_pipeline_segments(normalized)
    if not segments and not redirects:
        return lex_unscoped, (), lex_unscoped
    if not lex_unscoped and _is_standalone_permit_segment(segments, redirects):
        return False, (), False

    overflow = len(segments) > 64
    targets: list[str] = list(redirects)
    is_mutating = bool(redirects) or lex_unscoped or overflow
    unscoped = lex_unscoped or overflow
    for seg in segments[:64]:
        seg_mut, seg_targets, seg_unscoped = _classify_single_segment(seg)
        is_mutating = is_mutating or seg_mut
        unscoped = unscoped or seg_unscoped
        targets.extend(seg_targets)
    return is_mutating, tuple(targets[:256]), unscoped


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
        tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=128)
    ] = ()
    skipped_files: Annotated[
        tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=128)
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
            (
                f"- **Jezz Executable:** `{self.jezz_executable}`",
                f"- **`pyproject.toml` Updated:** `{self.pyproject_updated}`",
                f"- **Git Pre-Commit Installed:** `{self.pre_commit_installed}`",
            )
        )
        if self.plugin_dir is not None:
            lines.append(f"- **Plugin Directory:** `{self.plugin_dir}`")
        if self.written_files:
            lines.extend(("", "## Written Artifacts", *(f"- `{x}`" for x in self.written_files)))
        if self.skipped_files:
            hdr = "## Preserved Existing Artifacts (Use `--overwrite` to Replace)"
            lines.extend(("", hdr, *(f"- `{x}`" for x in self.skipped_files)))
        return "\n".join(lines)


@jezz_callable
def resolve_scaffold_template_dir(template: ScaffoldTemplate) -> Path:
    """Resolve the bundled or editable-checkout starter template directory dynamically."""
    pkg_root = Path(str(importlib.resources.files("jezz"))).resolve()
    for anchor, sub in (
        (pkg_root, f"_templates/{template.value}"),
        (Path(__file__).resolve().parents[2], f"templates/{template.value}"),
    ):
        cand = ContainedPath.from_parts(anchor, sub)
        if cand.resolved_path.is_dir():
            return cand.resolved_path
    msg = f"Bundled starter template '{template.value}' could not be located."
    raise FileNotFoundError(msg)


@jezz_callable
def resolve_jezz_executable(preferred_repo: Path | None = None) -> Path:
    """Locate the canonical ``jezz`` CLI executable for MCP and lifecycle hook commands."""
    if preferred_repo is not None:
        venv_bin = preferred_repo.resolve() / ".venv" / "bin" / "jezz"
        if venv_bin.is_file():
            return venv_bin
    sibling_bin = Path(sys.executable).resolve().parent / "jezz"
    if sibling_bin.is_file():
        return sibling_bin
    found = shutil.which("jezz")
    return Path(found).resolve() if found is not None else sibling_bin


_DYNAMIC_PLUGIN_WORKSPACE_PREFIX: Final[str] = (
    'REPO_ROOT="$(CDPATH= cd -- "${PLUGIN_ROOT:-.}/../../.." && pwd)"; '
    'JEZZ_BIN="$REPO_ROOT/.venv/bin/jezz"; '
    '[ -x "$JEZZ_BIN" ] || JEZZ_BIN=jezz; '
)
_ISOLATED_PRETOOL_WORKSPACE_CMD: Final[str] = (
    'REPO_ROOT="$(CDPATH= cd -- "${PLUGIN_ROOT:-.}/../../.." && pwd)"; '
    'PY_BIN="$REPO_ROOT/.venv/bin/python"; '
    'if [ -x "$PY_BIN" ]; then exec "$PY_BIN" -m jezz.hooks pre-tool --root "$REPO_ROOT"; fi; '
    'JEZZ_BIN="$REPO_ROOT/.venv/bin/jezz"; [ -x "$JEZZ_BIN" ] || JEZZ_BIN=jezz; '
    'exec "$JEZZ_BIN" hook pre-tool --root "$REPO_ROOT"'
)


def _build_mcp_config_json(scope: PluginInstallScope) -> str:
    ws_cmd = f'{_DYNAMIC_PLUGIN_WORKSPACE_PREFIX}exec "$JEZZ_BIN" mcp --root "$REPO_ROOT"'
    entry = (
        {"command": "sh", "args": ["-c", ws_cmd]}
        if scope == PluginInstallScope.WORKSPACE
        else {"command": "jezz", "args": ["mcp"]}
    )
    return json.dumps({"mcpServers": {"jezz": entry}}, indent=2) + "\n"


def _build_hooks_json(scope: PluginInstallScope) -> str:
    is_ws = scope == PluginInstallScope.WORKSPACE
    stop_c = (
        f'{_DYNAMIC_PLUGIN_WORKSPACE_PREFIX}exec "$JEZZ_BIN" hook stop --root "$REPO_ROOT"'
        if is_ws
        else "exec jezz hook stop --require-marker"
    )
    pre_c = _ISOLATED_PRETOOL_WORKSPACE_CMD if is_ws else "exec jezz hook pre-tool --require-marker"
    pre_h = {"type": "command", "command": pre_c, "timeout": 10}
    payload = {
        "jezz-pce-pretool-gate": {
            "PreToolUse": [{"matcher": PRETOOL_HOOK_MATCHER, "hooks": [pre_h]}]
        },
        "jezz-jbc-stop-gate": {"Stop": [{"type": "command", "command": stop_c, "timeout": 15}]},
    }
    return json.dumps(payload, indent=2) + "\n"


def _write_or_skip_contained(
    anchor_dir: Path, rel_path: str, content: str, *, overwrite: bool, executable: bool = False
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
    template_dir: Path, resolved_repo: Path, *, overwrite: bool
) -> tuple[list[str], list[str]]:
    written, skipped = list[str](), list[str]()
    budget = LoopBudget(max_steps=4096)
    for src_path in sorted(template_dir.rglob("*")):
        budget.tick()
        rel_parts = src_path.relative_to(template_dir).parts
        if not src_path.is_file() or any(part in _SCAFFOLD_SKIP_DIRS for part in rel_parts):
            continue
        rel_posix = "/".join(rel_parts)
        content = read_bounded_text(ContainedPath.from_parts(template_dir, rel_posix))
        did_write, full_str = _write_or_skip_contained(
            resolved_repo, rel_posix, content, overwrite=overwrite
        )
        (written if did_write else skipped).append(full_str)
    return written, skipped


def _resolve_plugin_target_dir(spec: PluginInstallSpec, resolved_repo: Path) -> Path | None:
    if spec.scope == PluginInstallScope.NONE:
        return None
    if spec.scope == PluginInstallScope.WORKSPACE:
        return ContainedPath.from_parts(resolved_repo, ".agents/plugins/jezz").resolved_path
    base_global = (spec.global_config_dir or (Path.home() / ".gemini" / "config")).resolve()
    base_global.mkdir(parents=True, exist_ok=True)
    return ContainedPath.from_parts(base_global, "plugins/jezz").resolved_path


def _install_bundle(plugin_dir: Path, spec: PluginInstallSpec) -> tuple[list[str], list[str]]:
    plugin_dir.mkdir(parents=True, exist_ok=True)
    files = (
        ("plugin.json", json.dumps({"name": "jezz", "repository": JEZZ_REPO_URL}, indent=2) + "\n"),
        ("mcp_config.json", _build_mcp_config_json(spec.scope)),
        ("hooks.json", _build_hooks_json(spec.scope)),
        ("rules/AGENTS.md", _RULES_AGENTS_MD),
        ("skills/pce/SKILL.md", _PCE_SKILL_MD),
    )
    written, skipped = list[str](), list[str]()
    for rel_name, text in files:
        did_write, full_str = _write_or_skip_contained(
            plugin_dir, rel_name, text, overwrite=spec.overwrite
        )
        (written if did_write else skipped).append(full_str)
    return written, skipped


def _maybe_bootstrap_pyproject(resolved_repo: Path, default_model: str) -> tuple[bool, str | None]:
    pyproject = ContainedPath.from_parts(resolved_repo, "pyproject.toml")
    if (
        ContainedPath.from_parts(resolved_repo, "jezz.toml").resolved_path.is_file()
        or not pyproject.resolved_path.is_file()
    ):
        return False, None
    existing = read_bounded_text(pyproject)
    if "[tool.jezz" in existing:
        return False, None
    sep = "" if existing.endswith("\n") else "\n"
    stanza = f'{sep}\n[tool.jezz.models]\ndefault = "{default_model}"\n'
    with pyproject.resolved_path.open("w", encoding="utf-8") as fh:
        fh.write(existing + stanza)
    return True, str(pyproject.resolved_path)


def _install_pre_commit(repo: Path, *, overwrite: bool) -> tuple[bool, str | None, str | None]:
    if not ContainedPath.from_parts(repo, ".git").resolved_path.is_dir():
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
        repo, ".git/hooks/pre-commit", script, overwrite=overwrite, executable=True
    )
    return (True, path_str, None) if did_write else (False, None, path_str)


def _ensure_target_workspace_dir(spec: PluginInstallSpec) -> Path:
    resolved_repo = spec.repo_root.resolve()
    if spec.scaffold is not None:
        resolved_repo.mkdir(parents=True, exist_ok=True)
    if not resolved_repo.is_dir():
        raise FileNotFoundError(f"Target workspace directory does not exist: '{spec.repo_root}'.")
    return resolved_repo


@jezz_callable
def initialize_jezz_workspace(spec: PluginInstallSpec) -> WorkspaceInitReport:
    """Install the Antigravity ``jezz`` plugin bundle and optional workspace config hooks."""
    repo = _ensure_target_workspace_dir(spec)
    jezz_exe = (
        spec.jezz_executable.resolve() if spec.jezz_executable else resolve_jezz_executable(repo)
    )
    written, skipped = list[str](), list[str]()
    if spec.scaffold is not None:
        s_w, s_s = _materialize_scaffold_template(
            resolve_scaffold_template_dir(spec.scaffold), repo, overwrite=spec.overwrite
        )
        written.extend(s_w)
        skipped.extend(s_s)
    plugin_dir = _resolve_plugin_target_dir(spec, repo)
    if plugin_dir is not None:
        p_w, p_s = _install_bundle(plugin_dir, spec)
        written.extend(p_w)
        skipped.extend(p_s)
    py_up, up_p = (
        _maybe_bootstrap_pyproject(repo, spec.default_model)
        if spec.bootstrap_pyproject
        else (False, None)
    )
    written.extend([up_p] if up_p is not None else [])
    pc_inst, h_w, h_s = (
        _install_pre_commit(repo, overwrite=spec.overwrite)
        if spec.install_pre_commit
        else (False, None, None)
    )
    written.extend([h_w] if h_w is not None else [])
    skipped.extend([h_s] if h_s is not None else [])
    return WorkspaceInitReport(
        repo_root=repo,
        plugin_scope=spec.scope,
        scaffold_applied=spec.scaffold,
        plugin_dir=plugin_dir,
        jezz_executable=jezz_exe,
        written_files=tuple(written),
        skipped_files=tuple(skipped),
        pyproject_updated=py_up,
        pre_commit_installed=pc_inst,
    )
