"""Go (.go) CST hazard scanners for JBC Edition 1.3 inspection."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import tree_sitter as ts

from jezz.codes.ast_utils import RawDiscrepancy, SourceSpan
from jezz.codes.polyglot_cst import (
    GO_DOT_IMPORT_EXPORTS,
    GO_EXEC_ARGV_CALLS,
    GO_TRACKED_PKGS,
    check_go_test_tautology_if,
    extract_env_kv_prefix,
    has_shell_exec_vector,
    is_sensitive_identifier,
    iter_cst_nodes,
    iter_local_cst_nodes,
    node_span,
    node_text,
    unquote_cst_string,
)
from jezz.codes.polyglot_cst import GO_RAW_FS_CALLS as GO_RAW_FS_CALLS
from jezz.codes.polyglot_ir import GuardedTsNode
from jezz.guards import IdentifierStr, LoopBudget, jezz_callable

GO_SCOPE_BOUNDARIES: Final[frozenset[str]] = frozenset(
    {"function_declaration", "method_declaration", "func_literal"}
)
_GO_ENV_GETTERS: Final[frozenset[str]] = frozenset({"os.Getenv", "os.LookupEnv", "syscall.Getenv"})
_GO_CLOSE_REQUIRED_CALLS: Final[frozenset[str]] = frozenset({"os.Open", "os.Create", "sql.Open"})
_GO_UNBOUNDED_READ_CALLS: Final[frozenset[str]] = frozenset(
    {"io.ReadAll", "ioutil.ReadAll", "os.ReadFile"}
)

type _GoNodeScanner = Callable[[str, ts.Node, bool], list[RawDiscrepancy]]


def _go_callee_name(call_node: ts.Node) -> str:
    fn = call_node.child_by_field_name("function")
    if fn is None:
        return ""
    return re.sub(r"\s+", "", node_text(fn))[:256]


def _resolve_go_alias_str(raw: str, aliases: Mapping[str, str]) -> str:
    if not raw:
        return ""
    head, dot, tail = raw.partition(".")
    mapped = aliases.get(head)
    if mapped is None:
        return raw
    return f"{mapped}.{tail}" if dot else mapped


def _record_go_import_spec(node: ts.Node, aliases: dict[str, str]) -> None:
    path_node = node.child_by_field_name("path")
    if path_node is None:
        return
    pkg_canon = GO_TRACKED_PKGS.get(unquote_cst_string(node_text(path_node)).strip())
    if pkg_canon is None:
        return
    name_node = node.child_by_field_name("name")
    alias = node_text(name_node).strip() if name_node is not None else ""
    if alias == ".":
        for sym in GO_DOT_IMPORT_EXPORTS.get(pkg_canon, ()):
            aliases[sym] = f"{pkg_canon}.{sym}"
    elif alias and alias != "_":
        aliases[alias] = pkg_canon


def _extract_go_spec_str_pair(spec: ts.Node) -> tuple[str, str] | None:
    n_node = spec.child_by_field_name("name")
    v_node = spec.child_by_field_name("value")
    if n_node is None or v_node is None or len(v_node.named_children) != 1:
        return None
    rhs = v_node.named_children[0]
    if rhs.type not in {"interpreted_string_literal", "raw_string_literal"}:
        return None
    lhs = node_text(n_node).strip()
    return (lhs, unquote_cst_string(node_text(rhs))) if lhs else None


@dataclass(frozen=True)
class _GoExecEnv:
    aliases: Mapping[str, str]
    str_consts: Mapping[str, str]
    slice_consts: Mapping[str, tuple[str | None, ...]]
    cmd_paths: Mapping[str, str | None] = MappingProxyType({})
    unbounded_ctx_vars: frozenset[str] = frozenset()
    raw_cmd_vars: frozenset[str] = frozenset()


def _unwrap_go_lit_elem(node: ts.Node) -> ts.Node:
    if node.type == "literal_element" and len(node.named_children) == 1:
        return node.named_children[0]
    return node


def _resolve_go_env_call(
    call_node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str | None:
    if remaining_depth <= 0:
        return None
    callee = _resolve_go_alias_str(_go_callee_name(call_node), aliases)
    args = call_node.child_by_field_name("arguments")
    if callee == "fmt.Sprintf" and args and args.named_children:
        fmt_str = _resolve_go_str_arg(
            args.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
        return extract_env_kv_prefix(fmt_str) if fmt_str is not None else None
    if callee not in _GO_ENV_GETTERS or args is None or not args.named_children:
        return None
    key = _resolve_go_str_arg(
        args.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
    )
    return "$shell" if (key or "").upper() in {"SHELL", "COMSPEC"} else None


def _resolve_go_binary_concat(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    remaining_depth: int,
) -> str | None:
    if "+" not in node_text(node):
        return None
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if left is None or right is None:
        return None
    l_s = _resolve_go_str_arg(left, aliases, str_consts, remaining_depth=remaining_depth - 1)
    r_s = _resolve_go_str_arg(right, aliases, str_consts, remaining_depth=remaining_depth - 1)
    return f"{l_s}{r_s}"[:256] if (l_s is not None and r_s is not None) else None


def _resolve_go_str_arg(
    arg_node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    *,
    remaining_depth: int = 6,
) -> str | None:
    if remaining_depth <= 0:
        return None
    inner = _unwrap_go_lit_elem(arg_node)
    if inner.type == "parenthesized_expression" and inner.named_children:
        return _resolve_go_str_arg(
            inner.named_children[0], aliases, str_consts, remaining_depth=remaining_depth - 1
        )
    if inner.type in {"interpreted_string_literal", "raw_string_literal"}:
        return unquote_cst_string(node_text(inner))[:256]
    if inner.type == "identifier":
        return str_consts.get(node_text(inner).strip())
    if inner.type == "call_expression":
        return _resolve_go_env_call(inner, aliases, str_consts, remaining_depth - 1)
    if inner.type == "binary_expression":
        return _resolve_go_binary_concat(inner, aliases, str_consts, remaining_depth)
    return None


def _extract_go_composite_slice_tokens(
    comp_node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
) -> list[str | None]:
    body = comp_node.child_by_field_name("body")
    if body is None:
        return []
    return [_resolve_go_str_arg(c, aliases, str_consts) for c in body.named_children[:64]]


def _eval_go_append_call(
    args: Sequence[ts.Node],
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    slice_lists: Mapping[str, Sequence[str | None]],
    remaining_depth: int,
) -> list[str | None]:
    base = _eval_go_slice_expr(
        args[0], aliases, str_consts, slice_lists, remaining_depth=remaining_depth - 1
    )
    out: list[str | None] = list(base) if base is not None else [None]
    for extra in args[1:64]:
        if extra.type == "variadic_argument" and extra.named_children:
            sub = _eval_go_slice_expr(
                extra.named_children[0],
                aliases,
                str_consts,
                slice_lists,
                remaining_depth=remaining_depth - 1,
            )
            out.extend(sub if sub is not None else [None])
            continue
        out.append(_resolve_go_str_arg(extra, aliases, str_consts))
    return out[:64]


def _eval_go_slice_expr(
    expr: ts.Node | None,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    slice_lists: Mapping[str, Sequence[str | None]],
    *,
    remaining_depth: int = 6,
) -> list[str | None] | None:
    if expr is None or remaining_depth <= 0:
        return None
    inner = _unwrap_go_lit_elem(expr)
    if inner.type == "nil":
        return []
    if inner.type == "composite_literal":
        return _extract_go_composite_slice_tokens(inner, aliases, str_consts)
    if inner.type == "identifier":
        ident = node_text(inner).strip()
        return list(slice_lists[ident][:64]) if ident in slice_lists else None
    if inner.type != "call_expression":
        return None
    fn_name = _go_callee_name(inner)
    args_node = inner.child_by_field_name("arguments")
    args = args_node.named_children if args_node is not None else []
    if fn_name == "make" and args and args[0].type == "slice_type":
        return []
    if fn_name == "append" and args:
        return _eval_go_append_call(args, aliases, str_consts, slice_lists, remaining_depth)
    return None


def _extract_go_assign_lhs_rhs(node: ts.Node) -> tuple[str, ts.Node] | None:
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if left is None or right is None or not left.named_children or len(right.named_children) != 1:
        return None
    lhs_node = left.named_children[0]
    if lhs_node.type != "identifier":
        return None
    return node_text(lhs_node).strip(), right.named_children[0]


def _record_go_assign_pass1(
    node: ts.Node,
    str_consts: dict[str, str],
    expr_assigns: list[tuple[str, ts.Node]],
    rebinds: list[tuple[str, str]],
) -> None:
    pair = _extract_go_assign_lhs_rhs(node)
    if pair is None:
        return
    lhs, rhs_node = pair
    if rhs_node.type in {"interpreted_string_literal", "raw_string_literal"}:
        str_consts[lhs] = unquote_cst_string(node_text(rhs_node))[:256]
        return
    expr_assigns.append((lhs, rhs_node))
    if rhs_node.type in {"identifier", "selector_expression"}:
        rebinds.append((lhs, re.sub(r"\s+", "", node_text(rhs_node))[:256]))


def _step_go_alias_rebind(
    lhs: str,
    rhs: str,
    tracked_heads: frozenset[str],
    aliases: dict[str, str],
    str_consts: dict[str, str],
) -> None:
    if rhs in str_consts and lhs not in str_consts:
        str_consts[lhs] = str_consts[rhs]
        return
    resolved = _resolve_go_alias_str(rhs, aliases)
    if lhs != resolved and resolved.partition(".")[0] in tracked_heads:
        aliases[lhs] = resolved


def _propagate_go_rebinds(
    rebinds: Sequence[tuple[str, str]],
    expr_assigns: Sequence[tuple[str, ts.Node]],
    aliases: dict[str, str],
    str_consts: dict[str, str],
) -> None:
    tracked_heads = frozenset(GO_TRACKED_PKGS.values())
    for _ in range(3):
        for lhs, rhs in rebinds:
            _step_go_alias_rebind(lhs, rhs, tracked_heads, aliases, str_consts)
        for lhs, rhs_node in expr_assigns:
            s_val = _resolve_go_str_arg(rhs_node, aliases, str_consts)
            if s_val is not None and lhs not in str_consts:
                str_consts[lhs] = s_val


def _apply_go_var_spec_slice(
    spec: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    slice_lists: dict[str, list[str | None]],
) -> None:
    n_node = spec.child_by_field_name("name")
    if n_node is None:
        return
    lhs = node_text(n_node).strip()
    v_node = spec.child_by_field_name("value")
    t_node = spec.child_by_field_name("type")
    if v_node is None and t_node is not None and t_node.type == "slice_type":
        slice_lists[lhs] = []
        return
    if v_node is not None and len(v_node.named_children) == 1:
        elts = _eval_go_slice_expr(v_node.named_children[0], aliases, str_consts, slice_lists)
        if elts is not None:
            slice_lists[lhs] = elts


def _step_go_pass1_node(
    node: ts.Node,
    aliases: dict[str, str],
    str_consts: dict[str, str],
    expr_assigns: list[tuple[str, ts.Node]],
    rebinds: list[tuple[str, str]],
) -> None:
    if node.type == "import_spec":
        _record_go_import_spec(node, aliases)
        return
    if node.type in {"const_spec", "var_spec"}:
        pair = _extract_go_spec_str_pair(node)
        if pair is not None:
            str_consts[pair[0]] = pair[1][:256]
            return
        n_n = node.child_by_field_name("name")
        v_n = node.child_by_field_name("value")
        if n_n is not None and v_n is not None and len(v_n.named_children) == 1:
            rhs_n = v_n.named_children[0]
            if rhs_n.type in {"identifier", "selector_expression"}:
                rebinds.append((node_text(n_n).strip(), re.sub(r"\s+", "", node_text(rhs_n))[:256]))
        return
    if node.type in {"short_var_declaration", "assignment_statement"}:
        _record_go_assign_pass1(node, str_consts, expr_assigns, rebinds)


def _step_go_pass2_node(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    slice_lists: dict[str, list[str | None]],
) -> None:
    if node.type == "var_spec":
        _apply_go_var_spec_slice(node, aliases, str_consts, slice_lists)
        return
    if node.type in {"short_var_declaration", "assignment_statement"}:
        a_pair = _extract_go_assign_lhs_rhs(node)
        if a_pair is not None:
            elts = _eval_go_slice_expr(a_pair[1], aliases, str_consts, slice_lists)
            if elts is not None:
                slice_lists[a_pair[0]] = elts


@dataclass
class _GoCmdAcc:
    cmd_paths: dict[str, str | None]
    unbounded_ctxs: set[str]
    raw_cmds: set[str]


def _record_go_cmd_or_ctx_rhs(
    lhs: str,
    rhs: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    acc: _GoCmdAcc,
) -> None:
    rhs_txt = re.sub(r"\s+", "", node_text(rhs))
    if rhs.type == "call_expression":
        callee = _resolve_go_alias_str(_go_callee_name(rhs), aliases)
        c_args = rhs.child_by_field_name("arguments")
        args = c_args.named_children if c_args is not None else ()
        if callee in {"context.Background", "context.TODO"}:
            acc.unbounded_ctxs.add(lhs)
            return
        if callee == "exec.Command" and args:
            acc.cmd_paths[lhs] = _resolve_go_str_arg(args[0], aliases, str_consts)
            return
        if callee == "exec.CommandContext" and len(args) >= 2:
            acc.cmd_paths[lhs] = _resolve_go_str_arg(args[1], aliases, str_consts)
        return
    if rhs.type == "identifier" and rhs_txt in acc.unbounded_ctxs:
        acc.unbounded_ctxs.add(lhs)
        return
    if "exec.Cmd{" in rhs_txt or "Cmd{" in rhs_txt:
        acc.raw_cmds.add(lhs)


def _record_go_lhs_ambig(lf: ts.Node, ambig: set[str], counts: dict[str, int]) -> None:
    for ch in lf.named_children:
        if ch.type == "identifier":
            k = node_text(ch).strip()
            counts[k] = counts.get(k, 0) + 1
        if ch.type == "index_expression" and (op := ch.child_by_field_name("operand")):
            ambig.add(node_text(op).strip())


def _step_go_ambig_node(node: ts.Node, ambig: set[str], counts: dict[str, int]) -> None:
    if node.type in {"parameter_declaration", "variadic_parameter_declaration"}:
        ambig.update(node_text(c).strip() for c in node.children_by_field_name("name"))
        return
    if node.type in {"const_spec", "var_spec"}:
        for c in node.children_by_field_name("name"):
            k = node_text(c).strip()
            counts[k] = counts.get(k, 0) + 1
        return
    if node.type in {"short_var_declaration", "assignment_statement", "range_clause"}:
        if (lf := node.child_by_field_name("left")) is not None:
            _record_go_lhs_ambig(lf, ambig, counts)
        return
    if (
        node.type == "call_expression"
        and _go_callee_name(node) in {"copy", "slices.Insert", "slices.Replace", "slices.Delete"}
        and (ca := node.child_by_field_name("arguments"))
        and ca.named_children
    ):
        ambig.add(node_text(ca.named_children[0]).strip())


def _collect_go_ambig_vars(cst_nodes: Sequence[ts.Node]) -> set[str]:
    ambig: set[str] = set()
    counts: dict[str, int] = {}
    for node in cst_nodes:
        _step_go_ambig_node(node, ambig, counts)
    ambig.update(k for k, cnt in counts.items() if cnt > 1)
    return ambig


def _collect_go_exec_env(root: ts.Node) -> _GoExecEnv:
    aliases: dict[str, str] = {}
    str_consts: dict[str, str] = {}
    expr_assigns: list[tuple[str, ts.Node]] = []
    rebinds: list[tuple[str, str]] = []
    cst_nodes = tuple(iter_cst_nodes(root))
    reassigned = _collect_go_ambig_vars(cst_nodes)
    for node in cst_nodes:
        _step_go_pass1_node(node, aliases, str_consts, expr_assigns, rebinds)
    for k in reassigned:
        str_consts.pop(k, None)
    _propagate_go_rebinds(rebinds, expr_assigns, aliases, str_consts)
    for k in reassigned:
        str_consts.pop(k, None)
    slice_lists: dict[str, list[str | None]] = {}
    acc = _GoCmdAcc(cmd_paths={}, unbounded_ctxs=set(), raw_cmds=set())
    for node in cst_nodes:
        _step_go_pass2_node(node, aliases, str_consts, slice_lists)
    for k in reassigned:
        slice_lists.pop(k, None)
    for lhs, rhs in expr_assigns:
        _record_go_cmd_or_ctx_rhs(lhs, rhs, aliases, str_consts, acc)
    return _GoExecEnv(
        aliases=MappingProxyType(aliases),
        str_consts=MappingProxyType(str_consts),
        slice_consts=MappingProxyType({k: tuple(v) for k, v in slice_lists.items()}),
        cmd_paths=MappingProxyType(acc.cmd_paths),
        unbounded_ctx_vars=frozenset(acc.unbounded_ctxs),
        raw_cmd_vars=frozenset(acc.raw_cmds),
    )


def _identifiers_in_go_node(node: ts.Node | None) -> set[str]:
    if node is None:
        return set()
    return {node_text(i) for i in iter_cst_nodes(node) if i.type == "identifier"}


def _enclosing_go_func_body(node: ts.Node) -> ts.Node | None:
    curr = node.parent
    budget = LoopBudget(max_steps=128)
    while curr is not None:
        budget.tick()
        if curr.type in GO_SCOPE_BOUNDARIES:
            return curr.child_by_field_name("body")
        curr = curr.parent
    return None


def _check_go_assign_node(file_path: str, node: ts.Node, is_test: bool) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    left = node.child_by_field_name("left")
    right = node.child_by_field_name("right")
    if left is None or right is None:
        return out
    lhs_items = [node_text(c).strip() for c in left.named_children]
    has_call_rhs = any(c.type == "call_expression" for c in right.named_children)
    if not is_test and has_call_rhs and any(item == "_" for item in lhs_items):
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-001",
                location=node_span(file_path, node),
                message="Blank identifier '_' discards returned error/result from call.",
                remediation="Inspect and propagate returned error values explicitly.",
            )
        )
    if len(lhs_items) == 1 and len(right.named_children) == 1:
        r0 = right.named_children[0]
        if r0.type in {"interpreted_string_literal", "raw_string_literal"}:
            ident = lhs_items[0]
            lit = unquote_cst_string(node_text(r0))
            if ident and lit and is_sensitive_identifier(ident) and lit.lower() != ident.lower():
                out.append(
                    RawDiscrepancy(
                        code_id="JBC-SEC-002",
                        location=node_span(file_path, node, ident),
                        message=f"Sensitive identifier '{ident}' assigned a hardcoded literal.",
                        remediation="Inject secrets from runtime config rather than literals.",
                    )
                )
    return out


def _go_disc(code_id: str, loc: SourceSpan, message: str, remediation: str) -> RawDiscrepancy:
    return RawDiscrepancy(code_id=code_id, location=loc, message=message, remediation=remediation)


def _check_go_for_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    if any(c.type in {"for_clause", "range_clause"} for c in node.named_children):
        return []
    body = node.child_by_field_name("body")
    if body is not None and (".Tick(" in node_text(body) or ".tick(" in node_text(body)):
        return []
    msg = "Condition/infinite 'for' loop omits a deterministic '.Tick()' step budget."
    rem = "Use 'for range' / bounded index clause or tick a LoopBudget."
    return [_go_disc("JBC-FLT-004", node_span(file_path, node), msg, rem)]


def _check_go_goroutine_node(file_path: str, node: ts.Node, _is_test: bool) -> list[RawDiscrepancy]:
    enclosing_body = _enclosing_go_func_body(node)
    body_txt = node_text(enclosing_body) if enclosing_body is not None else ""
    if "WaitGroup" in body_txt or ".Add(" in body_txt or "errgroup" in body_txt:
        return []
    msg = "Unstructured 'go' spawn lacks WaitGroup or errgroup lifecycle supervision."
    rem = "Coordinate workers with errgroup.WithContext or sync.WaitGroup."
    return [_go_disc("JBC-FLT-005", node_span(file_path, node), msg, rem)]


def _check_go_top_var_node(file_path: str, node: ts.Node, is_test: bool) -> list[RawDiscrepancy]:
    if is_test or node.parent is None or node.parent.type != "source_file":
        return []
    out: list[RawDiscrepancy] = []
    for spec in iter_cst_nodes(node):
        if spec.type != "var_spec":
            continue
        n_node = spec.child_by_field_name("name")
        v_name = node_text(n_node).strip() if n_node is not None else ""
        if v_name == "_" or v_name.startswith("Err") or "errors.New" in node_text(spec):
            continue
        msg = f"Package-level mutable 'var {v_name}' introduces global state."
        rem = "Use 'const' or pass explicit dependency structs."
        out.append(_go_disc("JBC-OBS-002", node_span(file_path, spec, v_name), msg, rem))
    return out


def _check_go_unsafe_ptr_node(
    file_path: str, node: ts.Node, _is_test: bool
) -> list[RawDiscrepancy]:
    if node_text(node).strip() != "unsafe.Pointer":
        return []
    msg = "'unsafe.Pointer' bypasses Go type and memory safety."
    rem = "Eliminate unsafe pointer cast or attach a narrow CodeVariance."
    return [_go_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


def _is_inside_go_err_if(node: ts.Node) -> bool:
    curr = node.parent
    budget = LoopBudget(max_steps=128)
    while curr is not None and curr.type not in GO_SCOPE_BOUNDARIES:
        budget.tick()
        if curr.type == "if_statement":
            cond = curr.child_by_field_name("condition")
            if cond is not None and "err" in node_text(cond).lower() and "nil" in node_text(cond):
                return True
        curr = curr.parent
    return False


def _check_go_panic_or_err_call(
    span: SourceSpan, call: ts.Node, callee: str, args_txt: str, is_test: bool
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if not is_test and callee == "panic":
        low = args_txt.lower()
        code = "JBC-VRF-002" if ("not implemented" in low or "todo" in low) else "JBC-FLT-002"
        msg = (
            "Unimplemented 'panic(\"not implemented\")' stub in production Go code."
            if code == "JBC-VRF-002"
            else "'panic()' in library Go code crashes process instead of returning error."
        )
        out.append(_go_disc(code, span, msg, "Return an explicit typed 'error' value to callers."))
    if callee == "errors.New" and args_txt.strip() in {'("")', "('')", "()"}:
        out.append(
            _go_disc(
                "JBC-FLT-002",
                span,
                "'errors.New(\"\")' constructed with an empty diagnostic message.",
                "Provide an actionable message naming the violated invariant.",
            )
        )
    if (
        not is_test
        and callee == "fmt.Errorf"
        and "%w" not in args_txt
        and _is_inside_go_err_if(call)
    ):
        out.append(
            _go_disc(
                "JBC-FLT-002",
                span,
                "'fmt.Errorf' inside error handler omits '%w' causal error wrapping.",
                "Wrap the underlying cause with '%w' to preserve errors.Is/As.",
            )
        )
    return out


def _is_go_unbounded_proc_call(call: ts.Node, callee: str, args_txt: str, env: _GoExecEnv) -> bool:
    if callee in {"exec.Command", "os.StartProcess"}:
        return True
    if callee == "exec.CommandContext":
        c_args = call.child_by_field_name("arguments")
        a0 = node_text(c_args.named_children[0]).strip() if c_args and c_args.named_children else ""
        return (
            "context.Background()" in args_txt
            or "context.TODO()" in args_txt
            or a0 in env.unbounded_ctx_vars
        )
    if callee.endswith((".Run", ".Output", ".CombinedOutput", ".Wait")):
        recv = callee.rsplit(".", maxsplit=1)[0]
        return "exec.Cmd{" in recv or "Cmd{" in recv or recv in env.raw_cmd_vars
    return False


def _go_words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


_GO_HTTP_DEFAULT_CALLS: Final[frozenset[str]] = _go_words(
    "http.Get http.Post http.Head http.PostForm http.DefaultClient.Get "
    "http.DefaultClient.Post http.DefaultClient.Head http.DefaultClient.PostForm"
)


def _check_go_resource_call(
    span: SourceSpan, call: ts.Node, callee: str, args_txt: str, is_test: bool, env: _GoExecEnv
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if callee in _GO_HTTP_DEFAULT_CALLS:
        rem = "Use '&http.Client{Timeout: ...}' and NewRequestWithContext."
        out.append(
            _go_disc(
                "JBC-FLT-003", span, f"'{callee}()' uses http.DefaultClient with zero timeout.", rem
            )
        )
    if not is_test and _is_go_unbounded_proc_call(call, callee, args_txt, env):
        rem = "Pass a context.WithTimeout / context.WithDeadline to CommandContext."
        out.append(
            _go_disc(
                "JBC-FLT-003",
                span,
                f"Subprocess '{callee}()' omits a deadline-bounded Context.",
                rem,
            )
        )

    if not is_test and callee in _GO_CLOSE_REQUIRED_CALLS:
        fn_body = _enclosing_go_func_body(call)
        body_txt = node_text(fn_body) if fn_body is not None else ""
        if "defer " not in body_txt or ".Close(" not in body_txt:
            out.append(
                _go_disc(
                    "JBC-FLT-003",
                    span,
                    f"Resource '{callee}()' acquired without a 'defer ...Close()' guard.",
                    "Register 'defer handle.Close()' immediately after error check.",
                )
            )
    if not is_test and callee in _GO_UNBOUNDED_READ_CALLS and "LimitReader" not in args_txt:
        out.append(
            _go_disc(
                "JBC-FLT-006",
                span,
                f"Unbounded '{callee}()' slurp risks memory exhaustion (OOM).",
                "Wrap stream in 'io.LimitReader(r, maxBytes)' before reading.",
            )
        )
    return out


def _go_arg_is_dynamic_sql_alias(call: ts.Node, args_txt: str) -> bool:
    if "fmt.Sprintf(" in args_txt or "+" in args_txt:
        return True
    args_node = call.child_by_field_name("arguments")
    body = _enclosing_go_func_body(call)
    if args_node is None or body is None:
        return False
    arg_ids = _identifiers_in_go_node(args_node)
    for sub in iter_local_cst_nodes(body, GO_SCOPE_BOUNDARIES):
        if sub.type in {"short_var_declaration", "assignment_statement"}:
            lhs = _identifiers_in_go_node(sub.child_by_field_name("left"))
            rhs = sub.child_by_field_name("right")
            rhs_txt = node_text(rhs) if rhs is not None else ""
            if (lhs & arg_ids) and ("fmt.Sprintf(" in rhs_txt or "+" in rhs_txt):
                return True
    return False


def _resolve_go_slice_arg(arg_node: ts.Node, env: _GoExecEnv) -> Sequence[str | None]:
    evaluated = _eval_go_slice_expr(arg_node, env.aliases, env.str_consts, env.slice_consts)
    return evaluated if evaluated is not None else (None,)


def _has_go_path_argv_shell(bin_tok: str | None, argv_toks: Sequence[str | None]) -> bool:
    replaced_arg0 = [bin_tok, *argv_toks[1:]] if argv_toks else [bin_tok]
    arg0_flag = bool(argv_toks) and (argv_toks[0] or "").strip().startswith("-")
    return (
        has_shell_exec_vector(replaced_arg0)
        or (bool(argv_toks) and has_shell_exec_vector(argv_toks))
        or (arg0_flag and has_shell_exec_vector([bin_tok, *argv_toks]))
    )


def _collect_go_command_tokens(args: Sequence[ts.Node], env: _GoExecEnv) -> list[str | None]:
    toks: list[str | None] = []
    for arg in args:
        if arg.type == "variadic_argument" and arg.named_children:
            toks.extend(_resolve_go_slice_arg(arg.named_children[0], env))
        else:
            toks.append(_resolve_go_str_arg(arg, env.aliases, env.str_consts))
    return toks


def _is_go_exec_shell_hazard(call: ts.Node, callee: str, env: _GoExecEnv) -> bool:
    if callee == "plugin.Open" or callee.startswith(
        ("syscall.Syscall", "syscall.RawSyscall", "unix.Syscall", "unix.RawSyscall")
    ):
        return True
    args_node = call.child_by_field_name("arguments")
    if args_node is None:
        return False
    args = args_node.named_children
    if callee in {"exec.Command", "exec.CommandContext"}:
        start_idx = 1 if callee == "exec.CommandContext" else 0
        if len(args) < start_idx + 1:
            return True
        return has_shell_exec_vector(_collect_go_command_tokens(args[start_idx:], env))
    if callee in GO_EXEC_ARGV_CALLS:
        if len(args) < 2:
            return True
        bin_tok = _resolve_go_str_arg(args[0], env.aliases, env.str_consts)
        argv_toks = _resolve_go_slice_arg(args[1], env)
        return _has_go_path_argv_shell(bin_tok, argv_toks)
    return False


def _check_go_injection_call(
    span: SourceSpan, call: ts.Node, callee: str, args_txt: str, env: _GoExecEnv
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if _is_go_exec_shell_hazard(call, callee, env):
        msg = f"Shell call '{callee}(..., \"-c\", ...)' enables command injection."
        rem = "Execute target binary directly with discrete argument strings."
        out.append(_go_disc("JBC-SEC-001", span, msg, rem))
    if callee.endswith(
        (".Query", ".QueryContext", ".Exec", ".ExecContext")
    ) and _go_arg_is_dynamic_sql_alias(call, args_txt):
        msg = "SQL sink receives dynamically concatenated/Sprintf query."
        rem = "Use parameterized SQL placeholders ('?' / '$1') and bound args."
        out.append(_go_disc("JBC-SEC-001", span, msg, rem))
    return out


def _check_go_wire_json_call(
    span: SourceSpan, call: ts.Node, callee: str, args_txt: str, is_test: bool
) -> list[RawDiscrepancy]:
    if is_test:
        return []
    out: list[RawDiscrepancy] = []
    if callee == "json.NewDecoder":
        fn_body = _enclosing_go_func_body(call)
        if "DisallowUnknownFields(" not in (node_text(fn_body) if fn_body is not None else ""):
            msg = "'json.NewDecoder' used without '.DisallowUnknownFields()'."
            rem = "Call 'dec.DisallowUnknownFields()' before 'dec.Decode(&dst)'."
            out.append(_go_disc("JBC-SEC-003", span, msg, rem))
    if callee == "json.Unmarshal" and (
        "map[string]" in args_txt or "any" in args_txt or "interface{}" in args_txt
    ):
        msg = "'json.Unmarshal' decodes into untyped map/any target."
        rem = "Decode JSON via a strict typed struct with DisallowUnknownFields."
        out.append(_go_disc("JBC-SEC-004", span, msg, rem))
    return out


def _check_go_fs_and_path_call(
    span: SourceSpan, callee: str, first_arg: ts.Node | None, is_test: bool
) -> list[RawDiscrepancy]:
    if is_test or first_arg is None:
        return []
    out: list[RawDiscrepancy] = []
    raw_types = {
        "interpreted_string_literal",
        "raw_string_literal",
        "identifier",
        "binary_expression",
    }
    if callee in GO_RAW_FS_CALLS and first_arg.type in raw_types:
        msg = f"Filesystem sink '{callee}()' invoked with uncontained raw path."
        rem = "Use os.OpenRoot / canonical root containment before file access."
        out.append(_go_disc("JBC-SEC-005", span, msg, rem))
    if callee in {"filepath.Abs", "path.Join", "filepath.Join"} and first_arg.type in {
        "interpreted_string_literal",
        "raw_string_literal",
    }:
        lit = unquote_cst_string(node_text(first_arg))
        if lit.startswith(("/", "~")):
            msg = f"Path helper '{callee}()' anchored on hardcoded literal '{lit[:48]}'."
            rem = "Anchor paths from os.Getwd(), os.UserConfigDir(), or root."
            out.append(_go_disc("JBC-SEC-006", span, msg, rem))
    return out


def _check_go_obs_and_vrf_call(
    span: SourceSpan, callee: str, is_test: bool
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if not is_test and callee in {"fmt.Print", "fmt.Println", "fmt.Printf", "println", "print"}:
        msg = f"Unstructured '{callee}()' output in production Go module."
        rem = "Emit structured records via 'log/slog' or return typed values."
        out.append(_go_disc("JBC-OBS-001", span, msg, rem))
    if not is_test and callee in {
        "rand.Int",
        "rand.Intn",
        "rand.Float64",
        "os.Setenv",
        "os.Unsetenv",
    }:
        msg = f"Global PRNG or process-env mutation via '{callee}()'."
        rem = "Inject seeded math/rand/v2 source or immutable config structs."
        out.append(_go_disc("JBC-OBS-003", span, msg, rem))
    if callee.endswith((".Skip", ".Skipf", ".SkipNow")):
        msg = f"Skipped Go test '{callee}()' bypasses dynamic verification."
        rem = "Remove t.Skip or register a time-bounded CodeVariance."
        out.append(_go_disc("JBC-VRF-004", span, msg, rem))
    return out


def _check_go_cmd_composite_node(
    file_path: str, node: ts.Node, env: _GoExecEnv
) -> list[RawDiscrepancy]:
    type_node, body = node.child_by_field_name("type"), node.child_by_field_name("body")
    if type_node is None or body is None:
        return []
    resolved_type = _resolve_go_alias_str(re.sub(r"\s+", "", node_text(type_node)), env.aliases)
    if resolved_type != "exec.Cmd":
        return []
    path_tok: str | None = None
    args_toks: Sequence[str | None] = ()
    for elem in body.named_children:
        if elem.type == "keyed_element" and len(elem.named_children) >= 2:
            key = node_text(_unwrap_go_lit_elem(elem.named_children[0])).strip()
            val_node = elem.named_children[1]
            if key == "Path":
                path_tok = _resolve_go_str_arg(val_node, env.aliases, env.str_consts)
            elif key == "Args":
                args_toks = _resolve_go_slice_arg(val_node, env)
    if not _has_go_path_argv_shell(path_tok, args_toks):
        return []
    msg = "Struct literal 'exec.Cmd{...}' configures shell '-c' execution."
    rem = "Execute target binary directly with discrete non-shell Args."
    return [_go_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


_GO_SINK_REFS: Final[frozenset[str]] = GO_EXEC_ARGV_CALLS | {"exec.Command", "exec.CommandContext"}


def _check_go_sink_ref_node(
    file_path: str, node: ts.Node, env: _GoExecEnv, is_test: bool
) -> list[RawDiscrepancy]:
    p = node.parent
    if is_test or p is None or p.type in {"selector_expression", "import_spec"}:
        return []
    if p.type == "call_expression" and p.child_by_field_name("function") == node:
        return []
    if node.type == "identifier" and node_text(node).strip() not in env.aliases:
        return []
    resolved = _resolve_go_alias_str(re.sub(r"\s+", "", node_text(node)), env.aliases)
    if resolved not in _GO_SINK_REFS:
        return []
    msg = f"Process sink '{resolved}' referenced as a first-class callable."
    rem = "Invoke target binary directly at call site with static argument slices."
    return [_go_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


def _check_go_call_node(
    file_path: str, call: ts.Node, is_test: bool, env: _GoExecEnv
) -> list[RawDiscrepancy]:
    callee = _resolve_go_alias_str(_go_callee_name(call), env.aliases)
    args_node = call.child_by_field_name("arguments")
    args_txt = node_text(args_node) if args_node is not None else "()"
    first_arg = args_node.named_children[0] if args_node and args_node.named_children else None
    span = node_span(file_path, call)
    return [
        *_check_go_panic_or_err_call(span, call, callee, args_txt, is_test),
        *_check_go_resource_call(span, call, callee, args_txt, is_test, env),
        *_check_go_injection_call(span, call, callee, args_txt, env),
        *_check_go_wire_json_call(span, call, callee, args_txt, is_test),
        *_check_go_fs_and_path_call(span, callee, first_arg, is_test),
        *_check_go_obs_and_vrf_call(span, callee, is_test),
    ]


_GO_NODE_SCANNERS: Final[Mapping[str, _GoNodeScanner]] = MappingProxyType(
    {
        "assignment_statement": _check_go_assign_node,
        "short_var_declaration": _check_go_assign_node,
        "for_statement": _check_go_for_node,
        "go_statement": _check_go_goroutine_node,
        "var_declaration": _check_go_top_var_node,
        "qualified_type": _check_go_unsafe_ptr_node,
        "if_statement": check_go_test_tautology_if,
    }
)


def _is_go_cmd_mut_shell(lhs_node: ts.Node, rhs_node: ts.Node, env: _GoExecEnv) -> tuple[str, bool]:
    lhs_txt = re.sub(r"\s+", "", node_text(lhs_node))
    if lhs_txt.endswith(".Path"):
        p_tok = _resolve_go_str_arg(rhs_node, env.aliases, env.str_consts)
        return lhs_txt, has_shell_exec_vector([p_tok, None])
    if lhs_node.type == "index_expression" and (op := lhs_node.child_by_field_name("operand")):
        op_txt = re.sub(r"\s+", "", node_text(op))
        if op_txt.endswith(".Args"):
            recv = op_txt.removesuffix(".Args")
            r_tok = _resolve_go_str_arg(rhs_node, env.aliases, env.str_consts)
            b_tok = env.cmd_paths.get(recv)
            is_sh = (
                _has_go_path_argv_shell(b_tok, [b_tok, r_tok, None])
                if recv in env.cmd_paths
                else has_shell_exec_vector([None, r_tok])
            )
            return lhs_txt, is_sh
    if not lhs_txt.endswith(".Args"):
        return lhs_txt, False
    recv = lhs_txt.removesuffix(".Args")
    if recv in env.cmd_paths and has_shell_exec_vector([env.cmd_paths[recv]]):
        return lhs_txt, False
    argv_toks = _resolve_go_slice_arg(rhs_node, env)
    b_tok = env.cmd_paths.get(recv)
    return lhs_txt, (
        _has_go_path_argv_shell(b_tok, argv_toks)
        if recv in env.cmd_paths
        else has_shell_exec_vector(argv_toks)
    )


def _check_go_cmd_field_mut(file_path: str, node: ts.Node, env: _GoExecEnv) -> list[RawDiscrepancy]:
    left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
    if left is None or right is None or not left.named_children or not right.named_children:
        return []
    lhs_txt, is_sh = _is_go_cmd_mut_shell(left.named_children[0], right.named_children[0], env)
    if not is_sh:
        return []
    msg = f"Field mutation '{lhs_txt}' configures shell '-c' execution."
    rem = "Assign discrete non-shell binary arguments to Cmd.Args."
    return [_go_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


@jezz_callable
def scan_go_cst_hazards(
    file_path: IdentifierStr,
    root: GuardedTsNode,
    *,
    is_test: bool = False,
) -> list[RawDiscrepancy]:
    """Scan a Go CST ``root`` for Articles I-VI node-level discrepancies."""
    env = _collect_go_exec_env(root)
    out: list[RawDiscrepancy] = []
    for node in iter_cst_nodes(root):
        if node.type == "call_expression":
            out.extend(_check_go_call_node(file_path, node, is_test, env))
            continue
        if node.type == "composite_literal":
            out.extend(_check_go_cmd_composite_node(file_path, node, env))
            continue
        if node.type in {"selector_expression", "identifier"}:
            out.extend(_check_go_sink_ref_node(file_path, node, env, is_test))
        if node.type == "assignment_statement":
            out.extend(_check_go_cmd_field_mut(file_path, node, env))
        scanner = _GO_NODE_SCANNERS.get(node.type)
        if scanner is not None:
            out.extend(scanner(file_path, node, is_test))
    return out
