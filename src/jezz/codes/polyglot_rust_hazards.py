"""Rust (.rs) CST hazard scanners for JBC Edition 1.3 inspection."""

import re
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

import tree_sitter as ts
from pydantic import Field

from jezz.codes.ast_utils import RawDiscrepancy, SourceSpan
from jezz.codes.polyglot_cst import (
    RS_USE_ALIAS_RULES,
    extract_env_kv_prefix,
    has_shell_exec_vector,
    is_sensitive_identifier,
    iter_cst_nodes,
    iter_local_cst_nodes,
    node_span,
    node_text,
    unquote_cst_string,
)
from jezz.codes.polyglot_ir import GuardedTsNode
from jezz.guards import IdentifierStr, LoopBudget, NonNegativeInt, jezz_callable

RS_SCOPE_BOUNDARIES: Final[frozenset[str]] = frozenset(
    {"function_item", "closure_expression", "struct_item", "impl_item", "trait_item", "mod_item"}
)


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


_RS_SUPPRESSION_RE: Final[str] = r"#!?\[\s*allow\s*\("
_RS_COMMAND_CTORS: Final[frozenset[str]] = _words(
    "Command::new process::Command::new std::process::Command::new "
    "tokio::process::Command::new async_process::Command::new"
)
_RS_BANNED_FFI_CALLS: Final[frozenset[str]] = _words(
    "std::mem::transmute mem::transmute libloading::Library::new "
    "libc::system libc::popen libc::execv libc::execve libc::execvp"
)
_RS_ENV_CALLS: Final[frozenset[str]] = _words("std::env::var env::var std::env::var_os env::var_os")
_RS_STR_CONV_METHODS: Final[frozenset[str]] = _words("to_string to_owned into as_str as_os_str")
_RS_STR_CONV_CTORS: Final[frozenset[str]] = _words(
    "String::from OsString::from OsStr::new std::ffi::OsString::from std::ffi::OsStr::new"
)
_RS_UNBOUNDED_FS_CALLS: Final[frozenset[str]] = _words(
    "std::fs::read_to_string fs::read_to_string std::fs::read fs::read"
)
RS_RAW_PATH_SINKS: Final[frozenset[str]] = _words(
    "std::fs::read_to_string fs::read_to_string std::fs::read fs::read "
    "std::fs::remove_file fs::remove_file std::fs::remove_dir_all fs::remove_dir_all "
    "File::open std::fs::File::open"
)
_RS_UNANCHORED_PATH_CTORS: Final[frozenset[str]] = frozenset(
    {"Path::new", "std::path::Path::new", "PathBuf::from", "std::path::PathBuf::from"}
)

type _RsNodeScanner = Callable[[str, ts.Node, bool], list[RawDiscrepancy]]


@dataclass(frozen=True)
class _RsExecEnv:
    aliases: Mapping[str, str]
    str_consts: Mapping[str, str]
    vec_consts: Mapping[str, tuple[str | None, ...]]


def _rs_callee_name(call_node: ts.Node) -> str:
    fn = call_node.child_by_field_name("function")
    if fn is None:
        return ""
    if fn.type == "field_expression":
        val = fn.child_by_field_name("value")
        fld = fn.child_by_field_name("field")
        if val is not None and fld is not None:
            lhs = re.sub(r"\s+", "", node_text(val))
            return f"{lhs}.{node_text(fld).strip()}"[:256]
    return re.sub(r"[\s<>()]+", "", node_text(fn))[:256]


def _resolve_rs_alias_str(raw: str, aliases: Mapping[str, str]) -> str:
    if not raw:
        return ""
    head, sep, tail = raw.partition("::")
    mapped = aliases.get(head)
    if mapped is None:
        return raw
    return f"{mapped}::{tail}" if sep else mapped


def _record_rs_use_aliases(txt: str, aliases: dict[str, str]) -> None:
    for guard_tok, pattern, target in RS_USE_ALIAS_RULES:
        if guard_tok in txt:
            for match in pattern.finditer(txt):
                aliases[match.group(1)] = target
    if "env::" in txt:
        if re.search(r"\bvar\b(?!\s+as\b)", txt):
            aliases.setdefault("var", "std::env::var")
        if re.search(r"\bvar_os\b(?!\s+as\b)", txt):
            aliases.setdefault("var_os", "std::env::var_os")


def _step_unwrap_rs_node(cur: ts.Node) -> ts.Node | None:
    if cur.type in {"reference_expression", "try_expression"} and cur.named_children:
        return cur.named_children[-1]
    if cur.type != "call_expression":
        return None
    fn = cur.child_by_field_name("function")
    args = cur.child_by_field_name("arguments")
    if fn is None or args is None:
        return None
    if fn.type == "field_expression" and not args.named_children:
        fld = fn.child_by_field_name("field")
        if fld is not None and node_text(fld).strip() in _RS_STR_CONV_METHODS:
            return fn.child_by_field_name("value")
    if re.sub(r"\s+", "", node_text(fn)) in _RS_STR_CONV_CTORS and len(args.named_children) == 1:
        return args.named_children[0]
    return None


def _unwrap_rs_ref_or_conv(node: ts.Node) -> ts.Node:
    cur = node
    for _ in range(6):
        nxt = _step_unwrap_rs_node(cur)
        if nxt is None:
            break
        cur = nxt
    return cur


def _resolve_rs_basic_str(node: ts.Node, str_consts: Mapping[str, str]) -> str | None:
    target = _unwrap_rs_ref_or_conv(node)
    if target.type in {"string_literal", "raw_string_literal"}:
        return unquote_cst_string(node_text(target))[:256]
    if target.type == "identifier":
        return str_consts.get(node_text(target).strip())
    return None


def _is_rs_env_shell_call(
    sub: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
) -> bool:
    callee = _resolve_rs_alias_str(_rs_callee_name(sub), aliases).lstrip(":")
    if callee not in _RS_ENV_CALLS:
        return False
    args = sub.child_by_field_name("arguments")
    if args is None or not args.named_children:
        return False
    key = _resolve_rs_basic_str(args.named_children[0], str_consts)
    return (key or "").upper() in {"SHELL", "COMSPEC"}


def _is_rs_env_shell_expr(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
) -> bool:
    for sub in iter_cst_nodes(node):
        if sub.type == "call_expression" and _is_rs_env_shell_call(sub, aliases, str_consts):
            return True
        if sub.type == "macro_invocation":
            m_node = sub.child_by_field_name("macro")
            m_name = node_text(m_node).strip() if m_node is not None else ""
            up = node_text(sub).upper()
            if m_name in {"env", "option_env"} and ('"SHELL"' in up or '"COMSPEC"' in up):
                return True
    return False


def _resolve_rs_str_node(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
) -> str | None:
    basic = _resolve_rs_basic_str(node, str_consts)
    if basic is not None:
        return basic
    target = _unwrap_rs_ref_or_conv(node)
    if target.type == "macro_invocation":
        m_n = target.child_by_field_name("macro")
        if m_n is not None and node_text(m_n).strip() == "format":
            lits = [
                c
                for c in iter_cst_nodes(target)
                if c.type in {"string_literal", "raw_string_literal"}
            ]
            if lits:
                kv = extract_env_kv_prefix(unquote_cst_string(node_text(lits[0])))
                if kv is not None:
                    return kv
    return "$shell" if _is_rs_env_shell_expr(node, aliases, str_consts) else None


def _extract_rs_vec_macro_tokens(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
) -> list[str | None] | None:
    m_node = node.child_by_field_name("macro")
    if m_node is None or node_text(m_node).strip() != "vec":
        return None
    tt = next((c for c in node.children if c.type == "token_tree"), None)
    if tt is None:
        return None
    inner = [c for c in tt.children if node_text(c).strip() not in {"[", "]", "(", ")", "{", "}"}]
    if not inner:
        return []
    out: list[str | None] = []
    seg: list[ts.Node] = []
    for tok in [*inner, None]:
        if tok is None or node_text(tok).strip() == ",":
            if seg:
                out.append(
                    _resolve_rs_str_node(seg[0], aliases, str_consts) if len(seg) == 1 else None
                )
                seg = []
            continue
        seg.append(tok)
    return out[:64]


def _eval_rs_seq_expr(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    vec_lists: Mapping[str, Sequence[str | None]],
) -> list[str | None] | None:
    target = _unwrap_rs_ref_or_conv(node)
    if target.type == "identifier":
        ident = node_text(target).strip()
        return list(vec_lists[ident][:64]) if ident in vec_lists else None
    if target.type == "array_expression":
        return [_resolve_rs_str_node(c, aliases, str_consts) for c in target.named_children[:64]]
    if target.type == "macro_invocation":
        return _extract_rs_vec_macro_tokens(target, aliases, str_consts)
    if target.type == "call_expression":
        callee = re.sub(r"\s+", "", node_text(target.child_by_field_name("function") or target))
        if callee.endswith(("Vec::new", "::new", "Vec::with_capacity")) and "Vec" in callee:
            return []
    return None


def _insert_rs_vec_item(
    cur: list[str | None], idx_node: ts.Node, val: str | None
) -> list[str | None]:
    raw_i = node_text(idx_node).strip()
    if idx_node.type == "integer_literal" and raw_i.isdigit():
        pos = min(len(cur), int(raw_i))
        return [*cur[:pos], val, *cur[pos:]][:64]
    return [None, *cur][:64]


def _apply_rs_vec_mut_call(
    call_node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    vec_lists: dict[str, list[str | None]],
) -> None:
    fn = call_node.child_by_field_name("function")
    args = call_node.child_by_field_name("arguments")
    if fn is None or fn.type != "field_expression" or args is None:
        return
    recv = fn.child_by_field_name("value")
    fld = fn.child_by_field_name("field")
    ident = node_text(recv).strip() if (recv and recv.type == "identifier") else ""
    method = node_text(fld).strip() if fld is not None else ""
    if ident not in vec_lists:
        return
    named = args.named_children
    if method == "push" and named:
        vec_lists[ident] = [*vec_lists[ident], _resolve_rs_str_node(named[0], aliases, str_consts)][
            :64
        ]
        return
    if method == "insert" and len(named) >= 2:
        vec_lists[ident] = _insert_rs_vec_item(
            vec_lists[ident], named[0], _resolve_rs_str_node(named[1], aliases, str_consts)
        )
        return
    if method in {"extend", "extend_from_slice"} and named:
        sub = _eval_rs_seq_expr(named[0], aliases, str_consts, vec_lists)
        vec_lists[ident] = [*vec_lists[ident], *(sub if sub is not None else [None])][:64]
        return
    if method not in {"len", "is_empty", "as_slice", "as_mut_slice", "iter", "capacity"}:
        vec_lists.pop(ident, None)


def _extract_rs_let_lhs_val(node: ts.Node) -> tuple[str, ts.Node] | None:
    lhs_node = node.child_by_field_name("pattern" if node.type == "let_declaration" else "name")
    val = node.child_by_field_name("value")
    if lhs_node is None or val is None:
        return None
    lhs = node_text(lhs_node).replace("mut ", "").strip()
    return (lhs, val) if (lhs and lhs.isidentifier()) else None


def _step_rs_alias_rebind(
    lhs: str,
    rhs: str,
    aliases: dict[str, str],
    str_consts: dict[str, str],
) -> None:
    if rhs in str_consts and lhs not in str_consts:
        str_consts[lhs] = str_consts[rhs]
        return
    resolved = _resolve_rs_alias_str(rhs, aliases)
    if lhs != resolved and "::" in resolved:
        aliases[lhs] = resolved


def _propagate_rs_rebinds(
    rebinds: Sequence[tuple[str, str]],
    val_nodes: Sequence[tuple[str, ts.Node]],
    aliases: dict[str, str],
    str_consts: dict[str, str],
) -> None:
    for _ in range(3):
        for lhs, rhs in rebinds:
            _step_rs_alias_rebind(lhs, rhs, aliases, str_consts)
        for lhs, val in val_nodes:
            s_val = _resolve_rs_str_node(val, aliases, str_consts)
            if s_val is not None and lhs not in str_consts:
                str_consts[lhs] = s_val


def _step_rs_pass1_node(
    node: ts.Node,
    aliases: dict[str, str],
    rebinds: list[tuple[str, str]],
    val_nodes: list[tuple[str, ts.Node]],
) -> None:
    if node.type == "use_declaration":
        _record_rs_use_aliases(node_text(node), aliases)
        return
    if node.type == "type_item":
        n_n = node.child_by_field_name("name")
        t_n = node.child_by_field_name("type")
        if n_n is not None and t_n is not None:
            rebinds.append((node_text(n_n).strip(), re.sub(r"\s+", "", node_text(t_n))[:256]))
        return
    if node.type in {"let_declaration", "const_item"}:
        pair = _extract_rs_let_lhs_val(node)
        if pair is not None:
            val_nodes.append(pair)
            rhs = re.sub(r"\s+", "", node_text(pair[1]))[:256]
            if rhs:
                rebinds.append((pair[0], rhs))


def _step_rs_pass2_node(
    node: ts.Node,
    aliases: Mapping[str, str],
    str_consts: Mapping[str, str],
    vec_lists: dict[str, list[str | None]],
) -> None:
    if node.type in {"let_declaration", "const_item"}:
        l_pair = _extract_rs_let_lhs_val(node)
        if l_pair is not None:
            seq = _eval_rs_seq_expr(l_pair[1], aliases, str_consts, vec_lists)
            if seq is not None:
                vec_lists[l_pair[0]] = seq
        return
    if node.type == "call_expression":
        _apply_rs_vec_mut_call(node, aliases, str_consts, vec_lists)


def _step_rs_ambig_node(node: ts.Node, ambig: set[str], counts: dict[str, int]) -> None:
    if node.type in {"parameter", "closure_parameters"}:
        pat = node.child_by_field_name("pattern") if node.type == "parameter" else node
        ambig.update(_identifiers_in_rs_node(pat))
        return
    if node.type in {"let_declaration", "const_item", "static_item", "for_expression"}:
        fld = "name" if node.type in {"const_item", "static_item"} else "pattern"
        for k in _identifiers_in_rs_node(node.child_by_field_name(fld)):
            counts[k] = counts.get(k, 0) + 1
        return
    if node.type == "assignment_expression" and (lf := node.child_by_field_name("left")):
        if lf.type == "identifier":
            k = node_text(lf).strip()
            counts[k] = counts.get(k, 0) + 1
        else:
            ambig.update(_identifiers_in_rs_node(lf))


def _collect_rs_ambig_vars(cst_nodes: Sequence[ts.Node]) -> set[str]:
    ambig: set[str] = set()
    counts: dict[str, int] = {}
    for node in cst_nodes:
        _step_rs_ambig_node(node, ambig, counts)
    ambig.update(k for k, cnt in counts.items() if cnt > 1)
    return ambig


def _collect_rs_exec_env(root: ts.Node) -> _RsExecEnv:
    aliases: dict[str, str] = {}
    str_consts: dict[str, str] = {}
    rebinds: list[tuple[str, str]] = []
    val_nodes: list[tuple[str, ts.Node]] = []
    cst_nodes = tuple(iter_cst_nodes(root))
    reassigned = _collect_rs_ambig_vars(cst_nodes)
    for node in cst_nodes:
        _step_rs_pass1_node(node, aliases, rebinds, val_nodes)
    for k in reassigned:
        str_consts.pop(k, None)
    _propagate_rs_rebinds(rebinds, val_nodes, aliases, str_consts)
    for k in reassigned:
        str_consts.pop(k, None)
    vec_lists: dict[str, list[str | None]] = {}
    for node in cst_nodes:
        _step_rs_pass2_node(node, aliases, str_consts, vec_lists)
    for k in reassigned:
        vec_lists.pop(k, None)
    return _RsExecEnv(
        aliases=MappingProxyType(aliases),
        str_consts=MappingProxyType(str_consts),
        vec_consts=MappingProxyType({k: tuple(v) for k, v in vec_lists.items()}),
    )


def _identifiers_in_rs_node(node: ts.Node | None) -> set[str]:
    if node is None:
        return set()
    return {node_text(i) for i in iter_cst_nodes(node) if i.type == "identifier"}


def _check_rs_unsafe_node(file_path: str, node: ts.Node, _in_test: bool) -> list[RawDiscrepancy]:
    msg = "Unwaived 'unsafe' block bypasses Rust borrow/memory safety guarantees."
    rem = "Eliminate unsafe block or register a narrow safety-justified variance."
    return [_rs_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


def _check_rs_loop_node(file_path: str, node: ts.Node, _in_test: bool) -> list[RawDiscrepancy]:
    body = node.child_by_field_name("body")
    if body is not None and ".tick(" in node_text(body):
        return []
    label = node.type.replace("_expression", "")
    msg = f"Rust '{label}' omits a '.tick()' step budget."
    rem = "Use a bounded iterator range or tick an explicit step budget."
    return [_rs_disc("JBC-FLT-004", node_span(file_path, node), msg, rem)]


def _check_rs_let_node(file_path: str, node: ts.Node, in_test: bool) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    pat = node.child_by_field_name("pattern")
    val = node.child_by_field_name("value")
    if (
        not in_test
        and pat is not None
        and node_text(pat).strip() == "_"
        and val is not None
        and val.type == "call_expression"
    ):
        msg = "Wildcard 'let _ = call()' silently discards Result/error outcome."
        rem = "Propagate error via '?' or match explicitly on Ok/Err."
        out.append(_rs_disc("JBC-FLT-001", node_span(file_path, node), msg, rem))
    if pat is not None and val is not None and val.type in {"string_literal", "raw_string_literal"}:
        ident = node_text(pat).replace("mut ", "").strip()
        lit = unquote_cst_string(node_text(val))
        if ident and lit and is_sensitive_identifier(ident) and lit.lower() != ident.lower():
            msg = f"Sensitive identifier '{ident}' assigned a hardcoded literal."
            rem = "Load secret at runtime rather than embedding string literals."
            out.append(_rs_disc("JBC-SEC-002", node_span(file_path, node, ident), msg, rem))
    return out


def _check_rs_static_node(file_path: str, node: ts.Node, _in_test: bool) -> list[RawDiscrepancy]:
    if not any(c.type == "mutable_specifier" for c in node.children):
        return []
    msg = "'static mut' introduces unsynchronized global mutable state."
    rem = "Thread explicit owned/borrowed state rather than static mut."
    return [_rs_disc("JBC-OBS-002", node_span(file_path, node), msg, rem)]


def _check_rs_attr_node(file_path: str, node: ts.Node, _in_test: bool) -> list[RawDiscrepancy]:
    txt = node_text(node).strip()
    if re.search(_RS_SUPPRESSION_RE, txt) is None:
        return []
    msg = f"Compiler/Clippy lint suppression '{txt[:120]}' requires variance."
    rem = "Resolve underlying lint diagnostic or attach a signed CodeVariance."
    return [_rs_disc("JBC-VRF-004", node_span(file_path, node), msg, rem)]


def _check_rs_test_macro_tautology(span: SourceSpan, full: str) -> list[RawDiscrepancy]:
    if full in {"assert!(true)", "assert!(false)"}:
        return [
            RawDiscrepancy(
                code_id="JBC-VRF-001",
                location=span,
                message=f"Vacuous test assertion '{full}'.",
                remediation="Assert a falsifiable behavioral property of the target unit.",
            )
        ]
    eq_m = re.match(r"^assert_eq!\(([^,]+),([^,)]+)\)$", full)
    if eq_m is not None and eq_m.group(1) == eq_m.group(2):
        return [
            RawDiscrepancy(
                code_id="JBC-VRF-001",
                location=span,
                message=f"Reflexive tautology '{full[:80]}' compares identical expressions.",
                remediation="Compare computed result against independent expected value.",
            )
        ]
    return []


def _check_rs_macro_node(file_path: str, node: ts.Node, in_test: bool) -> list[RawDiscrepancy]:
    m_node = node.child_by_field_name("macro")
    m_name = node_text(m_node).strip() if m_node is not None else ""
    full = re.sub(r"\s+", "", node_text(node))
    span = node_span(file_path, node)
    out: list[RawDiscrepancy] = []

    if m_name == "dbg" or (not in_test and m_name in {"println", "eprintln"}):
        out.append(
            RawDiscrepancy(
                code_id="JBC-OBS-001",
                location=span,
                message=f"Unstructured '{m_name}!' macro in production Rust module.",
                remediation="Emit structured tracing events or return typed Result values.",
            )
        )
    if not in_test and m_name in {"todo", "unimplemented"}:
        out.append(
            RawDiscrepancy(
                code_id="JBC-VRF-002",
                location=span,
                message=f"Unimplemented '{m_name}!()' stub macro in production Rust code.",
                remediation="Implement complete contract behavior before occupancy.",
            )
        )
    if not in_test and m_name == "panic" and full in {"panic!()", 'panic!("")'}:
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-002",
                location=span,
                message="Empty 'panic!()' omits actionable failure diagnostics.",
                remediation="Return a typed Err(...) or provide invariant failure details.",
            )
        )
    if in_test and m_name in {"assert", "assert_eq"}:
        out.extend(_check_rs_test_macro_tautology(span, full))
    return out


def _check_rs_call_err_handling(
    span: SourceSpan,
    callee: str,
    args_txt: str,
    in_test: bool,
) -> list[RawDiscrepancy]:
    if in_test or "." not in callee:
        return []
    out: list[RawDiscrepancy] = []
    tail = callee.rsplit(".", maxsplit=1)[-1].rsplit("::", maxsplit=1)[-1]
    if tail in {"unwrap", "expect"}:
        out.append(
            RawDiscrepancy(
                code_id="JBC-DBC-003",
                location=span,
                message=f"'.{tail}()' in production Rust converts Option/Result into panic.",
                remediation="Propagate via '?' or handle None/Err branches exhaustively.",
            )
        )
    if tail == "ok" and args_txt == "()":
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-001",
                location=span,
                message="Result '.ok()' silently discards error payload without logging/chaining.",
                remediation="Propagate error via '?' or inspect/wrap the Err variant.",
            )
        )
    if tail == "map_err" and "|_|" in args_txt:
        out.append(
            RawDiscrepancy(
                code_id="JBC-FLT-002",
                location=span,
                message="'.map_err(|_| ...)' discards underlying source error cause.",
                remediation="Preserve causal chain by wrapping source error in #[source] variant.",
            )
        )
    return out


def _enclosing_rs_fn_body(node: ts.Node) -> ts.Node | None:
    curr = node.parent
    budget = LoopBudget(max_steps=128)
    while curr is not None:
        budget.tick()
        if curr.type in {"function_item", "closure_expression"}:
            return curr.child_by_field_name("body")
        curr = curr.parent
    return None


def _rs_arg_is_formatted_sql_alias(call: ts.Node, args_txt: str) -> bool:
    if "format!(" in args_txt:
        return True
    args_node = call.child_by_field_name("arguments")
    if args_node is None or not args_node.named_children:
        return False
    first_ids = _identifiers_in_rs_node(args_node.named_children[0])
    body = _enclosing_rs_fn_body(call)
    if not first_ids or body is None:
        return False
    for sub in iter_local_cst_nodes(body, RS_SCOPE_BOUNDARIES):
        if sub.type == "let_declaration":
            lhs_ids = _identifiers_in_rs_node(sub.child_by_field_name("pattern"))
            val = sub.child_by_field_name("value")
            if (lhs_ids & first_ids) and val is not None and "format!(" in node_text(val):
                return True
    return False


def _extract_rs_arg_call_tokens(
    method_name: str,
    arg_node: ts.Node,
    env: _RsExecEnv,
) -> list[str | None]:
    if method_name == "arg":
        return [_resolve_rs_str_node(arg_node, env.aliases, env.str_consts)]
    seq = _eval_rs_seq_expr(arg_node, env.aliases, env.str_consts, env.vec_consts)
    return seq if seq is not None else [None]


def _next_rs_chained_call(curr: ts.Node) -> tuple[ts.Node, str] | None:
    parent = curr.parent
    if (
        parent is None
        or parent.type != "field_expression"
        or parent.child_by_field_name("value") != curr
    ):
        return None
    gparent = parent.parent
    if (
        gparent is None
        or gparent.type != "call_expression"
        or gparent.child_by_field_name("function") != parent
    ):
        return None
    fld_n = parent.child_by_field_name("field")
    return gparent, (node_text(fld_n).strip() if fld_n is not None else "")


def _append_rs_chain_arg_tokens(
    root_expr: ts.Node,
    env: _RsExecEnv,
    tokens: list[str | None],
) -> ts.Node:
    curr = root_expr
    budget = LoopBudget(max_steps=32)
    while curr.parent is not None:
        budget.tick()
        nxt = _next_rs_chained_call(curr)
        if nxt is None:
            break
        m_call, m_name = nxt
        m_args = m_call.child_by_field_name("arguments")
        if m_name in {"arg", "args"} and m_args and m_args.named_children:
            tokens.extend(_extract_rs_arg_call_tokens(m_name, m_args.named_children[0], env))
        curr = m_call
    return curr


def _is_rs_receiver_after(sub: ts.Node, ident: str, min_byte: int) -> bool:
    if sub.type != "identifier" or sub.start_byte <= min_byte or node_text(sub).strip() != ident:
        return False
    p = sub.parent
    return p is not None and p.type == "field_expression" and p.child_by_field_name("value") == sub


def _extract_rs_split_cmd_binding(chain_top: ts.Node) -> tuple[str, int]:
    cur = chain_top.parent
    budget = LoopBudget(max_steps=32)
    while cur is not None and cur.type in {
        "block",
        "parenthesized_expression",
        "expression_statement",
    }:
        budget.tick()
        cur = cur.parent
    if cur is None:
        return "", 0
    if cur.type == "let_declaration":
        pat = cur.child_by_field_name("pattern")
        return (node_text(pat).replace("mut ", "").strip() if pat is not None else ""), cur.end_byte
    if cur.type == "assignment_expression":
        left = cur.child_by_field_name("left")
        return (node_text(left).strip() if left is not None else ""), cur.end_byte
    return "", 0


def _expand_rs_cmd_ids(ident: str, body_nodes: Sequence[ts.Node]) -> set[str]:
    cmd_ids = {ident}
    for _ in range(3):
        for sub in body_nodes:
            if (
                sub.type == "let_declaration"
                and (lp := _extract_rs_let_lhs_val(sub))
                and re.sub(r"[\s&]+", "", node_text(lp[1]).replace("mut ", "")) in cmd_ids
            ):
                cmd_ids.add(lp[0])
    return cmd_ids


def _collect_rs_split_cmd_tokens(
    chain_top: ts.Node,
    call: ts.Node,
    env: _RsExecEnv,
    tokens: list[str | None],
) -> None:
    ident, after_byte = _extract_rs_split_cmd_binding(chain_top)
    body = _enclosing_rs_fn_body(call)
    if not ident or not ident.isidentifier() or body is None:
        return
    body_nodes = tuple(iter_cst_nodes(body))
    cmd_ids = _expand_rs_cmd_ids(ident, body_nodes)
    for sub in body_nodes:
        if any(_is_rs_receiver_after(sub, cid, after_byte) for cid in cmd_ids):
            _append_rs_chain_arg_tokens(sub, env, tokens)


def _is_rs_command_shell_hazard(call: ts.Node, env: _RsExecEnv) -> bool:
    args_node = call.child_by_field_name("arguments")
    if args_node is None or not args_node.named_children:
        return False
    tokens: list[str | None] = [
        _resolve_rs_str_node(args_node.named_children[0], env.aliases, env.str_consts)
    ]
    chain_top = _append_rs_chain_arg_tokens(call, env, tokens)
    _collect_rs_split_cmd_tokens(chain_top, call, env, tokens)
    return has_shell_exec_vector(tokens)


def _rs_body_has_timeout_call(body: ts.Node) -> bool:
    for sub in iter_local_cst_nodes(body, RS_SCOPE_BOUNDARIES):
        if sub.type == "call_expression":
            fn = sub.child_by_field_name("function")
            fn_txt = re.sub(r"\s+", "", node_text(fn)) if fn is not None else ""
            if fn_txt.endswith((".wait_timeout", "::timeout")) or fn_txt == "timeout":
                return True
    return False


def _rs_cmd_waits_without_timeout(call: ts.Node) -> bool:
    body = _enclosing_rs_fn_body(call)
    if body is not None and _rs_body_has_timeout_call(body):
        return False
    chain_top = call
    cur = call.parent
    budget = LoopBudget(max_steps=32)
    while cur is not None and cur.type in {
        "field_expression",
        "call_expression",
        "try_expression",
        "await_expression",
    }:
        budget.tick()
        chain_top = cur
        if cur.type == "field_expression":
            f_n = cur.child_by_field_name("field")
            if f_n is not None and node_text(f_n).strip() in {
                "status",
                "output",
                "wait",
                "wait_with_output",
            }:
                return True
        cur = cur.parent
    ident, after_byte = _extract_rs_split_cmd_binding(chain_top)
    if not ident or body is None:
        return False
    return any(
        sub.start_byte >= after_byte
        and sub.type == "call_expression"
        and node_text(sub).startswith(f"{ident}.")
        and any(
            m in node_text(sub) for m in (".status(", ".output(", ".wait(", ".wait_with_output(")
        )
        for sub in iter_local_cst_nodes(body, RS_SCOPE_BOUNDARIES)
    )


def _rs_disc(code_id: str, span: SourceSpan, message: str, remediation: str) -> RawDiscrepancy:
    return RawDiscrepancy(code_id=code_id, location=span, message=message, remediation=remediation)


def _check_rs_call_injection(
    span: SourceSpan, call: ts.Node, callee: str, args_txt: str, env: _RsExecEnv
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    if callee.lstrip(":") in _RS_BANNED_FFI_CALLS:
        msg = f"Prohibited FFI or unsafe bit cast '{callee}()' violates JBC-SEC-001."
        rem = "Use safe TryFrom/From conversions or statically verified Rust APIs."
        out.append(_rs_disc("JBC-SEC-001", span, msg, rem))
    if callee.endswith((".execute", ".query")) and _rs_arg_is_formatted_sql_alias(call, args_txt):
        msg = "SQL sink receives dynamically formatted query via 'format!(...)'."
        rem = "Use parameterized SQL placeholders and bound parameters."
        out.append(_rs_disc("JBC-SEC-001", span, msg, rem))
    if callee.lstrip(":") in _RS_COMMAND_CTORS and _is_rs_command_shell_hazard(call, env):
        msg = 'Shell call \'Command::new("sh").arg("-c")\' enables injection.'
        rem = "Invoke target binary directly with explicit argument vectors."
        out.append(_rs_disc("JBC-SEC-001", span, msg, rem))
    return out


def _check_rs_call_resources(
    span: SourceSpan, call: ts.Node, callee: str, in_test: bool
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    tail = callee.rsplit(".", maxsplit=1)[-1].rsplit("::", maxsplit=1)[-1]
    if (
        not in_test
        and callee.lstrip(":") in _RS_COMMAND_CTORS
        and _rs_cmd_waits_without_timeout(call)
    ):
        msg = f"Blocking subprocess '{callee}()' waits without a bounded timeout."
        out.append(
            _rs_disc(
                "JBC-FLT-003",
                span,
                msg,
                "Use wait_timeout(...) or tokio::time::timeout(...) around execution.",
            )
        )
    if callee in {"reqwest::get", "TcpStream::connect", "std::net::TcpStream::connect"}:
        msg = f"Blocking/network call '{callee}()' omits an explicit timeout."
        out.append(
            _rs_disc(
                "JBC-FLT-003",
                span,
                msg,
                "Use Client::builder().timeout(...) or connect_timeout(...).",
            )
        )
    if callee in {"std::mem::forget", "mem::forget"}:
        out.append(
            _rs_disc(
                "JBC-FLT-003",
                span,
                "'mem::forget()' intentionally leaks RAII Drop cleanup.",
                "Allow deterministic Drop execution at scope exit.",
            )
        )
    if (
        callee in {"tokio::spawn", "thread::spawn", "std::thread::spawn"}
        and call.parent is not None
        and call.parent.type == "expression_statement"
    ):
        msg = f"Detached '{callee}()' drops JoinHandle without supervision."
        out.append(
            _rs_disc(
                "JBC-FLT-005",
                span,
                msg,
                "Track tasks inside a tokio::task::JoinSet or thread::scope.",
            )
        )
    is_slurp = callee in _RS_UNBOUNDED_FS_CALLS or tail in {"read_to_end", "read_to_string"}
    if not in_test and is_slurp and ".take(" not in node_text(call):
        msg = f"Unbounded read '{callee}()' risks OOM on oversized inputs."
        out.append(_rs_disc("JBC-FLT-006", span, msg, "Cap reader via 'reader.take(MAX_BYTES)'."))
    return out


def _check_rs_call_paths_and_env(
    span: SourceSpan, callee: str, args_node: ts.Node | None, in_test: bool
) -> list[RawDiscrepancy]:
    out: list[RawDiscrepancy] = []
    first_arg = args_node.named_children[0] if args_node and args_node.named_children else None
    if (
        not in_test
        and callee in RS_RAW_PATH_SINKS
        and first_arg is not None
        and first_arg.type
        in {"string_literal", "raw_string_literal", "identifier", "macro_invocation"}
    ):
        msg = f"Filesystem sink '{callee}()' invoked with uncontained raw path."
        rem = "Canonicalize and verify path prefix containment before access."
        out.append(_rs_disc("JBC-SEC-005", span, msg, rem))
    if (
        not in_test
        and callee in _RS_UNANCHORED_PATH_CTORS
        and first_arg is not None
        and first_arg.type in {"string_literal", "raw_string_literal"}
    ):
        msg = f"Path constructor '{callee}()' invoked with hardcoded literal."
        rem = "Derive paths from env::current_dir() or CARGO_MANIFEST_DIR."
        out.append(_rs_disc("JBC-SEC-006", span, msg, rem))
    env_mut_calls = {"std::env::set_var", "env::set_var", "std::env::remove_var", "env::remove_var"}
    if callee in {"rand::random", "thread_rng"} or (not in_test and callee in env_mut_calls):
        msg = f"Global nondeterminism or process-env mutation via '{callee}()'."
        out.append(_rs_disc("JBC-OBS-003", span, msg, "Inject seeded StdRng or immutable config."))
    return out


_RS_SINK_REFS: Final[frozenset[str]] = _RS_COMMAND_CTORS | _RS_BANNED_FFI_CALLS


def _is_rs_in_use_decl(node: ts.Node) -> bool:
    cur = node.parent
    budget = LoopBudget(max_steps=16)
    while cur is not None:
        budget.tick()
        if cur.type == "use_declaration":
            return True
        cur = cur.parent
    return False


def _check_rs_sink_ref_node(
    file_path: str, node: ts.Node, env: _RsExecEnv, in_test: bool
) -> list[RawDiscrepancy]:
    p = node.parent
    if in_test or p is None or p.type == "scoped_identifier" or _is_rs_in_use_decl(node):
        return []
    if p.type == "call_expression" and p.child_by_field_name("function") == node:
        return []
    if (
        p.type == "generic_function"
        and p.parent is not None
        and p.parent.type == "call_expression"
        and p.parent.child_by_field_name("function") == p
    ):
        return []
    if node.type == "identifier" and node_text(node).strip() not in env.aliases:
        return []
    resolved = _resolve_rs_alias_str(re.sub(r"\s+", "", node_text(node)), env.aliases).lstrip(":")
    if resolved not in _RS_SINK_REFS:
        return []
    msg = f"Sink '{resolved}' referenced as a first-class callable."
    rem = "Invoke process/FFI APIs directly with statically verified arguments."
    return [_rs_disc("JBC-SEC-001", node_span(file_path, node), msg, rem)]


def _check_rs_call_node(
    file_path: str, call: ts.Node, in_test: bool, env: _RsExecEnv
) -> list[RawDiscrepancy]:
    callee = _resolve_rs_alias_str(_rs_callee_name(call), env.aliases)
    args_node = call.child_by_field_name("arguments")
    args_txt = node_text(args_node) if args_node is not None else "()"
    span = node_span(file_path, call)
    return [
        *_check_rs_call_err_handling(span, callee, args_txt, in_test),
        *_check_rs_call_injection(span, call, callee, args_txt, env),
        *_check_rs_call_resources(span, call, callee, in_test),
        *_check_rs_call_paths_and_env(span, callee, args_node, in_test),
    ]


_RS_NODE_SCANNERS: Final[Mapping[str, _RsNodeScanner]] = MappingProxyType(
    {
        "unsafe_block": _check_rs_unsafe_node,
        "loop_expression": _check_rs_loop_node,
        "while_expression": _check_rs_loop_node,
        "let_declaration": _check_rs_let_node,
        "static_item": _check_rs_static_node,
        "attribute_item": _check_rs_attr_node,
        "inner_attribute_item": _check_rs_attr_node,
        "macro_invocation": _check_rs_macro_node,
    }
)


@jezz_callable
def scan_rust_cst_hazards(
    file_path: IdentifierStr,
    root: GuardedTsNode,
    test_ids: Annotated[AbstractSet[NonNegativeInt], Field(max_length=250_000)],
    *,
    unit_is_test: bool = False,
) -> list[RawDiscrepancy]:
    """Scan a Rust CST ``root`` for Articles I-VI node-level discrepancies."""
    env = _collect_rs_exec_env(root)
    out: list[RawDiscrepancy] = []
    for node in iter_cst_nodes(root):
        in_test = unit_is_test or (node.id in test_ids)
        if node.type == "call_expression":
            out.extend(_check_rs_call_node(file_path, node, in_test, env))
            continue
        if node.type in {"scoped_identifier", "identifier"}:
            out.extend(_check_rs_sink_ref_node(file_path, node, env, in_test))
        scanner = _RS_NODE_SCANNERS.get(node.type)
        if scanner is not None:
            out.extend(scanner(file_path, node, in_test))
    return out
