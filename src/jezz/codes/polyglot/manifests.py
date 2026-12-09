"""Ecosystem manifest parsers (package.json, Cargo.toml, go.mod) and TS alias binders."""

import re
import tomllib
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final

import tree_sitter as ts
from pydantic import Field, TypeAdapter, ValidationError

from jezz.codes.polyglot.cst import (
    extract_env_kv_prefix,
    iter_cst_nodes,
    node_text,
    unquote_cst_string,
)
from jezz.codes.polyglot_ir import EcosystemManifest, GuardedTsNode
from jezz.guards import (
    WIRE_FROZENSET_VALIDATOR,
    BoundedText,
    ContainedPath,
    IdentifierStr,
    InstanceGuard,
    LoopBudget,
    NonNegativeInt,
    jezz_callable,
    read_bounded_text,
)

_PACKAGE_JSON_ADAPTER: Final[TypeAdapter[dict[BoundedText, object]]] = TypeAdapter(
    dict[BoundedText, object]
)
_GO_MODULE_RE: Final[re.Pattern[str]] = re.compile(r"^\s*module\s+([^\s/]+(?:/[^\s]+)*)")
_GO_SINGLE_REQ_RE: Final[re.Pattern[str]] = re.compile(r"^\s*require\s+([^\s(]+)\s+v[^\s]+")
_GO_REPLACE_RE: Final[re.Pattern[str]] = re.compile(r"^\s*replace\s+([^\s=(]+)\s*(?:v[^\s]+\s*)?=>")
_GO_BLOCK_ITEM_RE: Final[re.Pattern[str]] = re.compile(r"^\s*([^\s/]+(?:/[^\s]+)+)\s+v[^\s]+")

TS_BUILTIN_MODULES: Final[frozenset[str]] = frozenset(
    {
        "assert",
        "async_hooks",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "constants",
        "crypto",
        "dgram",
        "diagnostics_channel",
        "dns",
        "domain",
        "events",
        "fs",
        "http",
        "http2",
        "https",
        "inspector",
        "module",
        "net",
        "os",
        "path",
        "perf_hooks",
        "process",
        "punycode",
        "querystring",
        "readline",
        "repl",
        "stream",
        "string_decoder",
        "sys",
        "test",
        "timers",
        "tls",
        "trace_events",
        "tty",
        "url",
        "util",
        "v8",
        "vm",
        "wasi",
        "worker_threads",
        "zlib",
    }
)

RUST_BUILTIN_CRATES: Final[frozenset[str]] = frozenset(
    {"std", "core", "alloc", "proc_macro", "test", "crate", "self", "super"}
)

GO_STDLIB_ROOTS: Final[frozenset[str]] = frozenset(
    {
        "C",
        "archive",
        "bufio",
        "builtin",
        "bytes",
        "cmp",
        "compress",
        "container",
        "context",
        "crypto",
        "database",
        "debug",
        "embed",
        "encoding",
        "errors",
        "expvar",
        "flag",
        "fmt",
        "go",
        "hash",
        "html",
        "image",
        "index",
        "io",
        "iter",
        "log",
        "maps",
        "math",
        "mime",
        "net",
        "os",
        "path",
        "plugin",
        "reflect",
        "regexp",
        "runtime",
        "slices",
        "sort",
        "strconv",
        "strings",
        "structs",
        "sync",
        "syscall",
        "testing",
        "text",
        "time",
        "unicode",
        "unique",
        "unsafe",
        "weak",
    }
)

_TS_TRACKED_MOD_SPECS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "child_process": "child_process",
        "node:child_process": "child_process",
        "fs": "fs",
        "node:fs": "fs",
        "fs/promises": "fs.promises",
        "node:fs/promises": "fs.promises",
        "path": "path",
        "node:path": "path",
        "undici": "undici",
        "util": "util",
        "node:util": "util",
        "vm": "vm",
        "node:vm": "vm",
        "worker_threads": "worker_threads",
        "node:worker_threads": "worker_threads",
    }
)


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


_TS_GLOBAL_ROOTS: Final[frozenset[str]] = frozenset({"globalThis", "window", "global", "self"})
TS_BANNED_EXEC_SINKS: Final[frozenset[str]] = _words(
    "eval Function AsyncFunction GeneratorFunction AsyncGeneratorFunction "
    "child_process.exec child_process.execSync exec execSync vm.runInContext "
    "vm.runInNewContext vm.runInThisContext vm.compileFunction runInContext "
    "runInNewContext runInThisContext compileFunction"
)
TS_BANNED_NEW_CTORS: Final[frozenset[str]] = _words(
    "Function AsyncFunction GeneratorFunction AsyncGeneratorFunction "
    "vm.Script Script Worker worker_threads.Worker"
)
TS_SHELL_OPT_SINKS: Final[frozenset[str]] = _words(
    "child_process.spawn child_process.spawnSync child_process.execFile "
    "child_process.execFileSync child_process.fork spawn spawnSync execFile "
    "execFileSync fork Bun.spawn Bun.spawnSync"
)
TS_RAW_FS_SINKS: Final[frozenset[str]] = frozenset(
    {
        "fs.readFileSync",
        "fs.readFile",
        "fs.promises.readFile",
        "readFileSync",
        "readFile",
        "fs.unlinkSync",
        "fs.unlink",
        "fs.rmSync",
        "fs.rm",
    }
)
TS_SHELL_TRUE_RE: Final[re.Pattern[str]] = re.compile(
    r"""(?:\bshell\b|["']shell["']|\[\s*["'`]shell["'`]\s*])\s*:\s*(?!false\b|undefined\b|0\b|""\b|''\b)\S"""
)
_TS_ENV_SHELL_PATHS: Final[frozenset[str]] = frozenset(
    {"process.env.SHELL", "process.env.COMSPEC", "Bun.env.SHELL", "Bun.env.COMSPEC"}
)
TS_WRAPPER_EXPR_TYPES: Final[frozenset[str]] = frozenset(
    {
        "parenthesized_expression",
        "non_null_expression",
        "as_expression",
        "satisfies_expression",
        "type_assertion",
        "await_expression",
    }
)


@dataclass(frozen=True)
class TsExecEnv:
    """Pre-collected TypeScript import aliases, string constants, and array/option bindings."""

    aliases: Mapping[str, str]
    str_consts: Mapping[str, str]
    arr_consts: Mapping[str, tuple[str | None, ...]]
    shell_opt_vars: frozenset[str]
    timed_opt_vars: frozenset[str] = frozenset()
    signal_opt_vars: frozenset[str] = frozenset()
    promisified_vars: frozenset[str] = frozenset()
    falsy_vars: frozenset[str] = frozenset()
    bad_timeout_vars: frozenset[str] = frozenset()
    regex_vars: frozenset[str] = frozenset()
    safe_opt_vars: frozenset[str] = frozenset()


@jezz_callable
def extract_npm_package_root(specifier: BoundedText) -> BoundedText:
    """Extract canonical npm package root (``@scope/pkg`` or ``pkg``) from an import specifier."""
    trimmed = specifier.strip()
    if not trimmed or trimmed.startswith((".", "/")):
        return ""
    if trimmed.startswith(("node:", "bun:")):
        return trimmed
    parts = trimmed.split("/")
    if trimmed.startswith("@") and len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"[:256]
    return parts[0][:256]


def _extract_json_keys(section: object) -> set[str]:
    if not isinstance(section, dict):
        return set()
    return {str(key)[:256] for key in section if isinstance(key, str) and key}


def _expand_types_companions(dev_keys: set[str]) -> set[str]:
    expanded = set(dev_keys)
    for key in dev_keys:
        if key.startswith("@types/") and len(key) > 7:
            tail = key[7:]
            if "__" in tail:
                scope, pkg = tail.split("__", maxsplit=1)
                expanded.add(f"@{scope}/{pkg}")
            else:
                expanded.add(tail)
    return expanded


def _parse_single_package_json(pkg_target: ContainedPath) -> tuple[set[str], set[str], set[str]]:
    try:
        raw_text = read_bounded_text(pkg_target, max_bytes=524_288)
        data = _PACKAGE_JSON_ADAPTER.validate_json(raw_text)
    except OSError, ValidationError, ValueError:
        return set(), set(), set()
    run_roots = (
        _extract_json_keys(data.get("dependencies"))
        | _extract_json_keys(data.get("peerDependencies"))
        | _extract_json_keys(data.get("optionalDependencies"))
    )
    dev_roots = _expand_types_companions(_extract_json_keys(data.get("devDependencies")))
    ws_roots: set[str] = set()
    raw_name = data.get("name")
    if isinstance(raw_name, str) and raw_name:
        ws_roots.add(raw_name[:256])
    return run_roots, dev_roots, ws_roots


def _discover_npm_workspace_manifests(
    resolved_root: Path,
) -> tuple[set[str], set[str], set[str]]:
    run_roots, dev_roots, ws_roots = set[str](), set[str](), set[str]()
    for group_dir in ("packages", "apps"):
        contained_group = ContainedPath.from_parts(resolved_root, group_dir)
        if not contained_group.resolved_path.is_dir():
            continue
        for child in sorted(contained_group.resolved_path.iterdir())[:128]:
            rel_pkg = f"{group_dir}/{child.name}/package.json"
            pkg_file = ContainedPath.from_parts(resolved_root, rel_pkg)
            if child.is_dir() and pkg_file.resolved_path.is_file():
                m_run, m_dev, m_ws = _parse_single_package_json(pkg_file)
                run_roots |= m_run
                dev_roots |= m_dev
                ws_roots |= m_ws
    return run_roots, dev_roots, ws_roots


@jezz_callable
def load_package_json_manifest(repo_root: Path) -> EcosystemManifest:
    """Parse ``package.json`` (including monorepo ``packages/*`` and ``apps/*`` members)."""
    resolved_root = repo_root.resolve()
    pkg_target = ContainedPath.from_parts(resolved_root, "package.json")
    run_roots, dev_roots, ws_roots = (
        _parse_single_package_json(pkg_target)
        if pkg_target.resolved_path.is_file()
        else (set(), set(), set())
    )
    m_run, m_dev, m_ws = _discover_npm_workspace_manifests(resolved_root)
    merged_run = run_roots | m_run
    merged_dev = (dev_roots | m_dev) - merged_run
    return EcosystemManifest(
        runtime_roots=frozenset(merged_run),
        dev_roots=frozenset(merged_dev),
        workspace_roots=frozenset(ws_roots | m_ws),
    )


def _normalize_crate_ident(raw_name: str) -> str:
    return raw_name.strip().replace("-", "_")[:256]


def _extract_cargo_dep_table(section: object) -> set[str]:
    if not isinstance(section, dict):
        return set()
    crates: set[str] = set()
    for key, spec in section.items():
        if not isinstance(key, str) or not key:
            continue
        crates.add(_normalize_crate_ident(key))
        if isinstance(spec, dict):
            renamed = spec.get("package")
            if isinstance(renamed, str) and renamed:
                crates.add(_normalize_crate_ident(renamed))
    return crates


def _extract_cargo_target_deps(targets_tbl: object) -> tuple[set[str], set[str]]:
    if not isinstance(targets_tbl, dict):
        return set(), set()
    run_roots: set[str] = set()
    dev_roots: set[str] = set()
    for cfg_tbl in targets_tbl.values():
        if isinstance(cfg_tbl, dict):
            run_roots |= _extract_cargo_dep_table(cfg_tbl.get("dependencies"))
            dev_roots |= _extract_cargo_dep_table(cfg_tbl.get("dev-dependencies"))
            dev_roots |= _extract_cargo_dep_table(cfg_tbl.get("build-dependencies"))
    return run_roots, dev_roots


def _extract_cargo_crate_self_roots(data: dict[str, object]) -> set[str]:
    roots: set[str] = set()
    pkg = data.get("package")
    if isinstance(pkg, dict):
        name = pkg.get("name")
        if isinstance(name, str) and name:
            roots.add(_normalize_crate_ident(name))
    lib = data.get("lib")
    if isinstance(lib, dict):
        lib_name = lib.get("name")
        if isinstance(lib_name, str) and lib_name:
            roots.add(_normalize_crate_ident(lib_name))
    return roots


def _parse_single_cargo_toml(cargo_target: ContainedPath) -> tuple[set[str], set[str], set[str]]:
    try:
        data = tomllib.loads(read_bounded_text(cargo_target, max_bytes=524_288))
    except OSError, tomllib.TOMLDecodeError, ValueError:
        return set(), set(), set()
    ws_tbl = data.get("workspace")
    ws_deps = ws_tbl.get("dependencies") if isinstance(ws_tbl, dict) else None
    t_run, t_dev = _extract_cargo_target_deps(data.get("target"))
    run_roots = (
        _extract_cargo_dep_table(data.get("dependencies"))
        | _extract_cargo_dep_table(ws_deps)
        | t_run
    )
    dev_roots = (
        _extract_cargo_dep_table(data.get("dev-dependencies"))
        | _extract_cargo_dep_table(data.get("build-dependencies"))
        | t_dev
    )
    ws_roots = _extract_cargo_crate_self_roots(data)
    return run_roots, dev_roots, ws_roots


def _discover_cargo_member_manifests(
    resolved_root: Path,
    ws_tbl: object,
) -> tuple[set[str], set[str], set[str]]:
    if not isinstance(ws_tbl, dict):
        return set(), set(), set()
    raw_members = ws_tbl.get("members")
    if not isinstance(raw_members, list):
        return set(), set(), set()
    run_roots: set[str] = set()
    dev_roots: set[str] = set()
    ws_roots: set[str] = set()
    for member in raw_members[:128]:
        if not isinstance(member, str) or "*" in member:
            continue
        member_toml = ContainedPath.from_parts(resolved_root, f"{member.strip('/')}/Cargo.toml")
        if not member_toml.resolved_path.is_file():
            continue
        m_run, m_dev, m_ws = _parse_single_cargo_toml(member_toml)
        run_roots |= m_run
        dev_roots |= m_dev
        ws_roots |= m_ws
    return run_roots, dev_roots, ws_roots


@jezz_callable
def load_cargo_toml_manifest(repo_root: Path) -> EcosystemManifest:
    """Parse ``Cargo.toml`` (including Cargo workspace members) for crate dependency roots."""
    resolved_root = repo_root.resolve()
    cargo_target = ContainedPath.from_parts(resolved_root, "Cargo.toml")
    if not cargo_target.resolved_path.is_file():
        return EcosystemManifest()
    try:
        raw_data = tomllib.loads(read_bounded_text(cargo_target, max_bytes=524_288))
    except OSError, tomllib.TOMLDecodeError, ValueError:
        return EcosystemManifest()
    run_roots, dev_roots, ws_roots = _parse_single_cargo_toml(cargo_target)
    m_run, m_dev, m_ws = _discover_cargo_member_manifests(resolved_root, raw_data.get("workspace"))
    merged_run = run_roots | m_run
    merged_dev = (dev_roots | m_dev) - merged_run
    return EcosystemManifest(
        runtime_roots=frozenset(merged_run),
        dev_roots=frozenset(merged_dev),
        workspace_roots=frozenset(ws_roots | m_ws),
    )


def _strip_go_mod_comment(line: str) -> str:
    idx = line.find("//")
    return line[:idx].strip() if idx >= 0 else line.strip()


def _consume_top_go_directive(
    clean: str,
    current_prefix: str,
    requires: set[str],
) -> tuple[bool, str]:
    if clean.startswith("require") and clean.endswith("("):
        return True, current_prefix
    mod_match = _GO_MODULE_RE.match(clean)
    if mod_match is not None:
        return False, mod_match.group(1)[:256]
    req_match = _GO_SINGLE_REQ_RE.match(clean)
    if req_match is not None:
        requires.add(req_match.group(1)[:256])
        return False, current_prefix
    rep_match = _GO_REPLACE_RE.match(clean)
    if rep_match is not None:
        requires.add(rep_match.group(1)[:256])
    return False, current_prefix


def _parse_go_mod_lines(raw_text: str) -> tuple[str, set[str]]:
    module_prefix = ""
    requires: set[str] = set()
    in_require_block = False
    lines = raw_text.splitlines()
    budget = LoopBudget(max_steps=max(16, len(lines) + 4))
    idx = 0
    while idx < len(lines):
        budget.tick()
        clean = _strip_go_mod_comment(lines[idx])
        idx += 1
        if not clean:
            continue
        if in_require_block:
            if clean.startswith(")"):
                in_require_block = False
                continue
            item_match = _GO_BLOCK_ITEM_RE.match(clean)
            if item_match is not None:
                requires.add(item_match.group(1)[:256])
            continue
        in_require_block, module_prefix = _consume_top_go_directive(clean, module_prefix, requires)
    return module_prefix, requires


@jezz_callable
def load_go_mod_manifest(repo_root: Path) -> EcosystemManifest:
    """Parse ``go.mod`` module path and ``require`` / ``replace`` dependency directives."""
    resolved_root = repo_root.resolve()
    gomod_target = ContainedPath.from_parts(resolved_root, "go.mod")
    if not gomod_target.resolved_path.is_file():
        return EcosystemManifest()
    try:
        raw_text = read_bounded_text(gomod_target, max_bytes=524_288)
    except OSError, ValueError:
        return EcosystemManifest()
    module_prefix, requires = _parse_go_mod_lines(raw_text)
    ws_roots = frozenset({module_prefix}) if module_prefix else frozenset()
    return EcosystemManifest(
        runtime_roots=frozenset(requires),
        dev_roots=frozenset(),
        workspace_roots=ws_roots,
        module_prefix=module_prefix,
    )


@jezz_callable
def is_go_import_grounded(
    import_path: BoundedText,
    manifest: EcosystemManifest,
    extra_workspace_roots: Annotated[
        AbstractSet[IdentifierStr],
        WIRE_FROZENSET_VALIDATOR,
    ] = frozenset(),
) -> bool:
    """Return True iff Go ``import_path`` belongs to stdlib, workspace module, or ``go.mod``."""
    trimmed = import_path.strip()
    if not trimmed:
        return True
    first_seg = trimmed.split("/", maxsplit=1)[0]
    if "." not in first_seg and first_seg in GO_STDLIB_ROOTS:
        return True
    ws_prefixes = set(manifest.workspace_roots) | set(extra_workspace_roots)
    if manifest.module_prefix:
        ws_prefixes.add(manifest.module_prefix)
    for prefix in ws_prefixes:
        if prefix and (trimmed == prefix or trimmed.startswith(f"{prefix}/")):
            return True
    for declared in manifest.runtime_roots | manifest.dev_roots:
        if trimmed == declared or trimmed.startswith(f"{declared}/"):
            return True
    return False


def _normalize_ts_global_prefix(canonical: str) -> str:
    head, dot, tail = canonical.partition(".")
    if dot and head in _TS_GLOBAL_ROOTS:
        return tail
    return "fetch" if canonical == "undici.fetch" else canonical


def _resolve_ts_alias_str(raw: str, aliases: Mapping[str, str]) -> str:
    if not raw:
        return ""
    head, dot, tail = raw.partition(".")
    mapped = aliases.get(head)
    resolved = (f"{mapped}.{tail}" if dot else mapped) if mapped is not None else raw
    return _normalize_ts_global_prefix(resolved)


def _extract_ts_require_spec(call_node: ts.Node) -> str | None:
    fn = call_node.child_by_field_name("function")
    args = call_node.child_by_field_name("arguments")
    if (
        fn is None
        or args is None
        or not args.named_children
        or node_text(fn).strip() not in {"require", "import"}
    ):
        return None
    return _TS_TRACKED_MOD_SPECS.get(unquote_cst_string(node_text(args.named_children[0])).strip())


@jezz_callable
def extract_ts_index_prop(
    idx_node: GuardedTsNode | None,
    str_consts: Annotated[Mapping[BoundedText, BoundedText], Field(max_length=10_000)],
    *,
    remaining_depth: NonNegativeInt = 16,
) -> BoundedText:
    """Resolve a static string or constant-identifier property key from a TS subscript."""
    if idx_node is None or remaining_depth <= 0:
        return ""
    folded = _resolve_ts_str_raw(idx_node, {}, str_consts, remaining_depth=remaining_depth - 1)
    return folded.strip()[:256] if folded is not None and folded != "$shell" else ""


def _canonical_ts_prop_access(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str:
    obj = _canonical_ts_raw(
        node.child_by_field_name("object"),
        aliases,
        str_consts,
        remaining_depth=remaining_depth - 1,
    )
    if node.type == "member_expression":
        prop_n = node.child_by_field_name("property")
        prop = node_text(prop_n).strip() if prop_n is not None else ""
        return _resolve_ts_alias_str(f"{obj}.{prop}" if obj else prop, aliases)
    prop = extract_ts_index_prop(
        node.child_by_field_name("index"), str_consts, remaining_depth=remaining_depth - 1
    )
    if obj and prop:
        return _resolve_ts_alias_str(f"{obj}.{prop}", aliases)
    raw_obj = node.child_by_field_name("object")
    raw_head = node_text(raw_obj).strip() if raw_obj is not None else ""
    if (
        raw_head in _TS_GLOBAL_ROOTS
        or obj in _TS_GLOBAL_ROOTS
        or obj.startswith(("child_process", "Bun", "Deno", "vm", "process"))
    ):
        return "eval"
    return ""


def _canonical_ts_call_expr(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str:
    req_mod = _extract_ts_require_spec(node)
    if req_mod is not None:
        return req_mod
    fn_canon = _canonical_ts_raw(
        node.child_by_field_name("function"),
        aliases,
        str_consts,
        remaining_depth=remaining_depth - 1,
    )
    args = node.child_by_field_name("arguments")
    if fn_canon in {"util.promisify", "promisify"} and args and args.named_children:
        return _canonical_ts_raw(
            args.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
    return ""


def _canonical_ts_raw(
    node: ts.Node | None,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    *,
    remaining_depth: int = 16,
) -> str:
    if node is None or remaining_depth <= 0 or node.type == "new_expression":
        return ""
    if node.type in TS_WRAPPER_EXPR_TYPES and node.named_children:
        return _canonical_ts_raw(
            node.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
    if node.type == "identifier":
        return _resolve_ts_alias_str(node_text(node).strip(), aliases)
    if node.type == "call_expression":
        return _canonical_ts_call_expr(node, aliases, str_consts, remaining_depth)
    if node.type in {"member_expression", "subscript_expression"}:
        return _canonical_ts_prop_access(node, aliases, str_consts, remaining_depth)
    return re.sub(r"\s+", "", node_text(node))[:256]


@jezz_callable
def canonical_ts_expr(
    node: GuardedTsNode | None,
    env: Annotated[TsExecEnv, InstanceGuard(TsExecEnv)],
) -> BoundedText:
    """Resolve a TypeScript CST expression into its canonical module/global symbol name."""
    return _canonical_ts_raw(node, env.aliases, env.str_consts)


@jezz_callable
def canonical_ts_from_maps(
    node: GuardedTsNode | None,
    aliases: Annotated[Mapping[BoundedText, BoundedText], Field(max_length=10_000)],
    str_consts: Annotated[Mapping[BoundedText, BoundedText], Field(max_length=10_000)],
) -> BoundedText:
    """Resolve a TypeScript CST expression directly from alias and string-constant maps."""
    return _canonical_ts_raw(node, aliases, str_consts)


def _bind_ts_identifier_children(node: ts.Node, target: str, aliases: dict[str, str]) -> None:
    for child in node.named_children:
        if child.type == "identifier":
            aliases[node_text(child).strip()] = target


def _record_ts_import_specifier(sub: ts.Node, mod_canon: str, aliases: dict[str, str]) -> None:
    orig_n = sub.child_by_field_name("name")
    alias_n = sub.child_by_field_name("alias")
    orig = node_text(orig_n).strip() if orig_n is not None else ""
    local = node_text(alias_n).strip() if alias_n is not None else orig
    if orig and local:
        aliases[local] = _normalize_ts_global_prefix(f"{mod_canon}.{orig}")


def _record_ts_tracked_import(stmt: ts.Node, aliases: dict[str, str]) -> None:
    src_node = stmt.child_by_field_name("source")
    if src_node is None:
        return
    mod_canon = _TS_TRACKED_MOD_SPECS.get(unquote_cst_string(node_text(src_node)).strip())
    if mod_canon is None:
        return
    for sub in iter_cst_nodes(stmt):
        if sub.type in {"namespace_import", "import_clause"}:
            _bind_ts_identifier_children(sub, mod_canon, aliases)
        if sub.type == "import_specifier":
            _record_ts_import_specifier(sub, mod_canon, aliases)


def _pair_from_ts_pattern_child(
    child: ts.Node,
    v_node: ts.Node,
) -> tuple[str, ts.Node, str] | None:
    if child.type == "shorthand_property_identifier_pattern":
        ident = node_text(child).strip()
        return (ident, v_node, ident) if ident else None
    if child.type != "pair_pattern":
        return None
    k_n = child.child_by_field_name("key")
    val_n = child.child_by_field_name("value")
    key = unquote_cst_string(node_text(k_n)).strip() if k_n is not None else ""
    lhs = node_text(val_n).strip() if (val_n and val_n.type == "identifier") else ""
    return (lhs, v_node, key) if (key and lhs) else None


def _ts_binary_op_tok(node: ts.Node) -> str:
    for child in node.children:
        if not child.is_named and (tok := node_text(child).strip()):
            return tok
    return ""


def _resolve_ts_env_call_lookup(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str | None:
    fn = _canonical_ts_raw(node.child_by_field_name("function"), aliases, str_consts)
    args = node.child_by_field_name("arguments")
    if fn == "Deno.execPath":
        return "deno"
    if fn == "Deno.env.get" and args and args.named_children:
        key = _resolve_ts_str_raw(
            args.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
        return "$shell" if (key or "").upper() in {"SHELL", "COMSPEC"} else None
    return None


def _resolve_ts_env_lookup(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str | None:
    if remaining_depth <= 0:
        return None
    if node.type in {"member_expression", "subscript_expression"}:
        canon = _canonical_ts_raw(node, aliases, str_consts)
        if canon == "process.execPath":
            return "node"
        return "$shell" if canon in _TS_ENV_SHELL_PATHS else None
    if node.type == "call_expression":
        return _resolve_ts_env_call_lookup(node, aliases, str_consts, remaining_depth)
    return None


def _resolve_ts_binary_str(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str | None:
    op = _ts_binary_op_tok(node)
    left = _resolve_ts_str_raw(
        node.child_by_field_name("left"), aliases, str_consts, remaining_depth=remaining_depth - 1
    )
    right = _resolve_ts_str_raw(
        node.child_by_field_name("right"), aliases, str_consts, remaining_depth=remaining_depth - 1
    )
    if op == "+":
        return f"{left}{right}"[:256] if (left is not None and right is not None) else None
    if op in {"??", "||"}:
        return "$shell" if "$shell" in (left, right) else left
    return None


def _resolve_ts_lit_or_template(node: ts.Node) -> str | None:
    txt = node_text(node)
    if "${" not in txt:
        return unquote_cst_string(txt).strip()[:256]
    head = unquote_cst_string(txt).split("${", maxsplit=1)[0]
    return extract_env_kv_prefix(head)


def _resolve_ts_str_raw(
    node: ts.Node | None,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    *,
    remaining_depth: int = 8,
) -> str | None:
    if node is None or remaining_depth <= 0:
        return None
    if node.type in TS_WRAPPER_EXPR_TYPES and node.named_children:
        return _resolve_ts_str_raw(
            node.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
    if node.type in {"string", "template_string"}:
        return _resolve_ts_lit_or_template(node)
    if node.type == "identifier":
        return str_consts.get(node_text(node).strip())
    if node.type == "binary_expression":
        return _resolve_ts_binary_str(node, aliases, str_consts, remaining_depth)
    if node.type == "ternary_expression":
        c_tok = _resolve_ts_str_raw(
            node.child_by_field_name("consequence"),
            aliases,
            str_consts,
            remaining_depth=remaining_depth - 1,
        )
        a_tok = _resolve_ts_str_raw(
            node.child_by_field_name("alternative"),
            aliases,
            str_consts,
            remaining_depth=remaining_depth - 1,
        )
        return "$shell" if "$shell" in (c_tok, a_tok) else None
    return _resolve_ts_env_lookup(node, aliases, str_consts, remaining_depth - 1)


@jezz_callable
def resolve_ts_str_token(
    node: GuardedTsNode | None,
    aliases: Annotated[Mapping[BoundedText, BoundedText], Field(max_length=10_000)],
    str_consts: Annotated[Mapping[BoundedText, BoundedText], Field(max_length=10_000)],
) -> BoundedText | None:
    """Resolve a TypeScript string expression or SHELL/COMSPEC lookup to a bounded token."""
    return _resolve_ts_str_raw(node, aliases, str_consts)


def _is_ts_trackable_alias(resolved: str) -> bool:
    return (
        resolved in {"fetch", "eval", "Function", "exec", "execSync", "promisify"}
        or resolved in TS_BANNED_EXEC_SINKS
        or resolved in TS_BANNED_NEW_CTORS
        or resolved in TS_SHELL_OPT_SINKS
        or resolved in TS_RAW_FS_SINKS
        or resolved.startswith(("child_process", "fs", "path", "util", "vm", "worker_threads"))
    )


def _step_ts_rebind(
    lhs: str,
    rhs_node: ts.Node,
    attr_suffix: str,
    aliases: dict[str, str],
    str_consts: dict[str, str],
) -> None:
    if not attr_suffix:
        s_val = _resolve_ts_str_raw(rhs_node, aliases, str_consts)
        if s_val is not None and lhs not in str_consts:
            str_consts[lhs] = s_val
            return
    base = _canonical_ts_raw(rhs_node, aliases, str_consts)
    if not base:
        return
    full = _normalize_ts_global_prefix(f"{base}.{attr_suffix}" if attr_suffix else base)
    if lhs != full and _is_ts_trackable_alias(full):
        aliases[lhs] = full


def _propagate_ts_rebinds(
    rebinds: Sequence[tuple[str, ts.Node, str]],
    aliases: dict[str, str],
    str_consts: dict[str, str],
) -> None:
    for _ in range(3):
        for lhs, rhs_node, attr_suffix in rebinds:
            _step_ts_rebind(lhs, rhs_node, attr_suffix, aliases, str_consts)


def _record_ts_decl_pass1(
    node: ts.Node,
    str_consts: dict[str, str],
    rebinds: list[tuple[str, ts.Node, str]],
) -> None:
    n_node = node.child_by_field_name("name")
    v_node = node.child_by_field_name("value")
    if n_node is None or v_node is None:
        return
    if n_node.type == "object_pattern":
        rebinds.extend(
            e
            for c in n_node.named_children
            if (e := _pair_from_ts_pattern_child(c, v_node)) is not None
        )
        return
    if n_node.type != "identifier":
        return
    lhs = node_text(n_node).strip()
    if v_node.type in {"string", "template_string"} and "${" not in node_text(v_node):
        str_consts[lhs] = unquote_cst_string(node_text(v_node)).strip()[:256]
        return
    rebinds.append((lhs, v_node, ""))


def _step_ts_env_node(
    node: ts.Node,
    aliases: dict[str, str],
    str_consts: dict[str, str],
    rebinds: list[tuple[str, ts.Node, str]],
) -> None:
    if node.type == "import_statement":
        _record_ts_tracked_import(node, aliases)
        return
    if node.type == "variable_declarator":
        _record_ts_decl_pass1(node, str_consts, rebinds)
        return
    if node.type != "assignment_expression":
        return
    left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
    if left is None or right is None:
        return
    if left.type == "identifier":
        rebinds.append((node_text(left).strip(), right, ""))
        return
    if left.type == "object_pattern":
        rebinds.extend(
            e for c in left.named_children if (e := _pair_from_ts_pattern_child(c, right))
        )


def _record_ts_pat_counts(pat_root: ts.Node, counts: dict[str, int]) -> None:
    for sub in iter_cst_nodes(pat_root):
        if sub.type in {"identifier", "shorthand_property_identifier_pattern"}:
            k = node_text(sub).strip()
            counts[k] = counts.get(k, 0) + 1


def _collect_ts_param_and_ambig_vars(
    cst_nodes: Sequence[ts.Node],
) -> tuple[frozenset[str], frozenset[str]]:
    params: set[str] = set()
    counts: dict[str, int] = {}
    for node in cst_nodes:
        if node.type in {"formal_parameters", "catch_clause"}:
            params.update(
                node_text(sub).strip() for sub in iter_cst_nodes(node) if sub.type == "identifier"
            )
        if node.type == "arrow_function" and (p := node.child_by_field_name("parameter")):
            params.add(node_text(p).strip())
        if (
            node.type == "variable_declarator"
            and node.child_by_field_name("value") is not None
            and (n_n := node.child_by_field_name("name"))
        ):
            _record_ts_pat_counts(n_n, counts)
        if (
            node.type == "assignment_expression"
            and (lf := node.child_by_field_name("left"))
            and lf.type in {"identifier", "array_pattern", "object_pattern"}
        ):
            _record_ts_pat_counts(lf, counts)
    p_set = frozenset(params)
    return p_set, frozenset(p_set | {k for k, cnt in counts.items() if cnt > 1})


@jezz_callable
def collect_ts_ambiguous_vars(
    cst_nodes: Annotated[Sequence[GuardedTsNode], Field(max_length=500_000)],
) -> frozenset[str]:
    """Return TypeScript identifiers bound as formal parameters or assigned more than once."""
    return _collect_ts_param_and_ambig_vars(cst_nodes)[1]


@jezz_callable
def collect_ts_alias_and_str_env(
    root: GuardedTsNode,
) -> tuple[Mapping[str, str], Mapping[str, str], tuple[ts.Node, ...]]:
    """Collect TypeScript pass-1 import aliases, string constants, and flattened CST nodes."""
    aliases: dict[str, str] = {}
    str_consts: dict[str, str] = {}
    rebinds: list[tuple[str, ts.Node, str]] = []
    cst_nodes = tuple(iter_cst_nodes(root))
    params, ambig = _collect_ts_param_and_ambig_vars(cst_nodes)
    for node in cst_nodes:
        _step_ts_env_node(node, aliases, str_consts, rebinds)
    for k in ambig:
        str_consts.pop(k, None)
    _propagate_ts_rebinds(rebinds, aliases, str_consts)
    for k in ambig:
        str_consts.pop(k, None)
    for k in params:
        aliases.pop(k, None)
    return MappingProxyType(aliases), MappingProxyType(str_consts), cst_nodes
