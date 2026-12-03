"""Python AST and shared contract-directive VCGen into quantifier-free SMT IR (Track 27)."""

import ast
import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import Field

from jezz.codes.ast_utils import (
    CallableContext,
    CommentToken,
    GuardedSourceUnit,
    SourceUnit,
    build_python_symbol_aliases,
    collect_python_const_bindings,
    collect_split_subscript_pairs,
    dotted_expr_name,
    extract_isinstance_bool_var,
    extract_open_suffix_slice,
    extract_re_literal_call,
    extract_round_call_args,
    extract_simple_fstring_parts,
    extract_strip_receiver,
    extract_uf_call_arg_ids,
    has_strict_call_breaker,
    iter_icontract_decorator_specs,
    match_optional_model_or_pair,
    resolve_aliased_dotted_name,
)
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.codes.smt.ir import (
    ContractObligation,
    PureHelperSpec,
    SmtAssert,
    SmtAssign,
    SmtAssume,
    SmtBinary,
    SmtBinaryOp,
    SmtBranch,
    SmtConstBool,
    SmtConstInt,
    SmtConstReal,
    SmtConstStr,
    SmtExpr,
    SmtIte,
    SmtLen,
    SmtRegexMatch,
    SmtReturn,
    SmtRound,
    SmtSort,
    SmtStmt,
    SmtStrSlice,
    SmtStrStrip,
    SmtUnary,
    SmtUnaryOp,
    SmtVar,
    SplitListBinding,
    SymbolicVar,
    build_bound_exprs,
    build_char_split_stmts,
    build_maxsplit1_stmts,
    build_pure_helper_spec,
    infer_smt_expr_sort,
    subst_smt_vars,
    to_bool_smt_expr,
)
from jezz.codes.smt.vcgen_py_ext import (
    CollectedPyParams,
    ModelClassSpec,
    ModuleSmtContext,
    attach_py_return_signature,
    build_model_ctor_return_stmts,
    collect_py_callable_params,
    extract_assign_name_val,
    extract_comment_directives,
    extract_fn_defaults,
    extract_leading_raise_preconditions,
    extract_numeric_literal,
    extract_pydantic_schema_obligation,
    is_docstring_stmt,
    is_final_or_upper_const,
    is_pure_raise_guard_body,
    lower_bounded_any_call,
    match_char_split_assign,
    match_maxsplit1_assign,
    normalize_directive_syntax,
    populate_module_patterns_and_enums,
    register_model_class_spec,
)
from jezz.guards import BoundedText, IdentifierStr, LoopBudget, jezz_callable

_MAX_AST_DEPTH: Final[int] = 64
_MAX_STMT_STEPS: Final[int] = 512

type _PureHelperSpec = PureHelperSpec


@dataclass(frozen=True)
class _PyExprEnv:
    var_sorts: Mapping[str, SmtSort]
    constants: Mapping[str, SmtExpr] = MappingProxyType({})
    helpers: Mapping[str, _PureHelperSpec] = MappingProxyType({})
    regex_constants: Mapping[str, str] = MappingProxyType({})
    str_tuples: Mapping[str, tuple[str, ...]] = MappingProxyType({})
    field_exprs: Mapping[str, SmtExpr] = MappingProxyType({})
    opt_exprs: Mapping[str, SmtExpr] = MappingProxyType({})
    dict_lookups: Mapping[str, tuple[SmtExpr, SmtExpr]] = MappingProxyType({})
    split_lists: Mapping[str, SplitListBinding] = MappingProxyType({})
    models: Mapping[str, ModelClassSpec] = MappingProxyType({})
    total_fn_sorts: Mapping[str, SmtSort] = MappingProxyType({})
    sym_aliases: Mapping[str, str] = MappingProxyType({})
    allow_uf_calls: bool = False
    strict_int_guard: bool = False
    extra_vars: dict[str, SymbolicVar] | None = None


@dataclass
class _PyBlockState:
    local_sorts: dict[str, SmtSort]
    field_exprs: dict[str, SmtExpr]
    opt_exprs: dict[str, SmtExpr]
    split_lists: dict[str, SplitListBinding]
    model_var_types: dict[str, str]
    extra_vars: dict[str, SymbolicVar]
    loop: LoopBudget
    step_counter: int = 0


_PY_BIN_OPS: Final[Mapping[type[ast.operator], SmtBinaryOp]] = MappingProxyType(
    {
        ast.Add: SmtBinaryOp.ADD,
        ast.Sub: SmtBinaryOp.SUB,
        ast.Mult: SmtBinaryOp.MUL,
        ast.FloorDiv: SmtBinaryOp.FLOORDIV,
        ast.Div: SmtBinaryOp.TRUEDIV,
        ast.Mod: SmtBinaryOp.MOD,
    }
)
_PY_CMP_OPS: Final[Mapping[type[ast.cmpop], SmtBinaryOp]] = MappingProxyType(
    {
        ast.Eq: SmtBinaryOp.EQ,
        ast.NotEq: SmtBinaryOp.NE,
        ast.Lt: SmtBinaryOp.LT,
        ast.LtE: SmtBinaryOp.LE,
        ast.Gt: SmtBinaryOp.GT,
        ast.GtE: SmtBinaryOp.GE,
    }
)


def _build_module_smt_context(unit: SourceUnit) -> ModuleSmtContext:
    mod_ctx = ModuleSmtContext()
    populate_module_patterns_and_enums(unit.tree, mod_ctx)
    for stmt in unit.tree.body:
        pair = extract_assign_name_val(stmt)
        if pair is None or not is_final_or_upper_const(stmt, pair[0]):
            continue
        lowered = _lower_py_ast_expr(pair[1], _PyExprEnv(var_sorts={}, constants=mod_ctx.constants))
        if isinstance(lowered, SmtConstInt | SmtConstReal | SmtConstBool | SmtConstStr):
            mod_ctx.constants[pair[0]] = lowered
    for cls_node in unit.classes:
        register_model_class_spec(cls_node, mod_ctx)
    return mod_ctx


def _lower_isinstance_bool(call: ast.Call, env: _PyExprEnv) -> SmtExpr | None:
    var_id = extract_isinstance_bool_var(call)
    sort = env.var_sorts.get(var_id) if var_id else None
    if sort in {SmtSort.REAL, SmtSort.STRING}:
        return SmtConstBool(value=False)
    return SmtConstBool(value=False) if (sort == SmtSort.INT and env.strict_int_guard) else None


def _lower_minmax_call(
    fn_name: str, args: Sequence[ast.expr], env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    if len(args) != 2:
        return None
    lhs = _lower_py_ast_expr(args[0], env, max_depth=max_depth - 1)
    rhs = _lower_py_ast_expr(args[1], env, max_depth=max_depth - 1)
    if lhs is None or rhs is None:
        return None
    cmp_op = SmtBinaryOp.LE if fn_name == "min" else SmtBinaryOp.GE
    return SmtIte(cond=SmtBinary(op=cmp_op, left=lhs, right=rhs), then_expr=lhs, else_expr=rhs)


def _lower_round_call(call: ast.Call, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    hit = extract_round_call_args(call)
    if hit is None:
        return None
    operand = _lower_py_ast_expr(hit[0], env, max_depth=max_depth - 1)
    return SmtRound(operand=operand, ndigits=hit[1]) if operand is not None else None


def _bind_helper_call_args(
    spec: _PureHelperSpec, call: ast.Call, env: _PyExprEnv, max_depth: int
) -> dict[str, SmtExpr] | None:
    if len(call.args) > len(spec.params):
        return None
    bindings: dict[str, SmtExpr] = dict(spec.defaults)
    for pname, arg_node in zip(spec.params, call.args, strict=False):
        low = _lower_py_ast_expr(arg_node, env, max_depth=max_depth - 1)
        if low is None:
            return None
        bindings[pname] = low
    for kw in call.keywords:
        if kw.arg is None or kw.arg not in spec.params:
            return None
        low = _lower_py_ast_expr(kw.value, env, max_depth=max_depth - 1)
        if low is None:
            return None
        bindings[kw.arg] = low
    return None if any(p not in bindings for p in spec.params) else bindings


def _lower_helper_call(
    spec: _PureHelperSpec, call: ast.Call, env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    if not spec.is_total:
        return None
    bindings = _bind_helper_call_args(spec, call, env, max_depth)
    if bindings is None:
        return None
    return subst_smt_vars(spec.body_expr, bindings, remaining_depth=min(96, max_depth))


def _lower_uf_congruence_call(fn_name: str, call: ast.Call, env: _PyExprEnv) -> SmtExpr | None:
    ret_sort = env.total_fn_sorts.get(fn_name)
    known = frozenset(env.var_sorts)
    arg_ids = extract_uf_call_arg_ids(call, known) if env.allow_uf_calls else None
    if ret_sort is None or arg_ids is None:
        return None
    uf_name = f"__uf_{fn_name}__{'__'.join(arg_ids)}"[:200]
    if env.extra_vars is not None:
        env.extra_vars[uf_name] = SymbolicVar(name=uf_name, sort=ret_sort)
    return SmtVar(name=uf_name, sort=ret_sort)


def _lower_unary_builtin(
    fn_name: str, arg_node: ast.expr, env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    if fn_name == "len" and isinstance(arg_node, ast.Name) and arg_node.id in env.split_lists:
        return SmtVar(name=env.split_lists[arg_node.id].len_var, sort=SmtSort.INT)
    arg = _lower_py_ast_expr(arg_node, env, max_depth=max_depth - 1)
    if arg is None:
        return None
    if fn_name == "bool":
        return to_bool_smt_expr(arg, infer_smt_expr_sort(arg))
    return SmtLen(operand=arg) if fn_name == "len" else SmtUnary(op=SmtUnaryOp.ABS, operand=arg)


def _lower_prefix_suffix_arg(
    op: SmtBinaryOp, recv: SmtExpr, arg_node: ast.expr, env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    elts = arg_node.elts if (isinstance(arg_node, ast.Tuple) and arg_node.elts) else (arg_node,)
    clauses: list[SmtExpr] = []
    for elt in elts:
        sub = _lower_py_ast_expr(elt, env, max_depth=max_depth - 1)
        if sub is None or infer_smt_expr_sort(sub) != SmtSort.STRING:
            return None
        clauses.append(SmtBinary(op=op, left=recv, right=sub))
    acc = clauses[0]
    for nxt in clauses[1:]:
        acc = SmtBinary(op=SmtBinaryOp.OR, left=acc, right=nxt)
    return acc


def _lower_str_method_1arg(
    attr: str, recv: SmtExpr, arg_node: ast.expr, env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    if attr in {"startswith", "endswith"}:
        op = SmtBinaryOp.STR_PREFIX if attr == "startswith" else SmtBinaryOp.STR_SUFFIX
        return _lower_prefix_suffix_arg(op, recv, arg_node, env, max_depth)
    if attr == "removeprefix":
        arg = _lower_py_ast_expr(arg_node, env, max_depth=max_depth - 1)
        if arg is None or infer_smt_expr_sort(arg) != SmtSort.STRING:
            return None
        return SmtIte(
            cond=SmtBinary(op=SmtBinaryOp.STR_PREFIX, left=recv, right=arg),
            then_expr=SmtStrSlice(operand=recv, start=SmtLen(operand=arg)),
            else_expr=recv,
        )
    return None


def _lower_strip_method(call: ast.Call, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    recv_ast = extract_strip_receiver(call)
    recv = _lower_py_ast_expr(recv_ast, env, max_depth=max_depth - 1) if recv_ast else None
    return (
        SmtStrStrip(operand=recv)
        if (recv is not None and infer_smt_expr_sort(recv) == SmtSort.STRING)
        else None
    )


def _lower_attr_method_call(call: ast.Call, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    if not isinstance(call.func, ast.Attribute) or call.keywords:
        return None
    attr = call.func.attr
    if attr == "strip":
        return _lower_strip_method(call, env, max_depth)
    recv_dotted = dotted_expr_name(call.func.value)
    if (
        attr in {"match", "fullmatch"}
        and len(call.args) == 1
        and recv_dotted in env.regex_constants
    ):
        op = _lower_py_ast_expr(call.args[0], env, max_depth=max_depth - 1)
        pat = env.regex_constants[recv_dotted]
        return (
            SmtRegexMatch(operand=op, pattern=pat, fullmatch=(attr == "fullmatch")) if op else None
        )
    if attr == "get" and len(call.args) == 2 and recv_dotted in env.dict_lookups:
        fb = _lower_py_ast_expr(call.args[1], env, max_depth=max_depth - 1)
        has_e, val_e = env.dict_lookups[recv_dotted]
        return SmtIte(cond=has_e, then_expr=val_e, else_expr=fb) if fb is not None else None
    if len(call.args) != 1:
        return None
    recv = _lower_py_ast_expr(call.func.value, env, max_depth=max_depth - 1)
    if recv is None or infer_smt_expr_sort(recv) != SmtSort.STRING:
        return None
    return _lower_str_method_1arg(attr, recv, call.args[0], env, max_depth)


def _lower_re_module_call(
    resolved_fn: str, call: ast.Call, env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    hit = extract_re_literal_call(resolved_fn, call)
    if hit is None:
        return None
    pat, subj_ast, is_full = hit
    op = _lower_py_ast_expr(subj_ast, env, max_depth=max_depth - 1)
    return SmtRegexMatch(operand=op, pattern=pat, fullmatch=is_full) if op is not None else None


def _collect_split_bounds_asserts(
    stmt: ast.stmt, split_lists: Mapping[str, SplitListBinding]
) -> tuple[SmtStmt, ...]:
    return tuple(
        SmtAssert(
            cond=SmtBinary(
                op=SmtBinaryOp.GT,
                left=SmtVar(name=split_lists[var_id].len_var, sort=SmtSort.INT),
                right=SmtConstInt(value=idx),
            )
        )
        for var_id, idx in collect_split_subscript_pairs(stmt, tuple(split_lists))
    )


def _lower_builtin_call(call: ast.Call, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    if max_depth <= 0:
        return None
    fn_name = dotted_expr_name(call.func)
    resolved_fn = resolve_aliased_dotted_name(call.func, env.sym_aliases)
    if resolved_fn in {"isinstance", "builtins.isinstance"}:
        return _lower_isinstance_bool(call, env)
    re_res = _lower_re_module_call(resolved_fn, call, env, max_depth)
    if re_res is not None:
        return re_res
    if fn_name in {"len", "abs", "bool"} and len(call.args) == 1 and not call.keywords:
        return _lower_unary_builtin(fn_name, call.args[0], env, max_depth - 1)
    if fn_name == "any":
        return lower_bounded_any_call(
            call, env.str_tuples, lambda n: _lower_py_ast_expr(n, env, max_depth=max_depth - 1)
        )
    if fn_name in {"min", "max"} and not call.keywords:
        return _lower_minmax_call(fn_name, call.args, env, max_depth - 1)
    if fn_name == "round":
        return _lower_round_call(call, env, max_depth - 1)
    helper = env.helpers.get(fn_name)
    inlined = _lower_helper_call(helper, call, env, max_depth - 1) if helper is not None else None
    if inlined is not None:
        return inlined
    attr_res = _lower_attr_method_call(call, env, max_depth - 1)
    return attr_res if attr_res is not None else _lower_uf_congruence_call(fn_name, call, env)


def _lower_in_compare(
    lhs_ast: ast.expr, rhs_ast: ast.expr, negate: bool, env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    lhs = _lower_py_ast_expr(lhs_ast, env, max_depth=max_depth - 1)
    if lhs is None:
        return None
    if isinstance(rhs_ast, ast.Set | ast.Tuple) and rhs_ast.elts:
        clauses: list[SmtExpr] = []
        for elt in rhs_ast.elts:
            ev = _lower_py_ast_expr(elt, env, max_depth=max_depth - 1)
            if ev is None:
                return None
            clauses.append(SmtBinary(op=SmtBinaryOp.EQ, left=lhs, right=ev))
        acc = clauses[0]
        for nxt in clauses[1:]:
            acc = SmtBinary(op=SmtBinaryOp.OR, left=acc, right=nxt)
        return SmtUnary(op=SmtUnaryOp.NOT, operand=acc) if negate else acc
    rhs = _lower_py_ast_expr(rhs_ast, env, max_depth=max_depth - 1)
    if (
        rhs is None
        or infer_smt_expr_sort(lhs) != SmtSort.STRING
        or infer_smt_expr_sort(rhs) != SmtSort.STRING
    ):
        return None
    contains = SmtBinary(op=SmtBinaryOp.STR_CONTAINS, left=rhs, right=lhs)
    return SmtUnary(op=SmtUnaryOp.NOT, operand=contains) if negate else contains


def _lower_single_compare_step(
    op_node: ast.cmpop, left_ast: ast.expr, right_ast: ast.expr, env: _PyExprEnv, max_depth: int
) -> SmtExpr | None:
    if isinstance(op_node, ast.Is | ast.IsNot) and (
        isinstance(right_ast, ast.Constant) and right_ast.value is None
    ):
        opt_e = env.opt_exprs.get(dotted_expr_name(left_ast))
        if opt_e is None:
            return None
        return SmtUnary(op=SmtUnaryOp.NOT, operand=opt_e) if isinstance(op_node, ast.Is) else opt_e
    if isinstance(op_node, ast.In | ast.NotIn):
        return _lower_in_compare(
            left_ast, right_ast, isinstance(op_node, ast.NotIn), env, max_depth
        )
    op_kind = _PY_CMP_OPS.get(type(op_node))
    lhs = _lower_py_ast_expr(left_ast, env, max_depth=max_depth - 1)
    rhs = _lower_py_ast_expr(right_ast, env, max_depth=max_depth - 1)
    return SmtBinary(op=op_kind, left=lhs, right=rhs) if (op_kind and lhs and rhs) else None


def _lower_py_compare(node: ast.Compare, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    if max_depth <= 0 or len(node.ops) != len(node.comparators) or not node.ops:
        return None
    terms: list[SmtExpr] = []
    left_ast = node.left
    for op_node, right_ast in zip(node.ops, node.comparators, strict=True):
        step = _lower_single_compare_step(op_node, left_ast, right_ast, env, max_depth)
        if step is None:
            return None
        terms.append(step)
        left_ast = right_ast
    acc = terms[0]
    for nxt in terms[1:]:
        acc = SmtBinary(op=SmtBinaryOp.AND, left=acc, right=nxt)
    return acc


def _lower_py_boolop(node: ast.BoolOp, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    if max_depth <= 0 or not node.values:
        return None
    valid: list[SmtExpr] = []
    for item_node in node.values:
        low = _lower_py_ast_expr(item_node, env, max_depth=max_depth - 1)
        if low is None:
            return None
        valid.append(low)
    if (
        isinstance(node.op, ast.Or)
        and len(valid) == 2
        and infer_smt_expr_sort(valid[0]) == SmtSort.INT
        and infer_smt_expr_sort(valid[1]) == SmtSort.INT
    ):
        nz = SmtBinary(op=SmtBinaryOp.NE, left=valid[0], right=SmtConstInt(value=0))
        return SmtIte(cond=nz, then_expr=valid[0], else_expr=valid[1])
    op = SmtBinaryOp.AND if isinstance(node.op, ast.And) else SmtBinaryOp.OR
    acc = to_bool_smt_expr(valid[0], infer_smt_expr_sort(valid[0]))
    for nxt in valid[1:]:
        acc = SmtBinary(op=op, left=acc, right=to_bool_smt_expr(nxt, infer_smt_expr_sort(nxt)))
    return acc


def _lower_py_constant(node: ast.Constant) -> SmtExpr | None:
    if isinstance(node.value, bool):
        return SmtConstBool(value=node.value)
    if isinstance(node.value, int):
        return SmtConstInt(value=node.value) if -(10**18) <= node.value <= 10**18 else None
    if isinstance(node.value, float):
        return SmtConstReal(value=node.value)
    return SmtConstStr(value=node.value[:65_536]) if isinstance(node.value, str) else None


def _lower_py_unary(node: ast.UnaryOp, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    inner = _lower_py_ast_expr(node.operand, env, max_depth=max_depth - 1)
    if inner is None:
        return None
    if isinstance(node.op, ast.Not):
        return SmtUnary(
            op=SmtUnaryOp.NOT, operand=to_bool_smt_expr(inner, infer_smt_expr_sort(inner))
        )
    if isinstance(node.op, ast.USub):
        return SmtUnary(op=SmtUnaryOp.NEG, operand=inner)
    return inner if isinstance(node.op, ast.UAdd) else None


def _lower_py_binop(node: ast.BinOp, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    if max_depth <= 0:
        return None
    op = _PY_BIN_OPS.get(type(node.op))
    if op is None:
        return None
    lhs = _lower_py_ast_expr(node.left, env, max_depth=max_depth - 1)
    rhs = _lower_py_ast_expr(node.right, env, max_depth=max_depth - 1)
    if lhs is None or rhs is None:
        return None
    is_str_add = op == SmtBinaryOp.ADD and infer_smt_expr_sort(lhs) == SmtSort.STRING
    return SmtBinary(op=SmtBinaryOp.STR_CONCAT if is_str_add else op, left=lhs, right=rhs)


def _lower_py_ifexp(node: ast.IfExp, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    c = _lower_py_ast_expr(node.test, env, max_depth=max_depth - 1)
    t = _lower_py_ast_expr(node.body, env, max_depth=max_depth - 1)
    e = _lower_py_ast_expr(node.orelse, env, max_depth=max_depth - 1)
    if c is None or t is None or e is None:
        return None
    return SmtIte(cond=to_bool_smt_expr(c, infer_smt_expr_sort(c)), then_expr=t, else_expr=e)


def _lower_py_fstring(node: ast.JoinedStr, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    raw_parts = extract_simple_fstring_parts(node)
    if raw_parts is None:
        return None
    if not raw_parts:
        return SmtConstStr(value="")
    parts: list[SmtExpr] = []
    for item in raw_parts:
        if isinstance(item, str):
            parts.append(SmtConstStr(value=item))
            continue
        sub = _lower_py_ast_expr(item, env, max_depth=max_depth - 1)
        if sub is None or infer_smt_expr_sort(sub) != SmtSort.STRING:
            return None
        parts.append(sub)
    acc = parts[0]
    for nxt in parts[1:]:
        acc = SmtBinary(op=SmtBinaryOp.STR_CONCAT, left=acc, right=nxt)
    return acc


def _lower_py_subscript(node: ast.Subscript, env: _PyExprEnv, max_depth: int) -> SmtExpr | None:
    if isinstance(node.value, ast.Name) and node.value.id in env.split_lists:
        idx = extract_numeric_literal(node.slice)
        items = env.split_lists[node.value.id].item_vars
        return (
            SmtVar(name=items[idx], sort=SmtSort.STRING)
            if isinstance(idx, int) and 0 <= idx < len(items)
            else None
        )
    slice_pair = extract_open_suffix_slice(node)
    if slice_pair is None:
        return None
    seq = _lower_py_ast_expr(slice_pair[0], env, max_depth=max_depth - 1)
    low = _lower_py_ast_expr(slice_pair[1], env, max_depth=max_depth - 1)
    if seq is None or low is None:
        return None
    if infer_smt_expr_sort(seq) != SmtSort.STRING or infer_smt_expr_sort(low) != SmtSort.INT:
        return None
    return SmtStrSlice(operand=seq, start=low)


def _lower_py_name_or_attr(node: ast.Name | ast.Attribute, env: _PyExprEnv) -> SmtExpr | None:
    if isinstance(node, ast.Name):
        sort = env.var_sorts.get(node.id)
        return SmtVar(name=node.id, sort=sort) if sort is not None else env.constants.get(node.id)
    dotted = dotted_expr_name(node)
    return (env.field_exprs.get(dotted) or env.constants.get(dotted)) if dotted else None


def _lower_py_ast_expr(
    node: ast.expr, env: _PyExprEnv, *, max_depth: int = _MAX_AST_DEPTH
) -> SmtExpr | None:
    if max_depth <= 0:
        return None
    if isinstance(node, ast.Constant):
        return _lower_py_constant(node)
    if isinstance(node, ast.Name | ast.Attribute):
        return _lower_py_name_or_attr(node, env)
    if isinstance(node, ast.JoinedStr):
        return _lower_py_fstring(node, env, max_depth - 1)
    if isinstance(node, ast.Subscript):
        return _lower_py_subscript(node, env, max_depth - 1)
    if isinstance(node, ast.UnaryOp):
        return _lower_py_unary(node, env, max_depth - 1)
    if isinstance(node, ast.BinOp):
        return _lower_py_binop(node, env, max_depth - 1)
    if isinstance(node, ast.BoolOp):
        return _lower_py_boolop(node, env, max_depth - 1)
    if isinstance(node, ast.Compare):
        return _lower_py_compare(node, env, max_depth - 1)
    if isinstance(node, ast.IfExp):
        return _lower_py_ifexp(node, env, max_depth - 1)
    if isinstance(node, ast.Call):
        return _lower_builtin_call(node, env, max_depth - 1)
    return None


@jezz_callable
def parse_contract_directive_expr(
    raw_expr: BoundedText,
    var_sorts: Annotated[Mapping[IdentifierStr, SmtSort], Field(max_length=256)],
) -> SmtExpr | None:
    """Parse a normalized ``@requires``/``@ensures`` expression safely without ``eval``."""
    normalized = normalize_directive_syntax(raw_expr)
    try:
        parsed = ast.parse(normalized, mode="eval")
    except SyntaxError:
        return None
    return _lower_py_ast_expr(parsed.body, _PyExprEnv(var_sorts=var_sorts))


def _env_for_block(base_env: _PyExprEnv, state: _PyBlockState) -> _PyExprEnv:
    return dataclasses.replace(
        base_env,
        var_sorts=state.local_sorts,
        field_exprs=state.field_exprs,
        opt_exprs=state.opt_exprs,
        split_lists=state.split_lists,
        extra_vars=state.extra_vars,
    )


def _clone_block_state(state: _PyBlockState) -> _PyBlockState:
    return dataclasses.replace(
        state,
        local_sorts=dict(state.local_sorts),
        field_exprs=dict(state.field_exprs),
        opt_exprs=dict(state.opt_exprs),
        split_lists=dict(state.split_lists),
        model_var_types=dict(state.model_var_types),
    )


def _lower_py_if_stmt(
    stmt: ast.If, state: _PyBlockState, base_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[SmtStmt, ...] | None, str]:
    cur_env = _env_for_block(base_env, state)
    raw_cond = _lower_py_ast_expr(stmt.test, cur_env, max_depth=max_depth - 1)
    if raw_cond is None:
        return None, "Branch condition uses unmodeled expression."
    cond = to_bool_smt_expr(raw_cond, infer_smt_expr_sort(raw_cond))
    if not stmt.orelse and stmt.body and is_pure_raise_guard_body(stmt.body):
        return (SmtAssume(cond=SmtUnary(op=SmtUnaryOp.NOT, operand=cond)),), ""
    then_st = _clone_block_state(state)
    then_stmts, t_err = _lower_py_stmt_block(stmt.body, then_st, base_env, max_depth - 1)
    if then_stmts is None:
        return None, t_err
    else_st = _clone_block_state(state)
    else_st.step_counter = then_st.step_counter
    else_stmts, e_err = _lower_py_stmt_block(stmt.orelse, else_st, base_env, max_depth - 1)
    if else_stmts is None:
        return None, e_err
    state.local_sorts.update(then_st.local_sorts)
    state.local_sorts.update(else_st.local_sorts)
    state.step_counter = else_st.step_counter
    return (SmtBranch(cond=cond, then_body=then_stmts, else_body=else_stmts),), ""


def _lower_guarded_call_pair(
    rhs_ast: ast.expr, cur_env: _PyExprEnv, max_depth: int
) -> tuple[SmtExpr, SmtExpr] | None:
    if not isinstance(rhs_ast, ast.Call):
        return None
    spec = cur_env.helpers.get(dotted_expr_name(rhs_ast.func))
    if spec is None or spec.is_total:
        return None
    bindings = _bind_helper_call_args(spec, rhs_ast, cur_env, max_depth)
    if bindings is None:
        return None
    g_sub = subst_smt_vars(spec.guard_expr, bindings, remaining_depth=min(96, max_depth))
    v_sub = subst_smt_vars(spec.body_expr, bindings, remaining_depth=min(96, max_depth))
    return (g_sub, v_sub) if (g_sub is not None and v_sub is not None) else None


def _try_lower_split_assign(
    stmt: ast.stmt, state: _PyBlockState, cur_env: _PyExprEnv
) -> tuple[SmtStmt, ...] | None:
    pair_match = match_maxsplit1_assign(stmt)
    if pair_match is not None:
        lhs_a, lhs_b, src_ast, sep = pair_match
        src = _lower_py_ast_expr(src_ast, cur_env)
        if src is None:
            return None
        state.step_counter += 1
        svars, stmts = build_maxsplit1_stmts(src, sep, lhs_a, lhs_b, state.step_counter)
        for sv in svars:
            state.extra_vars[sv.name] = sv
        state.local_sorts[lhs_a] = SmtSort.STRING
        state.local_sorts[lhs_b] = SmtSort.STRING
        return stmts
    char_match = match_char_split_assign(stmt)
    if char_match is not None:
        tgt_name, src_ast, sep_ch = char_match
        src = _lower_py_ast_expr(src_ast, cur_env)
        if src is None:
            return None
        state.step_counter += 1
        binding, svars, stmts = build_char_split_stmts(src, sep_ch, state.step_counter)
        state.split_lists[tgt_name] = binding
        for sv in svars:
            state.extra_vars[sv.name] = sv
        return stmts
    return None


def _try_alias_optional_model_or(
    target_name: str, rhs_ast: ast.expr, state: _PyBlockState, models: Mapping[str, ModelClassSpec]
) -> bool:
    pair = match_optional_model_or_pair(rhs_ast)
    if pair is None:
        return False
    lhs_id, cls_name = pair
    mspec = models.get(cls_name)
    if mspec is None or state.model_var_types.get(lhs_id) != cls_name:
        return False
    if not all(f.optional and f.default_expr is None for f in mspec.fields.values()):
        return False
    for fname in mspec.fields:
        src_k, dst_k = f"{lhs_id}.{fname}", f"{target_name}.{fname}"
        if src_k in state.field_exprs:
            state.field_exprs[dst_k] = state.field_exprs[src_k]
        if src_k in state.opt_exprs:
            state.opt_exprs[dst_k] = state.opt_exprs[src_k]
    state.model_var_types[target_name] = cls_name
    return True


def _lower_py_return_stmt(
    stmt: ast.Return, cur_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[SmtStmt, ...] | None, str]:
    if stmt.value is None:
        return None, "Bare return without value is outside symbolic fragment."
    if isinstance(stmt.value, ast.Call):
        ctor_stmts = build_model_ctor_return_stmts(
            stmt.value,
            cur_env.models,
            lambda n: _lower_py_ast_expr(n, cur_env, max_depth=max_depth - 1),
        )
        if ctor_stmts is not None:
            return ctor_stmts, ""
        guarded = _lower_guarded_call_pair(stmt.value, cur_env, max_depth - 1)
        if guarded is not None:
            return (SmtAssume(cond=guarded[0]), SmtReturn(value=guarded[1])), ""
    val = _lower_py_ast_expr(stmt.value, cur_env, max_depth=max_depth - 1)
    return (
        ((SmtReturn(value=val),), "")
        if val is not None
        else (None, "Return uses opaque expression.")
    )


def _lower_py_assign_stmt(
    target_name: str, rhs_ast: ast.expr, state: _PyBlockState, cur_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[SmtStmt, ...] | None, str]:
    if _try_alias_optional_model_or(target_name, rhs_ast, state, cur_env.models):
        return (), ""
    guarded = _lower_guarded_call_pair(rhs_ast, cur_env, max_depth - 1)
    if guarded is not None:
        state.local_sorts[target_name] = infer_smt_expr_sort(guarded[1])
        return (SmtAssume(cond=guarded[0]), SmtAssign(target=target_name, value=guarded[1])), ""
    val = _lower_py_ast_expr(rhs_ast, cur_env, max_depth=max_depth - 1)
    if val is None:
        return None, f"Assignment to '{target_name}' uses opaque expression."
    state.local_sorts[target_name] = infer_smt_expr_sort(val)
    return (SmtAssign(target=target_name, value=val),), ""


def _lower_py_single_stmt(
    stmt: ast.stmt, state: _PyBlockState, base_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[SmtStmt, ...] | None, str]:
    if is_docstring_stmt(stmt):
        return (), ""
    if isinstance(stmt, ast.Raise):
        return (SmtAssume(cond=SmtConstBool(value=False)),), ""
    cur_env = _env_for_block(base_env, state)
    split_stmts = _try_lower_split_assign(stmt, state, cur_env)
    if split_stmts is not None:
        return split_stmts, ""
    assign_pair = extract_assign_name_val(stmt)
    if assign_pair is not None:
        guards = _collect_split_bounds_asserts(stmt, state.split_lists)
        asg, err = _lower_py_assign_stmt(assign_pair[0], assign_pair[1], state, cur_env, max_depth)
        return ((*guards, *asg), "") if asg is not None else (None, err)
    if isinstance(stmt, ast.Return):
        guards = _collect_split_bounds_asserts(stmt, state.split_lists)
        ret, err = _lower_py_return_stmt(stmt, cur_env, max_depth)
        return ((*guards, *ret), "") if ret is not None else (None, err)
    if isinstance(stmt, ast.If):
        return _lower_py_if_stmt(stmt, state, base_env, max_depth - 1)
    return None, f"Statement '{type(stmt).__name__}' is outside decidable pure fragment."


def _lower_py_stmt_block(
    stmts: Sequence[ast.stmt], state: _PyBlockState, base_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[SmtStmt, ...] | None, str]:
    if max_depth <= 0:
        return None, "Function nesting exceeded symbolic depth budget."
    out: list[SmtStmt] = []
    for stmt in stmts:
        state.loop.tick()
        lowered, err = _lower_py_single_stmt(stmt, state, base_env, max_depth - 1)
        if lowered is None:
            return None, err
        out.extend(lowered)
    return tuple(out), ""


@dataclass
class _ContractAcc:
    pres: list[SmtExpr]
    posts: list[SmtExpr]
    has_contract: bool = False
    opaque_pre: bool = False
    opaque_post: bool = False


def _record_contract_expr(acc: _ContractAcc, expr: SmtExpr | None, *, is_req: bool) -> None:
    if expr is None:
        if is_req:
            acc.opaque_pre = True
        else:
            acc.opaque_post = True
        return
    coerced = to_bool_smt_expr(expr, infer_smt_expr_sort(expr))
    (acc.pres if is_req else acc.posts).append(coerced)


def _extract_icontract_decorators(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    pre_env: _PyExprEnv,
    post_env: _PyExprEnv,
    sym_aliases: Mapping[str, str],
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
) -> _ContractAcc:
    acc = _ContractAcc(pres=[], posts=[])
    for kind, lam in iter_icontract_decorator_specs(fn_node, sym_aliases, dict_vars):
        acc.has_contract = True
        if kind == "opaque":
            acc.opaque_post = True
            continue
        is_req = kind == "require"
        expr = _lower_py_ast_expr(lam.body, pre_env if is_req else post_env) if lam else None
        _record_contract_expr(acc, expr, is_req=is_req)
    return acc


def _apply_comment_directives(
    acc: _ContractAcc,
    comments: Sequence[CommentToken],
    start_line: int,
    end_line: int,
    var_sorts: Mapping[str, SmtSort],
) -> None:
    req_dirs, ens_dirs = extract_comment_directives(comments, max(1, start_line), max(1, end_line))
    if req_dirs or ens_dirs:
        acc.has_contract = True
    for raw_r in req_dirs:
        _record_contract_expr(acc, parse_contract_directive_expr(raw_r, var_sorts), is_req=True)
    for raw_e in ens_dirs:
        _record_contract_expr(acc, parse_contract_directive_expr(raw_e, var_sorts), is_req=False)


def _select_py_body_lowering(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    param_env: _PyExprEnv,
    params: CollectedPyParams,
    extra_vars: dict[str, SymbolicVar],
) -> tuple[tuple[SmtStmt, ...] | None, str]:
    if params.unmodeled:
        return None, f"Parameter '{params.unmodeled}' has composite/non-scalar type."
    if fn.args.vararg is not None or fn.args.kwarg is not None:
        return None, "Variadic *args/**kwargs callable outside decidable SMT fragment."
    state = _PyBlockState(
        local_sorts=dict(param_env.var_sorts),
        field_exprs=dict(params.field_exprs),
        opt_exprs=dict(params.opt_exprs),
        split_lists={},
        model_var_types=dict(params.model_var_types),
        extra_vars=extra_vars,
        loop=LoopBudget(max_steps=_MAX_STMT_STEPS),
    )
    return _lower_py_stmt_block(fn.body, state, param_env, _MAX_AST_DEPTH)


def _maybe_register_pure_helper(
    ctx: CallableContext,
    params: CollectedPyParams,
    body_stmts: Sequence[SmtStmt] | None,
    base_env: _PyExprEnv,
    helpers: dict[str, _PureHelperSpec],
) -> None:
    if (
        ctx.enclosing_class is not None
        or body_stmts is None
        or params.opt_exprs
        or params.model_var_types
    ):
        return
    def_env = dataclasses.replace(base_env, var_sorts={})
    defaults = extract_fn_defaults(ctx.node, lambda n: _lower_py_ast_expr(n, def_env))
    spec = (
        build_pure_helper_spec(tuple(params.var_sorts), defaults, body_stmts)
        if defaults is not None
        else None
    )
    if spec is not None:
        helpers[ctx.node.name] = spec


def _build_py_callable_obligation(
    unit: SourceUnit,
    ctx: CallableContext,
    mod_ctx: ModuleSmtContext,
    helpers: dict[str, _PureHelperSpec],
    sym_aliases: Mapping[str, str],
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
) -> ContractObligation | None:
    fn = ctx.node
    params = collect_py_callable_params(ctx, mod_ctx)
    extra_vars: dict[str, SymbolicVar] = {}
    base_env = _PyExprEnv(
        var_sorts=dict(params.var_sorts),
        constants=mod_ctx.constants,
        helpers=helpers,
        regex_constants=mod_ctx.regex_constants,
        str_tuples=mod_ctx.str_tuples,
        field_exprs=dict(params.field_exprs),
        opt_exprs=dict(params.opt_exprs),
        dict_lookups=dict(params.dict_lookups),
        models=mod_ctx.models,
        total_fn_sorts=mod_ctx.total_fn_sorts,
        sym_aliases=sym_aliases,
        allow_uf_calls=True,
        strict_int_guard=has_strict_call_breaker(fn, sym_aliases),
        extra_vars=extra_vars,
    )
    body_stmts, opaque_reason = _select_py_body_lowering(fn, base_env, params, extra_vars)
    if not params.unmodeled and not extra_vars:
        _maybe_register_pure_helper(ctx, params, body_stmts, base_env, helpers)

    ret_spec = attach_py_return_signature(fn.returns, mod_ctx, params)
    post_env = dataclasses.replace(
        base_env, var_sorts=params.var_sorts, field_exprs=params.field_exprs, allow_uf_calls=True
    )
    pre_env = dataclasses.replace(post_env, allow_uf_calls=False)
    acc = _extract_icontract_decorators(fn, pre_env, post_env, sym_aliases, dict_vars)
    end_ln = getattr(fn, "end_lineno", fn.lineno) or fn.lineno
    _apply_comment_directives(acc, unit.comments, fn.lineno, end_ln, params.var_sorts)
    has_ret_bound = (
        ret_spec is not None and ret_spec.has_explicit_bound and ret_spec.sort != SmtSort.STRING
    )
    if not (acc.has_contract or has_ret_bound):
        return None
    if acc.opaque_pre:
        body_stmts, opaque_reason = None, "Precondition uses opaque helper; callable unproved."
    ret_posts = list(build_bound_exprs("result", ret_spec)) if ret_spec is not None else []
    guard_pres = extract_leading_raise_preconditions(
        fn.body, lambda n: _lower_py_ast_expr(n, pre_env)
    )
    seen = {v.name for v in params.variables}
    extra = [sv for name, sv in sorted(extra_vars.items()) if name not in seen]
    return ContractObligation(
        obligation_id=f"{unit.file_path}::{ctx.qualname}",
        file_path=unit.file_path,
        line=max(1, fn.lineno),
        language=SupportedLanguage.PYTHON,
        symbol=ctx.qualname,
        variables=tuple([*params.variables, *extra]),
        preconditions=tuple([*params.type_pres, *guard_pres, *acc.pres]),
        postconditions=tuple([*ret_posts, *acc.posts]),
        body_stmts=body_stmts,
        has_opaque_postcondition=acc.opaque_post,
        opaque_reason=opaque_reason[:2048],
    )


@jezz_callable
def extract_python_unit_obligations(unit: GuardedSourceUnit) -> tuple[ContractObligation, ...]:
    """Extract schema and callable ``ContractObligation`` items from a Python ``SourceUnit``."""
    if unit.is_test_file:
        return ()
    mod_ctx = _build_module_smt_context(unit)
    sym_aliases = build_python_symbol_aliases(unit.all_nodes)
    _str_vars, dict_vars = collect_python_const_bindings(unit.all_nodes)
    helpers: dict[str, _PureHelperSpec] = {}
    obligations: list[ContractObligation] = []
    for cls_node in unit.classes:
        schema_ob = extract_pydantic_schema_obligation(
            unit.file_path, cls_node, mod_ctx.type_aliases
        )
        if schema_ob is not None:
            obligations.append(schema_ob)
    for ctx in unit.callables:
        if not ctx.in_type_checking:
            ob = _build_py_callable_obligation(unit, ctx, mod_ctx, helpers, sym_aliases, dict_vars)
            if ob is not None:
                obligations.append(ob)
    return tuple(obligations)
