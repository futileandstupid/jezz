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

import jezz.guards as _g
import jezz.mcp_reload as _mr
from jezz.guards import (
    COMMAND_TOOLS,
    FILE_MUTATION_SUFFIXES,
    FILE_MUTATION_TOOLS,
    PERMIT_ISSUANCE_TOOLS,
    READONLY_TOOL_ALLOWLIST,
    STEWARD_CONDITIONAL_MCP_TOOLS,
    STRICT_FROZEN_CONFIG,
    WIRE_FROZENSET_VALIDATOR,
    WIRE_TUPLE_VALIDATOR,
    BoundedText,
    IdentifierStr,
    jezz_callable,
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

_GIT_RO_SPEC = _g.build_ro_spec(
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
_GH_JSON_V = "--json -q --jq -L --limit -R --repo"
_GH_COMMON_RO_SPEC = _g.build_ro_spec("--json -q --jq --web -w --log --log-failed", _GH_JSON_V)
_GH_ISSUE_RO_SPEC = _g.build_ro_spec(
    "-c --comments --web -w",
    f"{_GH_JSON_V} -s --state -l --label -a --assignee -A --author -m --milestone -S --search",
)
_GH_LABEL_RO_SPEC = _g.build_ro_spec(
    "--web -w", f"{_GH_JSON_V} -S --search --sort --order", allow_pos=False
)
_GH_ISSUE_CREATE_SPEC = _g.build_ro_spec(
    "-w --web",
    "-t --title -b --body -F --body-file -l --label -a --assignee "
    "-m --milestone -p --project -R --repo -T --template",
    allow_pos=False,
)
_GH_ISSUE_EDIT_SPEC = _g.build_ro_spec(
    "--remove-milestone",
    "-t --title -b --body -F --body-file --add-label --remove-label "
    "--add-assignee --remove-assignee --add-project --remove-project -m --milestone -R --repo",
)
_GH_REPO_CREATE_SPEC = _g.build_ro_spec(
    "--public --private --internal --push --add-readme --disable-issues "
    "--disable-wiki --include-all-branches",
    "-d --description -h --homepage -s --source -r --remote "
    "-g --gitignore -l --license -t --team -p --template",
)
_STW_ROLL_V = "--manifest --target-repo --tag --repo --sibling-root --format"
_STEWARD_RO_SPECS: Final[Mapping[str, _g.ShellRoSpec]] = MappingProxyType(
    {
        "status": _g.build_ro_spec("-h --help", "--manifest --format", allow_pos=False),
        "issues": _g.build_ro_spec(
            "-h --help", "--manifest --repo --label --format", allow_pos=False
        ),
        "reconcile": _g.build_ro_spec("-h --help", "--manifest --format", allow_pos=False),
        "rollout": _g.build_ro_spec("-h --help", _STW_ROLL_V, allow_pos=False),
        "pr": _mr.STEWARD_PR_RO_SPEC,
    }
)
_STEWARD_ISSUE_SPEC = _g.build_ro_spec("-h --help", "--manifest --format")
_STEWARD_QUERY_SPEC = _g.build_ro_spec("-h --help", "--catalog --format")
_STEWARD_RECONCILE_ASK_SPEC = _g.build_ro_spec("--apply", "--manifest --format", allow_pos=False)
_STEWARD_ROLLOUT_ASK_SPEC = _g.build_ro_spec("--apply", _STW_ROLL_V, allow_pos=False)
_STEWARD_INDEX_SPEC = _g.build_ro_spec(
    "", "--manifest --repo --sibling-root --format", allow_pos=False
)
_STEWARD_SEAL_SPEC = _g.build_ro_spec("", "--dossier --blueprint --format", allow_pos=False)
_JEZZ_INIT_SPEC = _g.build_ro_spec(
    "--pre-commit --no-pyproject --overwrite",
    "--scaffold --plugin-scope --scope --default-model --format",
)
_JEZZ_PERMIT_RO_SPEC = _g.build_ro_spec("-h --help", "--format --timeout-sec --permit")
_JEZZ_INSPECT_RO_SPEC = _g.build_ro_spec(
    "-h --help --allow-custom-plugins --final --staged",
    "--target-dir --language --permit --profile --gate-timeout --changed-since --as-of --format",
)
_JEZZ_AUDIT_RO_SPEC = _g.build_ro_spec("-h --help", "--repo --target-dir --format")
_JEZZ_PROVE_RO_SPEC = _g.build_ro_spec(
    "-h --help --require-deductive", "--target-dir --symbol --timeout-ms --format"
)
_JEZZ_BP_RO_SPEC = _g.build_ro_spec(
    "-h --help", "--title --target-dir --profile --redlines --verify-target --format"
)
_JEZZ_BP_WRITE_FLAGS: Final[frozenset[str]] = _words(
    "--write-json --write-html --write-svg-a1 --write-svg-e1"
)
_JEZZ_BMK_CAT_RO_SPEC = _g.build_ro_spec(
    "-h --help --matrix --matrix-catalog --rubric --no-sdd-verify-tool --sdd-require-verify",
    "--model --architect-model --builder-model --inspector-model --prompt-cache --suite "
    "--max-concurrency --language --case-id --trials --seed --gate-runner --timeout-sec "
    "--secret-uri --api-key-uri --pass-uri --agent-reason --format",
)
_JEZZ_ALL_WRITE_FLAGS: Final[frozenset[str]] = _JEZZ_BP_WRITE_FLAGS | _words(
    "--write-artifacts-dir --write-dossier --write-elicitation --write-mandate "
    "--write-intake --write-charter --write-mandates-dir --output"
)
_JEZZ_CODES_RO_SPECS: Final[Mapping[str, _g.ShellRoSpec]] = MappingProxyType(
    {
        "list": _g.build_ro_spec("-h --help --allow-custom-plugins", "--format"),
        "verify": _g.build_ro_spec("-h --help", "--format --code"),
        "create": _g.build_ro_spec(
            "-h --help", "--format --code-id --prompt --severity --remediation"
        ),
        "onboard": _g.build_ro_spec("-h --help", "--format --from-file --text --prefix"),
    }
)
_VITEST_POS_SPEC = _g.build_ro_spec(
    "run --run --silent --no-color --passWithNoTests --globals --no-watch",
    "-t --testNamePattern --reporter --bail --testTimeout --root --dir --watch",
)
_TEST_RUNNER_ROOTS: Final[frozenset[str]] = _words(
    "tests test src packages crates apps libs services cmd internal pkg templates"
)
_TEST_RUNNER_EXEMPT_SEGS: Final[frozenset[str]] = _words(
    "node_modules target dist build coverage htmlcov __pycache__ "
    ".pytest_cache .mypy_cache .ruff_cache .venv .git"
)


type _ToolSet256 = Annotated[
    frozenset[IdentifierStr], WIRE_FROZENSET_VALIDATOR, Field(max_length=256)
]


class WorkspaceMcpToolPolicy(BaseModel):
    """Sanitized ``[pretool]`` declarative MCP tool allowances loaded from workspace TOML."""

    model_config = STRICT_FROZEN_CONFIG

    readonly_tools: _ToolSet256 = frozenset()
    ask_tools: _ToolSet256 = frozenset()


def _skip_git_global_flags(tail: Sequence[str]) -> int:
    idx = 0
    budget = _g.LoopBudget(max_steps=len(tail) + 2)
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
        return _g.matches_ro_flag_spec(sub_tail, _GIT_RO_SPEC)
    if sub == "branch":
        return bool(sub_tail) and all(x in _GIT_BRANCH_RO_FLAGS for x in sub_tail)
    if sub == "tag":
        return not sub_tail or (sub_tail[0] in {"-l", "--list"} and len(sub_tail) <= 2)
    return sub == "remote" and (
        not sub_tail
        or list(sub_tail) == ["-v"]
        or (len(sub_tail) == 2 and sub_tail[0] == "get-url" and not sub_tail[1].startswith("-"))
    )


def _classify_git(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    idx = _skip_git_global_flags(tail)
    if (
        idx < len(tail)
        and not tail[idx].startswith("-")
        and _is_git_readonly_sub(tail[idx], tail[idx + 1 :])
    ):
        return False, (), False
    if (git_rm := _mr.classify_git_rm_segment(tail, idx)) is not None:
        return git_rm
    return True, _g.non_flag_tokens(tail), True


def _classify_gh(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    g, a, rest = (tail[0], tail[1], tail[2:]) if len(tail) >= 2 else ("", "", ())
    if g == "issue" and a in _words("list view status"):
        return _ro_unless(not _g.matches_ro_flag_spec(rest, _GH_ISSUE_RO_SPEC), tail)
    if (g, a) == ("label", "list"):
        return _ro_unless(not _g.matches_ro_flag_spec(rest, _GH_LABEL_RO_SPEC), tail)
    sub_ok = (
        (g == "pr" and a in _words("list view status checks diff"))
        or (g == "run" and a in _words("list view watch"))
        or (g == "release" and a in {"list", "view"})
        or (g, a) in {("repo", "view"), ("auth", "status")}
    )
    return _ro_unless(not (sub_ok and _g.matches_ro_flag_spec(rest, _GH_COMMON_RO_SPEC)), tail)


def _classify_jezz_ro_or_writes(
    rest: Sequence[str], ro_spec: _g.ShellRoSpec, write_flags: frozenset[str] = frozenset()
) -> tuple[bool, tuple[str, ...], bool]:
    if _is_help_only(rest):
        return False, (), False
    pos_ro = _g.extract_spec_positionals(rest, ro_spec)
    if pos_ro is not None and len(pos_ro) <= 1:
        return False, (), False
    if write_flags:
        w_spec = _g.ShellRoSpec(ro_spec.no_arg, ro_spec.val | write_flags, ro_spec.allow_pos)
        pos_w = _g.extract_spec_positionals(rest, w_spec)
        outs = tuple(v for v in _g.extract_flag_values(rest, write_flags) if v.strip())
        if pos_w is not None and len(pos_w) <= 1 and outs:
            return True, outs, False
    outs_all = _g.extract_flag_values(rest, _JEZZ_ALL_WRITE_FLAGS)
    return True, (*outs_all, *_g.non_flag_tokens(rest)), True


def _classify_codes_learn(sub: str, rest: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if _is_help_only(rest):
        return False, (), False
    action, sub_rest = (rest[0], rest[1:]) if rest else ("", ())
    if sub == "codes":
        spec = _JEZZ_CODES_RO_SPECS.get(action)
        pos = _g.extract_spec_positionals(sub_rest, spec) if spec is not None else None
        ok = pos is not None and len(pos) <= 1
        return (False, (), False) if ok else (True, (".jezz/codes/onboarded.toml",), True)
    if action == "triage":
        t_spec = _g.build_ro_spec("-h --help", "--format --min-occurrences")
        pos_t = _g.extract_spec_positionals(sub_rest, t_spec)
        if pos_t is not None and len(pos_t) <= 1:
            return False, (), False
    if action == "export":
        return _classify_jezz_ro_or_writes(
            sub_rest, _g.build_ro_spec("-h --help", "--format"), frozenset({"--output"})
        )
    return True, (".jezz/learnings.json",), True


_JEZZ_SPEC_DISPATCH: Final[Mapping[str, tuple[_g.ShellRoSpec, frozenset[str]]]] = MappingProxyType(
    {
        "inspect": (_JEZZ_INSPECT_RO_SPEC, frozenset()),
        "audit": (_JEZZ_AUDIT_RO_SPEC, frozenset()),
        "prove": (_JEZZ_PROVE_RO_SPEC, frozenset({"--write-json"})),
        "blueprint": (_JEZZ_BP_RO_SPEC, _JEZZ_BP_WRITE_FLAGS),
    }
)


def _classify_jezz(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if not tail or tail[0] in {"-h", "--help", "--version"}:
        return False, (), False
    sub, rest = tail[0], tail[1:]
    if (pair := _JEZZ_SPEC_DISPATCH.get(sub)) is not None:
        return _classify_jezz_ro_or_writes(rest, pair[0], pair[1])
    if sub == "permit":
        if _is_help_only(rest):
            return False, (), False
        pos_p = (
            _g.extract_spec_positionals(rest[1:], _JEZZ_PERMIT_RO_SPEC)
            if (rest and rest[0] in _PERMIT_READONLY_SUBCOMMANDS)
            else None
        )
        return _ro_unless(pos_p is None or len(pos_p) > 1, rest)
    if sub in {"codes", "learn"}:
        return _classify_codes_learn(sub, rest)
    outs = _g.extract_flag_values(rest, _JEZZ_ALL_WRITE_FLAGS)
    if sub == "benchmark":
        pos_c = _g.extract_spec_positionals(rest, _JEZZ_BMK_CAT_RO_SPEC)
        if "--matrix-catalog" in rest and pos_c is not None and len(pos_c) <= 1:
            return False, (), False
        pos = _g.non_flag_tokens(rest)
        return (True, (*outs, *pos[:1]), not pos)
    return True, (*outs, *_g.non_flag_tokens(rest)), True


def _is_help_only(tokens: Sequence[str]) -> bool:
    return tuple(tokens) in {("-h",), ("--help",)}


def _classify_steward_mut(
    sub: str, rest: Sequence[str], tail: Sequence[str]
) -> tuple[bool, tuple[str, ...], bool]:
    if _is_help_only(rest):
        return False, (), False
    if sub == "index" and _g.matches_ro_flag_spec(rest, _STEWARD_INDEX_SPEC):
        return True, ("catalog/index.json",), False
    if sub == "seal" and _g.matches_ro_flag_spec(rest, _STEWARD_SEAL_SPEC):
        bp = _g.extract_flag_values(rest, frozenset({"--blueprint"})) or ("blueprint.json",)
        ds = _g.extract_flag_values(rest, frozenset({"--dossier"})) or ("dossier.json",)
        return True, (*bp, *ds), False
    return True, _g.non_flag_tokens(tail), True


def _classify_steward(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    if _is_help_only(tail):
        return False, (), False
    if not tail:
        return True, (), True
    sub, rest = tail[0], tail[1:]
    if (spec := _STEWARD_RO_SPECS.get(sub)) is not None:
        return _ro_unless(not _g.matches_ro_flag_spec(rest, spec), tail)
    if sub in {"issue", "query"}:
        p_spec = _STEWARD_ISSUE_SPEC if sub == "issue" else _STEWARD_QUERY_SPEC
        pos = _g.extract_spec_positionals(rest, p_spec)
        ok = _is_help_only(rest) or (pos is not None and len(pos) == (2 if sub == "issue" else 1))
        return _ro_unless(not ok, tail)
    if sub in {"index", "seal"}:
        return _classify_steward_mut(sub, rest, tail)
    return True, _g.non_flag_tokens(tail), True


def _classify_ruff(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(itertools.dropwhile(lambda t: t in _g.RUFF_GLOBAL_FLAGS, tail))
    if not rem or rem[0] in {"version", "--version", "-h", "--help"}:
        return _ro_unless(len(rem) > 1, tail)
    sub, rest = rem[0], rem[1:]
    if sub == "check" and _g.matches_ro_flag_spec(rest, _g.RUFF_CHK_SPEC):
        return False, (), False
    if (
        sub == "format"
        and ("--check" in rest or "--diff" in rest)
        and _g.matches_ro_flag_spec(rest, _g.RUFF_FMT_RO_SPEC)
    ):
        return False, (), False
    if sub == "format" and _g.matches_ro_flag_spec(rest, _g.ShellRoSpec(_g.RUFF_GLOBAL_FLAGS)):
        pos = _g.non_flag_tokens(rest)
        return True, pos, not pos
    return True, _g.non_flag_tokens(rem), True


def _classify_npm(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(tail[2:]) if len(tail) >= 2 and tail[0] == "--prefix" else list(tail)
    is_ro = rem == ["test"] or (
        len(rem) == 2 and rem[0] == "run" and rem[1] in _words("test check typecheck lint")
    )
    return _ro_unless(not is_ro, rem)


def _classify_scoped_file_op(verb: str, tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    t_dirs = [
        *_g.extract_flag_values(tail, frozenset({"-t", "--target-directory"})),
        *(t[2:] for t in tail if t.startswith("-t") and len(t) > 2 and not t.startswith("--")),
    ]
    pos = [t for t in _g.non_flag_tokens(tail) if t not in t_dirs]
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
    return (True, _g.non_flag_tokens(tail), True) if bad else (False, (), False)


type _SegFn = Callable[[Sequence[str]], tuple[bool, tuple[str, ...], bool]]


def _ro_seg(spec: _g.ShellRoSpec) -> _SegFn:
    return lambda t: _ro_unless(not _g.matches_ro_flag_spec(t, spec), t)


def _is_governed_test_target(raw_tok: str) -> bool:
    path_part = raw_tok.split("::", maxsplit=1)[0].strip()
    if path_part == ".":
        return True
    if not path_part or path_part.startswith(("/", "~")) or "\\" in path_part:
        return False
    parts = PurePosixPath(path_part.strip("/")).parts
    if not parts or ".." in parts or parts[0] not in _TEST_RUNNER_ROOTS:
        return False
    return not any(
        s in _TEST_RUNNER_EXEMPT_SEGS or (s.startswith("wave_") and s.endswith("_artifacts"))
        for s in parts
    )


def _classify_pytest(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    pos = _g.extract_spec_positionals(tail, _g.PYTEST_RO_SPEC)
    ok = pos is not None and all(_is_governed_test_target(p) for p in pos)
    return _ro_unless(not ok, tail)


def _is_safe_vitest_targets(tail: Sequence[str]) -> bool:
    pos = _g.extract_spec_positionals(tail, _VITEST_POS_SPEC)
    if pos is None:
        return False
    targets = pos[1:] if (pos and pos[0] == "run") else pos
    dirs = _g.extract_flag_values(tail, _words("--root --dir"))
    return all(_is_governed_test_target(p) for p in (*targets, *dirs))


_SEGMENT_DISPATCH: Final[Mapping[str, _SegFn]] = MappingProxyType(
    {
        "git": _classify_git,
        "gh": _classify_gh,
        "jezz": _classify_jezz,
        "steward": _classify_steward,
        "assayer": _mr.classify_assayer_segment,
        "pytest": _classify_pytest,
        "mypy": _ro_seg(_g.MYPY_RO_SPEC),
        "ruff": _classify_ruff,
        "npm": _classify_npm,
        "sort": _ro_seg(_g.SORT_RO_SPEC),
        "find": _ro_seg(_g.FIND_RO_SPEC),
        **dict.fromkeys(("rg", "grep", "egrep", "fgrep"), _ro_seg(_g.GREP_RO_SPEC)),
    }
)


def _classify_single_segment(tokens: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem, blocked_env = _g.strip_benign_env_and_uv_run(tokens)
    if blocked_env or not rem:
        return (True, _g.non_flag_tokens(tokens), True) if blocked_env else (False, (), False)
    verb, tail = PurePosixPath(rem[0]).name, rem[1:]
    if verb in _g.PURE_READONLY_BINS:
        return False, (), False
    if (handler := _SEGMENT_DISPATCH.get(verb)) is not None:
        return handler(tail)
    if verb in {"tsc", "vitest", "cargo", "go"}:
        ok = _g.is_safe_polyglot_gate_cmd(verb, tail) and (
            verb != "vitest" or _is_safe_vitest_targets(tail)
        )
        return _ro_unless(not ok, tail)
    if verb in {"cp", "mv", "rm", "rmdir"}:
        return _classify_scoped_file_op(verb, tail)
    return True, _g.non_flag_tokens(tail), True


def _single_unredirected_segment(cmd_line: str) -> tuple[str, ...] | None:
    normalized = _g.normalize_shell_command(cmd_line.strip()) if cmd_line.strip() else None
    if normalized is None:
        return None
    segments, redirects, lex_unscoped = _g.lex_shell_pipeline(normalized)
    return None if (lex_unscoped or len(segments) != 1 or redirects) else segments[0]


@jezz_callable
def is_permit_issuance_shell_cmd(cmd_line: BoundedText) -> bool:
    """Return True iff ``cmd_line`` is a standalone ``jezz permit open`` or charter write op."""
    seg = _single_unredirected_segment(cmd_line)
    rem, bad = _g.strip_benign_env_and_uv_run(seg) if seg is not None else ((), True)
    if bad or len(rem) < 2 or PurePosixPath(rem[0]).name != "jezz":
        return False
    if len(rem) >= 3 and (rem[1], rem[2]) == ("permit", "open"):
        return True
    if rem[1] != "charter":
        return False
    c_outs = _g.extract_flag_values(rem[2:], frozenset({"--write-charter"}))
    other = _g.extract_flag_values(rem[2:], frozenset({"--write-intake", "--write-mandates-dir"}))
    return c_outs == (".jezz/charter.json",) and not other


def _is_uvx_from(s: str) -> bool:
    return bool(_JEZZ_PEP440_FROM_RE.fullmatch(s) or _JEZZ_GIT_FROM_RE.fullmatch(s))


def _strip_uvx_jezz_prefix(tokens: Sequence[str]) -> Sequence[str] | None:
    idx, total = 0, len(tokens)
    budget = _g.LoopBudget(max_steps=total + 2)
    while idx < total:
        budget.tick()
        tok = tokens[idx]
        if tok in _UVX_SAFE_NO_ARG_FLAGS or (
            tok.startswith("--from=") and _is_uvx_from(tok.removeprefix("--from="))
        ):
            idx += 1
        elif tok == "--from" and idx + 1 < total and _is_uvx_from(tokens[idx + 1]):
            idx += 2
        else:
            break
    return tokens[idx:] if (idx + 2 <= total and tokens[idx] == "jezz") else None


def _extract_jezz_init_tail(cmd_line: str) -> tuple[str, ...] | None:
    seg = _single_unredirected_segment(cmd_line)
    if seg is None:
        return None
    env_p = list(itertools.takewhile(lambda t: "=" in t and not t.startswith("-"), seg))
    if any(t.split("=", maxsplit=1)[0] not in _g.BENIGN_READONLY_ENV_VARS for t in env_p):
        return None
    ae = seg[len(env_p) :]
    verb = PurePosixPath(ae[0]).name if ae else ""
    if verb == "uvx":
        jt = _strip_uvx_jezz_prefix(ae[1:])
    elif verb == "uv" and ae[1:3] == ("tool", "run"):
        jt = _strip_uvx_jezz_prefix(ae[3:])
    else:
        rem, bad = _g.strip_benign_env_and_uv_run(seg)
        jt = rem if (not bad and len(rem) >= 2 and PurePosixPath(rem[0]).name == "jezz") else None
    return tuple(jt[2:]) if (jt is not None and len(jt) >= 2 and jt[1] == "init") else None


def _parse_valid_jezz_init_pos(init_tail: Sequence[str]) -> tuple[str, ...] | None:
    pos = _g.extract_spec_positionals(init_tail, _JEZZ_INIT_SPEC)
    if pos is None or len(pos) > 1:
        return None
    scaffolds = _g.extract_flag_values(init_tail, frozenset({"--scaffold"}))
    scopes = _g.extract_flag_values(init_tail, frozenset({"--scope", "--plugin-scope"}))
    fmts = _g.extract_flag_values(init_tail, frozenset({"--format"}))
    ok = (
        all(s in {"python", "typescript", "rust", "go"} for s in scaffolds)
        and all(sc in {"workspace", "global", "none"} for sc in scopes)
        and all(fmt in {"markdown", "json"} for fmt in fmts)
    )
    return pos if ok else None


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
    cmd_line: BoundedText, repo_root: Path, cwd_anchor: Path | None = None
) -> bool:
    """Return True iff a validated ``jezz init`` targets ``repo_root`` or ``--scope global``."""
    init_tail = _extract_jezz_init_tail(cmd_line)
    pos = _parse_valid_jezz_init_pos(init_tail) if init_tail is not None else None
    if init_tail is None or pos is None:
        return True
    if "global" in _g.extract_flag_values(init_tail, frozenset({"--scope", "--plugin-scope"})):
        return True
    resolved_root = repo_root.resolve()
    anchor = cwd_anchor.resolve() if cwd_anchor is not None else resolved_root
    try:
        cand = anchor.joinpath(pos[0] if pos else ".").resolve()
    except OSError, ValueError:
        return True
    return cand == resolved_root or resolved_root in cand.parents or cand in resolved_root.parents


def _git_push_ref_ok(sub_tail: Sequence[str]) -> bool:
    bad_exact, bad_suf = _words("main master"), (":main", ":master", "/main", "/master")
    spec = _g.build_ro_spec(
        "-u --set-upstream -q --quiet -v --verbose --porcelain --dry-run -n --tags --follow-tags"
    )
    return _g.matches_ro_flag_spec(sub_tail, spec) and not any(
        t in bad_exact or t.startswith(("+", ":")) or t.endswith(bad_suf) for t in sub_tail
    )


_GIT_GATED_SPECS: Final[Mapping[str, _g.ShellRoSpec]] = MappingProxyType(
    {
        "add": _g.build_ro_spec("-A --all -u --update -N -v --verbose -f -n --dry-run"),
        "commit": _g.build_ro_spec(
            "-q --quiet -v --verbose -s --signoff", "-m --message -F --file --author --date"
        ),
        "fetch": _g.build_ro_spec(
            "-q --quiet -v --verbose -p --prune --tags --no-tags --all", "--depth --filter"
        ),
    }
)


def _is_gated_git_segment(tail: Sequence[str]) -> bool:
    idx = _skip_git_global_flags(tail)
    if idx >= len(tail) or tail[idx].startswith("-"):
        return False
    sub, rest = tail[idx], tail[idx + 1 :]
    if (g_spec := _GIT_GATED_SPECS.get(sub)) is not None:
        return _g.matches_ro_flag_spec(rest, g_spec)
    if sub == "switch":
        return ("-c" in rest or "--create" in rest) and _g.matches_ro_flag_spec(
            rest, _g.build_ro_spec("-q --quiet --track --no-track", "-c --create")
        )
    if sub == "checkout":
        c_spec = _g.build_ro_spec("-q --quiet --track --no-track", "-b")
        return "-b" in rest and "--" not in rest and _g.matches_ro_flag_spec(rest, c_spec)
    return sub == "push" and _git_push_ref_ok(rest)


_GH_SINGLE_POS_GATED: Final[Mapping[tuple[str, str], _g.ShellRoSpec]] = MappingProxyType(
    {
        ("issue", "close"): _g.build_ro_spec("", "-c --comment -r --reason -R --repo"),
        ("issue", "comment"): _g.build_ro_spec(
            "-w --web --edit-last --create-if-none", "-b --body -F --body-file -R --repo"
        ),
        ("issue", "edit"): _GH_ISSUE_EDIT_SPEC,
        ("label", "create"): _g.build_ro_spec(
            "-f --force", "-d --description -c --color -R --repo"
        ),
    }
)


def _is_gated_gh_issue_or_label(g: str, a: str, rest: Sequence[str]) -> bool:
    if (g, a) == ("issue", "create"):
        return bool(rest) and _g.matches_ro_flag_spec(rest, _GH_ISSUE_CREATE_SPEC)
    if (p_spec := _GH_SINGLE_POS_GATED.get((g, a))) is not None:
        pos = _g.extract_spec_positionals(rest, p_spec)
        return pos is not None and len(pos) == 1
    if (g, a) == ("repo", "create"):
        vis_ok = any(v in rest for v in ("--public", "--private", "--internal"))
        pos = _g.extract_spec_positionals(rest, _GH_REPO_CREATE_SPEC)
        return vis_ok and pos is not None and len(pos) <= 1
    return False


def _is_gated_gh_segment(tail: Sequence[str]) -> bool:
    if len(tail) < 2:
        return False
    g, a, rest = tail[0], tail[1], tail[2:]
    if _is_gated_gh_issue_or_label(g, a, rest):
        return True
    if (g, a) == ("pr", "create"):
        spec = _g.build_ro_spec(
            "-d --draft -f --fill --fill-first -w --web",
            "-t --title -b --body -B --base -H --head -l --label "
            "-r --reviewer -a --assignee -R --repo",
        )
        return _g.matches_ro_flag_spec(rest, spec)
    if (g, a) == ("pr", "merge"):
        spec = _g.build_ro_spec(
            "-s --squash --auto --disable-auto",
            "-t --subject -b --body -R --repo --match-head-commit",
        )
        return any(t in {"--squash", "-s"} for t in rest) and _g.matches_ro_flag_spec(rest, spec)
    if (g, a) == ("release", "create") and rest and rest[0][:1] == "v":
        spec = _g.ShellRoSpec(
            _words("--draft --prerelease --verify-tag --generate-notes --latest"),
            _GH_REL_FLAGS,
            allow_pos=False,
        )
        return _g.matches_ro_flag_spec(rest[1:], spec)
    return False


def _is_gated_steward_segment(tail: Sequence[str]) -> bool:
    if not tail:
        return False
    sub, rest = tail[0], tail[1:]
    if sub == "reconcile":
        return "--apply" in rest and _g.matches_ro_flag_spec(rest, _STEWARD_RECONCILE_ASK_SPEC)
    if sub == "rollout":
        return "--apply" in rest and _g.matches_ro_flag_spec(rest, _STEWARD_ROLLOUT_ASK_SPEC)
    return sub == "pr" and _mr.is_gated_steward_pr_tail(rest)


def _is_gated_vcs_seg(seg: Sequence[str]) -> bool:
    if _mr.is_gated_sibling_steward_segment(seg):
        return True
    rem, bad = _g.strip_benign_env_and_uv_run(seg)
    if bad or not rem:
        return False
    verb, tail = PurePosixPath(rem[0]).name, rem[1:]
    return (
        (verb == "git" and _is_gated_git_segment(tail))
        or (verb == "gh" and _is_gated_gh_segment(tail))
        or (verb == "steward" and _is_gated_steward_segment(tail))
        or (verb == "assayer" and _mr.is_gated_assayer_segment(tail))
    )


def _mutating_unredirected_segments(cmd_line: str, max_segs: int) -> list[tuple[str, ...]]:
    normalized = _g.normalize_shell_command(cmd_line.strip()) if cmd_line.strip() else None
    if normalized is None:
        return []
    segments, redirects, lex_unscoped = _g.lex_shell_pipeline(normalized)
    if lex_unscoped or redirects or not (1 <= len(segments) <= max_segs):
        return []
    return [seg for seg in segments if _classify_single_segment(seg) != (False, (), False)]


@jezz_callable
def is_human_gated_vcs_command(cmd_line: BoundedText) -> bool:
    """Return True iff ``cmd_line`` consists of safe-formed VCS/PR/release/fleet ASK ops."""
    mut_segs = _mutating_unredirected_segments(cmd_line, 8)
    return bool(mut_segs) and all(_is_gated_vcs_seg(seg) for seg in mut_segs)


@jezz_callable
def is_deletion_only_shell_cmd(cmd_line: BoundedText) -> bool:
    """Return True iff every mutating segment in ``cmd_line`` is rm, rmdir, or git rm."""
    mut_segs = _mutating_unredirected_segments(cmd_line, 64)
    return bool(mut_segs) and all(_mr.is_deletion_segment(seg) for seg in mut_segs)


def _iter_workspace_pretool_tables(repo_root: Path) -> list[Mapping[str, object]]:
    tables: list[Mapping[str, object]] = []
    for rel, nested in (("jezz.toml", False), ("pyproject.toml", True)):
        cp = _g.ContainedPath.from_parts(repo_root, rel)
        if not cp.resolved_path.is_file():
            continue
        doc = tomllib.loads(_g.read_bounded_text(cp))
        src = doc.get("tool", {}) if nested else doc
        src = src.get("jezz", {}) if (nested and isinstance(src, Mapping)) else src
        if isinstance(src, Mapping) and isinstance(pre := src.get("pretool"), Mapping):
            tables.append(pre)
    return tables


@jezz_callable
def resolve_workspace_mcp_tool_policy(repo_root: Path) -> WorkspaceMcpToolPolicy:
    """Load sanitized ``readonly_mcp_tools`` and ``ask_mcp_tools`` from workspace TOML."""
    try:
        tables = _iter_workspace_pretool_tables(repo_root.resolve())
    except OSError, ValueError:
        return WorkspaceMcpToolPolicy()
    ro_tools, ask_tools = set[str](), set[str]()
    for tbl in tables:
        ro_tools.update(_g.sanitize_configured_mcp_tools(tbl.get("readonly_mcp_tools")))
        ask_tools.update(_g.sanitize_configured_mcp_tools(tbl.get("ask_mcp_tools")))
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
        vals = [
            v.strip().lower()
            for p in _iter_workspace_pretool_tables(repo_root)
            if isinstance(v := p.get("permit_open_decision"), str)
        ]
    except OSError, ValueError:
        return "deny"
    return vals[0] if (vals and vals[0] in {"allow", "ask", "deny"}) else "ask"


@jezz_callable
def classify_shell_command(cmd_line: BoundedText) -> tuple[bool, tuple[BoundedText, ...], bool]:
    """Classify a shell command via quote-aware lexing and a closed positive allowlist."""
    stripped = cmd_line.strip()
    if not stripped:
        return False, (), False
    normalized = _g.normalize_shell_command(stripped)
    if normalized is None:
        return True, (), True
    segments, redirects, lex_unscoped = _g.lex_shell_pipeline(normalized)
    if not segments and not redirects:
        return lex_unscoped, (), lex_unscoped
    overflow = len(segments) > 64
    targets: list[str] = list(redirects)
    unscoped = lex_unscoped or overflow
    is_mutating = bool(redirects) or unscoped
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


type _FileList128 = Annotated[tuple[BoundedText, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=128)]


class WorkspaceInitReport(BaseModel):
    """Structured ledger of artifacts created or preserved by ``jezz init``."""

    model_config = STRICT_FROZEN_CONFIG

    repo_root: Path
    plugin_scope: PluginInstallScope
    scaffold_applied: ScaffoldTemplate | None = None
    plugin_dir: Path | None = None
    jezz_executable: Path
    written_files: _FileList128 = ()
    skipped_files: _FileList128 = ()
    pyproject_updated: bool = False
    pre_commit_installed: bool = False

    @jezz_callable
    def to_markdown(self) -> BoundedText:
        """Render a concise Markdown summary of ``jezz init`` actions."""
        sc = f"- **Scaffold Template:** `{self.scaffold_applied}`"
        lines = [
            f"# Jezz Workspace Initialization — `{self.repo_root.name}`",
            f"- **Workspace Root:** `{self.repo_root}`",
            f"- **Plugin Scope:** `{self.plugin_scope}`",
            *([sc] if self.scaffold_applied else []),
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
        if (cand := _g.ContainedPath.from_parts(anchor, sub)).resolved_path.is_dir():
            return cand.resolved_path
    raise FileNotFoundError(f"Bundled starter template '{template.value}' could not be located.")


@jezz_callable
def resolve_jezz_executable(preferred_repo: Path | None = None) -> Path:
    """Locate the canonical ``jezz`` CLI executable for MCP and lifecycle hook commands."""
    if preferred_repo is not None and (vb := preferred_repo.resolve() / ".venv/bin/jezz").is_file():
        return vb
    if (sb := Path(sys.executable).resolve().parent / "jezz").is_file():
        return sb
    return Path(found).resolve() if (found := shutil.which("jezz")) is not None else sb


def _resolve_plugin_target_dir(spec: PluginInstallSpec, resolved_repo: Path) -> Path | None:
    if spec.scope == PluginInstallScope.NONE:
        return None
    if spec.scope == PluginInstallScope.WORKSPACE:
        return _g.ContainedPath.from_parts(resolved_repo, ".agents/plugins/jezz").resolved_path
    base_global = (spec.global_config_dir or (Path.home() / ".gemini" / "config")).resolve()
    base_global.mkdir(parents=True, exist_ok=True)
    return _g.ContainedPath.from_parts(base_global, "plugins/jezz").resolved_path


@jezz_callable
def initialize_jezz_workspace(spec: PluginInstallSpec) -> WorkspaceInitReport:
    """Install the Antigravity ``jezz`` plugin bundle and optional workspace config hooks."""
    import jezz.methodology.dossier as _dos

    repo = spec.repo_root.resolve()
    if spec.scaffold is not None:
        repo.mkdir(parents=True, exist_ok=True)
    if not repo.is_dir():
        raise FileNotFoundError(f"Target workspace directory does not exist: '{spec.repo_root}'.")
    jezz_exe = (
        spec.jezz_executable.resolve() if spec.jezz_executable else resolve_jezz_executable(repo)
    )
    written, skipped = list[str](), list[str]()
    if spec.scaffold is not None:
        s_w, s_s = _dos.materialize_scaffold_files(
            resolve_scaffold_template_dir(spec.scaffold), repo, overwrite=spec.overwrite
        )
        written.extend(s_w)
        skipped.extend(s_s)
    if (plugin_dir := _resolve_plugin_target_dir(spec, repo)) is not None:
        p_w, p_s = _dos.install_plugin_bundle_files(
            plugin_dir,
            is_workspace=spec.scope == PluginInstallScope.WORKSPACE,
            overwrite=spec.overwrite,
            repo_url=JEZZ_REPO_URL,
            hook_matcher=PRETOOL_HOOK_MATCHER,
        )
        written.extend(p_w)
        skipped.extend(p_s)
    py_up, up_p = (
        _dos.maybe_bootstrap_pyproject_stanza(repo, spec.default_model)
        if spec.bootstrap_pyproject
        else (False, None)
    )
    pc_inst, h_w, h_s = (
        _dos.install_git_pre_commit_hook(repo, overwrite=spec.overwrite)
        if spec.install_pre_commit
        else (False, None, None)
    )
    written.extend([x for x in (up_p, h_w) if x is not None])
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
