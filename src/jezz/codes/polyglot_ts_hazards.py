"""TypeScript (.ts/.tsx) CST hazard scanners for JBC Edition 1.3 inspection."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import tree_sitter as ts

from jezz.codes.ast_utils import RawDiscrepancy, SourceSpan
from jezz.codes.polyglot_cst import (
    has_shell_exec_vector,
    is_sensitive_identifier,
    iter_cst_nodes,
    iter_local_cst_nodes,
    node_span,
    node_text,
    unquote_cst_string,
)
from jezz.codes.polyglot_ir import GuardedTsNode
from jezz.guards import IdentifierStr, LoopBudget, jezz_callable

TS_SCOPE_BOUNDARIES: Final[frozenset[str]] = frozenset(
    {
        "function_declaration",
        "method_definition",
        "arrow_function",
        "function_expression",
        "generator_function_declaration",
        "class_declaration",
        "abstract_class_declaration",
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
    }
)
_TS_GLOBAL_ROOTS: Final[frozenset[str]] = frozenset({"globalThis", "window", "global", "self"})
_TS_BANNED_EXEC_SINKS: Final[frozenset[str]] = frozenset(
    {
        "eval",
        "Function",
        "child_process.exec",
        "child_process.execSync",
        "exec",
        "execSync",
        "vm.runInContext",
        "vm.runInNewContext",
        "vm.runInThisContext",
        "vm.compileFunction",
        "runInContext",
        "runInNewContext",
        "runInThisContext",
        "compileFunction",
    }
)
_TS_BANNED_NEW_CTORS: Final[frozenset[str]] = frozenset({"Function", "vm.Script", "Script"})
_TS_SHELL_OPT_SINKS: Final[frozenset[str]] = frozenset(
    {
        "child_process.spawn",
        "child_process.spawnSync",
        "child_process.execFile",
        "child_process.execFileSync",
        "spawn",
        "spawnSync",
        "execFile",
        "execFileSync",
    }
)
_TS_SHELL_TRUE_RE: Final[re.Pattern[str]] = re.compile(
    r"""(?:\bshell\b|["']shell["']|\[\s*["'`]shell["'`]\s*])\s*:\s*(?!false\b|undefined\b|0\b|""\b|''\b)\S"""
)
_TS_SQL_METHODS: Final[frozenset[str]] = frozenset({"query", "execute", "raw", "exec"})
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
_TS_UNANCHORED_PATH_CALLS: Final[frozenset[str]] = frozenset({"path.resolve", "path.normalize"})

type _TsHazardScanner = Callable[[str, ts.Node, bool], list[RawDiscrepancy]]


def _type_node_has_any(type_node: ts.Node | None) -> bool:
    if type_node is None:
        return False
    return any(
        sub.type == "predefined_type" and node_text(sub).strip() == "any"
        for sub in iter_cst_nodes(type_node)
    )


def _normalize_ts_global_prefix(canonical: str) -> str:
    head, dot, tail = canonical.partition(".")
    if dot and head in _TS_GLOBAL_ROOTS:
        return tail
    if canonical == "undici.fetch":
        return "fetch"
    return canonical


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
    if fn is None or args is None or not args.named_children:
        return None
    if node_text(fn).strip() != "require":
        return None
    spec = unquote_cst_string(node_text(args.named_children[0])).strip()
    return _TS_TRACKED_MOD_SPECS.get(spec)


def _extract_ts_index_prop(idx_node: ts.Node | None, str_consts: Mapping[str, str]) -> str:
    if idx_node is None:
        return ""
    if idx_node.type in {"string", "template_string"} and "${" not in node_text(idx_node):
        return unquote_cst_string(node_text(idx_node)).strip()
    if idx_node.type == "identifier":
        return str_consts.get(node_text(idx_node).strip(), "")
    return ""


def _canonical_ts_prop_access(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str:
    obj = _canonical_ts_expr(
        node.child_by_field_name("object"),
        aliases,
        str_consts,
        remaining_depth=remaining_depth - 1,
    )
    if node.type == "member_expression":
        prop_n = node.child_by_field_name("property")
        prop = node_text(prop_n).strip() if prop_n is not None else ""
        return _resolve_ts_alias_str(f"{obj}.{prop}" if obj else prop, aliases)
    prop = _extract_ts_index_prop(node.child_by_field_name("index"), str_consts)
    return _resolve_ts_alias_str(f"{obj}.{prop}", aliases) if (obj and prop) else ""


def _canonical_ts_call_expr(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str:
    req_mod = _extract_ts_require_spec(node)
    if req_mod is not None:
        return req_mod
    fn_canon = _canonical_ts_expr(
        node.child_by_field_name("function"),
        aliases,
        str_consts,
        remaining_depth=remaining_depth - 1,
    )
    args = node.child_by_field_name("arguments")
    if fn_canon in {"util.promisify", "promisify"} and args and args.named_children:
        return _canonical_ts_expr(
            args.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
    return ""


def _canonical_ts_expr(
    node: ts.Node | None,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    *,
    remaining_depth: int = 16,
) -> str:
    if node is None or remaining_depth <= 0 or node.type == "new_expression":
        return ""
    if node.type == "parenthesized_expression" and node.named_children:
        return _canonical_ts_expr(
            node.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
    if node.type == "identifier":
        return _resolve_ts_alias_str(node_text(node).strip(), aliases)
    if node.type == "call_expression":
        return _canonical_ts_call_expr(node, aliases, str_consts, remaining_depth)
    if node.type in {"member_expression", "subscript_expression"}:
        return _canonical_ts_prop_access(node, aliases, str_consts, remaining_depth)
    return re.sub(r"\s+", "", node_text(node))[:256]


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


def _extract_ts_object_pattern_pairs(
    pat_node: ts.Node,
    v_node: ts.Node,
) -> list[tuple[str, ts.Node, str]]:
    pairs: list[tuple[str, ts.Node, str]] = []
    for child in pat_node.named_children:
        entry = _pair_from_ts_pattern_child(child, v_node)
        if entry is not None:
            pairs.append(entry)
    return pairs


@dataclass(frozen=True)
class _TsExecEnv:
    aliases: Mapping[str, str]
    str_consts: Mapping[str, str]
    arr_consts: Mapping[str, tuple[str | None, ...]]
    shell_opt_vars: frozenset[str]


def _resolve_ts_str_token(node: ts.Node, str_consts: Mapping[str, str]) -> str | None:
    if node.type in {"string", "template_string"} and "${" not in node_text(node):
        return unquote_cst_string(node_text(node)).strip()[:256]
    if node.type == "identifier":
        return str_consts.get(node_text(node).strip())
    return None


def _extract_ts_array_tokens(
    arr_node: ts.Node,
    str_consts: Mapping[str, str],
) -> tuple[str | None, ...]:
    return tuple(_resolve_ts_str_token(c, str_consts) for c in arr_node.named_children[:64])


def _collect_ts_declarator_entries(
    node: ts.Node,
    str_consts: dict[str, str],
    arr_nodes: dict[str, ts.Node],
    shell_opts: set[str],
    rebinds: list[tuple[str, ts.Node, str]],
) -> None:
    n_node = node.child_by_field_name("name")
    v_node = node.child_by_field_name("value")
    if n_node is None or v_node is None:
        return
    if n_node.type == "object_pattern":
        rebinds.extend(_extract_ts_object_pattern_pairs(n_node, v_node))
        return
    if n_node.type != "identifier":
        return
    lhs = node_text(n_node).strip()
    if v_node.type in {"string", "template_string"} and "${" not in node_text(v_node):
        str_consts[lhs] = unquote_cst_string(node_text(v_node)).strip()[:256]
        return
    if v_node.type == "array":
        arr_nodes[lhs] = v_node
        return
    if v_node.type == "object" and _TS_SHELL_TRUE_RE.search(node_text(v_node)) is not None:
        shell_opts.add(lhs)
        return
    rebinds.append((lhs, v_node, ""))


def _is_ts_trackable_alias(resolved: str) -> bool:
    return (
        resolved in {"fetch", "eval", "Function", "exec", "execSync", "promisify"}
        or resolved in _TS_BANNED_EXEC_SINKS
        or resolved in _TS_BANNED_NEW_CTORS
        or resolved in _TS_SHELL_OPT_SINKS
        or resolved in TS_RAW_FS_SINKS
        or resolved.startswith(("child_process", "fs", "path", "util", "vm"))
    )


def _propagate_ts_rebinds(
    rebinds: Sequence[tuple[str, ts.Node, str]],
    aliases: dict[str, str],
    str_consts: Mapping[str, str],
) -> None:
    for _ in range(3):
        for lhs, rhs_node, attr_suffix in rebinds:
            base = _canonical_ts_expr(rhs_node, aliases, str_consts)
            if not base:
                continue
            full = _normalize_ts_global_prefix(f"{base}.{attr_suffix}" if attr_suffix else base)
            if lhs != full and _is_ts_trackable_alias(full):
                aliases[lhs] = full


def _collect_ts_exec_env(root: ts.Node) -> _TsExecEnv:
    aliases: dict[str, str] = {}
    str_consts: dict[str, str] = {}
    arr_nodes: dict[str, ts.Node] = {}
    shell_opts: set[str] = set()
    rebinds: list[tuple[str, ts.Node, str]] = []
    for node in iter_cst_nodes(root):
        if node.type == "import_statement":
            _record_ts_tracked_import(node, aliases)
        if node.type == "variable_declarator":
            _collect_ts_declarator_entries(node, str_consts, arr_nodes, shell_opts, rebinds)
    _propagate_ts_rebinds(rebinds, aliases, str_consts)
    arr_consts = {k: _extract_ts_array_tokens(v, str_consts) for k, v in arr_nodes.items()}
    return _TsExecEnv(
        aliases=MappingProxyType(aliases),
        str_consts=MappingProxyType(str_consts),
        arr_consts=MappingProxyType(arr_consts),
        shell_opt_vars=frozenset(shell_opts),
    )


def _check_ts_catch_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    body = node.child_by_field_name("body")
    if body is None or not body.named_children:
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-001",
                location=node_span(file_path, node),
                message="Empty 'catch' block silently discards runtime fault.",
                remediation="Propagate error, rethrow with '{ cause }', or log context.",
            )
        )
    for sub in iter_local_cst_nodes(node, TS_SCOPE_BOUNDARIES):
        if sub.type == "throw_statement":
            txt = node_text(sub)
            if "new Error" in txt and "cause" not in txt:
                out.append(
                    RawDiscrepancy(
                        code_id="JBC-FLT-002",
                        location=node_span(file_path, sub),
                        message="Replacement Error thrown in catch block without '{ cause }'.",
                        remediation="Preserve error chain via 'new Error(msg, { cause: err })'.",
                    )
                )
    return out


def _check_ts_throw_node(file_path: str, node: ts.Node, is_test: bool) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if not is_test:
        low = node_text(node).lower()
        if "not implemented" in low or "todo" in low:
            out.append(
                RawDiscrepancy(
                    code_id="JBC-VRF-002",
                    location=node_span(file_path, node),
                    message="Unimplemented stub throws placeholder Error in production module.",
                    remediation="Implement full contract logic or declare abstract method.",
                )
            )
    if not node.named_children:
        return out
    thrown = node.named_children[0]
    txt = node_text(thrown).strip()
    if thrown.type in {"string", "number", "true", "false"}:
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-002",
                location=node_span(file_path, node),
                message="Throwing primitive literal instead of an Error instance.",
                remediation="Throw a typed Error subclass with a diagnostic message.",
            )
        )
    elif txt in {"new Error()", 'new Error("")', "new Error('')"}:
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-002",
                location=node_span(file_path, node),
                message="Error constructed and thrown with an empty diagnostic message.",
                remediation="Provide an actionable error message naming the failed invariant.",
            )
        )
    return out


def _check_ts_while_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    body = node.child_by_field_name("body")
    if body is not None and ".tick(" in node_text(body):
        return []
    return [
        RawDiscrepancy(
            code_id="JBC-FLT-004",
            location=node_span(file_path, node),
            message="While loop omits a deterministic '.tick()' step budget guard.",
            remediation="Guard condition loops with an explicit LoopBudget.tick() ceiling.",
        )
    ]


def _check_ts_for_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    if node.child_by_field_name("condition") is not None:
        return []
    body = node.child_by_field_name("body")
    if body is not None and ".tick(" in node_text(body):
        return []
    return [
        RawDiscrepancy(
            code_id="JBC-FLT-004",
            location=node_span(file_path, node),
            message="Unbounded 'for (;;)' loop omits a '.tick()' step budget guard.",
            remediation="Bound loop iterations explicitly or tick a step budget.",
        )
    ]


def _check_ts_debugger_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    return [
        RawDiscrepancy(
            code_id="JBC-OBS-001",
            location=node_span(file_path, node),
            message="Interactive 'debugger' trap left in TypeScript source.",
            remediation="Remove debugger statement before certification.",
        )
    ]


def _check_ts_as_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    if not _type_node_has_any(node):
        return []
    return [
        RawDiscrepancy(
            code_id="JBC-DBC-002",
            location=node_span(file_path, node),
            message="Type assertion 'as any' erases static type safety.",
            remediation="Narrow unknown values via type guards or strict schemas.",
        )
    ]


def _check_ts_unary_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    if not node_text(node).lstrip().startswith("void "):
        return []
    if not any(c.type == "call_expression" for c in node.named_children):
        return []
    return [
        RawDiscrepancy(
            code_id="JBC-FLT-005",
            location=node_span(file_path, node),
            message="Fire-and-forget 'void asyncCall()' detaches promise lifecycle.",
            remediation="Await promise within structured Promise.all / AbortSignal scope.",
        )
    ]


def _check_ts_assign_node(file_path: str, node: ts.Node, is_test: bool) -> list[RawDiscrepancy]:
    if is_test:
        return []
    left = node.child_by_field_name("left")
    if left is None or not node_text(left).startswith("process.env"):
        return []
    return [
        RawDiscrepancy(
            code_id="JBC-OBS-003",
            location=node_span(file_path, node),
            message="Direct mutation of process.env in production TypeScript code.",
            remediation="Pass explicit immutable configuration objects instead.",
        )
    ]


def _check_ts_declarator_node(
    file_path: str,
    node: ts.Node,
    _is_test: bool,
) -> list[RawDiscrepancy]:
    n_node = node.child_by_field_name("name")
    v_node = node.child_by_field_name("value")
    if n_node is None or v_node is None or v_node.type != "string":
        return []
    ident = node_text(n_node).strip()
    lit = unquote_cst_string(node_text(v_node))
    if not (ident and lit and is_sensitive_identifier(ident) and lit.lower() != ident.lower()):
        return []
    return [
        RawDiscrepancy(
            code_id="JBC-SEC-002",
            location=node_span(file_path, node, ident),
            message=f"Sensitive identifier '{ident}' assigned a hardcoded literal.",
            remediation="Inject credentials at runtime rather than embedding literals.",
        )
    ]


def _first_named_arg(args_node: ts.Node | None) -> ts.Node | None:
    if args_node is None or not args_node.named_children:
        return None
    return args_node.named_children[0]


def _is_ts_dynamic_sql_expr(expr: ts.Node) -> bool:
    txt = node_text(expr)
    return (expr.type == "template_string" and "${" in txt) or (
        expr.type == "binary_expression" and "+" in txt
    )


def _enclosing_ts_block(node: ts.Node) -> ts.Node | None:
    curr = node.parent
    budget = LoopBudget(max_steps=128)
    while curr is not None:
        budget.tick()
        if curr.type in {"statement_block", "program"}:
            return curr
        curr = curr.parent
    return None


def _is_ts_sql_alias_interpolated(call: ts.Node, first_arg: ts.Node) -> bool:
    if _is_ts_dynamic_sql_expr(first_arg):
        return True
    if first_arg.type != "identifier":
        return False
    ident = node_text(first_arg).strip()
    block = _enclosing_ts_block(call)
    if not ident or block is None:
        return False
    for sub in iter_local_cst_nodes(block, TS_SCOPE_BOUNDARIES):
        if sub.type == "variable_declarator":
            n_node = sub.child_by_field_name("name")
            v_node = sub.child_by_field_name("value")
            if (
                n_node is not None
                and v_node is not None
                and node_text(n_node).strip() == ident
                and _is_ts_dynamic_sql_expr(v_node)
            ):
                return True
    return False


def _has_ts_shell_opt_or_argv(
    args_node: ts.Node | None,
    args_txt: str,
    env: _TsExecEnv,
    is_test: bool,
) -> bool:
    if _TS_SHELL_TRUE_RE.search(args_txt) is not None:
        return True
    if args_node is None or not args_node.named_children:
        return False
    named = args_node.named_children
    if env.shell_opt_vars and any(
        sub.type == "identifier" and node_text(sub).strip() in env.shell_opt_vars
        for arg in named[1:]
        for sub in iter_cst_nodes(arg)
    ):
        return True
    if is_test:
        return False
    prog_tok = _resolve_ts_str_token(named[0], env.str_consts)
    arg_toks: Sequence[str | None] = ()
    if len(named) >= 2:
        sec = named[1]
        if sec.type == "array":
            arg_toks = _extract_ts_array_tokens(sec, env.str_consts)
        elif sec.type == "identifier":
            arg_toks = env.arr_consts.get(node_text(sec).strip(), ())
    return has_shell_exec_vector([prog_tok, *arg_toks])


def _check_ts_sql_or_exec_call(
    span: SourceSpan,
    call: ts.Node,
    callee: str,
    env: _TsExecEnv,
    is_test: bool,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    args_node = call.child_by_field_name("arguments")
    args_txt = node_text(args_node) if args_node is not None else "()"
    first_arg = _first_named_arg(args_node)
    if callee in _TS_BANNED_EXEC_SINKS:
        out.append(
            RawDiscrepancy(
                code_id="JBC-SEC-001",
                location=span,
                message=f"Prohibited dynamic execution or shell sink '{callee}()'.",
                remediation="Use structured parsers or argument-array execFile/spawn.",
            )
        )
    elif callee in _TS_SHELL_OPT_SINKS and _has_ts_shell_opt_or_argv(
        args_node, args_txt, env, is_test
    ):
        out.append(
            RawDiscrepancy(
                code_id="JBC-SEC-001",
                location=span,
                message=f"Process call '{callee}()' invokes a shell via 'shell: true' or '-c'.",
                remediation="Pass discrete non-shell argument arrays with shell disabled.",
            )
        )
    tail = callee.rsplit(".", maxsplit=1)[-1]
    if (
        callee not in _TS_BANNED_EXEC_SINKS
        and tail in _TS_SQL_METHODS
        and first_arg is not None
        and _is_ts_sql_alias_interpolated(call, first_arg)
    ):
        out.append(
            RawDiscrepancy(
                code_id="JBC-SEC-001",
                location=span,
                message=f"SQL sink '.{tail}()' receives a dynamically interpolated query.",
                remediation="Use parameterized query placeholders with bound parameter arrays.",
            )
        )
    return out


def _check_ts_io_and_fetch_call(
    span: SourceSpan,
    callee: str,
    args_txt: str,
    first_arg: ts.Node | None,
    is_test: bool,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    raw_arg_types = {"string", "template_string", "identifier", "binary_expression"}
    if callee == "fetch":
        if "signal" not in args_txt and "AbortSignal" not in args_txt:
            out.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-003",
                    location=span,
                    message="Network call 'fetch()' omits an explicit AbortSignal timeout.",
                    remediation="Pass '{ signal: AbortSignal.timeout(ms) }' to fetch().",
                )
            )
        if not is_test and first_arg is not None and first_arg.type in raw_arg_types:
            out.append(
                RawDiscrepancy(
                    code_id="JBC-SEC-005",
                    location=span,
                    message="Network sink 'fetch()' invoked with unvalidated raw URL string.",
                    remediation="Validate URL scheme/host via 'new URL(...)' allowlist first.",
                )
            )
    if (
        callee in {"execSync", "spawnSync", "child_process.execSync", "child_process.spawnSync"}
        and "timeout" not in args_txt
    ):
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-003",
                location=span,
                message=f"Blocking process call '{callee}()' omits an explicit timeout.",
                remediation="Pass '{ timeout: ms }' in options.",
            )
        )
    if not is_test and callee in TS_RAW_FS_SINKS:
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-006",
                location=span,
                message=f"Unbounded file slurp '{callee}()' risks memory exhaustion (OOM).",
                remediation="Enforce a stat size cap or bounded byte reader before reading.",
            )
        )
        if first_arg is not None and first_arg.type in raw_arg_types:
            out.append(
                RawDiscrepancy(
                    code_id="JBC-SEC-005",
                    location=span,
                    message=f"Filesystem sink '{callee}()' invoked with uncontained raw path.",
                    remediation="Canonicalize and verify containment under an anchor root.",
                )
            )
    return out


def _check_ts_json_or_path_call(
    span: SourceSpan,
    call: ts.Node,
    callee: str,
    first_arg: ts.Node | None,
    is_test: bool,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if not is_test and callee == "JSON.parse":
        parent_node = call.parent
        ctx_node = (
            parent_node.parent
            if parent_node is not None
            and parent_node.type == "arguments"
            and parent_node.parent is not None
            else parent_node
        )
        parent_txt = node_text(ctx_node) if ctx_node is not None else ""
        stripped = parent_txt.replace("JSON.parse(", "")
        if ".parse(" not in stripped and ".safeParse(" not in parent_txt:
            out.append(
                RawDiscrepancy(
                    code_id="JBC-SEC-004",
                    location=span,
                    message="Untyped 'JSON.parse()' produces unvalidated any-typed trees.",
                    remediation="Validate parsed payload immediately through a strict schema.",
                )
            )
    if (
        not is_test
        and callee in _TS_UNANCHORED_PATH_CALLS
        and first_arg is not None
        and first_arg.type == "string"
    ):
        out.append(
            RawDiscrepancy(
                code_id="JBC-SEC-006",
                location=span,
                message=f"Path constructor '{callee}()' invoked with hardcoded literal.",
                remediation="Anchor paths from import.meta.url, process.cwd(), or root.",
            )
        )
    return out


def _check_ts_obs_vrf_call(
    span: SourceSpan,
    callee: str,
    first_arg: ts.Node | None,
    is_test: bool,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if not is_test and callee in {"console.log", "console.debug", "console.info"}:
        out.append(
            RawDiscrepancy(
                code_id="JBC-OBS-001",
                location=span,
                message=f"Unstructured '{callee}()' call in production TypeScript module.",
                remediation="Emit structured telemetry records or return typed domain values.",
            )
        )
    if callee == "Math.random":
        out.append(
            RawDiscrepancy(
                code_id="JBC-OBS-003",
                location=span,
                message="Unseeded 'Math.random()' compromises determinism and security.",
                remediation="Inject a seeded PRNG or use crypto.getRandomValues / randomBytes.",
            )
        )
    if callee in {"it.skip", "test.skip", "describe.skip"}:
        out.append(
            RawDiscrepancy(
                code_id="JBC-VRF-004",
                location=span,
                message=f"Skipped test '{callee}()' bypasses dynamic verification.",
                remediation="Remove .skip or register a time-bounded CodeVariance.",
            )
        )
    if callee.endswith(".catch") and first_arg is not None:
        cb_body = first_arg.child_by_field_name("body")
        if cb_body is not None and cb_body.type == "statement_block" and not cb_body.named_children:
            out.append(
                RawDiscrepancy(
                    code_id="JBC-FLT-001",
                    location=span,
                    message="Promise '.catch(() => {})' silently swallows rejected fault.",
                    remediation="Handle rejection explicitly or propagate a chained Error.",
                )
            )
    return out


def _check_ts_new_node(
    file_path: str,
    node: ts.Node,
    env: _TsExecEnv,
) -> list[RawDiscrepancy]:
    ctor = _canonical_ts_expr(node.child_by_field_name("constructor"), env.aliases, env.str_consts)
    if ctor not in _TS_BANNED_NEW_CTORS:
        return []
    return [
        RawDiscrepancy(
            code_id="JBC-SEC-001",
            location=node_span(file_path, node),
            message=f"Prohibited dynamic code compilation constructor 'new {ctor}()'.",
            remediation="Eliminate dynamic code compilation in favor of static dispatch.",
        )
    ]


def _check_ts_call_node(
    file_path: str,
    call: ts.Node,
    is_test: bool,
    env: _TsExecEnv,
) -> list[RawDiscrepancy]:
    callee = _canonical_ts_expr(call.child_by_field_name("function"), env.aliases, env.str_consts)
    args_node = call.child_by_field_name("arguments")
    args_txt = node_text(args_node) if args_node is not None else "()"
    first_arg = _first_named_arg(args_node)
    span = node_span(file_path, call)
    return [
        *_check_ts_sql_or_exec_call(span, call, callee, env, is_test),
        *_check_ts_io_and_fetch_call(span, callee, args_txt, first_arg, is_test),
        *_check_ts_json_or_path_call(span, call, callee, first_arg, is_test),
        *_check_ts_obs_vrf_call(span, callee, first_arg, is_test),
    ]


_TS_NODE_SCANNERS: Final[Mapping[str, _TsHazardScanner]] = MappingProxyType(
    {
        "catch_clause": _check_ts_catch_node,
        "throw_statement": _check_ts_throw_node,
        "while_statement": _check_ts_while_node,
        "for_statement": _check_ts_for_node,
        "debugger_statement": _check_ts_debugger_node,
        "as_expression": _check_ts_as_node,
        "unary_expression": _check_ts_unary_node,
        "assignment_expression": _check_ts_assign_node,
        "variable_declarator": _check_ts_declarator_node,
    }
)


@jezz_callable
def scan_typescript_cst_hazards(
    file_path: IdentifierStr,
    root: GuardedTsNode,
    *,
    is_test: bool = False,
) -> list[RawDiscrepancy]:
    """Scan a TypeScript CST ``root`` for Articles I-VI node-level discrepancies."""
    env = _collect_ts_exec_env(root)
    out: list[RawDiscrepancy] = []
    for node in iter_cst_nodes(root):
        if node.type == "call_expression":
            out.extend(_check_ts_call_node(file_path, node, is_test, env))
            continue
        if node.type == "new_expression":
            out.extend(_check_ts_new_node(file_path, node, env))
            continue
        scanner = _TS_NODE_SCANNERS.get(node.type)
        if scanner is not None:
            out.extend(scanner(file_path, node, is_test))
    return out
