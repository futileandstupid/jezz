"""TypeScript (.ts/.tsx) CST hazard scanners for JBC Edition 1.3 inspection."""

from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import tree_sitter as ts

from jezz.codes.ast_utils import RawDiscrepancy, SourceSpan
from jezz.codes.polyglot_cst import (
    has_shell_exec_vector,
    iter_cst_nodes,
    iter_local_cst_nodes,
    node_span,
    node_text,
    scan_ts_statement_node,
    unquote_cst_string,
)
from jezz.codes.polyglot_ir import GuardedTsNode
from jezz.codes.polyglot_manifests import (
    TS_BANNED_EXEC_SINKS,
    TS_BANNED_NEW_CTORS,
    TS_RAW_FS_SINKS,
    TS_SHELL_OPT_SINKS,
    TS_SHELL_TRUE_RE,
    TS_WRAPPER_EXPR_TYPES,
    TsExecEnv,
    canonical_ts_expr,
    canonical_ts_from_maps,
    collect_ts_alias_and_str_env,
    collect_ts_ambiguous_vars,
    extract_ts_index_prop,
    resolve_ts_str_token,
)
from jezz.guards import IdentifierStr, LoopBudget, jezz_callable

__all__ = ["TS_RAW_FS_SINKS", "TS_SCOPE_BOUNDARIES", "scan_typescript_cst_hazards"]

TS_SCOPE_BOUNDARIES: Final[frozenset[str]] = frozenset(
    [
        "function_declaration",
        "method_definition",
        "arrow_function",
        "function_expression",
        "generator_function_declaration",
        "class_declaration",
        "abstract_class_declaration",
    ]
)
_TS_SQL_METHODS: Final[frozenset[str]] = frozenset({"query", "execute", "raw", "exec"})
_TS_UNANCHORED_PATH_CALLS: Final[frozenset[str]] = frozenset({"path.resolve", "path.normalize"})

type _TsHazardScanner = Callable[[str, ts.Node, bool], list[RawDiscrepancy]]


def _expand_ts_array_items(
    items: Sequence[ts.Node],
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    arr_lists: Mapping[str, Sequence[str | None]],
    remaining_depth: int,
) -> list[str | None]:
    out: list[str | None] = []
    for item in items[:64]:
        if item.type == "spread_element" and item.named_children:
            sub = _eval_ts_array_expr(
                item.named_children[0],
                aliases,
                str_consts,
                arr_lists,
                remaining_depth=remaining_depth - 1,
            )
            out.extend(sub if sub is not None else [None])
            continue
        out.append(resolve_ts_str_token(item, aliases, str_consts))
    return out[:64]


def _eval_ts_array_call(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    arr_lists: Mapping[str, Sequence[str | None]],
    remaining_depth: int,
) -> list[str | None] | None:
    fn = node.child_by_field_name("function")
    c_args = node.child_by_field_name("arguments")
    if fn is None or c_args is None:
        return None
    if node_text(fn).strip() == "Array.of":
        return _expand_ts_array_items(
            c_args.named_children, aliases, str_consts, arr_lists, remaining_depth
        )
    if fn.type != "member_expression":
        return None
    prop = fn.child_by_field_name("property")
    p_txt = node_text(prop).strip() if prop is not None else ""
    if p_txt not in {"concat", "slice"}:
        return None
    base = _eval_ts_array_expr(
        fn.child_by_field_name("object"),
        aliases,
        str_consts,
        arr_lists,
        remaining_depth=remaining_depth - 1,
    )
    if base is None:
        return None
    if p_txt == "slice":
        return list(base) if not c_args.named_children else None
    out = list(base)
    for arg in c_args.named_children[:32]:
        sub = _eval_ts_array_expr(
            arg, aliases, str_consts, arr_lists, remaining_depth=remaining_depth - 1
        )
        out.extend(sub if sub is not None else [resolve_ts_str_token(arg, aliases, str_consts)])
    return out[:64]


def _eval_ts_array_expr(
    node: ts.Node | None,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    arr_lists: Mapping[str, Sequence[str | None]],
    *,
    remaining_depth: int = 6,
) -> list[str | None] | None:
    if node is None or remaining_depth <= 0:
        return None
    if node.type in TS_WRAPPER_EXPR_TYPES and node.named_children:
        return _eval_ts_array_expr(
            node.named_children[0],
            aliases,
            str_consts,
            arr_lists,
            remaining_depth=remaining_depth - 1,
        )
    if node.type == "array":
        return _expand_ts_array_items(
            node.named_children, aliases, str_consts, arr_lists, remaining_depth
        )
    if node.type == "identifier":
        ident = node_text(node).strip()
        return list(arr_lists[ident][:64]) if ident in arr_lists else None
    if node.type == "new_expression":
        ctor = node.child_by_field_name("constructor")
        args = node.child_by_field_name("arguments")
        is_empty = (
            ctor is not None
            and node_text(ctor).strip() == "Array"
            and not (args and args.named_children)
        )
        return [] if is_empty else None
    if node.type == "call_expression":
        return _eval_ts_array_call(node, aliases, str_consts, arr_lists, remaining_depth)
    return None


def _apply_ts_ident_rebind(
    lhs_id: str,
    right: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    arr_lists: dict[str, list[str | None]],
) -> None:
    if lhs_id in arr_lists:
        arr_lists[lhs_id] = [None]
        return
    arr_elts = _eval_ts_array_expr(right, aliases, str_consts, arr_lists)
    if arr_elts is not None:
        arr_lists[lhs_id] = arr_elts


def _apply_ts_assign_mut(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    arr_lists: dict[str, list[str | None]],
    shell_opts: set[str],
) -> None:
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if left is None or right is None:
        return
    if left.type == "identifier":
        _apply_ts_ident_rebind(node_text(left).strip(), right, aliases, str_consts, arr_lists)
        return
    if left.type not in {"member_expression", "subscript_expression"}:
        return
    obj_n = left.child_by_field_name("object")
    if obj_n is None or obj_n.type != "identifier":
        return
    obj_id = node_text(obj_n).strip()
    prop = (
        node_text(p).strip()
        if left.type == "member_expression" and (p := left.child_by_field_name("property"))
        else extract_ts_index_prop(left.child_by_field_name("index"), str_consts)
    )
    is_truthy = node_text(right).strip() not in {"false", "undefined", "0", '""', "''", "null"}
    if prop == "shell" and is_truthy:
        shell_opts.add(obj_id)
        return
    if left.type == "subscript_expression":
        arr_lists.pop(obj_id, None)


def _arg_has_ts_shell_opt(arg: ts.Node, shell_opts: set[str]) -> bool:
    if TS_SHELL_TRUE_RE.search(node_text(arg)) is not None:
        return True
    return arg.type == "identifier" and node_text(arg).strip() in shell_opts


def _apply_ts_arr_method(
    obj_id: str,
    prop: str,
    named: Sequence[ts.Node],
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    arr_lists: dict[str, list[str | None]],
) -> None:
    if obj_id not in arr_lists:
        return
    if prop in {"push", "unshift"}:
        added = _expand_ts_array_items(named, aliases, str_consts, arr_lists, 4)
        arr_lists[obj_id] = (
            [*arr_lists[obj_id], *added] if prop == "push" else [*added, *arr_lists[obj_id]]
        )[:64]
        return
    if prop in {"splice", "reverse", "sort", "copyWithin", "fill", "pop", "shift"}:
        arr_lists.pop(obj_id, None)


def _apply_ts_call_mut(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    arr_lists: dict[str, list[str | None]],
    shell_opts: set[str],
) -> None:
    fn = node.child_by_field_name("function")
    c_args = node.child_by_field_name("arguments")
    if fn is None or c_args is None or not c_args.named_children:
        return
    named = c_args.named_children
    if canonical_ts_from_maps(fn, aliases, str_consts) == "Object.assign" and (
        named[0].type == "identifier"
    ):
        if any(_arg_has_ts_shell_opt(a, shell_opts) for a in named[1:]):
            shell_opts.add(node_text(named[0]).strip())
        return
    if fn.type != "member_expression":
        return
    obj_n = fn.child_by_field_name("object")
    prop_n = fn.child_by_field_name("property")
    obj_id = node_text(obj_n).strip() if (obj_n and obj_n.type == "identifier") else ""
    prop = node_text(prop_n).strip() if prop_n is not None else ""
    _apply_ts_arr_method(obj_id, prop, named, aliases, str_consts, arr_lists)


@dataclass
class _TsPass2State:
    arr_lists: dict[str, list[str | None]]
    shell_opts: set[str]
    safe_opts: set[str]
    timed_opts: set[str]
    signal_opts: set[str]
    promisified: set[str]
    falsy_vars: frozenset[str]
    bad_timeout_vars: frozenset[str]


def _is_computed_truthy_pair(ch: ts.Node) -> bool:
    k_n = ch.child_by_field_name("key")
    v_n = ch.child_by_field_name("value")
    v_txt = node_text(v_n).strip() if v_n is not None else ""
    return (
        k_n is not None
        and k_n.type == "computed_property_name"
        and v_txt not in {"false", "0", '""', "''", "undefined", "null"}
    )


def _ts_obj_has_shell_opt(obj_node: ts.Node, falsy_vars: AbstractSet[str]) -> bool:
    if TS_SHELL_TRUE_RE.search(node_text(obj_node)) is not None:
        return True
    for ch in obj_node.named_children:
        if ch.type == "shorthand_property_identifier" and node_text(ch).strip() == "shell":
            return "shell" not in falsy_vars
        if ch.type == "pair" and _is_computed_truthy_pair(ch):
            return True
    return False


def _is_bad_ts_timeout_text(v_txt: str) -> bool:
    return (
        not v_txt
        or v_txt.startswith("-")
        or v_txt
        in {
            "undefined",
            "null",
            "0",
            "0.0",
            "0n",
            "NaN",
            "Infinity",
            "Number.POSITIVE_INFINITY",
            "Number.NEGATIVE_INFINITY",
            "Number.NaN",
        }
    )


def _is_valid_timeout_pair(ch: ts.Node, bad_timeout_vars: AbstractSet[str]) -> bool:
    k_n = ch.child_by_field_name("key")
    v_n = ch.child_by_field_name("value")
    k_txt = unquote_cst_string(node_text(k_n)).strip() if k_n is not None else ""
    v_txt = node_text(v_n).strip() if v_n is not None else ""
    return (
        k_txt == "timeout" and not _is_bad_ts_timeout_text(v_txt) and v_txt not in bad_timeout_vars
    )


def _ts_obj_has_valid_timeout(obj_node: ts.Node, bad_timeout_vars: AbstractSet[str]) -> bool:
    return any(
        (
            ch.type == "shorthand_property_identifier"
            and node_text(ch).strip() == "timeout"
            and "timeout" not in bad_timeout_vars
        )
        or (ch.type == "pair" and _is_valid_timeout_pair(ch, bad_timeout_vars))
        for ch in obj_node.named_children
    )


def _step_ts_falsy_regex_decl(
    node: ts.Node,
    falsy: set[str],
    bad_t: set[str],
    regex_v: set[str],
) -> None:
    n_n = node.child_by_field_name("name")
    v_n = node.child_by_field_name("value")
    if n_n is None or v_n is None or n_n.type != "identifier":
        return
    lhs = node_text(n_n).strip()
    v_txt = node_text(v_n).strip()
    if v_n.type == "regex" or v_txt.startswith(("new RegExp(", "RegExp(")):
        regex_v.add(lhs)
    if v_txt in {"false", "0", '""', "''", "null", "undefined"}:
        falsy.add(lhs)
    if _is_bad_ts_timeout_text(v_txt):
        bad_t.add(lhs)


def _collect_ts_falsy_and_regex_vars(
    cst_nodes: Sequence[ts.Node],
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    falsy: set[str] = set()
    bad_t: set[str] = set()
    reassigned: set[str] = set()
    regex_v: set[str] = set()
    for node in cst_nodes:
        if node.type == "assignment_expression":
            left = node.child_by_field_name("left")
            if left is not None and left.type == "identifier":
                reassigned.add(node_text(left).strip())
        if node.type == "variable_declarator":
            _step_ts_falsy_regex_decl(node, falsy, bad_t, regex_v)
    return frozenset(falsy - reassigned), frozenset(bad_t | reassigned), frozenset(regex_v)


def _classify_ts_obj_decl(lhs: str, v_node: ts.Node, v_txt: str, st: _TsPass2State) -> None:
    has_shell = _ts_obj_has_shell_opt(v_node, st.falsy_vars) or any(
        c.type == "spread_element"
        and c.named_children
        and node_text(c.named_children[0]).strip() in st.shell_opts
        for c in v_node.named_children
    )
    has_bad_spread = any(
        c.type == "spread_element"
        and (not c.named_children or node_text(c.named_children[0]).strip() not in st.safe_opts)
        for c in v_node.named_children
    )
    if has_shell:
        st.shell_opts.add(lhs)
    elif not has_bad_spread:
        st.safe_opts.add(lhs)
    if _ts_obj_has_valid_timeout(v_node, st.bad_timeout_vars):
        st.timed_opts.add(lhs)
    if "signal" in v_txt or "AbortSignal" in v_txt:
        st.signal_opts.add(lhs)


def _record_ts_decl_pass2(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    st: _TsPass2State,
) -> None:
    n_node = node.child_by_field_name("name")
    v_node = node.child_by_field_name("value")
    if n_node is None or v_node is None or n_node.type != "identifier":
        return
    lhs = node_text(n_node).strip()
    v_txt = node_text(v_node).strip()
    if v_node.type == "call_expression" and "promisify" in v_txt:
        st.promisified.add(lhs)
    arr_elts = _eval_ts_array_expr(v_node, aliases, str_consts, st.arr_lists)
    if arr_elts is not None:
        st.arr_lists[lhs] = arr_elts
        return
    if v_node.type == "object":
        _classify_ts_obj_decl(lhs, v_node, v_txt, st)


def _step_ts_pass2_node(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    st: _TsPass2State,
) -> None:
    if node.type == "variable_declarator":
        _record_ts_decl_pass2(node, aliases, str_consts, st)
        return
    if node.type == "assignment_expression":
        _apply_ts_assign_mut(node, aliases, str_consts, st.arr_lists, st.shell_opts)
        return
    if node.type == "call_expression":
        _apply_ts_call_mut(node, aliases, str_consts, st.arr_lists, st.shell_opts)


def _collect_ts_exec_env(root: GuardedTsNode) -> TsExecEnv:
    aliases, str_consts, cst_nodes = collect_ts_alias_and_str_env(root)
    falsy_vars, bad_t_vars, regex_vars = _collect_ts_falsy_and_regex_vars(cst_nodes)
    st = _TsPass2State(
        arr_lists={},
        shell_opts=set(),
        safe_opts=set(),
        timed_opts=set(),
        signal_opts=set(),
        promisified=set(),
        falsy_vars=falsy_vars,
        bad_timeout_vars=bad_t_vars,
    )
    for node in cst_nodes:
        _step_ts_pass2_node(node, aliases, str_consts, st)
    for k in collect_ts_ambiguous_vars(cst_nodes):
        st.arr_lists.pop(k, None)
    return TsExecEnv(
        aliases=aliases,
        str_consts=str_consts,
        arr_consts=MappingProxyType({k: tuple(v) for k, v in st.arr_lists.items()}),
        shell_opt_vars=frozenset(st.shell_opts),
        timed_opt_vars=frozenset(st.timed_opts),
        signal_opt_vars=frozenset(st.signal_opts),
        promisified_vars=frozenset(st.promisified),
        falsy_vars=falsy_vars,
        bad_timeout_vars=bad_t_vars,
        regex_vars=regex_vars,
        safe_opt_vars=frozenset(st.safe_opts - st.shell_opts),
    )


def _has_unsafe_ts_opt_arg(arg: ts.Node, env: TsExecEnv) -> bool:
    if arg.type == "object":
        return _ts_obj_has_shell_opt(arg, env.falsy_vars) or any(
            c.type == "spread_element"
            and (
                not c.named_children
                or node_text(c.named_children[0]).strip() not in env.safe_opt_vars
            )
            for c in arg.named_children
        )
    if arg.type in {"arrow_function", "function_expression", "undefined", "null"}:
        return False
    return not (
        arg.type == "identifier"
        and node_text(arg).strip() in (env.safe_opt_vars | {"undefined", "null"})
    )


def _eval_ts_spawn_argv(named: Sequence[ts.Node], callee: str, env: TsExecEnv) -> bool:
    if callee in {"fork", "child_process.fork"}:
        return has_shell_exec_vector(
            ["node", resolve_ts_str_token(named[0], env.aliases, env.str_consts)]
        )
    if callee in {"Bun.spawn", "Bun.spawnSync"}:
        first_arr = _eval_ts_array_expr(named[0], env.aliases, env.str_consts, env.arr_consts)
        return True if first_arr is None else has_shell_exec_vector(first_arr)
    prog_tok = resolve_ts_str_token(named[0], env.aliases, env.str_consts)
    if len(named) < 2 or not _has_unsafe_ts_opt_arg(named[1], env):
        return has_shell_exec_vector([prog_tok])
    evaluated = _eval_ts_array_expr(named[1], env.aliases, env.str_consts, env.arr_consts)
    return True if evaluated is None else has_shell_exec_vector([prog_tok, *evaluated])


def _has_ts_shell_opt_or_argv(
    args_node: ts.Node | None,
    args_txt: str,
    env: TsExecEnv,
    *,
    callee: str = "",
    is_test: bool = False,
) -> bool:
    if TS_SHELL_TRUE_RE.search(args_txt) is not None:
        return True
    if args_node is None or not args_node.named_children:
        return not is_test
    named = args_node.named_children
    if any(
        arg.type == "object" and _ts_obj_has_shell_opt(arg, env.falsy_vars) for arg in named[1:]
    ):
        return True
    if env.shell_opt_vars and any(
        sub.type == "identifier" and node_text(sub).strip() in env.shell_opt_vars
        for arg in named[1:]
        for sub in iter_cst_nodes(arg)
    ):
        return True
    if is_test:
        return False
    if any(_has_unsafe_ts_opt_arg(a, env) for a in named[2:]):
        return True
    return _eval_ts_spawn_argv(named, callee, env)


def _type_node_has_any(type_node: ts.Node | None) -> bool:
    if type_node is None:
        return False
    return any(
        sub.type == "predefined_type" and node_text(sub).strip() == "any"
        for sub in iter_cst_nodes(type_node)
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


def _first_named_arg(args_node: ts.Node | None) -> ts.Node | None:
    return args_node.named_children[0] if (args_node and args_node.named_children) else None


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


def _is_ts_regex_exec_call(call: ts.Node, env: TsExecEnv) -> bool:
    fn = call.child_by_field_name("function")
    if fn is None or fn.type != "member_expression":
        return False
    prop = fn.child_by_field_name("property")
    obj = fn.child_by_field_name("object")
    if prop is None or obj is None or node_text(prop).strip() != "exec":
        return False
    obj_txt = node_text(obj).strip()
    return (
        obj.type == "regex"
        or obj_txt in env.regex_vars
        or obj_txt.startswith(("new RegExp(", "RegExp("))
    )


def _has_ts_proc_timeout(args_node: ts.Node | None, env: TsExecEnv) -> bool:
    if args_node is None:
        return False
    for arg in args_node.named_children[1:]:
        if arg.type == "object" and _ts_obj_has_valid_timeout(arg, env.bad_timeout_vars):
            return True
        if arg.type == "identifier" and node_text(arg).strip() in env.timed_opt_vars:
            return True
    return False


def _is_ts_dyn_import_or_timer_eval(
    call: ts.Node,
    callee: str,
    first_arg: ts.Node | None,
    env: TsExecEnv,
    is_test: bool,
) -> bool:
    if is_test or first_arg is None:
        return False
    fn_node = call.child_by_field_name("function")
    raw_fn = node_text(fn_node).strip() if fn_node is not None else ""
    if raw_fn in {"import", "require"}:
        return resolve_ts_str_token(first_arg, env.aliases, env.str_consts) is None
    if callee in {"setTimeout", "setInterval", "setImmediate"}:
        return first_arg.type in {"string", "template_string"} or (
            first_arg.type == "identifier" and node_text(first_arg).strip() in env.str_consts
        )
    return False


def _check_ts_sql_or_exec_call(
    span: SourceSpan,
    call: ts.Node,
    callee: str,
    env: TsExecEnv,
    is_test: bool,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    args_node = call.child_by_field_name("arguments")
    args_txt = node_text(args_node) if args_node is not None else "()"
    first_arg = _first_named_arg(args_node)
    if (
        callee in TS_BANNED_EXEC_SINKS
        or (not is_test and callee.endswith(".constructor"))
        or _is_ts_dyn_import_or_timer_eval(call, callee, first_arg, env, is_test)
    ):
        out.append(
            RawDiscrepancy(
                code_id="JBC-SEC-001",
                location=span,
                message=f"Prohibited dynamic execution or shell sink '{callee or 'import'}()'.",
                remediation="Use structured parsers or argument-array execFile/spawn.",
            )
        )
    elif callee in TS_SHELL_OPT_SINKS and _has_ts_shell_opt_or_argv(
        args_node, args_txt, env, callee=callee, is_test=is_test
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
        callee not in TS_BANNED_EXEC_SINKS
        and tail in _TS_SQL_METHODS
        and not _is_ts_regex_exec_call(call, env)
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


def _has_ts_fetch_signal(args_node: ts.Node | None, args_txt: str, env: TsExecEnv) -> bool:
    if "signal" in args_txt or "AbortSignal" in args_txt:
        return True
    if args_node is None:
        return False
    return any(
        arg.type == "identifier" and node_text(arg).strip() in env.signal_opt_vars
        for arg in args_node.named_children[1:]
    )


def _is_ts_sync_or_prom_call(call: ts.Node, callee: str, env: TsExecEnv) -> bool:
    if callee in {
        "execSync",
        "spawnSync",
        "execFileSync",
        "Bun.spawnSync",
        "child_process.execSync",
        "child_process.spawnSync",
        "child_process.execFileSync",
    }:
        return True
    fn_node = call.child_by_field_name("function")
    return fn_node is not None and node_text(fn_node).strip() in env.promisified_vars


def _check_ts_io_and_fetch_call(
    span: SourceSpan,
    call: ts.Node,
    callee: str,
    args_node: ts.Node | None,
    env: TsExecEnv,
    is_test: bool,
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    args_txt = node_text(args_node) if args_node is not None else "()"
    first_arg = _first_named_arg(args_node)
    raw_arg_types = {"string", "template_string", "identifier", "binary_expression"}
    if callee == "fetch":
        if not _has_ts_fetch_signal(args_node, args_txt, env):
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
    if _is_ts_sync_or_prom_call(call, callee, env) and not _has_ts_proc_timeout(args_node, env):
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
    span: SourceSpan, call: ts.Node, callee: str, first_arg: ts.Node | None, is_test: bool
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if not is_test and callee == "JSON.parse":
        p_n = call.parent
        ctx_n = p_n.parent if (p_n and p_n.type == "arguments" and p_n.parent) else p_n
        p_txt = node_text(ctx_n) if ctx_n is not None else ""
        if ".parse(" not in p_txt.replace("JSON.parse(", "") and ".safeParse(" not in p_txt:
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
        and first_arg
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


def _ts_disc(cid: str, span: SourceSpan, msg: str, rem: str) -> RawDiscrepancy:
    return RawDiscrepancy(code_id=cid, location=span, message=msg, remediation=rem)


def _check_ts_obs_vrf_call(
    span: SourceSpan, callee: str, first_arg: ts.Node | None, is_test: bool
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if not is_test and callee in {"console.log", "console.debug", "console.info"}:
        msg = f"Unstructured '{callee}()' call in production TypeScript module."
        rem = "Emit structured telemetry records or return typed domain values."
        out.append(_ts_disc("JBC-OBS-001", span, msg, rem))
    if callee == "Math.random":
        msg = "Unseeded 'Math.random()' compromises determinism and security."
        rem = "Inject a seeded PRNG or use crypto.getRandomValues / randomBytes."
        out.append(_ts_disc("JBC-OBS-003", span, msg, rem))
    if callee in {"it.skip", "test.skip", "describe.skip"}:
        msg = f"Skipped test '{callee}()' bypasses dynamic verification."
        out.append(_ts_disc("JBC-VRF-004", span, msg, "Remove .skip or register a CodeVariance."))
    if callee.endswith(".catch") and first_arg is not None:
        cb_body = first_arg.child_by_field_name("body")
        if cb_body is not None and cb_body.type == "statement_block" and not cb_body.named_children:
            msg = "Promise '.catch(() => {})' silently swallows rejected fault."
            out.append(_ts_disc("JBC-FLT-001", span, msg, "Handle rejection or propagate Error."))
    return out


def _extract_deno_args_prop(obj_node: ts.Node, env: TsExecEnv) -> Sequence[str | None]:
    for ch in obj_node.named_children:
        if ch.type != "pair":
            continue
        k_n, v_n = ch.child_by_field_name("key"), ch.child_by_field_name("value")
        if k_n is not None and unquote_cst_string(node_text(k_n)).strip() == "args":
            ev = _eval_ts_array_expr(v_n, env.aliases, env.str_consts, env.arr_consts)
            return ev if ev is not None else (None,)
    return ()


def _is_deno_cmd_shell(node: ts.Node, env: TsExecEnv) -> bool:
    args_n = node.child_by_field_name("arguments")
    if args_n is None or not args_n.named_children:
        return True
    named = args_n.named_children
    prog = resolve_ts_str_token(named[0], env.aliases, env.str_consts)
    arg_toks = (
        ()
        if len(named) < 2
        else (_extract_deno_args_prop(named[1], env) if named[1].type == "object" else (None,))
    )
    return has_shell_exec_vector([prog, *arg_toks])


def _check_ts_new_node(file_path: str, node: ts.Node, env: TsExecEnv) -> list[RawDiscrepancy]:
    ctor = canonical_ts_expr(node.child_by_field_name("constructor"), env)
    if ctor == "Deno.Command" and _is_deno_cmd_shell(node, env):
        msg = "Process constructor 'new Deno.Command()' invokes shell '-c'."
        rem = "Pass discrete non-shell binary arguments to Deno.Command."
        return [_ts_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]
    if ctor not in TS_BANNED_NEW_CTORS:
        return []
    msg = f"Prohibited dynamic code compilation constructor 'new {ctor}()'."
    rem = "Eliminate dynamic code compilation in favor of static dispatch."
    return [_ts_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


_TS_ALL_SINK_REFS: Final[frozenset[str]] = (
    TS_BANNED_EXEC_SINKS | TS_SHELL_OPT_SINKS | TS_BANNED_NEW_CTORS
)
_TS_SKIP_REF_PARENTS: Final[frozenset[str]] = frozenset(
    {"import_specifier", "import_clause", "namespace_import", "export_specifier"}
) | frozenset({"pair_pattern", "object_pattern", "array_pattern"})


def _is_ts_non_callee_pos(node: ts.Node) -> bool:
    p = node.parent
    if p is None or p.type in _TS_SKIP_REF_PARENTS:
        return False
    if p.type == "member_expression" and p.child_by_field_name("object") == node:
        return False
    if p.type == "call_expression" and p.child_by_field_name("function") == node:
        return False
    if p.type == "new_expression" and p.child_by_field_name("constructor") == node:
        return False
    if p.type == "variable_declarator" and p.child_by_field_name("name") == node:
        return False
    if p.type == "assignment_expression" and p.child_by_field_name("left") == node:
        return False
    return not (p.type == "pair" and p.child_by_field_name("key") == node)


def _check_ts_sink_ref_node(file_path: str, node: ts.Node, env: TsExecEnv) -> list[RawDiscrepancy]:
    if not _is_ts_non_callee_pos(node):
        return []
    resolved = canonical_ts_expr(node, env)
    if resolved not in _TS_ALL_SINK_REFS:
        return []
    msg = f"Sink '{resolved}' passed or bound as a first-class callable."
    rem = "Invoke safe argument arrays directly rather than passing sink callables."
    return [_ts_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


def _check_ts_call_node(
    file_path: str, call: ts.Node, is_test: bool, env: TsExecEnv
) -> list[RawDiscrepancy]:
    callee = canonical_ts_expr(call.child_by_field_name("function"), env)
    args_node = call.child_by_field_name("arguments")
    first_arg = _first_named_arg(args_node)
    span = node_span(file_path, call)
    return [
        *_check_ts_sql_or_exec_call(span, call, callee, env, is_test),
        *_check_ts_io_and_fetch_call(span, call, callee, args_node, env, is_test),
        *_check_ts_json_or_path_call(span, call, callee, first_arg, is_test),
        *_check_ts_obs_vrf_call(span, callee, first_arg, is_test),
    ]


_TS_NODE_SCANNERS: Final[Mapping[str, _TsHazardScanner]] = MappingProxyType(
    {
        "catch_clause": _check_ts_catch_node,
        "as_expression": _check_ts_as_node,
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
        if node.type in {"identifier", "member_expression"}:
            out.extend(_check_ts_sink_ref_node(file_path, node, env))
        scanner = _TS_NODE_SCANNERS.get(node.type)
        if scanner is not None:
            out.extend(scanner(file_path, node, is_test))
            continue
        out.extend(scan_ts_statement_node(file_path, node, is_test=is_test))
    return out
