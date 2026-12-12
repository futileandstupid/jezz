"""Polyglot CST (TypeScript, Rust, Go) and unified workspace SMT VCGen (Track 27)."""

import dataclasses
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final

import tree_sitter as ts
import tree_sitter_go
import tree_sitter_rust
import tree_sitter_typescript
from pydantic import Field

import jezz.codes.polyglot_ir as _pir
import jezz.codes.smt.ir as _ir
import jezz.codes.smt.summaries as _sum
import jezz.codes.smt.vcgen_py as _vpy
import jezz.codes.smt.vcgen_py_ext as _pye
import jezz.guards as _g
from jezz.codes.polyglot import iter_cst_nodes, node_text

_MAX_CST_DEPTH: Final[int] = 64
_MAX_STMT_BUDGET: Final[int] = 512

_TS_LANG: Final[ts.Language] = ts.Language(tree_sitter_typescript.language_typescript())
_TSX_LANG: Final[ts.Language] = ts.Language(tree_sitter_typescript.language_tsx())
_RS_LANG: Final[ts.Language] = ts.Language(tree_sitter_rust.language())
_GO_LANG: Final[ts.Language] = ts.Language(tree_sitter_go.language())

_CALL_NODES_RAW: Final[str] = (
    "function_declaration method_definition arrow_function function_item method_declaration"
)
_ASGN_NODES_RAW: Final[str] = (
    "lexical_declaration variable_declaration let_declaration "
    "short_var_declaration var_declaration assignment_statement"
)
_CALLABLE_NODE_TYPES: Final[frozenset[str]] = frozenset(_CALL_NODES_RAW.split())
_ASSIGN_CST_TYPES: Final[frozenset[str]] = frozenset(_ASGN_NODES_RAW.split())
_ZOD_SCHEMA_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:const|export\s+const)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*z\s*\.\s*object\(\{([\s\S]*?)}\)([^\n;]*)"
)
_ZOD_OPAQUE_CHAIN_RE: Final[re.Pattern[str]] = re.compile(
    r"\.(?:refine|superRefine|transform)\s*\("
)
_RS_CONTRACT_ATTR_RE: Final[re.Pattern[str]] = re.compile(
    r"#\[\s*(?:[A-Za-z_][A-Za-z0-9_]*::)*(?:requires|ensures|invariant)\b"
)
_ZOD_FIELD_RE: Final[re.Pattern[str]] = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*z\.(number|string|boolean)\(\)([^\n,;]*)"
)
_ZOD_CALL_RE: Final[re.Pattern[str]] = re.compile(
    r"\.(min|max|gt|lt|positive|nonnegative|int)\(\s*(-?[0-9][0-9_]*(?:\.[0-9_]+)?)?\s*\)"
)
_TS_ZOD_INFER_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:z\s*\.\s*)?infer<\s*typeof\s+([A-Za-z_][A-Za-z0-9_]*)\s*>$"
)
_RS_INTERIOR_MUT_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:Cell|RefCell|UnsafeCell|OnceCell|LazyCell|Mutex|RwLock|Atomic[A-Za-z0-9_]*)\b"
)
_POLY_CALL_SCAN_RE: Final[re.Pattern[str]] = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_LEN_CALL_RE: Final[re.Pattern[str]] = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\.(?:length|len\(\))")
_BRACE_UNICODE_RE: Final[re.Pattern[str]] = re.compile(r"\\u\{([0-9A-Fa-f]{1,6})\}")
_MATH_FN_RE: Final[re.Pattern[str]] = re.compile(r"\bMath\.(abs|min|max)\(")
_GO_ERR_RETURN_RE: Final[re.Pattern[str]] = re.compile(r",\s*(?:err|Err)[A-Za-z0-9_]*\s*$")
_RAW_ASSERT_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:^|[^A-Za-z0-9_.])(?:debug_assert!|assert!|console\.assert|assert)\s*\("
)
_POLY_CONTRACT_MARKERS = ("@requires", "@ensures", "#[requires", "#[ensures", "#[invariant")
_TRUNC_DIV_LANGS = frozenset((_pir.SupportedLanguage.RUST, _pir.SupportedLanguage.GO))
_TRUNC_MOD_LANGS = _TRUNC_DIV_LANGS | frozenset((_pir.SupportedLanguage.TYPESCRIPT,))


@dataclass(frozen=True)
class _CstLowerCtx:
    language: _pir.SupportedLanguage
    loop: _g.LoopBudget
    is_tail_expr: bool
    field_rewrites: Mapping[str, str] = MappingProxyType({})
    caller_vars: tuple[_ir.SymbolicVar, ...] = ()
    modular: _sum.PyModularLowerSpec | None = None
    sink: _sum.SummaryCallSink | None = None


def _select_ts_lang(unit: _pir.PolyglotUnit) -> ts.Language:
    if unit.language == _pir.SupportedLanguage.RUST:
        return _RS_LANG
    if unit.language == _pir.SupportedLanguage.GO:
        return _GO_LANG
    return _TSX_LANG if PurePosixPath(unit.file_path).suffix.lower() == ".tsx" else _TS_LANG


def _trunc_int_div(lhs: _ir.SmtExpr, rhs: _ir.SmtExpr) -> _ir.SmtExpr:
    B, U, zero = _ir.SmtBinaryOp, _ir.SmtUnaryOp, _ir.SmtConstInt(value=0)
    neg_l, neg_r = _ir.SmtUnary(op=U.NEG, operand=lhs), _ir.SmtUnary(op=U.NEG, operand=rhs)
    ge_l = _ir.SmtBinary(op=B.GE, left=lhs, right=zero)
    q_pp = _ir.SmtBinary(op=B.FLOORDIV, left=lhs, right=rhs)
    q_np = _ir.SmtUnary(op=U.NEG, operand=_ir.SmtBinary(op=B.FLOORDIV, left=neg_l, right=rhs))
    q_pn = _ir.SmtUnary(op=U.NEG, operand=_ir.SmtBinary(op=B.FLOORDIV, left=lhs, right=neg_r))
    q_nn = _ir.SmtBinary(op=B.FLOORDIV, left=neg_l, right=neg_r)
    pos_q = _ir.SmtIte(cond=ge_l, then_expr=q_pp, else_expr=q_np)
    neg_q = _ir.SmtIte(cond=ge_l, then_expr=q_pn, else_expr=q_nn)
    return _ir.SmtIte(
        cond=_ir.SmtBinary(op=B.GE, left=rhs, right=zero), then_expr=pos_q, else_expr=neg_q
    )


def _is_int_expr(expr: _ir.SmtExpr, *, remaining_depth: int = 16) -> bool:
    if remaining_depth <= 0:
        return False
    if isinstance(expr, _ir.SmtConstInt | _ir.SmtLen):
        return True
    d = remaining_depth - 1
    if isinstance(expr, _ir.SmtUnary) and expr.op in {_ir.SmtUnaryOp.NEG, _ir.SmtUnaryOp.ABS}:
        return _is_int_expr(expr.operand, remaining_depth=d)
    if isinstance(expr, _ir.SmtIte):
        return _is_int_expr(expr.then_expr, remaining_depth=d) and _is_int_expr(
            expr.else_expr, remaining_depth=d
        )
    B = _ir.SmtBinaryOp
    if isinstance(expr, _ir.SmtBinary) and expr.op in {B.ADD, B.SUB, B.MUL, B.FLOORDIV, B.MOD}:
        return _is_int_expr(expr.left, remaining_depth=d) and _is_int_expr(
            expr.right, remaining_depth=d
        )
    return getattr(expr, "sort", None) == _ir.SmtSort.INT


def _rewrite_poly_bin(
    op: _ir.SmtBinaryOp, lhs: _ir.SmtExpr, rhs: _ir.SmtExpr, language: _pir.SupportedLanguage
) -> _ir.SmtExpr:
    B = _ir.SmtBinaryOp
    if _is_int_expr(lhs) and _is_int_expr(rhs):
        if op == B.TRUEDIV and language in _TRUNC_DIV_LANGS:
            return _trunc_int_div(lhs, rhs)
        if op == B.MOD:
            mul = _ir.SmtBinary(op=B.MUL, left=_trunc_int_div(lhs, rhs), right=rhs)
            return _ir.SmtBinary(op=B.SUB, left=lhs, right=mul)
    return _ir.SmtBinary(op=op, left=lhs, right=rhs)


def _rewrite_poly_div(
    expr: _ir.SmtExpr, language: _pir.SupportedLanguage, *, remaining_depth: int = _MAX_CST_DEPTH
) -> _ir.SmtExpr:
    if remaining_depth <= 0 or language not in _TRUNC_MOD_LANGS:
        return expr
    d = remaining_depth - 1
    if isinstance(expr, _ir.SmtUnary):
        return _ir.SmtUnary(
            op=expr.op, operand=_rewrite_poly_div(expr.operand, language, remaining_depth=d)
        )
    if isinstance(expr, _ir.SmtIte):
        c = _rewrite_poly_div(expr.cond, language, remaining_depth=d)
        t = _rewrite_poly_div(expr.then_expr, language, remaining_depth=d)
        e = _rewrite_poly_div(expr.else_expr, language, remaining_depth=d)
        return _ir.SmtIte(cond=c, then_expr=t, else_expr=e)
    if not isinstance(expr, _ir.SmtBinary):
        return expr
    lhs = _rewrite_poly_div(expr.left, language, remaining_depth=d)
    rhs = _rewrite_poly_div(expr.right, language, remaining_depth=d)
    return _rewrite_poly_bin(expr.op, lhs, rhs, language)


def _rewrite_poly_unquoted(chunk: str, field_rewrites: Mapping[str, str]) -> str:
    step = chunk
    for dot_k, var_v in sorted(field_rewrites.items(), key=lambda kv: -len(kv[0])):
        step = re.sub(rf"\b{re.escape(dot_k)}\b", var_v, step)
    return _MATH_FN_RE.sub(r"\1(", _LEN_CALL_RE.sub(r"len(\1)", step))


def _parse_poly_expr_text(
    raw_text: str,
    var_sorts: Mapping[str, _ir.SmtSort],
    language: _pir.SupportedLanguage,
    *,
    field_rewrites: Mapping[str, str] = MappingProxyType({}),
    ctx: _CstLowerCtx | None = None,
) -> _ir.SmtExpr | None:
    step = _BRACE_UNICODE_RE.sub(
        lambda m: f"\\U{cp:08x}" if (cp := int(m.group(1), 16)) <= 0x10FFFF else m.group(0),
        raw_text.strip().rstrip(";"),
    )
    step = _pye.map_unquoted_directive_spans(
        step[:4096], lambda ch: _rewrite_poly_unquoted(ch, field_rewrites)
    )
    if ctx and ctx.modular and ctx.sink and ctx.modular.summaries:
        parsed = _vpy.lower_poly_expr_with_summaries(
            step[:4096], var_sorts, ctx.caller_vars, ctx.modular, ctx.sink
        )
    else:
        parsed = _vpy.parse_contract_directive_expr(step[:4096], var_sorts)
    return _rewrite_poly_div(parsed, language) if parsed is not None else None


def _unwrap_return_expr_text(raw_ret: str, language: _pir.SupportedLanguage) -> str:
    cleaned = raw_ret.strip().removeprefix("return").strip().rstrip(";")
    if (
        language == _pir.SupportedLanguage.RUST
        and cleaned.startswith("Ok(")
        and cleaned.endswith(")")
    ):
        return cleaned[3:-1].strip()
    if language == _pir.SupportedLanguage.GO and "," in cleaned:
        parts = [p.strip() for p in cleaned.rsplit(",", maxsplit=1)]
        if len(parts) == 2 and parts[1] == "nil":
            return parts[0]
    return cleaned


def _unwrap_single_block_expr(block: ts.Node) -> ts.Node | None:
    if block.type == "else_clause" and block.named_children:
        block = block.named_children[0]
    if block.type != "block":
        return block
    named = [c for c in block.named_children if "comment" not in c.type]
    return named[0] if len(named) == 1 else None


def _lower_cond_value_expr(
    node: ts.Node, var_sorts: Mapping[str, _ir.SmtSort], ctx: _CstLowerCtx, *, remaining_depth: int
) -> _ir.SmtExpr | None:
    if remaining_depth <= 0:
        return None
    c_n = node.child_by_field_name("condition")
    t_b, e_b = node.child_by_field_name("consequence"), node.child_by_field_name("alternative")
    t_in = _unwrap_single_block_expr(t_b) if t_b is not None else None
    e_in = _unwrap_single_block_expr(e_b) if e_b is not None else None
    if c_n is None or t_in is None or e_in is None:
        return None
    d = remaining_depth - 1
    c = _lower_cst_expr_node(c_n, var_sorts, ctx, remaining_depth=d)
    t = _lower_cst_expr_node(t_in, var_sorts, ctx, remaining_depth=d)
    e = _lower_cst_expr_node(e_in, var_sorts, ctx, remaining_depth=d)
    return _ir.SmtIte(cond=c, then_expr=t, else_expr=e) if (c and t and e) else None


def _lower_cst_expr_node(
    node: ts.Node,
    var_sorts: Mapping[str, _ir.SmtSort],
    ctx: _CstLowerCtx,
    *,
    remaining_depth: int = _MAX_CST_DEPTH,
) -> _ir.SmtExpr | None:
    if remaining_depth <= 0:
        return None
    d = remaining_depth - 1
    if node.type == "parenthesized_expression" and node.named_children:
        return _lower_cst_expr_node(node.named_children[0], var_sorts, ctx, remaining_depth=d)
    if node.type in {"ternary_expression", "if_expression"}:
        return _lower_cond_value_expr(node, var_sorts, ctx, remaining_depth=d)
    return _parse_poly_expr_text(
        node_text(node), var_sorts, ctx.language, field_rewrites=ctx.field_rewrites, ctx=ctx
    )


def _block_statement_children(block: ts.Node) -> list[ts.Node]:
    children = [c for c in block.named_children if "comment" not in c.type]
    if len(children) == 1 and children[0].type == "statement_list":
        return [c for c in children[0].named_children if "comment" not in c.type]
    return children


def _is_abort_or_err_block(block: ts.Node) -> tuple[bool, bool]:
    stmts = _block_statement_children(block)
    if len(stmts) != 1:
        return False, False
    only, txt = stmts[0], node_text(stmts[0]).strip().rstrip(";")
    if only.type == "throw_statement" or txt.startswith("throw "):
        return True, False
    if txt.startswith(("panic(", "panic!(")):
        return False, True
    if only.type in {"return_statement", "return_expression"} or txt.startswith("return "):
        is_err = (
            "Err(" in txt
            or _GO_ERR_RETURN_RE.search(txt) is not None
            or "fmt.Errorf" in txt
            or "errors.New" in txt
        )
        return is_err, False
    return False, False


def _extract_assign_cst(
    stmt: ts.Node, local_sorts: dict[str, _ir.SmtSort], ctx: _CstLowerCtx, *, remaining_depth: int
) -> _ir.SmtStmt | None:
    cleaned = re.sub(r"^(?:const|let\s+mut|let|var)\s+", "", node_text(stmt).strip().rstrip(";"))
    sep = ":=" if ":=" in cleaned else ("=" if "=" in cleaned else "")
    if not sep:
        return None
    lhs_raw, rhs_raw = cleaned.split(sep, maxsplit=1)
    lhs_name = lhs_raw.split(":", maxsplit=1)[0].strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", lhs_name):
        return None
    rhs_n = next(
        (c for c in stmt.named_children if c.type in {"if_expression", "ternary_expression"}), None
    )
    val = (
        _lower_cst_expr_node(rhs_n, local_sorts, ctx, remaining_depth=remaining_depth - 1)
        if rhs_n is not None
        else _parse_poly_expr_text(
            rhs_raw, local_sorts, ctx.language, field_rewrites=ctx.field_rewrites, ctx=ctx
        )
    )
    if val is None:
        return None
    local_sorts[lhs_name] = _ir.infer_smt_expr_sort(val)
    if ctx.sink is not None:
        ctx.sink.sym_env[lhs_name] = _ir.subst_smt_vars(val, ctx.sink.sym_env) or val
    return _ir.SmtAssign(target=lhs_name, value=val)


def _extract_assert_cst(
    stmt: ts.Node, local_sorts: Mapping[str, _ir.SmtSort], ctx: _CstLowerCtx
) -> _ir.SmtAssert | None:
    pat = r"^(?:debug_assert!|assert!|console\.assert|assert)\s*\((.+)\)$"
    if (match := re.match(pat, node_text(stmt).strip().rstrip(";"), flags=re.DOTALL)) is None:
        return None
    arg_body = match.group(1).split(",", maxsplit=1)[0].strip()
    cond = _parse_poly_expr_text(
        arg_body, local_sorts, ctx.language, field_rewrites=ctx.field_rewrites, ctx=ctx
    )
    return _ir.SmtAssert(cond=cond) if cond is not None else None


def _clone_poly_branch_ctx(ctx: _CstLowerCtx, extra_fact: _ir.SmtExpr) -> _CstLowerCtx:
    if ctx.sink is None:
        return ctx
    sk = ctx.sink
    sub = dataclasses.replace(
        sk, sym_env=dict(sk.sym_env), path_facts=[*sk.path_facts, extra_fact], pending_stmts=[]
    )
    return dataclasses.replace(ctx, sink=sub)


def _lower_cst_else_branch(
    e_b: ts.Node | None, else_s: dict[str, _ir.SmtSort], ctx: _CstLowerCtx, *, remaining_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, int, str]:
    if e_b is None:
        return (), 0, ""
    inner = e_b.named_children[0] if (e_b.type == "else_clause" and e_b.named_children) else e_b
    if inner.type in {"if_statement", "if_expression"}:
        sub_br, sub_a, sub_err = _lower_cst_if(
            inner, else_s, ctx, remaining_depth=remaining_depth - 1
        )
        return (sub_br, sub_a, "") if sub_br is not None else (None, 0, sub_err)
    return _lower_cst_block(inner, else_s, ctx, remaining_depth=remaining_depth - 1)


def _flush_cst_sink(sink: _sum.SummaryCallSink | None) -> tuple[_ir.SmtStmt, ...]:
    if sink is None:
        return ()
    flushed = tuple(sink.pending_stmts)
    sink.pending_stmts.clear()
    return flushed


def _try_lower_cst_abort_if(
    t_b: ts.Node,
    cond: _ir.SmtExpr,
    sub_cond: _ir.SmtExpr,
    flushed: tuple[_ir.SmtStmt, ...],
    sink: _sum.SummaryCallSink | None,
) -> tuple[tuple[_ir.SmtStmt, ...], int, str] | None:
    is_err, is_panic = _is_abort_or_err_block(t_b)
    neg = _ir.SmtUnary(op=_ir.SmtUnaryOp.NOT, operand=cond)
    if is_err:
        if sink is not None:
            sink.path_facts.append(_ir.SmtUnary(op=_ir.SmtUnaryOp.NOT, operand=sub_cond))
        return (*flushed, _ir.SmtAssume(cond=neg)), 0, ""
    if is_panic:
        return (*flushed, _ir.SmtAssert(cond=neg)), 1, ""
    return None


def _sync_branch_step_counters(
    ctx: _CstLowerCtx, t_ctx: _CstLowerCtx, e_ctx: _CstLowerCtx, *, after_else: bool
) -> None:
    src, dst = (e_ctx, ctx) if after_else else (t_ctx, e_ctx)
    if dst.sink is not None and src.sink is not None:
        dst.sink.step_counter = src.sink.step_counter


def _lower_cst_if(
    stmt: ts.Node, local_sorts: dict[str, _ir.SmtSort], ctx: _CstLowerCtx, *, remaining_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, int, str]:
    if remaining_depth <= 0:
        return None, 0, "CST branch nesting exceeded symbolic depth budget."
    c_n = stmt.child_by_field_name("condition")
    t_b, e_b = stmt.child_by_field_name("consequence"), stmt.child_by_field_name("alternative")
    if c_n is None or t_b is None:
        return None, 0, "Malformed conditional CST node."
    if (
        cond := _lower_cst_expr_node(c_n, local_sorts, ctx, remaining_depth=remaining_depth - 1)
    ) is None:
        return None, 0, "Conditional expression uses unmodeled syntax."
    flushed = _flush_cst_sink(ctx.sink)
    sub_cond = (_ir.subst_smt_vars(cond, ctx.sink.sym_env) or cond) if ctx.sink else cond
    if e_b is None and (aborted := _try_lower_cst_abort_if(t_b, cond, sub_cond, flushed, ctx.sink)):
        return aborted
    then_s, else_s = dict(local_sorts), dict(local_sorts)
    t_ctx = _clone_poly_branch_ctx(ctx, sub_cond)
    t_stmts, t_a, t_err = _lower_cst_block(t_b, then_s, t_ctx, remaining_depth=remaining_depth - 1)
    if t_stmts is None:
        return None, 0, t_err
    e_ctx = _clone_poly_branch_ctx(ctx, _ir.SmtUnary(op=_ir.SmtUnaryOp.NOT, operand=sub_cond))
    _sync_branch_step_counters(ctx, t_ctx, e_ctx, after_else=False)
    e_stmts, e_a, e_err = _lower_cst_else_branch(
        e_b, else_s, e_ctx, remaining_depth=remaining_depth - 1
    )
    if e_stmts is None:
        return None, 0, e_err
    local_sorts.update({**then_s, **else_s})
    _sync_branch_step_counters(ctx, t_ctx, e_ctx, after_else=True)
    return (*flushed, _ir.SmtBranch(cond=cond, then_body=t_stmts, else_body=e_stmts)), t_a + e_a, ""


def _lower_cst_return(
    stmt: ts.Node, local_sorts: Mapping[str, _ir.SmtSort], ctx: _CstLowerCtx, remaining_depth: int
) -> _ir.SmtStmt | None:
    if (
        len(stmt.named_children) == 1
        and ctx.language == _pir.SupportedLanguage.TYPESCRIPT
        and (
            cv := _lower_cst_expr_node(
                stmt.named_children[0], local_sorts, ctx, remaining_depth=remaining_depth - 1
            )
        )
        is not None
    ):
        return _ir.SmtReturn(value=cv)
    unwrapped = _unwrap_return_expr_text(node_text(stmt), ctx.language)
    val = _parse_poly_expr_text(
        unwrapped, local_sorts, ctx.language, field_rewrites=ctx.field_rewrites, ctx=ctx
    )
    return _ir.SmtReturn(value=val) if val is not None else None


def _lower_cst_single_stmt(
    stmt: ts.Node,
    local_sorts: dict[str, _ir.SmtSort],
    ctx: _CstLowerCtx,
    is_last: bool,
    remaining_depth: int,
) -> tuple[tuple[_ir.SmtStmt, ...] | None, int, str]:
    if remaining_depth <= 0:
        return None, 0, "CST nesting exceeded symbolic depth budget."
    if (assert_stmt := _extract_assert_cst(stmt, local_sorts, ctx)) is not None:
        return (assert_stmt,), 1, ""
    is_expr_st = (stmt.type, len(stmt.named_children)) == ("expression_statement", 1)
    unwrapped = stmt.named_children[0] if is_expr_st else stmt
    d = remaining_depth - 1
    if unwrapped.type in {"if_statement", "if_expression"}:
        b_ctx = dataclasses.replace(ctx, is_tail_expr=(ctx.is_tail_expr and is_last))
        return _lower_cst_if(unwrapped, local_sorts, b_ctx, remaining_depth=d)
    if unwrapped.type in {"return_statement", "return_expression"}:
        ret = _lower_cst_return(unwrapped, local_sorts, ctx, d)
        return ((ret,), 0, "") if ret is not None else (None, 0, "Opaque return value.")
    if stmt.type in _ASSIGN_CST_TYPES:
        asg = _extract_assign_cst(stmt, local_sorts, ctx, remaining_depth=d)
        return ((asg,), 0, "") if asg is not None else (None, 0, "Opaque variable binding.")
    raw = node_text(stmt).strip()
    if (ctx.is_tail_expr, is_last, ctx.language) == (
        True,
        True,
        _pir.SupportedLanguage.RUST,
    ) and not raw.endswith(";"):
        u_txt = _unwrap_return_expr_text(raw, ctx.language)
        if val := _parse_poly_expr_text(
            u_txt, local_sorts, ctx.language, field_rewrites=ctx.field_rewrites, ctx=ctx
        ):
            return (_ir.SmtReturn(value=val),), 0, ""
    return None, 0, f"CST statement '{stmt.type}' is outside decidable pure fragment."


def _lower_cst_block(
    block: ts.Node, local_sorts: dict[str, _ir.SmtSort], ctx: _CstLowerCtx, *, remaining_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, int, str]:
    if remaining_depth <= 0:
        return None, 0, "CST nesting exceeded symbolic depth budget."
    children = _block_statement_children(block)
    out: list[_ir.SmtStmt] = []
    total_asserts = 0
    for idx, child in enumerate(children):
        ctx.loop.tick()
        is_last = idx == len(children) - 1
        lowered, a_cnt, err = _lower_cst_single_stmt(
            child, local_sorts, ctx, is_last, remaining_depth - 1
        )
        if lowered is None:
            return None, 0, err
        out.extend(_flush_cst_sink(ctx.sink))
        out.extend(lowered)
        total_asserts += a_cnt
    return tuple(out), total_asserts, ""


def _collect_leading_cst_guards(stmts: Sequence[_ir.SmtStmt]) -> list[_ir.SmtExpr]:
    guards: list[_ir.SmtExpr] = []
    for st in stmts:
        if not isinstance(st, _ir.SmtAssume):
            break
        guards.append(st.cond)
    return guards


def _record_cst_opaque_marker(node: ts.Node, opaque_lines: set[int]) -> None:
    if node.type == "decorator" and node.parent is not None:
        opaque_lines.add(node.parent.start_point.row + 1)
    elif (
        node.type == "attribute_item"
        and _RS_CONTRACT_ATTR_RE.search(node_text(node))
        and (sib := node.next_named_sibling) is not None
    ):
        opaque_lines.add(sib.start_point.row + 1)


def _register_arrow_ancestors(
    node: ts.Node, body: ts.Node, by_line: dict[int, tuple[ts.Node, ts.Node]]
) -> None:
    cur = node.parent
    for _ in range(3):
        if cur is None:
            return
        if cur.type in {"variable_declarator", "lexical_declaration", "export_statement"}:
            by_line.setdefault(cur.start_point.row + 1, (node, body))
        cur = cur.parent


def _index_callable_bodies(root: ts.Node) -> tuple[dict[int, tuple[ts.Node, ts.Node]], set[int]]:
    by_line: dict[int, tuple[ts.Node, ts.Node]] = {}
    opaque_lines: set[int] = set()
    for node in iter_cst_nodes(root):
        _record_cst_opaque_marker(node, opaque_lines)
        if (
            node.type in _CALLABLE_NODE_TYPES
            and (body := node.child_by_field_name("body")) is not None
        ):
            by_line[node.start_point.row + 1] = (node, body)
            if node.type == "arrow_function":
                _register_arrow_ancestors(node, body, by_line)
    return by_line, opaque_lines


def _collect_poly_params(
    language: _pir.SupportedLanguage,
    fn: _pir.PolyglotCallable,
    fn_cst_node: ts.Node | None,
    body_node: ts.Node | None,
    records: _sum.PolyWorkspaceRecords,
) -> tuple[list[_ir.SymbolicVar], dict[str, _ir.SmtSort], list[_ir.SmtExpr], dict[str, str], str]:
    variables: list[_ir.SymbolicVar] = []
    var_sorts: dict[str, _ir.SmtSort] = {}
    type_pres: list[_ir.SmtExpr] = []
    rewrites: dict[str, str] = {}
    unmodeled = ""
    for p in fn.params:
        if (spec := _ir.resolve_poly_type_spec(p.type_text)) is not None:
            variables.append(_ir.SymbolicVar(name=p.name, sort=spec.sort))
            var_sorts[p.name] = spec.sort
            type_pres.extend(_ir.build_bound_exprs(p.name, spec))
        elif (
            proj := _sum.collect_immutable_poly_record_param(
                language, p, fn_cst_node, body_node, records
            )
        ) is None:
            unmodeled = p.name
        else:
            variables.extend(proj[0])
            var_sorts.update(proj[1])
            type_pres.extend(proj[2])
            rewrites.update(proj[3])
    return variables, var_sorts, type_pres, rewrites, unmodeled


def _extract_poly_directives(
    unit: _pir.PolyglotUnit,
    fn: _pir.PolyglotCallable,
    var_sorts: Mapping[str, _ir.SmtSort],
    field_rewrites: Mapping[str, str],
) -> tuple[list[_ir.SmtExpr], list[_ir.SmtExpr], bool, bool, bool]:
    req_dirs, ens_dirs = _ir.extract_comment_directives(unit.comments, fn.start_line, fn.end_line)
    dir_pres: list[_ir.SmtExpr] = []
    dir_posts: list[_ir.SmtExpr] = []
    op_pre = op_post = False
    for r_txt in req_dirs:
        pr = _parse_poly_expr_text(r_txt, var_sorts, unit.language, field_rewrites=field_rewrites)
        op_pre = op_pre or (pr is None)
        if pr is not None:
            dir_pres.append(pr)
    for e_txt in ens_dirs:
        pe = _parse_poly_expr_text(e_txt, var_sorts, unit.language, field_rewrites=field_rewrites)
        op_post = op_post or (pe is None)
        if pe is not None:
            dir_posts.append(pe)
    return dir_pres, dir_posts, bool(req_dirs or ens_dirs), op_pre, op_post


def _select_poly_body_lowering(
    language: _pir.SupportedLanguage,
    body_node: ts.Node | None,
    param_sorts: Mapping[str, _ir.SmtSort],
    unmodeled: str,
    op_pre: bool,
    ctx: _CstLowerCtx,
) -> tuple[tuple[_ir.SmtStmt, ...] | None, int, str]:
    if unmodeled:
        return None, 0, f"Parameter '{unmodeled}' uses composite/non-scalar type."
    if op_pre:
        return None, 0, "Precondition directive uses opaque syntax; callable body unproved."
    if body_node is None:
        return None, 0, "Callable CST body unavailable."
    if language == _pir.SupportedLanguage.TYPESCRIPT and body_node.type != "statement_block":
        expr = _lower_cst_expr_node(body_node, param_sorts, ctx)
        flushed = _flush_cst_sink(ctx.sink)
        return (
            ((*flushed, _ir.SmtReturn(value=expr)), 0, "")
            if expr is not None
            else (None, 0, "Opaque arrow body.")
        )
    return _lower_cst_block(body_node, dict(param_sorts), ctx, remaining_depth=_MAX_CST_DEPTH)


@dataclass(frozen=True)
class _PolyUnitLoweringEnv:
    records: _sum.PolyWorkspaceRecords
    unit_aliases: Mapping[str, str]
    summaries: Mapping[str, _sum.CalleeContractSummary]
    timeout_ms: _ir.BoundedSolverTimeoutMs = 500


def _build_poly_callable_obligation(
    unit: _pir.PolyglotUnit,
    fn: _pir.PolyglotCallable,
    cst_pair: tuple[ts.Node, ts.Node] | None,
    u_env: _PolyUnitLoweringEnv,
    *,
    has_opaque_attr: bool = False,
) -> _ir.ContractObligation | None:
    if fn.is_test_callable or fn.is_abstract_or_stub:
        return None
    fn_cst, body_node = cst_pair if cst_pair is not None else (None, None)
    variables, var_sorts, type_pres, rewrites, unmodeled = _collect_poly_params(
        unit.language, fn, fn_cst, body_node, u_env.records
    )
    param_only, caller_vars = dict(var_sorts), tuple(variables)
    ret_spec = _ir.resolve_poly_type_spec(fn.return_type_text, is_return=True)
    if ret_spec is not None:
        variables.append(_ir.SymbolicVar(name="result", sort=ret_spec.sort))
        var_sorts["result"] = ret_spec.sort
    dir_pres, dir_posts, has_dirs, op_pre, op_post = _extract_poly_directives(
        unit, fn, var_sorts, rewrites
    )
    op_post = op_post or has_opaque_attr
    sink = _sum.SummaryCallSink({}, [], {}, [], [])
    mod = _sum.PyModularLowerSpec(
        u_env.summaries, u_env.unit_aliases, (*type_pres, *dir_pres), u_env.timeout_ms
    )
    is_rs, loop = (
        unit.language == _pir.SupportedLanguage.RUST,
        _g.LoopBudget(max_steps=_MAX_STMT_BUDGET),
    )
    ctx = _CstLowerCtx(unit.language, loop, is_rs, rewrites, caller_vars, mod, sink)
    body_stmts, assert_cnt, opaque_reason = _select_poly_body_lowering(
        unit.language, body_node, param_only, unmodeled, op_pre, ctx
    )
    has_raw_assert = bool(body_node and _RAW_ASSERT_RE.search(node_text(body_node)))
    if has_raw_assert and body_stmts is None:
        op_post = True
    has_ret_bound = ret_spec is not None and ret_spec.has_explicit_bound
    has_implicit = not unit.is_test_file and (assert_cnt > 0 or has_raw_assert or has_ret_bound)
    if not (has_dirs or has_opaque_attr or has_implicit):
        return None
    ret_posts = list(_ir.build_bound_exprs("result", ret_spec)) if ret_spec is not None else []
    lead_guards = _collect_leading_cst_guards(body_stmts or ())
    seen = {v.name for v in variables}
    extra = [sv for nm, sv in sorted(sink.extra_vars.items()) if nm not in seen]
    return _ir.ContractObligation(
        obligation_id=f"{unit.file_path}::{fn.qualname}",
        file_path=unit.file_path,
        line=fn.start_line,
        language=unit.language,
        symbol=fn.qualname,
        variables=tuple([*variables, *extra]),
        preconditions=tuple([*type_pres, *lead_guards, *dir_pres]),
        postconditions=tuple([*ret_posts, *dir_posts]),
        assertion_count=assert_cnt,
        body_stmts=body_stmts,
        summary_calls=tuple(sink.summary_calls),
        has_opaque_postcondition=op_post,
        opaque_reason=opaque_reason[:2048],
    )


def _apply_zod_modifier(
    spec: _ir.TypeBoundSpec, op: str, arg: str | None, *, is_str: bool
) -> _ir.TypeBoundSpec:
    if not is_str and op in {"int", "positive", "nonnegative"}:
        if op == "int":
            return dataclasses.replace(spec, sort=_ir.SmtSort.INT)
        return (
            dataclasses.replace(spec, gt=0.0, has_explicit_bound=True)
            if op == "positive"
            else dataclasses.replace(spec, ge=0.0, has_explicit_bound=True)
        )
    if arg is None:
        return spec
    num = float(arg.replace("_", ""))
    if is_str and op in {"min", "max"}:
        return (
            dataclasses.replace(spec, min_len=int(num), has_explicit_bound=True)
            if op == "min"
            else dataclasses.replace(spec, max_len=int(num), has_explicit_bound=True)
        )
    by_op = {
        "min": dataclasses.replace(spec, ge=num, has_explicit_bound=True),
        "max": dataclasses.replace(spec, le=num, has_explicit_bound=True),
        "gt": dataclasses.replace(spec, gt=num, has_explicit_bound=True),
        "lt": dataclasses.replace(spec, lt=num, has_explicit_bound=True),
    }
    return by_op.get(op, spec)


def _parse_zod_field_spec(
    kind: str, chain: str, *, require_bound: bool = True
) -> _ir.TypeBoundSpec | None:
    if kind == "boolean":
        return None if require_bound else _ir.TypeBoundSpec(sort=_ir.SmtSort.BOOL)
    is_str = kind == "string"
    cur = _ir.TypeBoundSpec(sort=_ir.SmtSort.STRING if is_str else _ir.SmtSort.REAL)
    for m in _ZOD_CALL_RE.finditer(chain):
        cur = _apply_zod_modifier(cur, m.group(1), m.group(2), is_str=is_str)
    return cur if (cur.has_explicit_bound or not require_bound) else None


def _extract_zod_schema_obligations(unit: _pir.PolyglotUnit) -> list[_ir.ContractObligation]:
    if unit.language != _pir.SupportedLanguage.TYPESCRIPT:
        return []
    out: list[_ir.ContractObligation] = []
    for match in _ZOD_SCHEMA_RE.finditer(unit.source):
        schema_name, body, tail_chain = match.group(1), match.group(2), match.group(3)
        line_no = unit.source[: match.start()].count("\n") + 1
        has_refine = bool(_ZOD_OPAQUE_CHAIN_RE.search(tail_chain + "\n" + body))
        vars_out: list[_ir.SymbolicVar] = []
        bounds_out: list[_ir.SmtExpr] = []
        for f_match in _ZOD_FIELD_RE.finditer(body):
            if (spec := _parse_zod_field_spec(f_match.group(2), f_match.group(3))) is not None:
                vars_out.append(_ir.SymbolicVar(name=f_match.group(1), sort=spec.sort))
                bounds_out.extend(_ir.build_bound_exprs(f_match.group(1), spec))
        if bounds_out or has_refine:
            r_op = "Zod .refine/.superRefine/.transform predicate outside decidable fragment."
            reason = r_op if has_refine else "Zod schema domain bounds satisfiable (non-vacuous)."
            out.append(
                _ir.ContractObligation(
                    obligation_id=f"{unit.file_path}::{schema_name}",
                    file_path=unit.file_path,
                    line=max(1, line_no),
                    language=_pir.SupportedLanguage.TYPESCRIPT,
                    symbol=schema_name,
                    is_schema_obligation=(not has_refine),
                    variables=tuple(vars_out),
                    preconditions=tuple(bounds_out),
                    has_opaque_postcondition=has_refine,
                    opaque_reason=reason,
                )
            )
    return out


def _make_poly_field(fname: str, raw_t: str) -> _sum.PolyRecordField | None:
    if not fname.isidentifier():
        return None
    if (sp := _ir.POLY_TYPE_SPECS.get(raw_t)) is not None:
        return _sum.PolyRecordField(name=fname, spec=sp)
    return _sum.PolyRecordField(name=fname, nested_type=raw_t) if raw_t.isidentifier() else None


def _parse_ts_object_body(obj_node: ts.Node) -> tuple[dict[str, _sum.PolyRecordField], bool] | None:
    members = [c for c in obj_node.named_children if "comment" not in c.type]
    if not members:
        return None
    fields: dict[str, _sum.PolyRecordField] = {}
    all_ro = True
    for mem in members:
        if mem.type != "property_signature" or any(c.type == "?" for c in mem.children):
            return None
        all_ro = all_ro and any(c.type == "readonly" for c in mem.children)
        nm_n, ty_n = mem.child_by_field_name("name"), mem.child_by_field_name("type")
        r_ty = node_text(ty_n).lstrip(":").strip() if ty_n else ""
        if not (nm_n and ty_n and (pf := _make_poly_field(node_text(nm_n).strip(), r_ty))):
            return None
        fields[pf.name] = pf
    return fields, all_ro


def _index_ts_zod_records(
    source: str, out: dict[tuple[_pir.SupportedLanguage, str], _sum.PolyRecordSpec]
) -> None:
    lang = _pir.SupportedLanguage.TYPESCRIPT
    for m in _ZOD_SCHEMA_RE.finditer(source):
        s_name, body, tail = m.group(1), m.group(2), m.group(3)
        if _ZOD_OPAQUE_CHAIN_RE.search(tail + "\n" + body):
            continue
        f_map: dict[str, _sum.PolyRecordField] = {}
        for fm in _ZOD_FIELD_RE.finditer(body):
            if sp := _parse_zod_field_spec(fm.group(2), fm.group(3), require_bound=False):
                f_map[fm.group(1)] = _sum.PolyRecordField(name=fm.group(1), spec=sp)
        if f_map:
            ro = ".readonly()" in tail
            out[(lang, s_name)] = _sum.PolyRecordSpec(s_name, lang, f_map, is_readonly_type=ro)


def _index_ts_type_alias_node(
    node: ts.Node,
    out: dict[tuple[_pir.SupportedLanguage, str], _sum.PolyRecordSpec],
    aliases: list[tuple[str, str, bool]],
) -> None:
    nm_n, val_n = node.child_by_field_name("name"), node.child_by_field_name("value")
    if not (nm_n and val_n):
        return
    nm, v_txt = node_text(nm_n).strip(), node_text(val_n).strip()
    if val_n.type == "object_type" and (parsed := _parse_ts_object_body(val_n)):
        lang = _pir.SupportedLanguage.TYPESCRIPT
        out[(lang, nm)] = _sum.PolyRecordSpec(nm, lang, parsed[0], is_readonly_type=parsed[1])
        return
    if (ro_m := _sum.TS_READONLY_WRAP_RE.match(v_txt)) is not None:
        aliases.append((nm, ro_m.group(1), True))
    elif (inf_m := _TS_ZOD_INFER_RE.match(v_txt)) is not None:
        aliases.append((nm, inf_m.group(1), False))


def _index_ts_unit_records(
    unit: _pir.PolyglotUnit,
    root: ts.Node,
    out: dict[tuple[_pir.SupportedLanguage, str], _sum.PolyRecordSpec],
    aliases: list[tuple[str, str, bool]],
) -> None:
    lang = _pir.SupportedLanguage.TYPESCRIPT
    _index_ts_zod_records(unit.source, out)
    for node in iter_cst_nodes(root):
        has_ext = any(c.type == "extends_type_clause" for c in node.named_children)
        if node.type == "interface_declaration" and not has_ext:
            nm_n, bd_n = node.child_by_field_name("name"), node.child_by_field_name("body")
            if nm_n and bd_n and (p := _parse_ts_object_body(bd_n)):
                nm = node_text(nm_n).strip()
                out[(lang, nm)] = _sum.PolyRecordSpec(nm, lang, p[0], is_readonly_type=p[1])
        elif node.type == "type_alias_declaration":
            _index_ts_type_alias_node(node, out, aliases)


def _parse_rs_struct_fields(bd_n: ts.Node | None) -> dict[str, _sum.PolyRecordField] | None:
    if bd_n is None or bd_n.type != "field_declaration_list":
        return None
    f_nodes = [c for c in bd_n.named_children if c.type == "field_declaration"]
    if not f_nodes:
        return None
    fields: dict[str, _sum.PolyRecordField] = {}
    for fn_n in f_nodes:
        f_nm, f_ty = fn_n.child_by_field_name("name"), fn_n.child_by_field_name("type")
        raw_t = node_text(f_ty).strip() if f_ty else ""
        pf = _make_poly_field(node_text(f_nm).strip(), raw_t) if (f_nm and f_ty) else None
        if pf is None or _RS_INTERIOR_MUT_RE.search(raw_t):
            return None
        fields[pf.name] = pf
    return fields


def _parse_go_struct_fields(ty_n: ts.Node | None) -> dict[str, _sum.PolyRecordField] | None:
    if ty_n is None or ty_n.type != "struct_type":
        return None
    flist = next((c for c in ty_n.named_children if c.type == "field_declaration_list"), None)
    f_decls = [c for c in (flist.named_children if flist else ()) if c.type == "field_declaration"]
    if not f_decls:
        return None
    fields: dict[str, _sum.PolyRecordField] = {}
    for fd in f_decls:
        f_ty = fd.child_by_field_name("type")
        names = [node_text(c).strip() for c in fd.named_children if c.type == "field_identifier"]
        if f_ty is None or not names:
            return None
        raw_t = node_text(f_ty).strip()
        for fname in names:
            if (pf := _make_poly_field(fname, raw_t)) is None:
                return None
            fields[fname] = pf
    return fields


def _try_extract_rs_or_go_record(
    lang: _pir.SupportedLanguage, n: ts.Node
) -> _sum.PolyRecordSpec | None:
    if lang == _pir.SupportedLanguage.RUST:
        if n.type != "struct_item" or n.child_by_field_name("type_parameters") is not None:
            return None
        nm_n = n.child_by_field_name("name")
        flds = _parse_rs_struct_fields(n.child_by_field_name("body"))
        return _sum.PolyRecordSpec(node_text(nm_n).strip(), lang, flds) if (nm_n and flds) else None
    if n.type != "type_spec":
        return None
    nm_n = n.child_by_field_name("name")
    flds = _parse_go_struct_fields(n.child_by_field_name("type"))
    return _sum.PolyRecordSpec(node_text(nm_n).strip(), lang, flds) if (nm_n and flds) else None


def _index_rs_or_go_unit_records(
    language: _pir.SupportedLanguage,
    root: ts.Node,
    out: dict[tuple[_pir.SupportedLanguage, str], _sum.PolyRecordSpec],
) -> None:
    for node in iter_cst_nodes(root):
        if (rec := _try_extract_rs_or_go_record(language, node)) is not None:
            out[(language, rec.name)] = rec


@_g.jezz_callable
def build_poly_workspace_records(
    units: Annotated[Sequence[_pir.PolyglotUnit], Field(max_length=100_000)],
) -> _sum.PolyWorkspaceRecords:
    """Index closed TypeScript, Rust, and Go record definitions across ``units``."""
    out: dict[tuple[_pir.SupportedLanguage, str], _sum.PolyRecordSpec] = {}
    ts_aliases: list[tuple[str, str, bool]] = []
    for unit in units:
        if unit.is_test_file and not any(m in unit.source for m in _POLY_CONTRACT_MARKERS):
            continue
        root = _pir.parse_cst_root(
            _select_ts_lang(unit), unit.language, unit.file_path, unit.source
        )
        if unit.language == _pir.SupportedLanguage.TYPESCRIPT:
            _index_ts_unit_records(unit, root, out, ts_aliases)
        else:
            _index_rs_or_go_unit_records(unit.language, root, out)
    lang_ts = _pir.SupportedLanguage.TYPESCRIPT
    for alias_nm, target_nm, force_ro in (*ts_aliases, *ts_aliases):
        if (base := out.get((lang_ts, target_nm))) is not None:
            ro = force_ro or base.is_readonly_type
            out[(lang_ts, alias_nm)] = _sum.PolyRecordSpec(
                alias_nm, lang_ts, base.fields, is_readonly_type=ro
            )
    return _sum.PolyWorkspaceRecords(MappingProxyType(out))


type _PolySig = tuple[tuple[str, ...], tuple[_ir.SmtSort, ...], _ir.SmtSort]


def _poly_summary_sig(fn: _pir.PolyglotCallable) -> _PolySig | None:
    if (ret_spec := _ir.resolve_poly_type_spec(fn.return_type_text, is_return=True)) is None:
        return None
    specs = [(_ir.resolve_poly_type_spec(p.type_text), p.name) for p in fn.params]
    if any(sp is None for sp, _ in specs):
        return None
    return tuple(n for _, n in specs), tuple(sp.sort for sp, _ in specs if sp), ret_spec.sort


@_g.jezz_callable
def extract_polyglot_unit_with_context(
    unit: _pir.GuardedPolyglotUnit,
    records: Annotated[_sum.PolyWorkspaceRecords, _g.InstanceGuard(_sum.PolyWorkspaceRecords)],
    poly_aliases: Annotated[Mapping[str, str], _g.InstanceGuard(Mapping)],
    *,
    summaries: Annotated[Mapping[str, _sum.CalleeContractSummary], _g.InstanceGuard(Mapping)]
    | None = None,
    timeout_ms: _ir.BoundedSolverTimeoutMs = 500,
) -> tuple[tuple[_ir.ContractObligation, ...], dict[str, frozenset[str]], dict[str, _PolySig]]:
    """Extract obligations, call-graph edges, and scalar summary signatures for ``unit``."""
    if unit.is_test_file and not any(m in unit.source for m in _POLY_CONTRACT_MARKERS):
        return (), {}, {}
    root = _pir.parse_cst_root(_select_ts_lang(unit), unit.language, unit.file_path, unit.source)
    bodies, opaque_lines = _index_callable_bodies(root)
    unit_aliases = _sum.build_unit_poly_call_aliases(unit, poly_aliases)
    u_env = _PolyUnitLoweringEnv(
        records, unit_aliases, summaries or MappingProxyType({}), timeout_ms
    )
    obligations = [] if unit.is_test_file else _extract_zod_schema_obligations(unit)
    edges: dict[str, frozenset[str]] = {}
    sigs: dict[str, _PolySig] = {}
    for fn in unit.callables:
        cst_pair = bodies.get(fn.start_line)
        ob = _build_poly_callable_obligation(
            unit, fn, cst_pair, u_env, has_opaque_attr=(fn.start_line in opaque_lines)
        )
        if ob is not None:
            obligations.append(ob)
            if cst_pair is not None and not fn.is_test_callable:
                scans = _POLY_CALL_SCAN_RE.finditer(node_text(cst_pair[1]))
                edges[ob.obligation_id] = frozenset(
                    tgt for m in scans if (tgt := unit_aliases.get(m.group(1)))
                )
            if (sig := _poly_summary_sig(fn)) is not None:
                sigs[ob.obligation_id] = sig
    return tuple(obligations), edges, sigs


@_g.jezz_callable
def extract_polyglot_unit_obligations(
    unit: _pir.GuardedPolyglotUnit,
) -> tuple[_ir.ContractObligation, ...]:
    """Extract schema and callable ``ContractObligation`` items from a TS, Rust, or Go unit."""
    recs, als = build_poly_workspace_records((unit,)), _sum.build_poly_call_aliases((unit,))
    return extract_polyglot_unit_with_context(unit, recs, als)[0]
