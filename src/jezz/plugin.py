"""Portable Antigravity plugin generator, PreToolUse allowlists, and ``jezz init`` bootstrapper."""

import importlib.resources
import itertools
import os
import shlex
import shutil
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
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


PERMIT_ISSUANCE_TOOLS: Final[frozenset[str]] = _words("pce_open_permit pce_seal_charter")
READONLY_TOOL_ALLOWLIST: Final[frozenset[str]] = _words(
    "read_file view_file view_file_outline view_code_item grep_search find_by_name "
    "list_dir list_directory glob read_resource list_resources search_web read_url_content "
    "update_steps ask_question invoke_subagent define_subagent manage_subagents "
    "send_message manage_task schedule "
    "jbc_list_codes jbc_get_code jbc_verify_behavior_graph jbc_inspect_workspace "
    "jbc_inspect_differential jbc_preview_source jbc_audit_dossier jbc_query_ast_graph "
    "jbc_assess_lot_line jbc_extract_blueprint jbc_verify_blueprint_lvs jbc_prove_contracts "
    "jbc_verify_custom_code pce_permit_status pce_start_intake "
    "pce_verify_red_test pce_seal_permit pce_record_observation "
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
FILE_MUTATION_SUFFIXES: Final[tuple[str, ...]] = (
    "apply_patch",
    "optimize_imports",
    "reformat_file",
    "rename_refactoring",
)
COMMAND_TOOLS: Final[frozenset[str]] = _words("run_command execute_terminal_command bash")

_PURE_READONLY_BINS: Final[frozenset[str]] = _words(
    "pwd ls cat head tail wc stat du df which uname whoami id true false "
    "echo printf basename dirname realpath readlink diff cmp comm cut tr jq "
    "sha256sum shasum md5 md5sum hexdump strings"
)
_BENIGN_READONLY_ENV_VARS: Final[frozenset[str]] = _words(
    "NO_COLOR FORCE_COLOR CLICOLOR CLICOLOR_FORCE TERM CI TZ LANG LC_ALL LC_CTYPE "
    "PYTHONHASHSEED PYTHONDONTWRITEBYTECODE PYTHONUNBUFFERED COLUMNS LINES RUST_BACKTRACE"
)
_UV_RUN_SAFE_FLAGS: Final[frozenset[str]] = _words(
    "--quiet -q --no-sync --frozen --offline --no-config"
)
_RUFF_GLOBAL_FLAGS: Final[frozenset[str]] = _words(
    "-q --quiet -v --verbose -s --silent --isolated --no-cache --preview --no-preview"
)
_GIT_PURE_READONLY_SUBS: Final[frozenset[str]] = _words(
    "status diff log show rev-parse ls-files ls-tree blame shortlog describe "
    "cat-file merge-base rev-list for-each-ref check-ignore"
)
_GIT_BRANCH_RO_FLAGS: Final[frozenset[str]] = _words(
    "-a -r -v -vv --list --show-current --all --remotes"
)
_PERMIT_READONLY_SUBCOMMANDS: Final[frozenset[str]] = _words("status verify-red seal")
_SEGMENT_SEPARATORS: Final[frozenset[str]] = frozenset({";", "|", "||", "&&", "|&"})
_INPUT_REDIRECTS: Final[frozenset[str]] = frozenset({"<", "<<", "<<<", "<&"})
_OUTPUT_REDIRECTS: Final[frozenset[str]] = frozenset({">", ">>", ">|", "&>", "&>>", "<>", ">&"})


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
    if any(tok.split("=", maxsplit=1)[0] not in _BENIGN_READONLY_ENV_VARS for tok in env_prefix):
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


@dataclass(frozen=True)
class _RoSpec:
    no_arg: frozenset[str]
    val: frozenset[str] = frozenset()
    allow_pos: bool = True


def _is_combined_short_no_arg(tok: str, no_arg: frozenset[str]) -> bool:
    return (
        len(tok) >= 3
        and tok[0] == "-"
        and tok[1] != "-"
        and "=" not in tok
        and all(f"-{ch}" in no_arg for ch in tok[1:])
    )


def _step_eq_ro_flag(tok: str, val_flags: frozenset[str]) -> int:
    head, val = tok.split("=", maxsplit=1)
    ok = val.startswith("term") if head == "--cov-report" else head in val_flags
    return 1 if ok else -1


def _step_ro_flag(tok: str, tokens: Sequence[str], idx: int, spec: _RoSpec) -> int:
    if tok in spec.no_arg or _is_combined_short_no_arg(tok, spec.no_arg):
        return 1
    if "=" in tok:
        return _step_eq_ro_flag(tok, spec.val)
    nxt = tokens[idx + 1] if idx + 1 < len(tokens) else None
    ok = nxt is not None and (nxt.startswith("term") if tok == "--cov-report" else tok in spec.val)
    return 2 if ok else -1


def _matches_ro_spec(tokens: Sequence[str], spec: _RoSpec) -> bool:
    idx, total = 0, len(tokens)
    budget = LoopBudget(max_steps=total + 2)
    while idx < total:
        budget.tick()
        tok = tokens[idx]
        if tok == "--":
            return spec.allow_pos or idx + 1 == total
        if not tok.startswith("-") or tok == "-":
            if not spec.allow_pos:
                return False
            idx += 1
            continue
        step = _step_ro_flag(tok, tokens, idx, spec)
        if step < 0:
            return False
        idx += step
    return True


def _ro(no_arg: str, val: str = "", *, allow_pos: bool = True) -> _RoSpec:
    return _RoSpec(_words(no_arg), _words(val), allow_pos)


_GIT_RO_SPEC: Final[_RoSpec] = _ro(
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
_PYTEST_RO_SPEC: Final[_RoSpec] = _ro(
    "-q --quiet -v --verbose -vv -vvv -x --exitfirst -s --no-header --no-summary "
    "--collect-only --co --lf --last-failed --ff --failed-first --nf --new-first "
    "--strict-markers --strict-config --disable-warnings --doctest-modules "
    "--import-mode=importlib -ra -rA -rf -rE -rx -rP --version -h --help",
    "-k -m --maxfail -n --numprocesses --durations --durations-min --cov "
    "--cov-fail-under --hypothesis-seed --hypothesis-profile --tb --capture --color",
)
_MYPY_RO_SPEC: Final[_RoSpec] = _ro(
    "--strict --pretty --no-pretty --show-error-codes --hide-error-codes "
    "--show-column-numbers --no-error-summary --ignore-missing-imports "
    "--explicit-package-bases --namespace-packages --check-untyped-defs "
    "--disallow-untyped-defs --warn-unused-ignores --warn-return-any --no-incremental "
    "--version -V -q --quiet -v --verbose -h --help",
    "--python-version --platform --follow-imports -m --module -p --package --exclude",
)
_RUFF_CHK_SPEC: Final[_RoSpec] = _RoSpec(
    _RUFF_GLOBAL_FLAGS | _words("--diff --no-fix --exit-zero --statistics --show-files -e"),
    _words(
        "--output-format --select --extend-select --ignore --extend-ignore "
        "--per-file-ignores --target-version --line-length --exclude --extend-exclude"
    ),
)
_RUFF_FMT_RO_SPEC: Final[_RoSpec] = _RoSpec(
    _RUFF_GLOBAL_FLAGS | _words("--check --diff"),
    _words("--line-length --target-version --exclude --extend-exclude"),
)
_GO_TEST_SPEC: Final[_RoSpec] = _ro(
    "-v -short -race -failfast -json -vet=off", "-run -bench -count -timeout -parallel -cpu -tags"
)
_GO_VET_SPEC: Final[_RoSpec] = _ro("-v -n -x -json", "-tags")
_CARGO_RO_SPEC: Final[_RoSpec] = _ro(
    "-q --quiet -v --verbose --workspace --all --all-targets --lib --bins --tests "
    "--benches --examples --doc --locked --frozen --offline --no-run --no-fail-fast "
    "--all-features --no-default-features --release",
    "-p --package --bin --test --bench --example --features -j --jobs --message-format",
)
_TSC_RO_SPEC: Final[_RoSpec] = _ro(
    "--noEmit --pretty --strict --skipLibCheck --version -v -h --help",
    "-p --project --target --module --moduleResolution --incremental",
    allow_pos=False,
)
_VITEST_RO_SPEC: Final[_RoSpec] = _ro(
    "run --run --silent --no-color --passWithNoTests --globals --no-watch",
    "-t --testNamePattern --reporter --bail --testTimeout --root --dir --watch",
)
_GREP_RO_SPEC: Final[_RoSpec] = _ro(
    "-n -H -h -i -v -w -x -F -E -G -P -c -l -L -o -q -r -R -s -I -a -U -z "
    "--line-number --with-filename --no-filename --ignore-case --invert-match "
    "--word-regexp --line-regexp --fixed-strings --extended-regexp --perl-regexp "
    "--count --files-with-matches --files-without-match --only-matching --quiet "
    "--no-messages --hidden --no-ignore --files --json --stats --vimgrep --heading --no-heading",
    "-e --regexp -g --glob -t --type -T --type-not -A -B -C -m --max-count "
    "--max-depth --max-filesize --iglob --include --exclude --exclude-dir --color",
)
_FIND_RO_SPEC: Final[_RoSpec] = _ro(
    "-empty -not -and -or -a -o -print -print0 -prune -L -P -H",
    "-name -iname -path -ipath -maxdepth -mindepth -type -size -mtime -newer -perm",
)
_SORT_RO_SPEC: Final[_RoSpec] = _ro(
    "-u -r -n -h -V -f -b -c -C -s -z --unique --reverse --numeric-sort "
    "--human-numeric-sort --version-sort --ignore-case --stable --check --zero-terminated",
    "-k --key -t --field-separator",
)
_GH_REL_FLAGS: Final[frozenset[str]] = _words("--target --title -t --notes -n --notes-file -F")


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
        return _matches_ro_spec(sub_tail, _GIT_RO_SPEC)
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
    return True, _non_flag_args(tail), True


def _classify_gh(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    g, a, rest = (tail[0], tail[1], tail[2:]) if len(tail) >= 2 else ("", "", ())
    ro_spec = _ro("--json -q --jq --web -w", "--json -q --jq -L --limit -R --repo")
    sub_ok = (
        (g == "pr" and a in _words("list view status checks diff"))
        or (g == "run" and a in _words("list view watch"))
        or (g == "release" and a in {"list", "view"})
        or (g, a) in {("repo", "view"), ("auth", "status")}
    )
    return _ro_unless(not (sub_ok and _matches_ro_spec(rest, ro_spec)), tail)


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


def _classify_ruff(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(itertools.dropwhile(lambda t: t in _RUFF_GLOBAL_FLAGS, tail))
    if not rem or rem[0] in {"version", "--version", "-h", "--help"}:
        return _ro_unless(len(rem) > 1, tail)
    sub, rest = rem[0], rem[1:]
    if sub == "check" and _matches_ro_spec(rest, _RUFF_CHK_SPEC):
        return False, (), False
    if (
        sub == "format"
        and ("--check" in rest or "--diff" in rest)
        and _matches_ro_spec(rest, _RUFF_FMT_RO_SPEC)
    ):
        return False, (), False
    if sub == "format" and _matches_ro_spec(rest, _RoSpec(_RUFF_GLOBAL_FLAGS)):
        pos = _non_flag_args(rest)
        return True, pos, not pos
    return True, _non_flag_args(rem), True


def _classify_npm(tail: Sequence[str]) -> tuple[bool, tuple[str, ...], bool]:
    rem = list(tail[2:]) if len(tail) >= 2 and tail[0] == "--prefix" else list(tail)
    is_ro = rem == ["test"] or (
        len(rem) == 2 and rem[0] == "run" and rem[1] in _words("test check typecheck lint")
    )
    return _ro_unless(not is_ro, rem)


def _is_safe_polyglot_gate(verb: str, tail: Sequence[str]) -> bool:
    if verb == "tsc":
        return "--noEmit" in tail and _matches_ro_spec(tail, _TSC_RO_SPEC)
    if verb == "vitest":
        return ("run" in tail or "--run" in tail) and _matches_ro_spec(tail, _VITEST_RO_SPEC)
    if verb == "cargo":
        return (
            bool(tail)
            and tail[0] in {"test", "check", "clippy"}
            and _matches_ro_spec(tail[1:], _CARGO_RO_SPEC)
        )
    if not tail:
        return False
    sub, rest = tail[0], tail[1:]
    if sub == "version":
        return not rest
    if sub == "env":
        return _matches_ro_spec(rest, _RoSpec(frozenset({"-json"})))
    if sub in {"test", "vet"}:
        return _matches_ro_spec(rest, _GO_TEST_SPEC if sub == "test" else _GO_VET_SPEC)
    return False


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


type _SegFn = Callable[[Sequence[str]], tuple[bool, tuple[str, ...], bool]]


def _ro_seg(spec: _RoSpec) -> _SegFn:
    return lambda t: _ro_unless(not _matches_ro_spec(t, spec), t)


_SEGMENT_DISPATCH: Final[Mapping[str, _SegFn]] = MappingProxyType(
    {
        "git": _classify_git,
        "gh": _classify_gh,
        "jezz": _classify_jezz,
        "pytest": _ro_seg(_PYTEST_RO_SPEC),
        "mypy": _ro_seg(_MYPY_RO_SPEC),
        "ruff": _classify_ruff,
        "npm": _classify_npm,
        "sort": _ro_seg(_SORT_RO_SPEC),
        "find": _ro_seg(_FIND_RO_SPEC),
        **dict.fromkeys(("rg", "grep", "egrep", "fgrep"), _ro_seg(_GREP_RO_SPEC)),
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
        return _ro_unless(not _is_safe_polyglot_gate(verb, tail), tail)
    if verb in {"cp", "mv", "rm"}:
        return _classify_scoped_file_op(verb, tail)
    return True, _non_flag_args(tail), True


def _single_jezz_sub_tokens(cmd_line: str) -> Sequence[str] | None:
    stripped = cmd_line.strip()
    normalized = (
        None
        if (not stripped or "\x00" in stripped)
        else _normalize_shell_newlines_or_fail(stripped)
    )
    if normalized is None:
        return None
    segments, redirects, lex_unscoped = _lex_pipeline_segments(normalized)
    if lex_unscoped or len(segments) != 1 or redirects:
        return None
    rem, bad = _strip_env_and_uv_run(segments[0])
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


def _git_push_ref_ok(sub_tail: Sequence[str]) -> bool:
    bad_exact = _words("main master")
    bad_suf = (":main", ":master", "/main", "/master")
    spec = _ro(
        "-u --set-upstream -q --quiet -v --verbose --porcelain --dry-run -n --tags --follow-tags"
    )
    return _matches_ro_spec(sub_tail, spec) and not any(
        t in bad_exact or t.startswith(("+", ":")) or t.endswith(bad_suf) for t in sub_tail
    )


def _is_gated_git_segment(tail: Sequence[str]) -> bool:
    idx = _skip_git_global_flags(tail)
    if idx >= len(tail) or tail[idx].startswith("-"):
        return False
    sub, rest = tail[idx], tail[idx + 1 :]
    if sub == "add":
        return _matches_ro_spec(rest, _ro("-A --all -u --update -N -v --verbose -f -n --dry-run"))
    if sub == "commit":
        return _matches_ro_spec(
            rest,
            _ro("-q --quiet -v --verbose -s --signoff", "-m --message -F --file --author --date"),
        )
    if sub == "fetch":
        return _matches_ro_spec(
            rest,
            _ro("-q --quiet -v --verbose -p --prune --tags --no-tags --all", "--depth --filter"),
        )
    if sub == "switch":
        return ("-c" in rest or "--create" in rest) and _matches_ro_spec(
            rest, _ro("-q --quiet --track --no-track", "-c --create")
        )
    if sub == "checkout":
        return (
            "-b" in rest
            and "--" not in rest
            and _matches_ro_spec(rest, _ro("-q --quiet --track --no-track", "-b"))
        )
    return sub == "push" and _git_push_ref_ok(rest)


def _is_gated_gh_segment(tail: Sequence[str]) -> bool:
    if len(tail) < 2:
        return False
    g, a, rest = tail[0], tail[1], tail[2:]
    if (g, a) == ("pr", "create"):
        spec = _ro(
            "-d --draft -f --fill --fill-first -w --web",
            "-t --title -b --body -B --base -H --head -l --label "
            "-r --reviewer -a --assignee -R --repo",
        )
        return _matches_ro_spec(rest, spec)
    if (g, a) == ("pr", "merge"):
        spec = _ro(
            "-s --squash --auto --disable-auto",
            "-t --subject -b --body -R --repo --match-head-commit",
        )
        return any(t in {"--squash", "-s"} for t in rest) and _matches_ro_spec(rest, spec)
    if (
        (g, a) == ("release", "create")
        and rest
        and rest[0].startswith("v")
        and not rest[0].startswith("-")
    ):
        spec = _RoSpec(
            _words("--draft --prerelease --verify-tag --generate-notes --latest"),
            _GH_REL_FLAGS,
            allow_pos=False,
        )
        return _matches_ro_spec(rest[1:], spec)
    return False


def _is_gated_vcs_seg(seg: Sequence[str]) -> bool:
    rem, bad = _strip_env_and_uv_run(seg)
    if bad or not rem:
        return False
    verb, tail = PurePosixPath(rem[0]).name, rem[1:]
    return (verb == "git" and _is_gated_git_segment(tail)) or (
        verb == "gh" and _is_gated_gh_segment(tail)
    )


@jezz_callable
def is_human_gated_vcs_command(cmd_line: BoundedText) -> bool:
    """Return True iff ``cmd_line`` consists of safe-formed VCS/PR/release ops requiring ASK."""
    stripped = cmd_line.strip()
    normalized = (
        None
        if (not stripped or "\x00" in stripped)
        else _normalize_shell_newlines_or_fail(stripped)
    )
    if normalized is None:
        return False
    segments, redirects, lex_unscoped = _lex_pipeline_segments(normalized)
    if lex_unscoped or redirects or not (1 <= len(segments) <= 8):
        return False
    mut_segs = [seg for seg in segments if _classify_single_segment(seg) != (False, (), False)]
    return bool(mut_segs) and all(_is_gated_vcs_seg(seg) for seg in mut_segs)


def _read_pretool_open_decision_toml(repo_root: Path) -> str | None:
    jezz_toml = ContainedPath.from_parts(repo_root, "jezz.toml")
    if jezz_toml.resolved_path.is_file():
        data = tomllib.loads(read_bounded_text(jezz_toml))
        pre = data.get("pretool")
        if isinstance(pre, Mapping) and isinstance(val := pre.get("permit_open_decision"), str):
            return val.strip().lower()
    pyproj = ContainedPath.from_parts(repo_root, "pyproject.toml")
    if pyproj.resolved_path.is_file():
        data = tomllib.loads(read_bounded_text(pyproj))
        tool_j = data.get("tool", {})
        jezz_tbl = tool_j.get("jezz", {}) if isinstance(tool_j, Mapping) else {}
        pre = jezz_tbl.get("pretool") if isinstance(jezz_tbl, Mapping) else None
        if isinstance(pre, Mapping) and isinstance(val := pre.get("permit_open_decision"), str):
            return val.strip().lower()
    return None


@jezz_callable
def resolve_permit_open_decision_name(
    repo_root: Path, configured: IdentifierStr | None = None
) -> IdentifierStr:
    """Resolve ``'deny'``, ``'ask'``, or ``'allow'`` for in-band permit/charter issuance."""
    hmac_set = bool(os.environ.get("JEZZ_PERMIT_HMAC_KEY", "").strip())
    sup_raw = os.environ.get("JEZZ_PERMIT_SUPERVISOR_LOCK", "").strip().lower()
    if hmac_set or sup_raw in _words("1 true yes"):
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
    normalized = None if "\x00" in stripped else _normalize_shell_newlines_or_fail(stripped)
    if normalized is None:
        return True, (), True
    segments, redirects, lex_unscoped = _lex_pipeline_segments(normalized)
    if not segments and not redirects:
        return lex_unscoped, (), lex_unscoped
    jezz_rem = (
        None
        if (lex_unscoped or redirects or len(segments) != 1)
        else _single_jezz_sub_tokens(stripped)
    )
    if (
        jezz_rem is not None
        and len(jezz_rem) >= 3
        and jezz_rem[1] == "permit"
        and jezz_rem[2] in _PERMIT_READONLY_SUBCOMMANDS
    ):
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
            *(
                [f"- **Scaffold Template:** `{self.scaffold_applied}`"]
                if self.scaffold_applied
                else []
            ),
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
