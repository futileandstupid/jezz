"""Portable Antigravity plugin generator, PreToolUse allowlists, and ``jezz init`` bootstrapper."""

import importlib.resources
import itertools
import os
import re
import shutil
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.guards import (
    BENIGN_READONLY_ENV_VARS,
    COMMAND_TOOLS,
    FILE_MUTATION_SUFFIXES,
    FILE_MUTATION_TOOLS,
    FIND_RO_SPEC,
    GREP_RO_SPEC,
    MYPY_RO_SPEC,
    PERMIT_ISSUANCE_TOOLS,
    PURE_READONLY_BINS,
    PYTEST_RO_SPEC,
    READONLY_TOOL_ALLOWLIST,
    RUFF_CHK_SPEC,
    RUFF_FMT_RO_SPEC,
    RUFF_GLOBAL_FLAGS,
    SORT_RO_SPEC,
    STEWARD_CONDITIONAL_MCP_TOOLS,
    STRICT_FROZEN_CONFIG,
    WIRE_FROZENSET_VALIDATOR,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    LoopBudget,
    ShellRoSpec,
    build_ro_spec,
    extract_flag_values,
    extract_spec_positionals,
    is_safe_polyglot_gate_cmd,
    jezz_callable,
    lex_shell_pipeline,
    matches_ro_flag_spec,
    non_flag_tokens,
    normalize_shell_command,
    read_bounded_text,
    sanitize_configured_mcp_tools,
    strip_benign_env_and_uv_run,
)
from jezz.mcp_reload import (
    STEWARD_PR_RO_SPEC,
    classify_assayer_segment,
    classify_git_rm_segment,
    is_deletion_segment,
    is_gated_assayer_segment,
    is_gated_sibling_steward_segment,
    is_gated_steward_pr_tail,
)

JEZZ_REPO_URL: Final[str] = "https://github.com/futileandstupid/jezz"
PRETOOL_HOOK_MATCHER: Final[str] = ".*"


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


_GIT_PURE_READONLY_SUBS: Final[frozenset[str]] = _words(
    "status diff log show rev-parse ls-files ls-tree blame shortlog describe "
    "cat-file merge-base rev-list for-each-ref check-ignore"
)
_GIT_BRANCH_RO_FLAGS: Final[frozenset[str]] = _words(
    "-a -r -v -vv --list --show-current --all --remotes"
)
_PERMIT_READONLY_SUBCOMMANDS: Final[frozenset[str]] = _words("status verify-red seal")
_UVX_SAFE_NO_ARG_FLAGS: Final[frozenset[str]] = _words("--quiet -q --offline --no-cache --refresh")
_JEZZ_PEP440_FROM_RE: Final[re.Pattern[str]] = re.compile(
    r"^jezz(?:(?:==|>=|~=)[0-9A-Za-z._+-]+)?$"
)
_JEZZ_GIT_FROM_RE: Final[re.Pattern[str]] = re.compile(
    r"^git\+https://github\.com/futileandstupid/jezz(?:\.git)?(?:@[A-Za-z0-9._/-]+)?$"
)

_GIT_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-s --short -b --branch -u -z --porcelain --untracked-files=all --untracked-files=no "
    "--stat --numstat --shortstat --name-only --name-status --summary --patch -p -w "
    "--ignore-space-change --no-ext-diff --no-textconv --cached --staged --check "
    "--oneline --graph --decorate --all --tags --remotes --first-parent --no-merges "
    "--merges --abbrev-commit --verify --quiet -q --symbolic-full-name --show-toplevel "
    "--is-inside-work-tree --git-dir --full-tree -r -t -l --long --always --dirty "
    "--exact-match -n -e --root --reverse --color=never --color=always --color=auto",
    "-n --max-count --since --until --author --grep --format --pretty -U --unified "
    "--diff-filter --abbrev --untracked-files --color --sort --count --merged --no-merged",
)
_GH_REL_FLAGS: Final[frozenset[str]] = _words("--target --title -t --notes -n --notes-file -F")
_GH_COMMON_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--json -q --jq --web -w", "--json -q --jq -L --limit -R --repo"
)
_GH_ISSUE_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-c --comments --web -w",
    "--json -q --jq -L --limit -R --repo -s --state -l --label -a --assignee "
    "-A --author -m --milestone -S --search",
)
_GH_LABEL_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--web -w", "--json -q --jq -L --limit -R --repo -S --search --sort --order", allow_pos=False
)
_GH_ISSUE_CREATE_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-w --web",
    "-t --title -b --body -F --body-file -l --label -a --assignee "
    "-m --milestone -p --project -R --repo -T --template",
    allow_pos=False,
)
_GH_ISSUE_EDIT_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--remove-milestone",
    "-t --title -b --body -F --body-file --add-label --remove-label "
    "--add-assignee --remove-assignee --add-project --remove-project -m --milestone -R --repo",
)
_GH_REPO_CREATE_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--public --private --internal --push --add-readme --disable-issues "
    "--disable-wiki --include-all-branches",
    "-d --description -h --homepage -s --source -r --remote "
    "-g --gitignore -l --license -t --team -p --template",
)
_STEWARD_STATUS_SPEC = build_ro_spec("-h --help", "--manifest --format", allow_pos=False)
_STEWARD_ISSUES_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-h --help", "--manifest --repo --label --format", allow_pos=False
)
_STEWARD_ISSUE_SPEC = build_ro_spec("-h --help", "--manifest --format")
_STEWARD_QUERY_SPEC = build_ro_spec("-h --help", "--catalog --format")
_STEWARD_RECONCILE_RO_SPEC = build_ro_spec("-h --help", "--manifest --format", allow_pos=False)
_STEWARD_RECONCILE_ASK_SPEC = build_ro_spec("--apply", "--manifest --format", allow_pos=False)
_STEWARD_ROLLOUT_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-h --help", "--manifest --target-repo --tag --repo --sibling-root --format", allow_pos=False
)
_STEWARD_ROLLOUT_ASK_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--apply", "--manifest --target-repo --tag --repo --sibling-root --format", allow_pos=False
)
_STEWARD_INDEX_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "", "--manifest --repo --sibling-root --format", allow_pos=False
)
_STEWARD_SEAL_SPEC = build_ro_spec("", "--dossier --blueprint --format", allow_pos=False)
_JEZZ_INIT_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--pre-commit --no-pyproject --overwrite",
    "--scaffold --plugin-scope --scope --default-model --format",
)
_JEZZ_PERMIT_RO_SPEC = build_ro_spec("-h --help", "--format --timeout-sec --permit")


class WorkspaceMcpToolPolicy(BaseModel):
    """Sanitized ``[pretool]`` declarative MCP tool allowances loaded from workspace TOML."""

    model_config = STRICT_FROZEN_CONFIG

    readonly_tools: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=256)
    ] = frozenset()
    ask_tools: Annotated[
        frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=256)
    ] = frozenset()


def _skip_git_global_flags(tail: Sequence[str]) -> int:
    idx = 0
    budget = LoopBudget(max_steps=len(tail) + 2)
    while idx < len(tail):
        budget.tick()
        tok = tail[idx]
        if tok in {"-P", "--no-pager"} or (tok == "-C" and idx + 1 < len(tail)):
            idx += 2 if tok == "-C" else 1
            continue
        break
    return idx


def _is_git_readonly_sub(sub: str, sub_tail: Sequence[str]) -> bool:
    if sub in _GIT_PURE_READONLY_SUBS:
        return matches_ro_flag_spec(sub_tail, _GIT_RO_SPEC)
    if sub == "branch":
        return bool(sub_tail) and all(x in _GIT_BRANCH_RO_FLAGS for x in sub_tail)
    if sub == "tag":
        return not sub_tail or (sub_tail[0] in {"-l", "--list"} and len(sub_tail) <= 2)
    if sub == "remote":
        return (
            not sub_tail
            or list(sub_tail) == ["-v"]
            or (len(sub_tail) == 2 and sub_tail[0] == "get-url" and not sub_tail[1].startswith("-"))
        )
    return False


def _classify_git(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    idx = _skip_git_global_flags(tail)
    if (
        idx < len(tail)
        and not tail[idx].startswith("-")
        and _is_git_readonly_sub(tail[idx], tail[idx + 1 :])
    ):
        return False, (), False
    if (git_rm := classify_git_rm_segment(tail, idx)) is not None:
        return git_rm
    return True, non_flag_tokens(tail), True


def _classify_gh(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    g, a, rest = (tail[0], tail[1], tail[2:]) if len(tail) >= 2 else ("", "", ())
    if g == "issue" and a in _words("list view status"):
        return _ro_unless(not matches_ro_flag_spec(rest, _GH_ISSUE_RO_SPEC), tail)
    if (g, a) == ("label", "list"):
        return _ro_unless(not matches_ro_flag_spec(rest, _GH_LABEL_RO_SPEC), tail)
    sub_ok = (
        (g == "pr" and a in _words("list view status checks diff"))
        or (g == "run" and a in _words("list view watch"))
        or (g == "release" and a in {"list", "view"})
        or (g, a) in {("repo", "view"), ("auth", "status")}
    )
    return _ro_unless(not (sub_ok and matches_ro_flag_spec(rest, _GH_COMMON_RO_SPEC)), tail)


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
        outs = extract_flag_values(rest[1:], frozenset({"--output"}))
        return (True, outs, False) if outs else (False, (), False)
    return True, (".jezz/learnings.json",), True


def _classify_jezz_permit(rest: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if _is_help_only(rest):
        return False, (), False
    pos = (
        extract_spec_positionals(rest[1:], _JEZZ_PERMIT_RO_SPEC)
        if (rest and rest[0] in _PERMIT_READONLY_SUBCOMMANDS)
        else None
    )
    return _ro_unless(pos is None or len(pos) > 1, rest)


def _classify_jezz(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if not tail or tail[0] in {"-h", "--help", "--version"}:
        return False, (), False
    sub, rest = tail[0], tail[1:]
    if sub in {"inspect", "prove", "audit"}:
        return False, (), False
    if sub == "permit":
        return _classify_jezz_permit(rest)
    if sub == "blueprint":
        outs = extract_flag_values(rest, frozenset({"--write-html", "--write-json"}))
        return (True, outs, False) if outs else (False, (), False)
    if sub in {"codes", "learn"}:
        return _classify_codes_learn(sub, rest)
    if sub == "benchmark":
        if "--matrix-catalog" in rest:
            return False, (), False
        pos = non_flag_tokens(rest)
        bmk_outs = extract_flag_values(rest, frozenset({"--output", "--write-json"}))
        return (True, (*pos[:1], *bmk_outs), not pos)
    return True, non_flag_tokens(rest), True


def _is_help_only(tokens: Sequence[str]) -> bool:
    return tuple(tokens) in {("-h",), ("--help",)}


def _classify_steward_mutating(
    sub: str, rest: Sequence[str], tail: Sequence[str]
) -> tuple[bool, tuple[str, ...], bool]:
    if _is_help_only(rest):
        return False, (), False
    if sub == "index" and matches_ro_flag_spec(rest, _STEWARD_INDEX_SPEC):
        return True, ("catalog/index.json",), False
    if sub == "seal" and matches_ro_flag_spec(rest, _STEWARD_SEAL_SPEC):
        bp = extract_flag_values(rest, frozenset({"--blueprint"})) or ("blueprint.json",)
        ds = extract_flag_values(rest, frozenset({"--dossier"})) or ("dossier.json",)
        return True, (*bp, *ds), False
    return True, non_flag_tokens(tail), True


def _classify_steward(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if _is_help_only(tail):
        return False, (), False
    if not tail:
        return True, (), True
    sub, rest = tail[0], tail[1:]
    ro_specs = {
        "status": _STEWARD_STATUS_SPEC,
        "issues": _STEWARD_ISSUES_SPEC,
        "reconcile": _STEWARD_RECONCILE_RO_SPEC,
        "rollout": _STEWARD_ROLLOUT_RO_SPEC,
        "pr": STEWARD_PR_RO_SPEC,
    }
    if (spec := ro_specs.get(sub)) is not None:
        return _ro_unless(not matches_ro_flag_spec(rest, spec), tail)
    if sub in {"issue", "query"}:
        req_pos = 2 if sub == "issue" else 1
        p_spec = _STEWARD_ISSUE_SPEC if sub == "issue" else _STEWARD_QUERY_SPEC
        pos = extract_spec_positionals(rest, p_spec)
        ok = _is_help_only(rest) or (pos is not None and len(pos) == req_pos)
        return _ro_unless(not ok, tail)
    if sub in {"index", "seal"}:
        return _classify_steward_mutating(sub, rest, tail)
    return True, non_flag_tokens(tail), True


def _classify_ruff(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(itertools.dropwhile(lambda t: t in RUFF_GLOBAL_FLAGS, tail))
    if not rem or rem[0] in {"version", "--version", "-h", "--help"}:
        return _ro_unless(len(rem) > 1, tail)
    sub, rest = rem[0], rem[1:]
    if sub == "check" and matches_ro_flag_spec(rest, RUFF_CHK_SPEC):
        return False, (), False
    if (
        sub == "format"
        and ("--check" in rest or "--diff" in rest)
        and matches_ro_flag_spec(rest, RUFF_FMT_RO_SPEC)
    ):
        return False, (), False
    if sub == "format" and matches_ro_flag_spec(rest, ShellRoSpec(RUFF_GLOBAL_FLAGS)):
        pos = non_flag_tokens(rest)
        return True, pos, not pos
    return True, non_flag_tokens(rem), True


def _classify_npm(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(tail[2:]) if len(tail) >= 2 and tail[0] == "--prefix" else list(tail)
    is_ro = rem == ["test"] or (
        len(rem) == 2 and rem[0] == "run" and rem[1] in _words("test check typecheck lint")
    )
    return _ro_unless(not is_ro, rem)


def _classify_scoped_file_op(verb: str, tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    t_dirs = [
        *extract_flag_values(tail, frozenset({"-t", "--target-directory"})),
        *(t[2:] for t in tail if t.startswith("-t") and len(t) > 2 and not t.startswith("--")),
    ]
    pos = [t for t in non_flag_tokens(tail) if t not in t_dirs]
    overflow = len(tail) > 64
    if verb in {"rm", "rmdir"}:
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
    return (True, non_flag_tokens(tail), True) if bad else (False, (), False)


type _SegFn = Callable[[Sequence[str]], tuple[bool, tuple[str, ...], bool]]


def _ro_seg(spec: ShellRoSpec) -> _SegFn:
    return lambda t: _ro_unless(not matches_ro_flag_spec(t, spec), t)


_SEGMENT_DISPATCH: Final[Mapping[str, _SegFn]] = MappingProxyType(
    {
        "git": _classify_git,
        "gh": _classify_gh,
        "jezz": _classify_jezz,
        "steward": _classify_steward,
        "assayer": classify_assayer_segment,
        "pytest": _ro_seg(PYTEST_RO_SPEC),
        "mypy": _ro_seg(MYPY_RO_SPEC),
        "ruff": _classify_ruff,
        "npm": _classify_npm,
        "sort": _ro_seg(SORT_RO_SPEC),
        "find": _ro_seg(FIND_RO_SPEC),
        **dict.fromkeys(("rg", "grep", "egrep", "fgrep"), _ro_seg(GREP_RO_SPEC)),
    }
)


def _classify_single_segment(tokens: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem, blocked_env = strip_benign_env_and_uv_run(tokens)
    if blocked_env or not rem:
        return (True, non_flag_tokens(tokens), True) if blocked_env else (False, (), False)
    verb, tail = PurePosixPath(rem[0]).name, rem[1:]
    if verb in PURE_READONLY_BINS:
        return False, (), False
    if (handler := _SEGMENT_DISPATCH.get(verb)) is not None:
        return handler(tail)
    if verb in {"tsc", "vitest", "cargo", "go"}:
        return _ro_unless(not is_safe_polyglot_gate_cmd(verb, tail), tail)
    if verb in {"cp", "mv", "rm", "rmdir"}:
        return _classify_scoped_file_op(verb, tail)
    return True, non_flag_tokens(tail), True


def _single_unredirected_segment(cmd_line: str) -> tuple[str, ...] | None:
    stripped = cmd_line.strip()
    normalized = normalize_shell_command(stripped) if stripped else None
    if normalized is None:
        return None
    segments, redirects, lex_unscoped = lex_shell_pipeline(normalized)
    return None if (lex_unscoped or len(segments) != 1 or redirects) else segments[0]


def _single_jezz_sub_tokens(cmd_line: str) -> Sequence[str] | None:
    seg = _single_unredirected_segment(cmd_line)
    if seg is None:
        return None
    rem, bad = strip_benign_env_and_uv_run(seg)
    return rem if (not bad and len(rem) >= 2 and PurePosixPath(rem[0]).name == "jezz") else None


@jezz_callable
def is_permit_issuance_shell_cmd(cmd_line: BoundedText) -> bool:
    """Return True iff ``cmd_line`` is a standalone ``jezz permit open`` or charter write op."""
    rem = _single_jezz_sub_tokens(cmd_line)
    if rem is None:
        return False
    if len(rem) >= 3 and (rem[1], rem[2]) == ("permit", "open"):
        return True
    return rem[1] == "charter" and any(t.startswith("--write-charter") for t in rem[2:])


def _is_canonical_jezz_uvx_from(spec: str) -> bool:
    return bool(_JEZZ_PEP440_FROM_RE.fullmatch(spec) or _JEZZ_GIT_FROM_RE.fullmatch(spec))


def _strip_uvx_jezz_prefix(tokens: Sequence[str]) -> Sequence[str] | None:
    idx, total = 0, len(tokens)
    budget = LoopBudget(max_steps=total + 2)
    while idx < total:
        budget.tick()
        tok = tokens[idx]
        if tok in _UVX_SAFE_NO_ARG_FLAGS:
            idx += 1
            continue
        if tok == "--from" and idx + 1 < total and _is_canonical_jezz_uvx_from(tokens[idx + 1]):
            idx += 2
            continue
        if tok.startswith("--from=") and _is_canonical_jezz_uvx_from(tok.removeprefix("--from=")):
            idx += 1
            continue
        break
    rem = tokens[idx:]
    return rem if (len(rem) >= 2 and rem[0] == "jezz") else None


def _extract_jezz_init_tail(cmd_line: str) -> tuple[str, ...] | None:
    seg = _single_unredirected_segment(cmd_line)
    if seg is None:
        return None
    env_prefix = list(itertools.takewhile(lambda t: "=" in t and not t.startswith("-"), seg))
    if any(tok.split("=", maxsplit=1)[0] not in BENIGN_READONLY_ENV_VARS for tok in env_prefix):
        return None
    after_env = seg[len(env_prefix) :]
    if not after_env:
        return None
    verb = PurePosixPath(after_env[0]).name
    jezz_tokens: Sequence[str] | None = None
    if verb == "uvx":
        jezz_tokens = _strip_uvx_jezz_prefix(after_env[1:])
    elif verb == "uv" and len(after_env) >= 3 and after_env[1:3] == ("tool", "run"):
        jezz_tokens = _strip_uvx_jezz_prefix(after_env[3:])
    else:
        rem, bad = strip_benign_env_and_uv_run(seg)
        if not bad and len(rem) >= 2 and PurePosixPath(rem[0]).name == "jezz":
            jezz_tokens = rem
    if jezz_tokens is None or len(jezz_tokens) < 2 or jezz_tokens[1] != "init":
        return None
    return tuple(jezz_tokens[2:])


def _parse_valid_jezz_init_pos(init_tail: Sequence[str]) -> tuple[str, ...] | None:
    pos = extract_spec_positionals(init_tail, _JEZZ_INIT_SPEC)
    if pos is None or len(pos) > 1:
        return None
    scaffolds = extract_flag_values(init_tail, frozenset({"--scaffold"}))
    if any(s not in {"python", "typescript", "rust", "go"} for s in scaffolds):
        return None
    scopes = extract_flag_values(init_tail, frozenset({"--scope", "--plugin-scope"}))
    if any(sc not in {"workspace", "global", "none"} for sc in scopes):
        return None
    fmts = extract_flag_values(init_tail, frozenset({"--format"}))
    return pos if all(fmt in {"markdown", "json"} for fmt in fmts) else None


@jezz_callable
def is_bootstrap_init_shell_cmd(cmd_line: BoundedText) -> bool:
    """Return True iff ``cmd_line`` is a standalone ``jezz init`` under closed positive flags."""
    init_tail = _extract_jezz_init_tail(cmd_line)
    return init_tail is not None and _parse_valid_jezz_init_pos(init_tail) is not None


@jezz_callable
def is_supervisor_permit_locked() -> bool:
    """Return True iff ``JEZZ_PERMIT_HMAC_KEY`` or ``JEZZ_PERMIT_SUPERVISOR_LOCK`` is active."""
    hmac_set = bool(os.environ.get("JEZZ_PERMIT_HMAC_KEY", "").strip())
    sup_raw = os.environ.get("JEZZ_PERMIT_SUPERVISOR_LOCK", "").strip().lower()
    return hmac_set or sup_raw in _words("1 true yes")


@jezz_callable
def bootstrap_init_targets_active_workspace(
    cmd_line: BoundedText,
    repo_root: Path,
    cwd_anchor: Path | None = None,
) -> bool:
    """Return True iff a validated ``jezz init`` targets ``repo_root`` or ``--scope global``."""
    init_tail = _extract_jezz_init_tail(cmd_line)
    pos = _parse_valid_jezz_init_pos(init_tail) if init_tail is not None else None
    if init_tail is None or pos is None:
        return True
    if "global" in extract_flag_values(init_tail, frozenset({"--scope", "--plugin-scope"})):
        return True
    raw_target = pos[0] if pos else "."
    resolved_root = repo_root.resolve()
    anchor = cwd_anchor.resolve() if cwd_anchor is not None else resolved_root
    try:
        cand = anchor.joinpath(raw_target).resolve()
    except OSError, ValueError:
        return True
    return cand == resolved_root or resolved_root in cand.parents or cand in resolved_root.parents


def _git_push_ref_ok(sub_tail: Sequence[str]) -> bool:
    bad_exact = _words("main master")
    bad_suf = (":main", ":master", "/main", "/master")
    spec = build_ro_spec(
        "-u --set-upstream -q --quiet -v --verbose --porcelain --dry-run -n --tags --follow-tags"
    )
    return matches_ro_flag_spec(sub_tail, spec) and not any(
        t in bad_exact or t.startswith(("+", ":")) or t.endswith(bad_suf) for t in sub_tail
    )


def _is_gated_git_segment(tail: Sequence[str]) -> bool:
    idx = _skip_git_global_flags(tail)
    if idx >= len(tail) or tail[idx].startswith("-"):
        return False
    sub, rest = tail[idx], tail[idx + 1 :]
    if sub == "add":
        return matches_ro_flag_spec(
            rest, build_ro_spec("-A --all -u --update -N -v --verbose -f -n --dry-run")
        )
    if sub == "commit":
        return matches_ro_flag_spec(
            rest,
            build_ro_spec(
                "-q --quiet -v --verbose -s --signoff", "-m --message -F --file --author --date"
            ),
        )
    if sub == "fetch":
        return matches_ro_flag_spec(
            rest,
            build_ro_spec(
                "-q --quiet -v --verbose -p --prune --tags --no-tags --all", "--depth --filter"
            ),
        )
    if sub == "switch":
        return ("-c" in rest or "--create" in rest) and matches_ro_flag_spec(
            rest, build_ro_spec("-q --quiet --track --no-track", "-c --create")
        )
    if sub == "checkout":
        return (
            "-b" in rest
            and "--" not in rest
            and matches_ro_flag_spec(rest, build_ro_spec("-q --quiet --track --no-track", "-b"))
        )
    return sub == "push" and _git_push_ref_ok(rest)


def _matches_pos_count(tokens: Sequence[str], spec: ShellRoSpec, count: int) -> bool:
    pos = extract_spec_positionals(tokens, spec)
    return pos is not None and len(pos) == count


def _is_gated_gh_issue_or_label(g: str, a: str, rest: Sequence[str]) -> bool:
    if (g, a) == ("issue", "create"):
        return bool(rest) and matches_ro_flag_spec(rest, _GH_ISSUE_CREATE_SPEC)
    if (g, a) == ("issue", "close"):
        return _matches_pos_count(rest, build_ro_spec("", "-c --comment -r --reason -R --repo"), 1)
    if (g, a) == ("issue", "comment"):
        spec = build_ro_spec(
            "-w --web --edit-last --create-if-none", "-b --body -F --body-file -R --repo"
        )
        return _matches_pos_count(rest, spec, 1)
    if (g, a) == ("issue", "edit"):
        return _matches_pos_count(rest, _GH_ISSUE_EDIT_SPEC, 1)
    if (g, a) == ("label", "create"):
        spec = build_ro_spec("-f --force", "-d --description -c --color -R --repo")
        return _matches_pos_count(rest, spec, 1)
    if (g, a) == ("repo", "create"):
        vis_ok = any(v in rest for v in ("--public", "--private", "--internal"))
        pos = extract_spec_positionals(rest, _GH_REPO_CREATE_SPEC)
        return vis_ok and pos is not None and len(pos) <= 1
    return False


def _is_gated_gh_segment(tail: Sequence[str]) -> bool:
    if len(tail) < 2:
        return False
    g, a, rest = tail[0], tail[1], tail[2:]
    if _is_gated_gh_issue_or_label(g, a, rest):
        return True
    if (g, a) == ("pr", "create"):
        spec = build_ro_spec(
            "-d --draft -f --fill --fill-first -w --web",
            "-t --title -b --body -B --base -H --head -l --label "
            "-r --reviewer -a --assignee -R --repo",
        )
        return matches_ro_flag_spec(rest, spec)
    if (g, a) == ("pr", "merge"):
        spec = build_ro_spec(
            "-s --squash --auto --disable-auto",
            "-t --subject -b --body -R --repo --match-head-commit",
        )
        return any(t in {"--squash", "-s"} for t in rest) and matches_ro_flag_spec(rest, spec)
    if (
        (g, a) == ("release", "create")
        and rest
        and rest[0].startswith("v")
        and not rest[0].startswith("-")
    ):
        spec = ShellRoSpec(
            _words("--draft --prerelease --verify-tag --generate-notes --latest"),
            _GH_REL_FLAGS,
            allow_pos=False,
        )
        return matches_ro_flag_spec(rest[1:], spec)
    return False


def _is_gated_steward_segment(tail: Sequence[str]) -> bool:
    if not tail:
        return False
    sub, rest = tail[0], tail[1:]
    if sub == "reconcile":
        return "--apply" in rest and matches_ro_flag_spec(rest, _STEWARD_RECONCILE_ASK_SPEC)
    if sub == "rollout":
        return "--apply" in rest and matches_ro_flag_spec(rest, _STEWARD_ROLLOUT_ASK_SPEC)
    return sub == "pr" and is_gated_steward_pr_tail(rest)


def _is_gated_vcs_seg(seg: Sequence[str]) -> bool:
    if is_gated_sibling_steward_segment(seg):
        return True
    rem, bad = strip_benign_env_and_uv_run(seg)
    if bad or not rem:
        return False
    verb, tail = PurePosixPath(rem[0]).name, rem[1:]
    return (
        (verb == "git" and _is_gated_git_segment(tail))
        or (verb == "gh" and _is_gated_gh_segment(tail))
        or (verb == "steward" and _is_gated_steward_segment(tail))
        or (verb == "assayer" and is_gated_assayer_segment(tail))
    )


@jezz_callable
def is_human_gated_vcs_command(cmd_line: BoundedText) -> bool:
    """Return True iff ``cmd_line`` consists of safe-formed VCS/PR/release/fleet ASK ops."""
    stripped = cmd_line.strip()
    normalized = normalize_shell_command(stripped) if stripped else None
    if normalized is None:
        return False
    segments, redirects, lex_unscoped = lex_shell_pipeline(normalized)
    if lex_unscoped or redirects or not (1 <= len(segments) <= 8):
        return False
    mut_segs = [seg for seg in segments if _classify_single_segment(seg) != (False, (), False)]
    return bool(mut_segs) and all(_is_gated_vcs_seg(seg) for seg in mut_segs)


@jezz_callable
def is_deletion_only_shell_cmd(cmd_line: BoundedText) -> bool:
    """Return True iff every mutating segment in ``cmd_line`` is rm, rmdir, or git rm."""
    stripped = cmd_line.strip()
    normalized = normalize_shell_command(stripped) if stripped else None
    if normalized is None:
        return False
    segments, redirects, lex_unscoped = lex_shell_pipeline(normalized)
    if lex_unscoped or redirects or not (1 <= len(segments) <= 64):
        return False
    mut_segs = [seg for seg in segments if _classify_single_segment(seg) != (False, (), False)]
    return bool(mut_segs) and all(is_deletion_segment(seg) for seg in mut_segs)


def _iter_workspace_pretool_tables(repo_root: Path) -> list[Mapping[str, object]]:
    tables: list[Mapping[str, object]] = []
    jezz_toml = ContainedPath.from_parts(repo_root, "jezz.toml")
    if jezz_toml.resolved_path.is_file():
        data = tomllib.loads(read_bounded_text(jezz_toml))
        if isinstance(pre := data.get("pretool"), Mapping):
            tables.append(pre)
    pyproj = ContainedPath.from_parts(repo_root, "pyproject.toml")
    if pyproj.resolved_path.is_file():
        data = tomllib.loads(read_bounded_text(pyproj))
        tool_j = data.get("tool", {})
        jezz_tbl = tool_j.get("jezz", {}) if isinstance(tool_j, Mapping) else {}
        if isinstance(jezz_tbl, Mapping) and isinstance(pre := jezz_tbl.get("pretool"), Mapping):
            tables.append(pre)
    return tables


def _read_pretool_open_decision_toml(repo_root: Path) -> str | None:
    for pre in _iter_workspace_pretool_tables(repo_root):
        if isinstance(val := pre.get("permit_open_decision"), str):
            return val.strip().lower()
    return None


@jezz_callable
def resolve_workspace_mcp_tool_policy(repo_root: Path) -> WorkspaceMcpToolPolicy:
    """Load sanitized ``readonly_mcp_tools`` and ``ask_mcp_tools`` from workspace TOML."""
    try:
        tables = _iter_workspace_pretool_tables(repo_root.resolve())
    except OSError, ValueError:
        return WorkspaceMcpToolPolicy()
    ro_tools: set[str] = set()
    ask_tools: set[str] = set()
    for tbl in tables:
        ro_tools.update(sanitize_configured_mcp_tools(tbl.get("readonly_mcp_tools")))
        ask_tools.update(sanitize_configured_mcp_tools(tbl.get("ask_mcp_tools")))
    return WorkspaceMcpToolPolicy(
        readonly_tools=frozenset(sorted(ro_tools - ask_tools)[:256]),
        ask_tools=frozenset(sorted(ask_tools)[:256]),
    )


@jezz_callable
def resolve_permit_open_decision_name(
    repo_root: Path, configured: IdentifierStr | None = None
) -> IdentifierStr:
    """Resolve ``'deny'``, ``'ask'``, or ``'allow'`` for in-band permit/charter issuance."""
    if is_supervisor_permit_locked():
        return "deny"
    if configured in {"allow", "ask", "deny"}:
        return configured
    try:
        from_toml = _read_pretool_open_decision_toml(repo_root)
    except OSError, ValueError:
        return "deny"
    return from_toml if from_toml in {"allow", "ask", "deny"} else "ask"


@jezz_callable
def classify_shell_command(cmd_line: BoundedText) -> tuple[bool, tuple[BoundedText, ...], bool]:
    """Classify a shell command via quote-aware lexing and a closed positive allowlist."""
    stripped = cmd_line.strip()
    if not stripped:
        return False, (), False
    normalized = normalize_shell_command(stripped)
    if normalized is None:
        return True, (), True
    segments, redirects, lex_unscoped = lex_shell_pipeline(normalized)
    if not segments and not redirects:
        return lex_unscoped, (), lex_unscoped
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
        scaf = (
            [f"- **Scaffold Template:** `{self.scaffold_applied}`"] if self.scaffold_applied else []
        )
        lines = [
            f"# Jezz Workspace Initialization — `{self.repo_root.name}`",
            f"- **Workspace Root:** `{self.repo_root}`",
            f"- **Plugin Scope:** `{self.plugin_scope}`",
            *scaf,
            f"- **Jezz Executable:** `{self.jezz_executable}`",
            f"- **`pyproject.toml` Updated:** `{self.pyproject_updated}`",
            f"- **Git Pre-Commit Installed:** `{self.pre_commit_installed}`",
            *([f"- **Plugin Directory:** `{self.plugin_dir}`"] if self.plugin_dir else []),
        ]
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


def _resolve_plugin_target_dir(spec: PluginInstallSpec, resolved_repo: Path) -> Path | None:
    if spec.scope == PluginInstallScope.NONE:
        return None
    if spec.scope == PluginInstallScope.WORKSPACE:
        return ContainedPath.from_parts(resolved_repo, ".agents/plugins/jezz").resolved_path
    base_global = (spec.global_config_dir or (Path.home() / ".gemini" / "config")).resolve()
    base_global.mkdir(parents=True, exist_ok=True)
    return ContainedPath.from_parts(base_global, "plugins/jezz").resolved_path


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
    from jezz.methodology.dossier import (
        install_git_pre_commit_hook,
        install_plugin_bundle_files,
        materialize_scaffold_files,
        maybe_bootstrap_pyproject_stanza,
    )

    repo = _ensure_target_workspace_dir(spec)
    jezz_exe = (
        spec.jezz_executable.resolve() if spec.jezz_executable else resolve_jezz_executable(repo)
    )
    written, skipped = list[str](), list[str]()
    if spec.scaffold is not None:
        s_w, s_s = materialize_scaffold_files(
            resolve_scaffold_template_dir(spec.scaffold), repo, overwrite=spec.overwrite
        )
        written.extend(s_w)
        skipped.extend(s_s)
    plugin_dir = _resolve_plugin_target_dir(spec, repo)
    if plugin_dir is not None:
        p_w, p_s = install_plugin_bundle_files(
            plugin_dir,
            is_workspace=spec.scope == PluginInstallScope.WORKSPACE,
            overwrite=spec.overwrite,
            repo_url=JEZZ_REPO_URL,
            hook_matcher=PRETOOL_HOOK_MATCHER,
        )
        written.extend(p_w)
        skipped.extend(p_s)
    py_up, up_p = (
        maybe_bootstrap_pyproject_stanza(repo, spec.default_model)
        if spec.bootstrap_pyproject
        else (False, None)
    )
    written.extend([up_p] if up_p is not None else [])
    pc_inst, h_w, h_s = (
        install_git_pre_commit_hook(repo, overwrite=spec.overwrite)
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


__all__ = [
    "COMMAND_TOOLS",
    "FILE_MUTATION_SUFFIXES",
    "FILE_MUTATION_TOOLS",
    "JEZZ_REPO_URL",
    "PERMIT_ISSUANCE_TOOLS",
    "PRETOOL_HOOK_MATCHER",
    "READONLY_TOOL_ALLOWLIST",
    "STEWARD_CONDITIONAL_MCP_TOOLS",
    "PluginInstallScope",
    "PluginInstallSpec",
    "ScaffoldTemplate",
    "WorkspaceInitReport",
    "WorkspaceMcpToolPolicy",
    "bootstrap_init_targets_active_workspace",
    "classify_shell_command",
    "initialize_jezz_workspace",
    "is_bootstrap_init_shell_cmd",
    "is_deletion_only_shell_cmd",
    "is_human_gated_vcs_command",
    "is_permit_issuance_shell_cmd",
    "is_supervisor_permit_locked",
    "resolve_jezz_executable",
    "resolve_permit_open_decision_name",
    "resolve_scaffold_template_dir",
    "resolve_workspace_mcp_tool_policy",
]
