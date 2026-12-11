"""Layer 0 runtime breakers: strict call validation, bounded primitives, budgets, and safe paths."""

import functools
import inspect
import itertools
import re
import shlex
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import MappingProxyType, TracebackType
from typing import Annotated, Final, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    PlainValidator,
    validate_call,
)

STRICT_FROZEN_CONFIG: Final[ConfigDict] = ConfigDict(
    frozen=True,
    extra="forbid",
    strict=True,
    allow_inf_nan=False,
)

STRICT_MUTABLE_CONFIG: Final[ConfigDict] = ConfigDict(
    extra="forbid",
    strict=True,
    allow_inf_nan=False,
)

_CALL_BREAKER_CONFIG: Final[ConfigDict] = ConfigDict(
    strict=True,
    allow_inf_nan=False,
    arbitrary_types_allowed=True,
)

# Reusable bounded scalar aliases (JBC-DBC-005)
type IdentifierStr = Annotated[str, Field(min_length=1, max_length=256)]
type NonEmptyStr = Annotated[str, Field(min_length=1, max_length=8192)]
type ShortText = Annotated[str, Field(min_length=1, max_length=1024)]
type BoundedText = Annotated[str, Field(max_length=65_536)]
type SourceCodeText = Annotated[str, Field(max_length=2_000_000)]

type LineNumber = Annotated[int, Field(ge=1, le=1_000_000)]
type ColumnOffset = Annotated[int, Field(ge=0, le=100_000)]
type NonNegativeInt = Annotated[int, Field(ge=0, le=1_000_000_000_000_000_000)]
type PositiveInt = Annotated[int, Field(ge=1, le=1_000_000_000_000_000_000)]
type BoundedInt = Annotated[int, Field(ge=-1_000_000_000_000_000, le=1_000_000_000_000_000)]
type FiniteFloat = Annotated[float, Field(ge=-1e18, le=1e18, allow_inf_nan=False)]


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


TRACKED_BARE_BUILTINS: Final[frozenset[str]] = _words(
    "__builtins__ __import__ breakpoint compile delattr eval exec getattr globals "
    "map open print setattr vars"
)
TRACKED_MODULE_ROOTS: Final[frozenset[str]] = _words(
    "_ctypes _pickle _tkinter asyncio atexit bdb builtins cProfile cffi cloudpickle code "
    "codeop concurrent contextlib ctypes dill doctest functools httpx icontract importlib io "
    "joblib json jsonpickle keras mako marshal multiprocessing numpy operator os pandas pdb "
    "pickle pkgutil profile pty pydantic re requests ruamel runpy sched shelve shutil socket "
    "subprocess sys tempfile tenacity tensorflow threading timeit tkinter torch trace urllib "
    "yaml zipimport"
)
DANGEROUS_DYNAMIC_ATTR_MODULES: Final[frozenset[str]] = _words(
    "os subprocess builtins __builtins__ pickle _pickle marshal runpy shelve pty code "
    "codeop ctypes _ctypes cffi timeit bdb pdb cProfile profile trace tkinter _tkinter "
    "dill cloudpickle jsonpickle joblib torch numpy pandas ruamel keras tensorflow mako "
    "pkgutil zipimport threading multiprocessing concurrent sched atexit yaml asyncio "
    "importlib importlib.util importlib.machinery importlib.import_module import_module "
    "__import__ __dynamic_sys_module__"
)
FORBIDDEN_ALLOWLIST_EXEC_STEMS: Final[frozenset[str]] = _words(
    "sh bash zsh dash ksh mksh pdksh ash csh tcsh fish yash nu nushell elvish xonsh "
    "rc es osh oil busybox toybox cmd powershell pwsh $shell $comspec su runuser sg pkexec "
    "dzdo pfexec env nohup nice time timeout stdbuf setsid caffeinate sudo doas chrt ionice "
    "taskset xargs command exec awk gawk mawk nawk sed gsed ed ex vi vim nvim emacs expect "
    "tclsh wish osascript m4 guile racket csi sbcl julia r rscript groovy scala jshell ghci "
    "runghc erl escript elixir iex gdb lldb pdb watch parallel script screen tmux ssh scp "
    "sftp socat nc ncat netcat telnet chroot nsenter unshare eval find node nodejs bun deno "
    "npx bunx pipx uv poetry"
)
BENIGN_READONLY_ENV_VARS: Final[frozenset[str]] = _words(
    "NO_COLOR FORCE_COLOR CLICOLOR CLICOLOR_FORCE TERM CI TZ LANG LC_ALL LC_CTYPE "
    "PYTHONHASHSEED PYTHONDONTWRITEBYTECODE PYTHONUNBUFFERED COLUMNS LINES RUST_BACKTRACE"
)
UV_RUN_SAFE_FLAGS: Final[frozenset[str]] = _words(
    "--quiet -q --no-sync --frozen --offline --no-config"
)
PERMIT_ISSUANCE_TOOLS: Final[frozenset[str]] = _words("pce_open_permit pce_seal_charter")
STEWARD_CONDITIONAL_MCP_TOOLS: Final[frozenset[str]] = _words(
    "steward_reconcile_fleet steward_rollout_pins steward_open_pr"
)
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
    "steward_plan_drift steward_list_issues steward_get_issue "
    "steward_catalog_overview steward_query_catalog steward_get_repo_blueprint "
    "assayer_compute_digest assayer_validate_routing "
    "assayer_run_probe assayer_review_workspace "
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
PURE_READONLY_BINS: Final[frozenset[str]] = _words(
    "pwd ls cat head tail wc stat du df which uname whoami id true false "
    "echo printf basename dirname realpath readlink diff cmp comm cut tr jq "
    "sha256sum shasum md5 md5sum hexdump strings"
)
UNSCOPED_PATCH_SENTINEL: Final[str] = "__JEZZ_UNSCOPED_OVERFLOW__"

_SEGMENT_SEPARATORS: Final[frozenset[str]] = frozenset({";", "|", "||", "&&", "|&"})
_INPUT_REDIRECTS: Final[frozenset[str]] = frozenset({"<", "<<", "<<<", "<&"})
_OUTPUT_REDIRECTS: Final[frozenset[str]] = frozenset({">", ">>", ">|", "&>", "&>>", "<>", ">&"})
_MCP_TOOL_IDENT_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z][a-z0-9_]{2,127}$")
_INTERPRETER_STEM_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:python(?:\d+(?:\.\d+)*)?|pypy\d*|perl\d*|ruby\d*|lua(?:\d+(?:\.\d+)*)?|php(?:\d+(?:\.\d+)*)?)$"
)
_TEST_MEMBER_CONTAINERS: Final[frozenset[str]] = frozenset(
    {"packages", "apps", "crates", "libs", "services"}
)
_PROD_LAYOUT_ROOTS: Final[frozenset[str]] = frozenset({"src", "cmd", "internal", "pkg", "lib"})


def _coerce_json_list_to_tuple(value: object) -> object:
    return tuple(value) if isinstance(value, list) else value


def _coerce_json_list_to_frozenset(value: object) -> object:
    return frozenset(value) if isinstance(value, list | set) else value


WIRE_TUPLE_VALIDATOR: Final[BeforeValidator] = BeforeValidator(_coerce_json_list_to_tuple)
WIRE_FROZENSET_VALIDATOR: Final[BeforeValidator] = BeforeValidator(_coerce_json_list_to_frozenset)


def _is_zero_arg_none_method(func: Callable[..., object]) -> bool:
    try:
        sig = inspect.signature(func)
    except NameError, TypeError, ValueError:
        return False
    params = tuple(sig.parameters.values())
    if len(params) != 1:
        return False
    p0 = params[0]
    return (
        p0.name == "self"
        and p0.annotation is inspect.Parameter.empty
        and p0.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD
        and sig.return_annotation in (None, "None")
    )


def _build_lazy_breaker[**P, R](
    func: Callable[P, R],
    *,
    check_return: bool,
) -> Callable[P, R]:
    compiled: Callable[P, R] | None = None
    fast_self_none: bool | None = None

    @functools.wraps(func)
    def _enforced(*args: P.args, **kwargs: P.kwargs) -> R:
        nonlocal compiled, fast_self_none
        if fast_self_none is None:
            fast_self_none = _is_zero_arg_none_method(func)
        if fast_self_none and len(args) == 1 and not kwargs:
            res = func(*args, **kwargs)
            if not check_return or res is None:
                return res
        active = compiled
        if active is None:
            active = validate_call(
                config=_CALL_BREAKER_CONFIG,
                validate_return=check_return,
            )(func)
            compiled = active
        return active(*args, **kwargs)

    return _enforced


def jezz_callable[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Attach a strict runtime input and return signature breaker (JBC-DBC-004)."""
    return _build_lazy_breaker(func, check_return=True)


def jezz_generator[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Attach a strict runtime input breaker without consuming lazy generator returns."""
    return _build_lazy_breaker(func, check_return=False)


class SupportedLanguage(StrEnum):
    """Canonical source languages governed by the Polyglot JBC Inspector."""

    PYTHON = "python"
    TYPESCRIPT = "typescript"
    RUST = "rust"
    GO = "go"


SUPPORTED_SOURCE_EXTENSIONS: Final[Mapping[str, SupportedLanguage]] = MappingProxyType(
    {
        ".py": SupportedLanguage.PYTHON,
        ".ts": SupportedLanguage.TYPESCRIPT,
        ".tsx": SupportedLanguage.TYPESCRIPT,
        ".rs": SupportedLanguage.RUST,
        ".go": SupportedLanguage.GO,
    }
)

LANGUAGE_DISPLAY_NAMES: Final[Mapping[SupportedLanguage, str]] = MappingProxyType(
    {
        SupportedLanguage.PYTHON: "Python",
        SupportedLanguage.TYPESCRIPT: "TypeScript",
        SupportedLanguage.RUST: "Rust",
        SupportedLanguage.GO: "Go",
    }
)


@jezz_callable
def detect_language_for_path(file_path: IdentifierStr) -> SupportedLanguage | None:
    """Return the ``SupportedLanguage`` for ``file_path``, or ``None`` if unsupported."""
    suffix = PurePosixPath(file_path).suffix.lower()
    return SUPPORTED_SOURCE_EXTENSIONS.get(suffix)


@jezz_callable
def is_supported_source_path(
    file_path: IdentifierStr,
    *,
    include_ambient_dts: bool = False,
) -> bool:
    """Return True iff ``file_path`` is an inspectable source module in a supported language."""
    lowered = file_path.lower()
    if not include_ambient_dts and lowered.endswith(".d.ts"):
        return False
    return detect_language_for_path(file_path) is not None


def _is_ts_test_rel(nm: str, dir_parts: tuple[str, ...]) -> bool:
    if nm.endswith((".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx")):
        return True
    if dir_parts and dir_parts[0] in {"tests", "test", "__tests__"}:
        return True
    return "__tests__" in dir_parts


def _is_py_or_default_test_rel(nm: str, dir_parts: tuple[str, ...]) -> bool:
    if not dir_parts:
        return nm.startswith("test_") or nm.endswith("_test.py") or nm == "conftest.py"
    if dir_parts[0] in _PROD_LAYOUT_ROOTS:
        return False
    if dir_parts[0] in {"tests", "test", "__tests__", "benches"}:
        return True
    return bool({"tests", "__tests__"} & set(dir_parts))


@jezz_callable
def is_test_source_path(file_path: IdentifierStr) -> bool:
    """Return True iff ``file_path`` resides in a canonical language verification suite."""
    cleaned = file_path.replace("\\", "/").strip("/")
    if not cleaned:
        return False
    low_parts = tuple(p.lower() for p in PurePosixPath(cleaned).parts if p and p != ".")
    if not low_parts:
        return False
    rel = (
        low_parts[2:]
        if len(low_parts) >= 3 and low_parts[0] in _TEST_MEMBER_CONTAINERS
        else low_parts
    )
    nm, dir_parts = rel[-1], rel[:-1]
    lang = detect_language_for_path(nm)
    if lang == SupportedLanguage.GO:
        return nm.endswith("_test.go")
    if lang == SupportedLanguage.RUST:
        return bool(dir_parts) and dir_parts[0] in {"tests", "benches"}
    if lang == SupportedLanguage.TYPESCRIPT:
        return _is_ts_test_rel(nm, dir_parts)
    return _is_py_or_default_test_rel(nm, dir_parts)


@jezz_callable
def is_forbidden_allowlist_stem(raw_stem: IdentifierStr) -> bool:
    """Return True iff ``raw_stem`` names a shell, wrapper, or script/code interpreter."""
    base = raw_stem.strip().replace("\\", "/").rsplit("/", maxsplit=1)[-1].lower()
    for ext in (".exe", ".cmd", ".bat"):
        if base.endswith(ext) and len(base) > len(ext):
            base = base[: -len(ext)]
            break
    if not base or base in FORBIDDEN_ALLOWLIST_EXEC_STEMS:
        return True
    return _INTERPRETER_STEM_RE.fullmatch(base) is not None


type _TypeOrTypeTuple = (
    type[object] | Annotated[tuple[type[object], ...], Field(min_length=1, max_length=16)]
)


class InstanceGuard:
    """Pydantic annotation enforcing runtime isinstance(v, cls) without dataclass recursion."""

    @jezz_callable
    def __init__(self, expected_type: _TypeOrTypeTuple) -> None:
        self._expected_type: _TypeOrTypeTuple = expected_type

    def _validate_instance(self, value: object) -> object:
        if not isinstance(value, self._expected_type):
            expected_label = (
                " | ".join(cls.__name__ for cls in self._expected_type)
                if isinstance(self._expected_type, tuple)
                else self._expected_type.__name__
            )
            msg = f"Expected instance of '{expected_label}', got '{type(value).__name__}'."
            raise TypeError(msg)
        return value

    def __get_pydantic_core_schema__(
        self,
        source_type: object,
        handler: GetCoreSchemaHandler,
    ) -> object:
        _ = source_type
        return handler.generate_schema(Annotated[object, PlainValidator(self._validate_instance)])


class BudgetExceededError(RuntimeError):
    """Raised when a deterministic loop step, recursion depth, or byte budget is exceeded."""


class LoopBudget:
    """Deterministic step counter guaranteeing finite while-loop termination (JBC-FLT-004)."""

    @jezz_callable
    def __init__(self, max_steps: PositiveInt) -> None:
        self._max_steps: int = max_steps
        self._steps: int = 0

    @property
    def steps(self) -> int:
        """Return the number of loop iterations executed so far."""
        return self._steps

    @jezz_callable
    def tick(self) -> None:
        """Advance iteration count by 1 or raise ``BudgetExceededError`` on overrun."""
        self._steps += 1
        if self._steps > self._max_steps:
            msg = f"While-loop exceeded deterministic budget of {self._max_steps} steps."
            raise BudgetExceededError(msg)


class RecursionBudget:
    """Context-managed fuel/depth guard preventing unbounded recursion (JBC-FLT-004, CWE-674)."""

    @jezz_callable
    def __init__(self, max_depth: Annotated[int, Field(ge=1, le=500)] = 64) -> None:
        self._max_depth: int = max_depth
        self._depth: int = 0

    @property
    def depth(self) -> int:
        """Return current active recursion nesting depth."""
        return self._depth

    def __enter__(self) -> Self:
        self._depth += 1
        if self._depth > self._max_depth:
            self._depth -= 1
            msg = f"Recursion exceeded maximum fuel depth of {self._max_depth}."
            raise BudgetExceededError(msg)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._depth > 0:
            self._depth -= 1


class ContainedPath(BaseModel):
    """Canonicalized filesystem path verified to stay inside a trusted root (JBC-SEC-005)."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        arbitrary_types_allowed=True,
    )

    root_dir: Path
    resolved_path: Path
    relative_posix: IdentifierStr

    @classmethod
    @jezz_callable
    def from_parts(cls, root_dir: Path, relative_target: IdentifierStr | Path) -> ContainedPath:
        """Resolve ``relative_target`` under ``root_dir`` and reject '../' or symlink escapes."""
        resolved_root = root_dir.resolve()
        candidate = resolved_root.joinpath(relative_target).resolve()
        if not candidate.is_relative_to(resolved_root):
            msg = f"Path traversal blocked: '{relative_target}' escapes root '{resolved_root}'."
            raise ValueError(msg)
        rel_str = candidate.relative_to(resolved_root).as_posix() or "."
        return ContainedPath(
            root_dir=resolved_root,
            resolved_path=candidate,
            relative_posix=rel_str,
        )


@jezz_callable
def read_bounded_text(
    target: ContainedPath,
    *,
    max_bytes: Annotated[int, Field(ge=1, le=10_000_000)] = 2_000_000,
) -> SourceCodeText:
    """Read UTF-8 text from ``target`` with a hard ``max_bytes`` ceiling (JBC-FLT-006)."""
    with target.resolved_path.open("rb") as fh:
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:
        msg = f"File '{target.relative_posix}' exceeds maximum read ceiling of {max_bytes} bytes."
        raise BudgetExceededError(msg)
    return raw.decode("utf-8")


@dataclass(frozen=True)
class ShellRoSpec:
    """Closed positive CLI flag specification for read-only and gated command classifiers."""

    no_arg: frozenset[str]
    val: frozenset[str] = frozenset()
    allow_pos: bool = True


type _TokenSeq = Annotated[Sequence[BoundedText], Field(max_length=4096)]
type _GuardedRoSpec = Annotated[ShellRoSpec, InstanceGuard(ShellRoSpec)]


@jezz_callable
def build_ro_spec(
    no_arg: BoundedText,
    val: BoundedText = "",
    *,
    allow_pos: bool = True,
) -> _GuardedRoSpec:
    """Compile whitespace-separated positive flag lists into a frozen ``ShellRoSpec``."""
    return ShellRoSpec(_words(no_arg), _words(val), allow_pos)


RUFF_GLOBAL_FLAGS: Final[frozenset[str]] = _words(
    "-q --quiet -v --verbose -s --silent --isolated --no-cache --preview --no-preview"
)
PYTEST_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-q --quiet -v --verbose -vv -vvv -x --exitfirst -s --no-header --no-summary "
    "--collect-only --co --lf --last-failed --ff --failed-first --nf --new-first "
    "--strict-markers --strict-config --disable-warnings --doctest-modules "
    "--import-mode=importlib -ra -rA -rf -rE -rx -rP --version -h --help",
    "-k -m --maxfail -n --numprocesses --durations --durations-min --cov "
    "--cov-fail-under --hypothesis-seed --hypothesis-profile --tb --capture --color",
)
MYPY_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--strict --pretty --no-pretty --show-error-codes --hide-error-codes "
    "--show-column-numbers --no-error-summary --ignore-missing-imports "
    "--explicit-package-bases --namespace-packages --check-untyped-defs "
    "--disallow-untyped-defs --warn-unused-ignores --warn-return-any --no-incremental "
    "--version -V -q --quiet -v --verbose -h --help",
    "--python-version --platform --follow-imports -m --module -p --package --exclude",
)
RUFF_CHK_SPEC: Final[ShellRoSpec] = ShellRoSpec(
    RUFF_GLOBAL_FLAGS | _words("--diff --no-fix --exit-zero --statistics --show-files -e"),
    _words(
        "--output-format --select --extend-select --ignore --extend-ignore "
        "--per-file-ignores --target-version --line-length --exclude --extend-exclude"
    ),
)
RUFF_FMT_RO_SPEC: Final[ShellRoSpec] = ShellRoSpec(
    RUFF_GLOBAL_FLAGS | _words("--check --diff"),
    _words("--line-length --target-version --exclude --extend-exclude"),
)
_GO_TEST_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-v -short -race -failfast -json -vet=off", "-run -bench -count -timeout -parallel -cpu -tags"
)
_GO_VET_SPEC: Final[ShellRoSpec] = build_ro_spec("-v -n -x -json", "-tags")
_CARGO_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-q --quiet -v --verbose --workspace --all --all-targets --lib --bins --tests "
    "--benches --examples --doc --locked --frozen --offline --no-run --no-fail-fast "
    "--all-features --no-default-features --release",
    "-p --package --bin --test --bench --example --features -j --jobs --message-format",
)
_TSC_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "--noEmit --pretty --strict --skipLibCheck --version -v -h --help",
    "-p --project --target --module --moduleResolution --incremental",
    allow_pos=False,
)
_VITEST_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "run --run --silent --no-color --passWithNoTests --globals --no-watch",
    "-t --testNamePattern --reporter --bail --testTimeout --root --dir --watch",
)
GREP_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-n -H -h -i -v -w -x -F -E -G -P -c -l -L -o -q -r -R -s -I -a -U -z "
    "--line-number --with-filename --no-filename --ignore-case --invert-match "
    "--word-regexp --line-regexp --fixed-strings --extended-regexp --perl-regexp "
    "--count --files-with-matches --files-without-match --only-matching --quiet "
    "--no-messages --hidden --no-ignore --files --json --stats --vimgrep --heading --no-heading",
    "-e --regexp -g --glob -t --type -T --type-not -A -B -C -m --max-count "
    "--max-depth --max-filesize --iglob --include --exclude --exclude-dir --color",
)
FIND_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-empty -not -and -or -a -o -print -print0 -prune -L -P -H",
    "-name -iname -path -ipath -maxdepth -mindepth -type -size -mtime -newer -perm",
)
SORT_RO_SPEC: Final[ShellRoSpec] = build_ro_spec(
    "-u -r -n -h -V -f -b -c -C -s -z --unique --reverse --numeric-sort "
    "--human-numeric-sort --version-sort --ignore-case --stable --check --zero-terminated",
    "-k --key -t --field-separator",
)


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


@jezz_callable
def normalize_shell_command(cmd: BoundedText) -> BoundedText | None:
    """Normalize shell newlines/comments and reject expansions, backticks, or unclosed quotes."""
    if "\x00" in cmd:
        return None
    out: list[str] = []
    in_s, in_d, idx, length = False, False, 0, len(cmd)
    budget = LoopBudget(max_steps=length + 4)
    while idx < length:
        budget.tick()
        idx, in_s, in_d, failed = _step_shell_char(cmd, idx, in_s, in_d, out)
        if failed:
            return None
    return None if (in_s or in_d) else "".join(out)[:65_536]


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


@jezz_callable
def lex_shell_pipeline(
    normalized: BoundedText,
) -> tuple[tuple[tuple[BoundedText, ...], ...], tuple[BoundedText, ...], bool]:
    """Split a normalized shell line into pipeline segments, output redirects, and unscoped flag."""
    lexer = shlex.shlex(normalized, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        raw_tokens = list(lexer)
    except ValueError:
        return (), (), True

    segments, cur, redirects = list[list[str]](), list[str](), list[str]()
    idx, total, unscoped = 0, len(raw_tokens), False
    budget = LoopBudget(max_steps=total + 4)
    while idx < total:
        budget.tick()
        idx, bad = _step_lex_token(raw_tokens, idx, cur, segments, redirects)
        unscoped = unscoped or bad
    if cur:
        segments.append(cur)
    seg_tuples = tuple(tuple(s[:512]) for s in segments[:128])
    overflow = len(segments) > 128 or any(len(s) > 512 for s in segments[:128])
    return seg_tuples, tuple(redirects[:256]), (unscoped or overflow)


@jezz_callable
def strip_benign_env_and_uv_run(tokens: _TokenSeq) -> tuple[tuple[BoundedText, ...], bool]:
    """Strip allowlisted ``ENV=val`` and ``uv run`` prefixes or signal blocked prefix state."""
    env_prefix = list(itertools.takewhile(lambda t: "=" in t and not t.startswith("-"), tokens))
    if any(tok.split("=", maxsplit=1)[0] not in BENIGN_READONLY_ENV_VARS for tok in env_prefix):
        return (), True
    rem = tuple(tokens[len(env_prefix) :])
    if len(rem) >= 2 and PurePosixPath(rem[0]).name == "uv" and rem[1] == "run":
        after_flags = tuple(itertools.dropwhile(lambda t: t in UV_RUN_SAFE_FLAGS, rem[2:]))
        if after_flags and not after_flags[0].startswith("-"):
            return after_flags, False
        return (), True
    return rem, False


@jezz_callable
def extract_flag_values(
    tail: _TokenSeq,
    flags: Annotated[frozenset[str], InstanceGuard(frozenset)],
) -> tuple[BoundedText, ...]:
    """Extract argument values assigned via ``--flag val`` or ``--flag=val``."""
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
    return tuple(vals[:256])


def _clean_arg_token(tok: str) -> str | None:
    if tok.startswith("--output="):
        return tok.split("=", maxsplit=1)[1]
    if tok.startswith("of="):
        return tok.removeprefix("of=")
    return None if tok.startswith("-") else tok


@jezz_callable
def non_flag_tokens(tail: _TokenSeq) -> tuple[BoundedText, ...]:
    """Return non-flag positional tokens (plus ``--output=`` / ``of=`` targets) up to 64 items."""
    return tuple(val for tok in tail[:64] if (val := _clean_arg_token(tok)) is not None)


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


def _step_ro_flag(tok: str, tokens: Sequence[str], idx: int, spec: ShellRoSpec) -> int:
    if tok in spec.no_arg or _is_combined_short_no_arg(tok, spec.no_arg):
        return 1
    if "=" in tok:
        return _step_eq_ro_flag(tok, spec.val)
    nxt = tokens[idx + 1] if idx + 1 < len(tokens) else None
    ok = nxt is not None and (nxt.startswith("term") if tok == "--cov-report" else tok in spec.val)
    return 2 if ok else -1


def _finish_after_double_dash(
    pos: list[str],
    tail: Sequence[str],
    *,
    allow_pos: bool,
) -> tuple[str, ...] | None:
    if not allow_pos and tail:
        return None
    return tuple((*pos, *tail)[:256])


@jezz_callable
def extract_spec_positionals(
    tokens: _TokenSeq,
    spec: _GuardedRoSpec,
) -> tuple[BoundedText, ...] | None:
    """Validate ``tokens`` against ``spec`` and return non-option positional args, or ``None``."""
    idx, total = 0, len(tokens)
    pos: list[str] = []
    budget = LoopBudget(max_steps=total + 2)
    while idx < total:
        budget.tick()
        tok = tokens[idx]
        if tok == "--":
            return _finish_after_double_dash(pos, tokens[idx + 1 :], allow_pos=spec.allow_pos)
        if not tok.startswith("-") or tok == "-":
            if not spec.allow_pos:
                return None
            pos.append(tok)
            idx += 1
            continue
        step = _step_ro_flag(tok, tokens, idx, spec)
        if step < 0:
            return None
        idx += step
    return tuple(pos[:256])


@jezz_callable
def matches_ro_flag_spec(tokens: _TokenSeq, spec: _GuardedRoSpec) -> bool:
    """Return True iff every flag and positional token in ``tokens`` satisfies ``spec``."""
    return extract_spec_positionals(tokens, spec) is not None


@jezz_callable
def is_safe_polyglot_gate_cmd(verb: IdentifierStr, tail: _TokenSeq) -> bool:
    """Return True iff ``verb`` and ``tail`` form an allowlisted read-only polyglot gate."""
    if verb == "tsc":
        return "--noEmit" in tail and matches_ro_flag_spec(tail, _TSC_RO_SPEC)
    if verb == "vitest":
        return ("run" in tail or "--run" in tail) and matches_ro_flag_spec(tail, _VITEST_RO_SPEC)
    if verb == "cargo":
        return (
            bool(tail)
            and tail[0] in {"test", "check", "clippy"}
            and matches_ro_flag_spec(tail[1:], _CARGO_RO_SPEC)
        )
    if verb != "go" or not tail:
        return False
    sub, rest = tail[0], tail[1:]
    if sub == "version":
        return not rest
    if sub == "env":
        return matches_ro_flag_spec(rest, ShellRoSpec(frozenset({"-json"})))
    return sub in {"test", "vet"} and matches_ro_flag_spec(
        rest, _GO_TEST_SPEC if sub == "test" else _GO_VET_SPEC
    )


def _is_protected_core_tool_name(norm: str) -> bool:
    if (
        norm in FILE_MUTATION_TOOLS
        or norm.endswith(FILE_MUTATION_SUFFIXES)
        or norm in COMMAND_TOOLS
        or norm in PERMIT_ISSUANCE_TOOLS
        or norm in STEWARD_CONDITIONAL_MCP_TOOLS
        or norm == "call_mcp_tool"
        or norm.endswith("onboard_custom_code")
    ):
        return True
    return is_forbidden_allowlist_stem(norm)


@jezz_callable
def sanitize_configured_mcp_tools(raw_val: object) -> Annotated[set[str], InstanceGuard(set)]:
    """Filter a TOML ``[pretool]`` tool list, rejecting wildcards and core mutation/shell tools."""
    if not isinstance(raw_val, Sequence) or isinstance(raw_val, str | bytes):
        return set()
    accepted: set[str] = set()
    for item in raw_val[:256]:
        if not isinstance(item, str):
            continue
        norm = item.strip().rsplit(":", maxsplit=1)[-1].rsplit("__", maxsplit=1)[-1].lower()
        if (
            "_" in norm
            and _MCP_TOOL_IDENT_RE.fullmatch(norm) is not None
            and not _is_protected_core_tool_name(norm)
        ):
            accepted.add(norm)
    return accepted


def _unquote_patch_path(raw_spec: str) -> str:
    txt = raw_spec.split("\t", maxsplit=1)[0].strip()
    if len(txt) >= 2 and txt.startswith('"') and txt.endswith('"'):
        txt = txt[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if not txt or txt == "/dev/null":
        return ""
    return (txt[2:] if txt.startswith(("a/", "b/")) else txt)[:4096]


def _parse_diff_git_line(rest: str) -> list[str]:
    if rest.startswith('"'):
        try:
            toks = shlex.split(rest)
        except ValueError:
            return [UNSCOPED_PATCH_SENTINEL]
        return [p for tok in toks[:2] if (p := _unquote_patch_path(tok))]
    if " b/" in rest:
        left, right = rest.split(" b/", maxsplit=1)
        return [p for p in (_unquote_patch_path(left), _unquote_patch_path(f"b/{right}")) if p]
    return [p for tok in rest.split()[:2] if (p := _unquote_patch_path(tok))]


def _extract_patch_line_paths(line: str) -> list[str]:
    if line.startswith(("--- ", "+++ ")):
        p = _unquote_patch_path(line[4:])
        return [p] if p else []
    for pfx in ("rename from ", "rename to ", "copy from ", "copy to "):
        if line.startswith(pfx):
            p = _unquote_patch_path(line[len(pfx) :])
            return [p] if p else []
    if line.startswith("diff --git "):
        return _parse_diff_git_line(line[11:])
    return []


@jezz_callable
def extract_patch_paths(patch_txt: SourceCodeText) -> tuple[BoundedText, ...]:
    """Extract target file paths from a unified diff or return ``UNSCOPED_PATCH_SENTINEL``."""
    if len(patch_txt) > 1_048_576 or "GIT binary patch" in patch_txt:
        return (UNSCOPED_PATCH_SENTINEL,)
    out: list[str] = []
    budget = LoopBudget(max_steps=100_000)
    for line in patch_txt.splitlines():
        budget.tick()
        out.extend(_extract_patch_line_paths(line))
    return tuple(out[:256]) if out else (UNSCOPED_PATCH_SENTINEL,)


@jezz_callable
def contains_decoded_nul(root: object) -> bool:
    """Recursively scan decoded JSON structures for embedded NUL characters."""
    stack: list[object] = [root]
    budget = LoopBudget(max_steps=50_000)
    while stack:
        budget.tick()
        cur = stack.pop()
        if isinstance(cur, str) and "\x00" in cur:
            return True
        if isinstance(cur, Mapping):
            stack.extend(cur.keys())
            stack.extend(cur.values())
        elif isinstance(cur, Sequence) and not isinstance(cur, str | bytes | bytearray):
            stack.extend(cur)
    return False
