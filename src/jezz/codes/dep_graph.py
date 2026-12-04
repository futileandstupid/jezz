"""Shared O(V + E) iterative Tarjan SCC and module-prefix resolution kernel for JBC-COG-003."""

import re
from collections.abc import Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

import icontract
from pydantic import Field

from jezz.codes.polyglot_ir import PolyglotImport, SupportedLanguage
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


SHELL_BASENAMES: Final[frozenset[str]] = frozenset(
    {
        "sh",
        "bash",
        "zsh",
        "dash",
        "ksh",
        "ash",
        "csh",
        "tcsh",
        "fish",
        "busybox",
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
        "pwsh.exe",
        "$shell",
        "$comspec",
    }
)
_POSIX_AND_CMD_SHELL_STEMS: Final[frozenset[str]] = frozenset(
    {"sh", "bash", "zsh", "dash", "ksh", "ash", "csh", "tcsh", "fish", "cmd", "$shell", "$comspec"}
)
_POWERSHELL_STEMS: Final[frozenset[str]] = frozenset({"powershell", "pwsh"})
_WRAPPER_VALUE_FLAGS: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        "env": frozenset({"-u", "--unset", "-C", "--chdir", "-S", "--split-string", "-a"}),
        "nohup": frozenset(),
        "nice": frozenset({"-n", "--adjustment"}),
        "time": frozenset({"-f", "--format", "-o", "--output"}),
        "timeout": frozenset({"-k", "--kill-after", "-s", "--signal"}),
        "stdbuf": frozenset({"-i", "--input", "-o", "--output", "-e", "--error"}),
        "setsid": frozenset(),
        "sudo": frozenset(
            {
                "-u",
                "--user",
                "-g",
                "--group",
                "-C",
                "--close-from",
                "-D",
                "--chdir",
                "-R",
                "--chroot",
                "-T",
                "--command-timeout",
                "-h",
                "--host",
                "-p",
                "--prompt",
                "-r",
                "--role",
                "-t",
                "--type",
                "-U",
                "--other-user",
            }
        ),
        "doas": frozenset({"-u", "-C", "-a"}),
        "chrt": frozenset({"-p"}),
        "ionice": frozenset({"-c", "--class", "-n", "--classdata", "-p", "-P", "-u"}),
        "taskset": frozenset({"-c", "--cpu-list"}),
        "xargs": frozenset(
            {
                "-I",
                "-L",
                "-n",
                "-P",
                "-s",
                "-d",
                "-a",
                "-E",
                "--arg-file",
                "--delimiter",
                "--max-args",
                "--max-lines",
                "--max-procs",
                "--max-chars",
            }
        ),
        "command": frozenset(),
        "exec": frozenset({"-a"}),
    }
)
SHELL_WRAPPER_BASENAMES: Final[frozenset[str]] = frozenset(_WRAPPER_VALUE_FLAGS)
_POSIX_SHORT_C_FLAG_RE: Final[re.Pattern[str]] = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
_PYTHON_BIN_RE: Final[re.Pattern[str]] = re.compile(r"^(?:python(?:\d+(?:\.\d+)*)?|pypy\d*)$")
_PYTHON_C_FLAG_RE: Final[re.Pattern[str]] = re.compile(r"^-[IOBbSsEuvqxX]*c")
_PERL_RUBY_LUA_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:perl\d*|ruby\d*|lua(?:\d+(?:\.\d+)*)?|osascript)$"
)
_PHP_BIN_RE: Final[re.Pattern[str]] = re.compile(r"^php(?:\d+(?:\.\d+)*)?$")
_SHORT_E_FLAG_RE: Final[re.Pattern[str]] = re.compile(r"^-[A-Za-z0-9]*[eE]$")
_EXPLICIT_SHELL_EXEC_FLAGS: Final[frozenset[str]] = frozenset(
    {"--command", "-command", "-encodedcommand", "-enc", "-ec", "/c", "/k"}
)
_UNAMBIGUOUS_SHELL_FLAGS: Final[frozenset[str]] = frozenset(
    {
        "-lc",
        "-ec",
        "-xc",
        "-ic",
        "/c",
        "/k",
        "--command",
        "-command",
        "-encodedcommand",
        "-enc",
        "--eval",
    }
)
SHELL_ENV_KEYS: Final[frozenset[str]] = frozenset({"SHELL", "COMSPEC"})
_SCRIPT_FILE_SUFFIXES: Final[tuple[str, ...]] = (
    ".py",
    ".pyc",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".pl",
    ".rb",
    ".php",
    ".lua",
)


@jezz_callable
def exec_token_basename(raw_bin: BoundedText) -> BoundedText:
    """Normalize a POSIX or Windows executable path to its lowercase basename."""
    cleaned = raw_bin.strip().replace("\\", "/")
    return cleaned.rsplit("/", maxsplit=1)[-1].lower()[:256] if cleaned else ""


def _canonical_exec_stem(raw_bin: str) -> str:
    base = exec_token_basename(raw_bin)
    for ext in (".exe", ".cmd", ".bat"):
        if base.endswith(ext) and len(base) > len(ext):
            return base[: -len(ext)]
    return base


def _is_powershell_eval_flag(flag_token: str) -> bool:
    low = flag_token.strip().lower()
    if low in {"/c", "--command", "-ec"}:
        return True
    if len(low) >= 2 and low.startswith("-") and not low.startswith("--"):
        return "-command".startswith(low) or "-encodedcommand".startswith(low)
    return False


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


def _step_wrapper_option(
    stem: str,
    val_flags: frozenset[str],
    tokens: Sequence[BoundedText | None],
    pos: int,
) -> tuple[int, bool, tuple[str, ...]]:
    opt = tokens[pos]
    if opt is None:
        return 0, False, ()
    if stem == "env" and "=" in opt and not opt.startswith(("/", "-")):
        return 1, False, ()
    if not opt.startswith("-"):
        return 0, False, ()
    split_extra: tuple[str, ...] = ()
    if stem == "env" and opt in {"-S", "--split-string"} and pos + 1 < len(tokens):
        nxt_s = tokens[pos + 1]
        split_extra = tuple(nxt_s.split()[:32]) if nxt_s is not None else ("sh", "-c")
    if opt in val_flags:
        is_cpu = stem == "taskset" and opt in {"-c", "--cpu-list"}
        return 2, is_cpu, split_extra
    return 1, False, ()


def _consume_single_wrapper(
    tokens: Sequence[BoundedText | None],
    start_idx: int,
) -> tuple[int, tuple[str, ...]] | None:
    head = tokens[start_idx]
    stem = _canonical_exec_stem(head) if head is not None else ""
    val_flags = _WRAPPER_VALUE_FLAGS.get(stem)
    if val_flags is None:
        return None
    pos = start_idx + 1
    used_cpu_list = False
    split_extra: tuple[str, ...] = ()
    budget = LoopBudget(max_steps=64)
    while pos < len(tokens):
        budget.tick()
        if tokens[pos] == "--":
            pos += 1
            break
        advance, is_cpu, extra = _step_wrapper_option(stem, val_flags, tokens, pos)
        if advance == 0:
            break
        used_cpu_list = used_cpu_list or is_cpu
        split_extra = extra or split_extra
        pos += advance
    needs_pos = stem in {"timeout", "chrt"} or (stem == "taskset" and not used_cpu_list)
    return (pos + 1 if needs_pos and pos < len(tokens) else pos), split_extra


def _advance_past_wrappers(
    tokens: Sequence[BoundedText | None],
) -> tuple[int, tuple[BoundedText | None, ...]]:
    cur_tokens: tuple[BoundedText | None, ...] = tuple(tokens)
    idx = 0
    budget = LoopBudget(max_steps=128)
    while idx < len(cur_tokens):
        budget.tick()
        step = _consume_single_wrapper(cur_tokens, idx)
        if step is None:
            return idx, cur_tokens
        nxt_idx, split_extra = step
        if split_extra:
            cur_tokens = (*cur_tokens[:nxt_idx], *split_extra, *cur_tokens[nxt_idx:])
        idx = nxt_idx
    return -1, cur_tokens


def _is_c_or_e_shell_arg(low: str, idx: int, rest: Sequence[BoundedText | None]) -> bool:
    if low not in {"-c", "-e"}:
        return False
    nxt = rest[idx + 1] if idx + 1 < len(rest) else None
    return not (low == "-c" and idx + 2 < len(rest) and nxt is not None and "=" in nxt)


def _has_unknown_bin_shell_flag(rest: Sequence[BoundedText | None]) -> bool:
    for idx, tok in enumerate(rest):
        if tok == "--":
            break
        if tok is None:
            continue
        low = tok.strip().lower()
        if low in _UNAMBIGUOUS_SHELL_FLAGS or _is_c_or_e_shell_arg(low, idx, rest):
            return True
    return False


def _is_node_or_bun_eval_flag(flag: str) -> bool:
    return flag in {"-e", "--eval", "-p", "--print", "-pe", "-ep"} or flag.startswith(
        ("--eval=", "--print=")
    )


def _has_pre_script_dyn(before_dd: Sequence[BoundedText | None]) -> bool:
    prev_was_flag = False
    for tok in before_dd:
        if tok is None:
            return True
        s = tok.strip()
        if not s:
            continue
        if s.startswith("-"):
            prev_was_flag = True
            continue
        if (
            s.endswith(_SCRIPT_FILE_SUFFIXES)
            or "/" in s
            or "\\" in s
            or (not prev_was_flag and s != "eval")
        ):
            return False
        prev_was_flag = False
    return False


def _is_runtime_inline_eval(stem: str, pre_script_dyn: bool, rest_strs: Sequence[str]) -> bool:
    if _PYTHON_BIN_RE.fullmatch(stem) is not None:
        return pre_script_dyn or any(_PYTHON_C_FLAG_RE.match(f) is not None for f in rest_strs)
    if stem in {"node", "nodejs", "bun"}:
        return pre_script_dyn or any(_is_node_or_bun_eval_flag(f) for f in rest_strs)
    if stem == "npx":
        return pre_script_dyn or any(
            f in {"-c", "--call"} or f.startswith("--call=") for f in rest_strs
        )
    if stem == "deno":
        return pre_script_dyn or next((f for f in rest_strs if not f.startswith("-")), "") == "eval"
    if _PERL_RUBY_LUA_RE.fullmatch(stem) is not None:
        return pre_script_dyn or any(_SHORT_E_FLAG_RE.fullmatch(f) is not None for f in rest_strs)
    if _PHP_BIN_RE.fullmatch(stem) is not None:
        return pre_script_dyn or any(f in {"-r", "--run"} for f in rest_strs)
    return False


def _is_interpreter_inline_eval(stem: str, rest_tokens: Sequence[BoundedText | None]) -> bool:
    before_dd: list[BoundedText | None] = []
    for tok in rest_tokens:
        if tok == "--":
            break
        before_dd.append(tok)
    rest_strs = [t.strip() for t in before_dd if t is not None and t.strip()]
    if stem in {"$shell", "$comspec"} | _POWERSHELL_STEMS | _POSIX_AND_CMD_SHELL_STEMS:
        if any(t is None for t in before_dd):
            return True
        if stem in _POWERSHELL_STEMS:
            return any(_is_powershell_eval_flag(f) for f in rest_strs)
        return any(is_shell_exec_flag(f) or _is_powershell_eval_flag(f) for f in rest_strs)
    return _is_runtime_inline_eval(stem, _has_pre_script_dyn(before_dd), rest_strs)


def _check_shell_tokens(tokens: Sequence[BoundedText | None], max_depth: int) -> bool:
    if max_depth <= 0:
        return False
    idx, eff_tokens = _advance_past_wrappers(tokens)
    if idx < 0 or idx >= len(eff_tokens):
        return False
    target_tok = eff_tokens[idx]
    if target_tok is None:
        if _has_unknown_bin_shell_flag(eff_tokens[idx + 1 :]):
            return True
        return (
            idx > 0
            and idx + 1 < len(eff_tokens)
            and _check_shell_tokens(eff_tokens[idx + 1 :], max_depth - 1)
        )
    stem = _canonical_exec_stem(target_tok)
    if stem == "busybox":
        nxt = eff_tokens[idx + 1] if idx + 1 < len(eff_tokens) else None
        if nxt is None:
            return True
        stem = _canonical_exec_stem(nxt)
        idx += 1
    return _is_interpreter_inline_eval(stem, eff_tokens[idx + 1 :])


@jezz_callable
def has_shell_exec_vector(
    tokens: Annotated[Sequence[BoundedText | None], Field(max_length=512)],
) -> bool:
    """Return True iff ``tokens`` invokes a shell or runtime inline-eval flag."""
    return _check_shell_tokens(tokens, max_depth=8)


__all__ = [
    "SHELL_BASENAMES",
    "SHELL_ENV_KEYS",
    "SHELL_WRAPPER_BASENAMES",
    "ModuleRefStr",
    "exec_token_basename",
    "find_tarjan_cycles",
    "has_shell_exec_vector",
    "is_shell_exec_flag",
    "match_known_module",
    "resolve_polyglot_import_target",
]
