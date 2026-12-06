"""Shared O(V + E) iterative Tarjan SCC and static exec allowlist kernel for JBC Edition 1.3."""

import re
from collections.abc import Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

import icontract
from pydantic import Field

from jezz.codes.permits import BinaryExecSpec, Sec001AllowlistPolicy
from jezz.codes.polyglot_ir import PolyglotImport, SupportedLanguage
from jezz.codes.rules_dbc import (
    bind_helper_call_params as bind_helper_call_params,
)
from jezz.codes.rules_dbc import (
    collect_sql_vars as collect_sql_vars,
)
from jezz.codes.rules_dbc import (
    extract_assign_pair as extract_assign_pair,
)
from jezz.codes.rules_dbc import (
    is_dynamic_sql_query as is_dynamic_sql_query,
)
from jezz.codes.rules_dbc import (
    is_untyped_object_bag as is_untyped_object_bag,
)
from jezz.codes.rules_dbc import (
    model_is_strictly_closed as model_is_strictly_closed,
)
from jezz.codes.rules_dbc import (
    unshadowed_top_nodes as unshadowed_top_nodes,
)
from jezz.guards import BoundedText, InstanceGuard, LoopBudget, jezz_callable

type ModuleRefStr = Annotated[str, Field(max_length=1024)]


@dataclass
class _TarjanState:
    """Mutable bookkeeping state for iterative O(V + E) Tarjan SCC discovery."""

    next_index: int
    indices: dict[str, int]
    lowlink: dict[str, int]
    stack: list[str]
    on_stack: set[str]


def _enter_tarjan_vertex(
    vertex: str,
    graph: Mapping[str, frozenset[str]],
    state: _TarjanState,
    frames: list[tuple[str, Iterator[str]]],
) -> None:
    state.indices[vertex] = state.next_index
    state.lowlink[vertex] = state.next_index
    state.next_index += 1
    state.stack.append(vertex)
    state.on_stack.add(vertex)
    frames.append((vertex, iter(sorted(graph.get(vertex, frozenset())))))


def _pop_tarjan_scc(root: str, state: _TarjanState) -> tuple[str, ...]:
    members: list[str] = []
    pop_budget = LoopBudget(max_steps=max(16, len(state.stack) + 4))
    while state.stack:
        pop_budget.tick()
        member = state.stack.pop()
        state.on_stack.discard(member)
        members.append(member)
        if member == root:
            break
    return tuple(sorted(members))


def _finish_tarjan_vertex(
    curr: str,
    state: _TarjanState,
    frames: list[tuple[str, Iterator[str]]],
    cycles: list[tuple[str, ...]],
) -> None:
    if frames:
        parent = frames[-1][0]
        state.lowlink[parent] = min(state.lowlink[parent], state.lowlink[curr])
    if state.lowlink[curr] == state.indices[curr]:
        scc = _pop_tarjan_scc(curr, state)
        if len(scc) >= 2:
            cycles.append(scc)


def _step_tarjan_edge(
    curr: str,
    nxt: str,
    graph: Mapping[str, frozenset[str]],
    state: _TarjanState,
    frames: list[tuple[str, Iterator[str]]],
) -> None:
    if nxt not in state.indices:
        _enter_tarjan_vertex(nxt, graph, state, frames)
        return
    if nxt in state.on_stack:
        state.lowlink[curr] = min(state.lowlink[curr], state.indices[nxt])


@icontract.ensure(lambda result: all(len(scc) >= 2 for scc in result))
@jezz_callable
def find_tarjan_cycles(
    graph: Annotated[Mapping[str, frozenset[str]], InstanceGuard(Mapping)],
) -> list[tuple[str, ...]]:
    """Return canonical sorted nontrivial SCC cycles in O(V + E) time without recursion."""
    state = _TarjanState(next_index=0, indices={}, lowlink={}, stack=[], on_stack=set())
    cycles: list[tuple[str, ...]] = []
    edge_total = sum(len(targets) for targets in graph.values())
    dfs_budget = LoopBudget(max_steps=max(64, len(graph) * 4 + edge_total * 4))

    for seed in sorted(graph):
        if seed in state.indices:
            continue
        frames: list[tuple[str, Iterator[str]]] = []
        _enter_tarjan_vertex(seed, graph, state, frames)
        while frames:
            dfs_budget.tick()
            curr, neighbors = frames[-1]
            nxt = next(neighbors, None)
            if nxt is None:
                frames.pop()
                _finish_tarjan_vertex(curr, state, frames, cycles)
                continue
            _step_tarjan_edge(curr, nxt, graph, state, frames)
    return sorted(cycles)


@icontract.ensure(
    lambda candidate, result: (
        not result or candidate == result or candidate.startswith(f"{result}.")
    )
)
@jezz_callable
def match_known_module(
    candidate: ModuleRefStr,
    known_modules: Annotated[AbstractSet[str], InstanceGuard(AbstractSet)],
) -> ModuleRefStr:
    """Resolve the longest dotted module prefix of ``candidate`` present in ``known_modules``."""
    probe = candidate
    budget = LoopBudget(max_steps=32)
    while probe:
        budget.tick()
        if probe in known_modules:
            return probe
        if "." not in probe:
            return ""
        probe = probe.rsplit(".", maxsplit=1)[0]
    return ""


@jezz_callable
def resolve_polyglot_import_target(
    language: SupportedLanguage,
    imp: PolyglotImport,
    known_modules: Annotated[AbstractSet[str], InstanceGuard(AbstractSet)],
) -> ModuleRefStr:
    """Resolve an intra-workspace polyglot import against ``known_modules``."""
    dotted_hit = match_known_module(imp.resolved_module, known_modules)
    if dotted_hit:
        return dotted_hit
    if language != SupportedLanguage.GO:
        return ""
    matches = [
        cand
        for cand in known_modules
        if imp.raw_target == cand or imp.raw_target.endswith(f"/{cand}")
    ]
    if not matches:
        return ""
    matches.sort(key=len, reverse=True)
    return matches[0]


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


SHELL_BASENAMES: Final[frozenset[str]] = _words(
    "sh bash zsh dash ksh mksh pdksh ash csh tcsh fish yash nu nushell elvish xonsh "
    "rc es osh oil busybox toybox cmd cmd.exe powershell powershell.exe pwsh pwsh.exe "
    "$shell $comspec"
)
_BANNED_EXEC_STEMS: Final[frozenset[str]] = _words(
    "sh bash zsh dash ksh mksh pdksh ash csh tcsh fish yash nu nushell elvish xonsh "
    "rc es osh oil cmd powershell pwsh $shell $comspec su runuser sg pkexec dzdo pfexec "
    "awk gawk mawk nawk sed gsed ed ex vi vim nvim emacs expect tclsh wish osascript m4 "
    "guile racket csi sbcl julia r rscript groovy scala jshell ghci runghc erl escript "
    "elixir iex gdb lldb pdb watch parallel script screen tmux ssh scp sftp socat nc ncat "
    "netcat telnet chroot nsenter unshare eval find"
)
_DANGEROUS_ENV_KEYS: Final[frozenset[str]] = _words(
    "LD_PRELOAD LD_LIBRARY_PATH DYLD_INSERT_LIBRARIES DYLD_LIBRARY_PATH PYTHONPATH "
    "PYTHONSTARTUP PYTHONINSPECT NODE_OPTIONS BASH_ENV ENV ZDOTDIR PERL5OPT PERL5LIB "
    "RUBYOPT RUBYLIB GIT_SSH_COMMAND GIT_EXEC_PATH GIT_EXTERNAL_DIFF PATH IFS SHELL COMSPEC"
)
_WRAPPER_VALUE_FLAGS: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        "env": _words("-u --unset -C --chdir -S --split-string -a"),
        "nohup": frozenset(),
        "nice": frozenset({"-n", "--adjustment"}),
        "time": _words("-f --format -o --output"),
        "timeout": _words("-k --kill-after -s --signal"),
        "stdbuf": _words("-i --input -o --output -e --error"),
        "setsid": frozenset(),
        "caffeinate": frozenset({"-t", "-w"}),
        "sudo": _words(
            "-u --user -g --group -C --close-from -D --chdir -R --chroot -T --command-timeout "
            "-h --host -p --prompt -r --role -t --type -U --other-user"
        ),
        "doas": frozenset({"-u", "-C", "-a"}),
        "chrt": frozenset({"-p"}),
        "ionice": _words("-c --class -n --classdata -p -P -u"),
        "taskset": frozenset({"-c", "--cpu-list"}),
        "xargs": _words(
            "-I -L -n -P -s -d -a -E --arg-file --delimiter --max-args --max-lines "
            "--max-procs --max-chars"
        ),
        "command": frozenset(),
        "exec": frozenset({"-a"}),
    }
)
SHELL_WRAPPER_BASENAMES: Final[frozenset[str]] = frozenset(_WRAPPER_VALUE_FLAGS)
SHELL_ENV_KEYS: Final[frozenset[str]] = frozenset({"SHELL", "COMSPEC"})
_ENV_KV_PREFIX_RE: Final[re.Pattern[str]] = re.compile(r"^([A-Za-z_][A-Za-z0-9_]{0,127})=")
_POSIX_SHORT_C_FLAG_RE: Final[re.Pattern[str]] = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
_PYTHON_BIN_RE: Final[re.Pattern[str]] = re.compile(r"^(?:python(?:\d+(?:\.\d+)*)?|pypy\d*)$")
_PERL_RUBY_LUA_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:perl\d*|ruby\d*|lua(?:\d+(?:\.\d+)*)?)$"
)
_PHP_BIN_RE: Final[re.Pattern[str]] = re.compile(r"^php(?:\d+(?:\.\d+)*)?$")
_SCRIPT_EVAL_FLAG_RE: Final[re.Pattern[str]] = re.compile(r"^-[A-Za-z0-9]*[eErRxS]")
_EXPLICIT_SHELL_EXEC_FLAGS: Final[frozenset[str]] = frozenset(
    {"--command", "-command", "-encodedcommand", "-enc", "-ec", "/c", "/k"}
)
_PY_SAFE_BOOL_FLAGS: Final[frozenset[str]] = _words("-P -I -S -E -B -b -s -u -v -q -O -OO -d")
_PY_BANNED_MOD_HEADS: Final[frozenset[str]] = _words(
    "code codeop pdb bdb timeit runpy cProfile profile trace doctest idlelib pip "
    "ensurepip webbrowser http asyncio venv site sysconfig tarfile zipfile compileall"
)
_NODE_BANNED_FLAGS: Final[frozenset[str]] = _words(
    "-e --eval -p --print -pe -ep -r --require --import --loader --experimental-loader "
    "-i --interactive"
)
_SAFE_GIT_SUBCOMMANDS: Final[frozenset[str]] = _words(
    "status diff log show rev-parse merge-base ls-files check-ignore commit add checkout "
    "switch branch tag stash fetch pull push init clone rm mv reset restore clean "
    "describe shortlog blame"
)
_GIT_VAL_FLAGS: Final[frozenset[str]] = _words(
    "-m --message -F -b -B --depth --format --pretty --author --grep -n --max-count"
)
_PYTEST_VAL_FLAGS: Final[frozenset[str]] = _words("-k -m --maxfail --hypothesis-seed")
_MYPY_VAL_FLAGS: Final[frozenset[str]] = frozenset({"--python-version"})
_RUFF_VAL_FLAGS: Final[frozenset[str]] = _words("--target-version --line-length")
_RUFF_SAFE_SUBS: Final[frozenset[str]] = _words("check format version rule linter")
_CARGO_VAL_FLAGS: Final[frozenset[str]] = _words(
    "-p --package --test --bin --example --bench --features --target -j --jobs"
)
_GO_VAL_FLAGS: Final[frozenset[str]] = _words("-run -bench -count -timeout -parallel -p -tags")
_AGY_VAL_FLAGS: Final[frozenset[str]] = _words("--model --conversation --print --output-format")
_PARAMETERIZED_SAFE_BINARIES: Final[frozenset[str]] = _words(
    "tsc vitest echo printf sleep true false cat ls mkdir rm cp mv chmod stat sha256sum shasum jq"
)
_EMBEDDED_EXEC_FLAG_PREFIXES: Final[tuple[str, ...]] = (
    "--to-command",
    "--checkpoint-action",
    "--upload-pack",
    "--receive-pack",
    "--exec-path",
    "--config-env",
    "--filter=",
)
_EMBEDDED_EXEC_FLAGS: Final[frozenset[str]] = frozenset(
    {"-TT", "-ex", "-exec", "-execdir", "-ok", "-okdir"}
)
_CARGO_SAFE_SUBS: Final[frozenset[str]] = _words(
    "check test build clippy fmt doc bench metadata verify-project add remove"
)
_GO_SAFE_SUBS: Final[frozenset[str]] = _words("test vet build list mod get fmt version env")


@jezz_callable
def extract_env_kv_prefix(raw_template_head: BoundedText) -> BoundedText | None:
    """Return ``'__env_kv__=<KEY>'`` when ``raw_template_head`` starts with ``IDENT=``."""
    match = _ENV_KV_PREFIX_RE.match(raw_template_head.strip())
    return f"__env_kv__={match.group(1)}" if match is not None else None


@jezz_callable
def exec_token_basename(raw_bin: BoundedText) -> BoundedText:
    """Normalize a POSIX or Windows executable path to its lowercase basename."""
    cleaned = raw_bin.strip().replace("\\", "/")
    return cleaned.rsplit("/", maxsplit=1)[-1].lower()[:256] if cleaned else ""


def _canonical_exec_stem(raw_bin: str) -> str:
    low_raw = raw_bin.strip().lower()
    if low_raw == "sys.executable":
        return "python3"
    if low_raw == "process.execpath":
        return "node"
    base = exec_token_basename(raw_bin)
    for ext in (".exe", ".cmd", ".bat"):
        if base.endswith(ext) and len(base) > len(ext):
            return base[: -len(ext)]
    return base


@jezz_callable
def is_shell_exec_flag(flag_token: BoundedText) -> bool:
    """Return True iff ``flag_token`` instructs a shell to evaluate a command string."""
    tok = flag_token.strip()
    if not tok:
        return False
    low = tok.lower()
    if low in _EXPLICIT_SHELL_EXEC_FLAGS:
        return True
    if (
        len(low) >= 2
        and low.startswith("-")
        and not low.startswith("--")
        and ("-command".startswith(low) or (len(low) >= 3 and "-encodedcommand".startswith(low)))
    ):
        return True
    return _POSIX_SHORT_C_FLAG_RE.match(tok) is not None


def _has_unguarded_dyn_before_terminator(
    tail: Sequence[BoundedText | None],
    val_flags: frozenset[str],
    terminators: frozenset[str] = frozenset({"--"}),
) -> bool:
    pos = 0
    budget = LoopBudget(max_steps=512)
    while pos < len(tail):
        budget.tick()
        tok = tail[pos]
        if tok in terminators:
            return False
        if tok is None:
            return True
        if tok.strip() in val_flags:
            if pos + 1 >= len(tail):
                return True
            pos += 2
            continue
        pos += 1
    return False


def _is_safe_env_assignment(opt: str) -> bool:
    if opt.startswith("__env_kv__="):
        key = opt.removeprefix("__env_kv__=").strip().upper()
        return bool(key) and key not in _DANGEROUS_ENV_KEYS
    if "=" in opt and not opt.startswith(("/", "-")):
        key = opt.split("=", maxsplit=1)[0].strip().upper()
        return bool(key) and key not in _DANGEROUS_ENV_KEYS
    return False


def _step_bundled_env_short(
    opt: str, tokens: Sequence[BoundedText | None], pos: int
) -> tuple[int, tuple[str, ...]] | None:
    if "S" not in opt[1:]:
        return (-1, ()) if any(ch in opt[1:] for ch in "uCa") else None
    s_idx = opt.index("S", 1)
    if any(ch in opt[1:s_idx] for ch in "uCa"):
        return -1, ()
    if s_idx == len(opt) - 1:
        nxt = tokens[pos + 1] if pos + 1 < len(tokens) else None
        return (-1, ()) if nxt is None else (2, tuple(nxt.split()[:32]))
    return 1, tuple(opt[s_idx + 1 :].split()[:32])


def _step_env_option(
    opt: str, tokens: Sequence[BoundedText | None], pos: int
) -> tuple[int, tuple[str, ...]] | None:
    if opt.startswith("__env_kv__=") or ("=" in opt and not opt.startswith(("/", "-"))):
        return (1 if _is_safe_env_assignment(opt) else -1), ()
    if opt in {"-S", "--split-string"}:
        nxt = tokens[pos + 1] if pos + 1 < len(tokens) else None
        return (-1, ()) if nxt is None else (2, tuple(nxt.split()[:32]))
    if opt.startswith("--split-string="):
        return 1, tuple(opt.removeprefix("--split-string=").split()[:32])
    if opt.startswith("-") and not opt.startswith("--") and len(opt) > 2:
        return _step_bundled_env_short(opt, tokens, pos)
    return None


def _is_banned_wrapper_shell_flag(stem: str, opt: str) -> bool:
    is_short = opt.startswith("-") and not opt.startswith("--")
    if stem == "sudo":
        return opt in {"-s", "--shell", "-i", "--login"} or (
            is_short and any(ch in opt[1:] for ch in "si")
        )
    if stem == "doas":
        return opt == "-s" or (is_short and "s" in opt[1:])
    return False


def _step_wrapper_flag_tail(
    stem: str,
    opt: str,
    val_flags: frozenset[str],
    tokens: Sequence[BoundedText | None],
    pos: int,
) -> tuple[int, bool, tuple[str, ...]]:
    if stem == "taskset" and (
        opt.startswith("--cpu-list=") or (opt.startswith("-c") and len(opt) > 2)
    ):
        return 1, True, ()
    if opt.startswith("--") and "=" in opt:
        return (1 if opt.split("=", maxsplit=1)[0] in val_flags else -1), False, ()
    if opt not in val_flags:
        return 1, False, ()
    if pos + 1 >= len(tokens) or tokens[pos + 1] is None:
        return -1, False, ()
    return 2, (stem == "taskset" and opt in {"-c", "--cpu-list"}), ()


def _step_wrapper_option(
    stem: str,
    val_flags: frozenset[str],
    tokens: Sequence[BoundedText | None],
    pos: int,
) -> tuple[int, bool, tuple[str, ...]]:
    opt = tokens[pos]
    if opt is None or _is_banned_wrapper_shell_flag(stem, opt):
        return -1, False, ()
    if stem == "env" and (env_step := _step_env_option(opt, tokens, pos)) is not None:
        return env_step[0], False, env_step[1]
    if not opt.startswith("-"):
        return 0, False, ()
    return _step_wrapper_flag_tail(stem, opt, val_flags, tokens, pos)


def _finalize_wrapper_pos(
    stem: str,
    used_cpu_list: bool,
    tokens: Sequence[BoundedText | None],
    pos: int,
    split_extra: tuple[str, ...],
) -> tuple[int, tuple[str, ...]]:
    needs_pos = stem in {"timeout", "chrt"} or (stem == "taskset" and not used_cpu_list)
    if not needs_pos:
        return pos, split_extra
    if pos >= len(tokens) or tokens[pos] is None:
        return -1, ()
    return pos + 1, split_extra


def _scan_wrapper_flags(
    stem: str,
    val_flags: frozenset[str],
    tokens: Sequence[BoundedText | None],
    start_pos: int,
) -> tuple[int, bool, tuple[str, ...]]:
    pos = start_pos
    used_cpu = False
    split_extra: tuple[str, ...] = ()
    budget = LoopBudget(max_steps=max(64, len(tokens) + 16))
    while pos < len(tokens) and tokens[pos] != "--":
        budget.tick()
        advance, is_cpu, extra = _step_wrapper_option(stem, val_flags, tokens, pos)
        if advance <= 0:
            return (-1 if advance < 0 else pos), used_cpu, split_extra
        used_cpu = used_cpu or is_cpu
        split_extra = (*split_extra, *extra)[:64]
        pos += advance
    if pos < len(tokens) and tokens[pos] == "--":
        pos += 1
    return pos, used_cpu, split_extra


def _consume_single_wrapper(
    tokens: Sequence[BoundedText | None],
    start_idx: int,
) -> tuple[int, tuple[str, ...]] | None:
    head = tokens[start_idx]
    stem = _canonical_exec_stem(head) if head is not None else ""
    val_flags = _WRAPPER_VALUE_FLAGS.get(stem)
    if val_flags is None:
        return None
    pos, used_cpu, split_extra = _scan_wrapper_flags(stem, val_flags, tokens, start_idx + 1)
    if pos < 0:
        return -1, ()
    return _finalize_wrapper_pos(stem, used_cpu, tokens, pos, split_extra)


def _advance_past_wrappers(
    tokens: Sequence[BoundedText | None],
) -> tuple[int, tuple[BoundedText | None, ...]]:
    cur_tokens: tuple[BoundedText | None, ...] = tuple(tokens)
    idx = 0
    budget = LoopBudget(max_steps=max(128, len(tokens) * 2 + 16))
    while idx < len(cur_tokens):
        budget.tick()
        step = _consume_single_wrapper(cur_tokens, idx)
        if step is None:
            return idx, cur_tokens
        nxt_idx, split_extra = step
        if nxt_idx < 0:
            return -1, cur_tokens
        if split_extra:
            cur_tokens = (*cur_tokens[:nxt_idx], *split_extra, *cur_tokens[nxt_idx:])
        idx = nxt_idx
    return -1, cur_tokens


def _skip_py_interpreter_flags(rest: Sequence[BoundedText | None]) -> int:
    pos = 0
    budget = LoopBudget(max_steps=max(64, len(rest) + 16))
    while pos < len(rest):
        budget.tick()
        tok = rest[pos]
        if tok is None:
            return -1
        s = tok.strip()
        if s in _PY_SAFE_BOOL_FLAGS:
            pos += 1
            continue
        if s not in {"-W", "-X"}:
            return pos
        if pos + 1 >= len(rest) or rest[pos + 1] is None:
            return -1
        pos += 2
    return -1


def _is_unsafe_py_cli_tool(stem: str, rest: Sequence[BoundedText | None]) -> bool:
    if any(t is not None and (t.strip() == "-c" or t.strip().startswith("--config")) for t in rest):
        return True
    if stem == "ruff":
        if not rest or rest[0] is None or rest[0].strip() not in _RUFF_SAFE_SUBS:
            return True
        return _has_unguarded_dyn_before_terminator(rest[1:], _RUFF_VAL_FLAGS)
    vflags = _PYTEST_VAL_FLAGS if stem == "pytest" else _MYPY_VAL_FLAGS
    return _has_unguarded_dyn_before_terminator(rest, vflags)


def _is_unsafe_py_module_mode(mod_tok: str, tail: Sequence[BoundedText | None]) -> bool:
    if not mod_tok or mod_tok.startswith("-") or mod_tok.split(".")[0] in _PY_BANNED_MOD_HEADS:
        return True
    if _has_embedded_exec_indicator(tail):
        return True
    if mod_tok in {"pytest", "mypy", "ruff", "unittest"}:
        eff_stem = "mypy" if mod_tok == "unittest" else mod_tok
        return _is_unsafe_py_cli_tool(eff_stem, tail)
    return any(t is None for t in tail)


def _is_unsafe_python_exec(rest: Sequence[BoundedText | None]) -> bool:
    pos = _skip_py_interpreter_flags(rest)
    if pos < 0 or pos >= len(rest) or rest[pos] is None:
        return True
    mode_tok = (rest[pos] or "").strip()
    if mode_tok == "-m":
        mod_tok = (rest[pos + 1] or "").strip() if pos + 1 < len(rest) and rest[pos + 1] else ""
        return _is_unsafe_py_module_mode(mod_tok, rest[pos + 2 :])
    if not mode_tok.endswith((".py", ".pyc")) or mode_tok.startswith("-"):
        return True
    return _has_unguarded_dyn_before_terminator(rest[pos + 1 :], frozenset())


def _is_bad_node_flag(s: str) -> bool:
    if s in _NODE_BANNED_FLAGS or s.startswith(
        ("--eval=", "--print=", "--require=", "--import=", "--loader=", "--experimental-loader=")
    ):
        return True
    return s.startswith("-") and not s.startswith("--") and any(ch in s[1:] for ch in "epri")


def _is_unsafe_node_test_tail(tail: Sequence[BoundedText | None]) -> bool:
    for tok in tail:
        if tok == "--":
            return False
        if tok is None or (tok.strip().startswith("-") and _is_bad_node_flag(tok.strip())):
            return True
    return False


def _is_unsafe_node_script(rest: Sequence[BoundedText | None]) -> bool:
    for idx, tok in enumerate(rest):
        if tok is None:
            return True
        s = tok.strip()
        if not s:
            continue
        if not s.startswith("-"):
            if not s.endswith((".js", ".mjs", ".cjs", ".ts", ".tsx")):
                return True
            return _has_unguarded_dyn_before_terminator(rest[idx + 1 :], frozenset())
        if _is_bad_node_flag(s):
            return True
    return True


def _is_unsafe_node_or_bun(stem: str, rest: Sequence[BoundedText | None]) -> bool:
    if not rest or rest[0] is None:
        return True
    first = rest[0].strip()
    if first == "--test" or (stem == "bun" and first == "test"):
        return _is_unsafe_node_test_tail(rest[1:])
    return _is_unsafe_node_script(rest)


def _is_unsafe_deno(rest: Sequence[BoundedText | None]) -> bool:
    if not rest or rest[0] is None:
        return True
    sub = rest[0].strip()
    if sub == "test":
        return _has_unguarded_dyn_before_terminator(rest[1:], frozenset())
    if sub != "run":
        return True
    for idx, tok in enumerate(rest[1:], start=1):
        if tok is None:
            return True
        s = tok.strip()
        if not s.startswith("-"):
            if not s.endswith((".ts", ".tsx", ".js", ".mjs")):
                return True
            return _has_unguarded_dyn_before_terminator(rest[idx + 1 :], frozenset())
    return True


def _is_unsafe_script_runtime(stem: str, rest: Sequence[BoundedText | None]) -> bool:
    if stem == "deno":
        return _is_unsafe_deno(rest)
    suffixes = (".php",) if _PHP_BIN_RE.fullmatch(stem) is not None else (".pl", ".rb", ".lua")
    for idx, tok in enumerate(rest):
        if tok is None:
            return True
        s = tok.strip()
        if not s.startswith("-"):
            if not s.endswith(suffixes):
                return True
            return _has_unguarded_dyn_before_terminator(rest[idx + 1 :], frozenset())
        if _SCRIPT_EVAL_FLAG_RE.match(s) is not None or s in {"--run", "--eval"}:
            return True
    return True


def _find_uv_run_target_pos(rest: Sequence[BoundedText | None]) -> int:
    safe_uv_flags = _words("--no-sync --offline --isolated --quiet -q --frozen --locked")
    for idx in range(1, len(rest)):
        tok = rest[idx]
        if tok is None:
            return -1
        if tok == "--":
            return idx + 1
        if tok.strip() in safe_uv_flags:
            continue
        return -1 if tok.strip().startswith("-") else idx
    return -1


def _is_unsafe_uv_or_poetry(
    rest: Sequence[BoundedText | None],
    max_depth: int,
    policy: Sec001AllowlistPolicy | None,
) -> bool:
    if not rest or rest[0] is None:
        return True
    sub = rest[0].strip()
    if sub in {"sync", "lock", "venv", "version"}:
        return any(t is None for t in rest[1:])
    if sub in {"add", "remove"}:
        if any(t in {"-c", "--config-file"} for t in rest[1:] if t is not None):
            return True
        return _has_unguarded_dyn_before_terminator(rest[1:], frozenset({"--group"}))
    if sub != "run":
        return True
    target_pos = _find_uv_run_target_pos(rest)
    return True if target_pos < 0 else _check_shell_tokens(rest[target_pos:], max_depth - 1, policy)


def _is_unsafe_npx(
    rest: Sequence[BoundedText | None],
    max_depth: int,
    policy: Sec001AllowlistPolicy | None,
) -> bool:
    if not rest:
        return True
    for idx, tok in enumerate(rest):
        if tok is None:
            return True
        s = tok.strip()
        if s in {"-c", "--call", "--shell-auto-fallback"} or s.startswith("--call="):
            return True
        if s == "--":
            return idx + 1 >= len(rest) or _check_shell_tokens(
                rest[idx + 1 :], max_depth - 1, policy
            )
        if not s.startswith("-"):
            return _check_shell_tokens(rest[idx:], max_depth - 1, policy)
    return True


def _is_unsafe_npm_sub(
    sub: str, rest: Sequence[BoundedText | None], tail_strs: Sequence[str]
) -> bool:
    if sub == "test":
        return any(t is None for t in rest[1:])
    if sub not in {"install", "ci", "add", "remove"} or any(
        s.startswith("--script-shell") for s in tail_strs
    ):
        return True
    return _has_unguarded_dyn_before_terminator(rest[1:], frozenset())


def _is_unsafe_pkg_manager(
    stem: str,
    rest: Sequence[BoundedText | None],
    max_depth: int,
    policy: Sec001AllowlistPolicy | None,
) -> bool:
    if stem in {"npx", "bunx", "pipx"}:
        return _is_unsafe_npx(rest, max_depth, policy)
    if not rest or rest[0] is None:
        return True
    sub = rest[0].strip()
    tail_strs = [t.strip() for t in rest[1:] if t is not None]
    if stem in {"npm", "pnpm", "yarn"}:
        return _is_unsafe_npm_sub(sub, rest, tail_strs)
    if stem == "cargo":
        if sub not in _CARGO_SAFE_SUBS or any(s.startswith("--config") for s in tail_strs):
            return True
        return _has_unguarded_dyn_before_terminator(rest[1:], _CARGO_VAL_FLAGS)
    if sub not in _GO_SAFE_SUBS or any(
        s.startswith(("-exec", "-toolexec", "-vettool", "-overlay")) for s in tail_strs
    ):
        return True
    return _has_unguarded_dyn_before_terminator(rest[1:], _GO_VAL_FLAGS)


def _dispatch_runtime_or_pkg(
    stem: str,
    rest: Sequence[BoundedText | None],
    max_depth: int,
    policy: Sec001AllowlistPolicy | None,
) -> bool | None:
    if _PYTHON_BIN_RE.fullmatch(stem) is not None:
        return _is_unsafe_python_exec(rest)
    if stem in {"node", "nodejs", "bun"}:
        return _is_unsafe_node_or_bun(stem, rest)
    if (
        stem == "deno"
        or _PERL_RUBY_LUA_RE.fullmatch(stem) is not None
        or _PHP_BIN_RE.fullmatch(stem) is not None
    ):
        return _is_unsafe_script_runtime(stem, rest)
    if stem in {"uv", "poetry"}:
        return _is_unsafe_uv_or_poetry(rest, max_depth, policy)
    if stem in {"npx", "bunx", "pipx", "npm", "pnpm", "yarn", "cargo", "go"}:
        return _is_unsafe_pkg_manager(stem, rest, max_depth, policy)
    return None


def _has_bad_git_post_flag(sub: str, tail: Sequence[BoundedText | None]) -> bool:
    bad_prefixes = ("--upload-pack", "--receive-pack", "--exec-path", "--exec=")
    allow_u_pack = sub in {"clone", "fetch", "pull", "ls-remote", "archive"}
    for t in tail:
        if t is None:
            continue
        s = t.strip()
        if s in {"-c", "--exec-path"} or s.startswith(bad_prefixes):
            return True
        if allow_u_pack and (s == "-u" or (s.startswith("-u") and not s.startswith("--"))):
            return True
    return _has_unguarded_dyn_before_terminator(
        tail, _GIT_VAL_FLAGS, frozenset({"--", "--end-of-options"})
    )


def _step_git_pre_flag(s: str, rest: Sequence[BoundedText | None], pos: int) -> int:
    if s == "-C":
        return -1 if pos + 1 >= len(rest) else 2
    if s in {"--no-pager", "--bare"} or s.startswith(("--git-dir=", "--work-tree=")):
        return 1
    return 0


def _is_unsafe_git_exec(rest: Sequence[BoundedText | None]) -> bool:
    pos = 0
    budget = LoopBudget(max_steps=max(64, len(rest) + 16))
    while pos < len(rest):
        budget.tick()
        tok = rest[pos]
        if tok is None:
            return True
        s = tok.strip()
        step = _step_git_pre_flag(s, rest, pos)
        if step < 0:
            return True
        if step > 0:
            pos += step
            continue
        if s.startswith("-") or s not in _SAFE_GIT_SUBCOMMANDS:
            return True
        return _has_bad_git_post_flag(s, rest[pos + 1 :])
    return True


def _has_embedded_exec_indicator(rest: Sequence[BoundedText | None]) -> bool:
    for tok in rest:
        if tok is None:
            continue
        s = tok.strip()
        if s in _EMBEDDED_EXEC_FLAGS or s.lower().startswith(_EMBEDDED_EXEC_FLAG_PREFIXES):
            return True
        if _canonical_exec_stem(s) in _BANNED_EXEC_STEMS:
            return True
    return False


def _step_policy_flag(
    spec: BinaryExecSpec, s: str, rest: Sequence[BoundedText | None], pos: int
) -> int:
    if "=" in s:
        return 1 if s.split("=", maxsplit=1)[0] in spec.value_flags else -1
    if s not in spec.allowed_flags:
        return -1
    if s in spec.value_flags:
        return -1 if pos + 1 >= len(rest) else 2
    return 1


def _step_policy_token(spec: BinaryExecSpec, rest: Sequence[BoundedText | None], pos: int) -> int:
    tok = rest[pos]
    if tok == "--":
        return len(rest) - pos
    if tok is None:
        return -1 if spec.require_double_dash else 1
    s = tok.strip()
    return _step_policy_flag(spec, s, rest, pos) if s.startswith("-") else 1


def _is_unsafe_policy_binary(spec: BinaryExecSpec, rest: Sequence[BoundedText | None]) -> bool:
    if _has_embedded_exec_indicator(rest):
        return True
    pos = 0
    if spec.allowed_subcommands:
        if not rest or rest[0] is None or rest[0].strip() not in spec.allowed_subcommands:
            return True
        pos = 1
    budget = LoopBudget(max_steps=max(512, len(rest) + 16))
    while pos < len(rest):
        budget.tick()
        step = _step_policy_token(spec, rest, pos)
        if step < 0:
            return True
        pos += step
    return False


def _is_unsafe_secret_or_agy_cli(stem: str, rest: Sequence[BoundedText | None]) -> bool | None:
    if stem == "agy":
        return _has_unguarded_dyn_before_terminator(rest, _AGY_VAL_FLAGS)
    if stem == "pass-cli":
        return not (len(rest) == 3 and tuple(rest[:2]) == ("item", "view"))
    if stem == "op":
        return not (len(rest) == 2 and rest[0] == "read")
    if stem == "security":
        if not rest or rest[0] != "find-generic-password":
            return True
        return _has_unguarded_dyn_before_terminator(rest[1:], frozenset({"-s", "-a"}))
    if stem == "secret-tool":
        if len(rest) < 3 or rest[0] != "lookup" or (len(rest) - 1) % 2 != 0:
            return True
        return any(
            rest[i] is None or (rest[i] or "").strip().startswith("-")
            for i in range(1, len(rest), 2)
        )
    return None


def _is_unsafe_dynamic_general_tail(stem: str, rest: Sequence[BoundedText | None]) -> bool:
    cli_verdict = _is_unsafe_secret_or_agy_cli(stem, rest)
    if cli_verdict is not None:
        return cli_verdict
    if stem not in _PARAMETERIZED_SAFE_BINARIES:
        return True
    return stem == "vitest" and (not rest or rest[0] is None)


def _is_unsafe_general_binary(
    stem: str,
    rest: Sequence[BoundedText | None],
    policy: Sec001AllowlistPolicy | None,
) -> bool:
    if stem == "git":
        return _is_unsafe_git_exec(rest)
    if stem in {"pytest", "mypy", "ruff"}:
        return _is_unsafe_py_cli_tool(stem, rest)
    if policy is not None and (p_spec := policy.lookup_binary(stem)) is not None:
        return _is_unsafe_policy_binary(p_spec, rest)
    if _has_embedded_exec_indicator(rest):
        return True
    if any(
        t is not None and (is_shell_exec_flag(t) or t.strip().lower() in {"-e", "--eval"})
        for t in rest
    ):
        return True
    if any(t is None for t in rest):
        return _is_unsafe_dynamic_general_tail(stem, rest)
    return False


def _check_shell_tokens(
    tokens: Sequence[BoundedText | None],
    max_depth: int,
    policy: Sec001AllowlistPolicy | None = None,
) -> bool:
    if not tokens or max_depth <= 0:
        return True
    idx, eff_tokens = _advance_past_wrappers(tokens)
    if idx < 0 or idx >= len(eff_tokens):
        return True
    target_tok = eff_tokens[idx]
    if target_tok is None or not target_tok.strip():
        return True
    stem = _canonical_exec_stem(target_tok)
    rest = eff_tokens[idx + 1 :]
    if stem in {"busybox", "toybox"}:
        return (
            True
            if (not rest or rest[0] is None)
            else _check_shell_tokens(rest, max_depth - 1, policy)
        )
    if stem in _BANNED_EXEC_STEMS:
        return True
    runtime_verdict = _dispatch_runtime_or_pkg(stem, rest, max_depth, policy)
    return (
        _is_unsafe_general_binary(stem, rest, policy)
        if runtime_verdict is None
        else runtime_verdict
    )


@jezz_callable
def has_shell_exec_vector(
    tokens: Annotated[Sequence[BoundedText | None], Field(max_length=512)],
    *,
    policy: Sec001AllowlistPolicy | None = None,
) -> bool:
    """Return True iff ``tokens`` is unresolved or invokes a shell/eval/untrusted binary."""
    return _check_shell_tokens(tokens, max_depth=8, policy=policy)


__all__ = [
    "SHELL_BASENAMES",
    "SHELL_ENV_KEYS",
    "SHELL_WRAPPER_BASENAMES",
    "ModuleRefStr",
    "bind_helper_call_params",
    "collect_sql_vars",
    "exec_token_basename",
    "extract_assign_pair",
    "extract_env_kv_prefix",
    "find_tarjan_cycles",
    "has_shell_exec_vector",
    "is_dynamic_sql_query",
    "is_shell_exec_flag",
    "is_untyped_object_bag",
    "match_known_module",
    "model_is_strictly_closed",
    "resolve_polyglot_import_target",
    "unshadowed_top_nodes",
]
