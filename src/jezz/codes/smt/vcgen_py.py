"""Python AST and shared contract-directive VCGen into quantifier-free SMT IR (Track 27)."""

import ast
import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import Field

import jezz.codes.polyglot as _pg
import jezz.codes.smt.ir as _ir
import jezz.codes.smt.summaries as _sum
import jezz.codes.smt.vcgen_py_ext as _pye
import jezz.guards as _g
from jezz.codes.ast_utils import (
    CallableContext,
    GuardedSourceUnit,
    dotted_expr_name,
    has_strict_call_breaker,
    resolve_aliased_dotted_name,
)

_MAX_AST_DEPTH: Final[int] = 64
_MAX_STMT_STEPS: Final[int] = 512
_B = _ir.SmtBinaryOp
_U = _ir.SmtUnaryOp
_S = _ir.SmtSort


@dataclass(frozen=True)
class LoweredPyCallableFrame:
    """Lowered parameters, body statements, and leading guard preconditions for a callable."""

    params: _pye.CollectedPyParams
    scalar_param_names: tuple[str, ...]
    defaults: Mapping[str, _ir.SmtExpr] | None
    ret_spec: _ir.TypeBoundSpec | None
    return_model_name: str
    body_stmts: tuple[_ir.SmtStmt, ...] | None
    opaque_reason: str
    guard_pres: tuple[_ir.SmtExpr, ...]
    extra_vars: dict[str, _ir.SymbolicVar]
    summary_calls: tuple[_ir.SummaryCallSpec, ...]
    strict_int_guard: bool


@dataclass(frozen=True)
class _PyExprEnv:
    var_sorts: Mapping[str, _ir.SmtSort]
    m: _pye.ModuleSmtContext = dataclasses.field(default_factory=_pye.ModuleSmtContext)
    helpers: Mapping[str, _sum.PureHelperSpec] = MappingProxyType({})
    field_exprs: Mapping[str, _ir.SmtExpr] = MappingProxyType({})
    opt_exprs: Mapping[str, _ir.SmtExpr] = MappingProxyType({})
    dict_lookups: Mapping[str, tuple[_ir.SmtExpr, _ir.SmtExpr]] = MappingProxyType({})
    seq_lens: Mapping[str, _ir.SmtExpr] = MappingProxyType({})
    split_lists: Mapping[str, _ir.SplitListBinding] = MappingProxyType({})
    sym_aliases: Mapping[str, str] = MappingProxyType({})
    allow_uf_calls: bool = False
    strict_int_guard: bool = False
    extra_vars: dict[str, _ir.SymbolicVar] | None = None
    caller_vars: tuple[_ir.SymbolicVar, ...] = ()
    modular: _sum.PyModularLowerSpec | None = None
    sink: _sum.SummaryCallSink | None = None


@dataclass
class _PyBlockState:
    local_sorts: dict[str, _ir.SmtSort]
    field_exprs: dict[str, _ir.SmtExpr]
    opt_exprs: dict[str, _ir.SmtExpr]
    split_lists: dict[str, _ir.SplitListBinding]
    model_var_types: dict[str, str]
    sink: _sum.SummaryCallSink
    loop: _g.LoopBudget


_PY_BIN_OPS: Final[Mapping[type[ast.operator], _ir.SmtBinaryOp]] = MappingProxyType(
    {
        ast.Add: _B.ADD,
        ast.Sub: _B.SUB,
        ast.Mult: _B.MUL,
        ast.FloorDiv: _B.FLOORDIV,
        ast.Div: _B.TRUEDIV,
        ast.Mod: _B.MOD,
    }
)
_PY_CMP_OPS: Final[Mapping[type[ast.cmpop], _ir.SmtBinaryOp]] = MappingProxyType(
    {ast.Eq: _B.EQ, ast.NotEq: _B.NE, ast.Lt: _B.LT, ast.LtE: _B.LE, ast.Gt: _B.GT, ast.GtE: _B.GE}
)


def _to_ast_truthy(expr_ast: ast.expr, low: _ir.SmtExpr, env: _PyExprEnv) -> _ir.SmtExpr:
    b_expr = _ir.to_bool_smt_expr(low, _ir.infer_smt_expr_sort(low))
    opt_e = env.opt_exprs.get(dotted_expr_name(expr_ast))
    return _ir.SmtBinary(op=_B.AND, left=opt_e, right=b_expr) if opt_e is not None else b_expr


def _lower_isinstance_bool(call: ast.Call, env: _PyExprEnv) -> _ir.SmtExpr | None:
    var_id = _pg.extract_isinstance_bool_var(call)
    sort = env.var_sorts.get(var_id) if var_id else None
    is_non_bool = sort in {_S.REAL, _S.STRING} or (sort == _S.INT and env.strict_int_guard)
    return _ir.SmtConstBool(value=False) if is_non_bool else None


def _lower_minmax_call(
    fn_name: str, args: Sequence[ast.expr], env: _PyExprEnv, max_depth: int
) -> _ir.SmtExpr | None:
    if len(args) != 2:
        return None
    lhs = _lower_py_ast_expr(args[0], env, max_depth=max_depth - 1)
    rhs = _lower_py_ast_expr(args[1], env, max_depth=max_depth - 1)
    if lhs is None or rhs is None:
        return None
    cmp_e = _ir.SmtBinary(op=_B.LE if fn_name == "min" else _B.GE, left=lhs, right=rhs)
    return _ir.SmtIte(cond=cmp_e, then_expr=lhs, else_expr=rhs)


def _bind_call_params(
    params: Sequence[str],
    defaults: Mapping[str, _ir.SmtExpr],
    call: ast.Call,
    env: _PyExprEnv,
    max_depth: int,
) -> dict[str, _ir.SmtExpr] | None:
    if max_depth <= 0 or len(call.args) > len(params):
        return None
    bindings: dict[str, _ir.SmtExpr] = dict(defaults)
    kw_pairs = [(kw.arg or "", kw.value) for kw in call.keywords]
    for pname, arg_node in [*zip(params, call.args, strict=False), *kw_pairs]:
        if (
            pname not in params
            or (low := _lower_py_ast_expr(arg_node, env, max_depth=max_depth - 1)) is None
        ):
            return None
        bindings[pname] = low
    return None if any(p not in bindings for p in params) else bindings


def _lower_summary_call_expr(
    call: ast.Call, env: _PyExprEnv, max_depth: int
) -> _sum.LoweredSummaryCall | None:
    mod, sink = env.modular, env.sink
    if mod is None or sink is None or not mod.summaries:
        return None
    raw_fn = dotted_expr_name(call.func)
    res_fn = resolve_aliased_dotted_name(call.func, env.sym_aliases)
    summary = mod.summaries.get(mod.call_aliases.get(res_fn) or mod.call_aliases.get(raw_fn) or "")
    if summary is None:
        return None
    if (
        arg_map := _bind_call_params(summary.param_names, summary.defaults, call, env, max_depth)
    ) is None:
        return None
    sink.step_counter += 1
    cvars = (*env.caller_vars, *sink.extra_vars.values())
    site = _sum.SummaryCallSiteCtx(
        sink.sym_env, (*mod.caller_pres, *sink.path_facts), cvars, sink.step_counter, mod.timeout_ms
    )
    if (res := _sum.instantiate_verified_summary_call(summary, arg_map, site)) is None:
        return None
    for sv in res.extra_vars:
        sink.extra_vars[sv.name] = sv
    sink.pending_stmts.extend(res.assume_stmts)
    sink.path_facts.extend(res.new_path_facts)
    sink.summary_calls.append(res.call_spec)
    return res


def _lower_uf_congruence_call(fn_name: str, call: ast.Call, env: _PyExprEnv) -> _ir.SmtExpr | None:
    ret_sort, exp_arity = env.m.total_fn_sorts.get(fn_name), env.m.total_fn_arities.get(fn_name)
    if not env.allow_uf_calls or call.keywords or not call.args or ret_sort is None:
        return None
    if exp_arity is not None and len(call.args) != exp_arity:
        return None
    arg_ids: list[str] = []
    for arg in call.args:
        low = (
            _lower_py_name_or_attr(arg, env) if isinstance(arg, ast.Name | ast.Attribute) else None
        )
        if not isinstance(low, _ir.SmtVar):
            return None
        arg_ids.append(low.name)
    enc = "__".join(f"{len(a)}a_{a}" for a in arg_ids)
    uf_name = f"__uf_{len(fn_name)}f_{fn_name}__{enc}"[:200]
    if env.extra_vars is not None:
        env.extra_vars[uf_name] = _ir.SymbolicVar(name=uf_name, sort=ret_sort)
    return _ir.SmtVar(name=uf_name, sort=ret_sort)


def _lower_unary_builtin(
    fn_name: str, arg_node: ast.expr, env: _PyExprEnv, max_depth: int
) -> _ir.SmtExpr | None:
    if fn_name == "bool":
        return _lower_py_truthy_expr(arg_node, env, max_depth)
    if fn_name == "len":
        if isinstance(arg_node, ast.Name) and arg_node.id in env.split_lists:
            return _ir.SmtVar(name=env.split_lists[arg_node.id].len_var, sort=_S.INT)
        if (dotted := dotted_expr_name(arg_node)) and dotted in env.seq_lens:
            return env.seq_lens[dotted]
    if (arg := _lower_py_ast_expr(arg_node, env, max_depth=max_depth - 1)) is None:
        return None
    return _ir.SmtLen(operand=arg) if fn_name == "len" else _ir.SmtUnary(op=_U.ABS, operand=arg)


def _lower_prefix_suffix_arg(
    op: _ir.SmtBinaryOp, recv: _ir.SmtExpr, arg_node: ast.expr, env: _PyExprEnv, max_depth: int
) -> _ir.SmtExpr | None:
    elts = arg_node.elts if (isinstance(arg_node, ast.Tuple) and arg_node.elts) else (arg_node,)
    clauses: list[_ir.SmtExpr] = []
    for elt in elts:
        sub = _lower_py_ast_expr(elt, env, max_depth=max_depth - 1)
        if sub is None or _ir.infer_smt_expr_sort(sub) != _S.STRING:
            return None
        clauses.append(_ir.SmtBinary(op=op, left=recv, right=sub))
    return _ir.fold_binary_chain(_B.OR, clauses)


def _lower_str_method_1arg(
    attr: str, recv: _ir.SmtExpr, arg_node: ast.expr, env: _PyExprEnv, max_depth: int
) -> _ir.SmtExpr | None:
    if attr in {"startswith", "endswith"}:
        op = _B.STR_PREFIX if attr == "startswith" else _B.STR_SUFFIX
        return _lower_prefix_suffix_arg(op, recv, arg_node, env, max_depth)
    if attr == "removeprefix":
        arg = _lower_py_ast_expr(arg_node, env, max_depth=max_depth - 1)
        if arg is None or _ir.infer_smt_expr_sort(arg) != _S.STRING:
            return None
        c = _ir.SmtBinary(op=_B.STR_PREFIX, left=recv, right=arg)
        sl = _ir.SmtStrSlice(operand=recv, start=_ir.SmtLen(operand=arg))
        return _ir.SmtIte(cond=c, then_expr=sl, else_expr=recv)
    return None


def _lower_strip_method(call: ast.Call, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    recv_ast = _pg.extract_strip_receiver(call)
    recv = _lower_py_ast_expr(recv_ast, env, max_depth=max_depth - 1) if recv_ast else None
    if recv is not None and _ir.infer_smt_expr_sort(recv) == _S.STRING:
        return _ir.SmtStrStrip(operand=recv)
    return None


def _lower_attr_method_call(call: ast.Call, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if not isinstance(call.func, ast.Attribute) or call.keywords:
        return None
    attr, r_dot = call.func.attr, dotted_expr_name(call.func.value)
    if attr == "strip":
        return _lower_strip_method(call, env, max_depth)
    if attr in {"match", "fullmatch"} and len(call.args) == 1 and r_dot in env.m.regex_constants:
        op = _lower_py_ast_expr(call.args[0], env, max_depth=max_depth - 1)
        pat, fm = env.m.regex_constants[r_dot], (attr == "fullmatch")
        return _ir.SmtRegexMatch(operand=op, pattern=pat, fullmatch=fm) if op is not None else None
    if attr == "get" and len(call.args) == 2 and r_dot in env.dict_lookups:
        fb = _lower_py_ast_expr(call.args[1], env, max_depth=max_depth - 1)
        has_e, val_e = env.dict_lookups[r_dot]
        return _ir.SmtIte(cond=has_e, then_expr=val_e, else_expr=fb) if fb is not None else None
    recv = (
        _lower_py_ast_expr(call.func.value, env, max_depth=max_depth - 1)
        if len(call.args) == 1
        else None
    )
    if recv is not None and _ir.infer_smt_expr_sort(recv) == _S.STRING:
        return _lower_str_method_1arg(attr, recv, call.args[0], env, max_depth)
    return None


def _collect_split_bounds_asserts(
    stmt: ast.stmt, split_lists: Mapping[str, _ir.SplitListBinding]
) -> tuple[_ir.SmtStmt, ...]:
    out: list[_ir.SmtStmt] = []
    for vid, idx in _pg.collect_split_subscript_pairs(stmt, tuple(split_lists)):
        lv = _ir.SmtVar(name=split_lists[vid].len_var, sort=_S.INT)
        out.append(
            _ir.SmtAssert(cond=_ir.SmtBinary(op=_B.GT, left=lv, right=_ir.SmtConstInt(value=idx)))
        )
    return tuple(out)


def _lower_non_builtin_call(
    fn_name: str, call: ast.Call, env: _PyExprEnv, max_depth: int
) -> _ir.SmtExpr | None:
    if fn_name == "round" and (rh := _pg.extract_round_call_args(call)) is not None:
        op = _lower_py_ast_expr(rh[0], env, max_depth=max_depth - 1)
        return _ir.SmtRound(operand=op, ndigits=rh[1]) if op is not None else None
    if (
        (hp := env.helpers.get(fn_name)) is not None
        and hp.is_total
        and (b := _bind_call_params(hp.params, hp.defaults, call, env, max_depth)) is not None
        and (inl := _ir.subst_smt_vars(hp.body_expr, b, remaining_depth=min(96, max_depth)))
        is not None
    ):
        return inl
    if (attr_res := _lower_attr_method_call(call, env, max_depth)) is not None:
        return attr_res
    if (sum_res := _lower_summary_call_expr(call, env, max_depth)) is not None:
        return None if sum_res.return_model_name else sum_res.skolem_expr
    return _lower_uf_congruence_call(fn_name, call, env)


def _lower_builtin_call(call: ast.Call, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if max_depth <= 0:
        return None
    fn_name = dotted_expr_name(call.func)
    resolved_fn = resolve_aliased_dotted_name(call.func, env.sym_aliases)
    if resolved_fn in {"isinstance", "builtins.isinstance"}:
        return _lower_isinstance_bool(call, env)
    if (re_h := _pg.extract_re_literal_call(resolved_fn, call)) is not None:
        op = _lower_py_ast_expr(re_h[1], env, max_depth=max_depth - 1)
        return _ir.SmtRegexMatch(operand=op, pattern=re_h[0], fullmatch=re_h[2]) if op else None
    if fn_name in {"len", "abs", "bool"} and len(call.args) == 1 and not call.keywords:
        return _lower_unary_builtin(fn_name, call.args[0], env, max_depth - 1)
    if fn_name == "any":
        return _pye.lower_bounded_any_call(
            call, env.m.str_tuples, lambda n: _lower_py_ast_expr(n, env, max_depth=max_depth - 1)
        )
    if fn_name in {"min", "max"} and not call.keywords:
        return _lower_minmax_call(fn_name, call.args, env, max_depth - 1)
    return _lower_non_builtin_call(fn_name, call, env, max_depth - 1)


def _lower_in_compare(
    lhs_ast: ast.expr, rhs_ast: ast.expr, negate: bool, env: _PyExprEnv, max_depth: int
) -> _ir.SmtExpr | None:
    if (lhs := _lower_py_ast_expr(lhs_ast, env, max_depth=max_depth - 1)) is None:
        return None
    if isinstance(rhs_ast, ast.Set | ast.Tuple) and rhs_ast.elts:
        clauses: list[_ir.SmtExpr] = []
        for elt in rhs_ast.elts:
            if (ev := _lower_py_ast_expr(elt, env, max_depth=max_depth - 1)) is None:
                return None
            clauses.append(_ir.SmtBinary(op=_B.EQ, left=lhs, right=ev))
        disj = _ir.fold_binary_chain(_B.OR, clauses)
        return _ir.SmtUnary(op=_U.NOT, operand=disj) if negate else disj
    rhs = _lower_py_ast_expr(rhs_ast, env, max_depth=max_depth - 1)
    if rhs is None or {_ir.infer_smt_expr_sort(lhs), _ir.infer_smt_expr_sort(rhs)} != {_S.STRING}:
        return None
    contains = _ir.SmtBinary(op=_B.STR_CONTAINS, left=rhs, right=lhs)
    return _ir.SmtUnary(op=_U.NOT, operand=contains) if negate else contains


def _lower_single_compare_step(
    op_node: ast.cmpop, left_ast: ast.expr, right_ast: ast.expr, env: _PyExprEnv, max_depth: int
) -> _ir.SmtExpr | None:
    if (
        isinstance(op_node, ast.Is | ast.IsNot)
        and isinstance(right_ast, ast.Constant)
        and right_ast.value is None
    ):
        if (opt_e := env.opt_exprs.get(dotted_expr_name(left_ast))) is None:
            return None
        return _ir.SmtUnary(op=_U.NOT, operand=opt_e) if isinstance(op_node, ast.Is) else opt_e
    if isinstance(op_node, ast.In | ast.NotIn):
        return _lower_in_compare(
            left_ast, right_ast, isinstance(op_node, ast.NotIn), env, max_depth
        )
    op_kind = _PY_CMP_OPS.get(type(op_node))
    lhs = _lower_py_ast_expr(left_ast, env, max_depth=max_depth - 1)
    rhs = _lower_py_ast_expr(right_ast, env, max_depth=max_depth - 1)
    return _ir.SmtBinary(op=op_kind, left=lhs, right=rhs) if (op_kind and lhs and rhs) else None


def _lower_py_compare(node: ast.Compare, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if max_depth <= 0 or len(node.ops) != len(node.comparators) or not node.ops:
        return None
    terms: list[_ir.SmtExpr] = []
    left_ast = node.left
    for op_node, right_ast in zip(node.ops, node.comparators, strict=True):
        if (
            step := _lower_single_compare_step(op_node, left_ast, right_ast, env, max_depth)
        ) is None:
            return None
        terms.append(step)
        left_ast = right_ast
    return _ir.fold_binary_chain(_B.AND, terms)


def _fold_value_boolop(
    is_and: bool, sort: _ir.SmtSort, valid: Sequence[_ir.SmtExpr]
) -> _ir.SmtExpr:
    acc, zero = valid[-1], _ir.SmtConstInt(value=0)
    for cur in reversed(valid[:-1]):
        nz = (
            _ir.SmtBinary(op=_B.NE, left=cur, right=zero)
            if sort == _S.INT
            else _ir.SmtBinary(op=_B.GT, left=_ir.SmtLen(operand=cur), right=zero)
        )
        acc = _ir.SmtIte(
            cond=nz, then_expr=(acc if is_and else cur), else_expr=(cur if is_and else acc)
        )
    return acc


def _lower_py_boolop(node: ast.BoolOp, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if max_depth <= 0 or not node.values:
        return None
    valid: list[_ir.SmtExpr] = []
    for item_node in node.values:
        if (low := _lower_py_ast_expr(item_node, env, max_depth=max_depth - 1)) is None:
            return None
        valid.append(low)
    sorts = {_ir.infer_smt_expr_sort(v) for v in valid}
    has_opt = any(dotted_expr_name(v) in env.opt_exprs for v in node.values)
    if not has_opt and len(sorts) == 1 and next(iter(sorts)) in {_S.INT, _S.STRING}:
        return _fold_value_boolop(isinstance(node.op, ast.And), next(iter(sorts)), valid)
    bools = [_to_ast_truthy(ast_n, v_e, env) for ast_n, v_e in zip(node.values, valid, strict=True)]
    return _ir.fold_binary_chain(_B.AND if isinstance(node.op, ast.And) else _B.OR, bools)


def _lower_py_constant(node: ast.Constant) -> _ir.SmtExpr | None:
    if isinstance(node.value, bool):
        return _ir.SmtConstBool(value=node.value)
    if isinstance(node.value, int):
        return _ir.SmtConstInt(value=node.value) if -(10**18) <= node.value <= 10**18 else None
    if isinstance(node.value, float):
        return _ir.SmtConstReal(value=node.value)
    return _ir.SmtConstStr(value=node.value[:65_536]) if isinstance(node.value, str) else None


def _has_seq_len_subexpr(node: ast.BoolOp, seq_lens: Mapping[str, _ir.SmtExpr]) -> bool:
    return bool(seq_lens) and any(
        dotted_expr_name(v) in seq_lens for v in ast.walk(node) if isinstance(v, ast.expr)
    )


def _lower_py_truthy_expr(node: ast.expr, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if max_depth <= 0:
        return None
    if (dotted := dotted_expr_name(node)) and (slen := env.seq_lens.get(dotted)) is not None:
        pos: _ir.SmtExpr = _ir.SmtBinary(op=_B.GT, left=slen, right=_ir.SmtConstInt(value=0))
        opt_e = env.opt_exprs.get(dotted)
        return _ir.SmtBinary(op=_B.AND, left=opt_e, right=pos) if opt_e is not None else pos
    if isinstance(node, ast.BoolOp) and node.values and _has_seq_len_subexpr(node, env.seq_lens):
        subs = [_lower_py_truthy_expr(val_n, env, max_depth - 1) for val_n in node.values]
        if any(s is None for s in subs):
            return None
        b_op = _B.AND if isinstance(node.op, ast.And) else _B.OR
        return _ir.fold_binary_chain(b_op, [s for s in subs if s is not None])
    low = _lower_py_ast_expr(node, env, max_depth=max_depth)
    return _to_ast_truthy(node, low, env) if low is not None else None


def _lower_py_unary(node: ast.UnaryOp, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if isinstance(node.op, ast.Not):
        sub = _lower_py_truthy_expr(node.operand, env, max_depth - 1)
        return _ir.SmtUnary(op=_U.NOT, operand=sub) if sub is not None else None
    if (inner := _lower_py_ast_expr(node.operand, env, max_depth=max_depth - 1)) is None:
        return None
    if isinstance(node.op, ast.USub):
        return _ir.SmtUnary(op=_U.NEG, operand=inner)
    return inner if isinstance(node.op, ast.UAdd) else None


def _lower_py_binop(node: ast.BinOp, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if max_depth <= 0 or (op := _PY_BIN_OPS.get(type(node.op))) is None:
        return None
    lhs = _lower_py_ast_expr(node.left, env, max_depth=max_depth - 1)
    rhs = _lower_py_ast_expr(node.right, env, max_depth=max_depth - 1)
    if lhs is None or rhs is None:
        return None
    is_str_add = op == _B.ADD and _ir.infer_smt_expr_sort(lhs) == _S.STRING
    return _ir.SmtBinary(op=_B.STR_CONCAT if is_str_add else op, left=lhs, right=rhs)


def _lower_py_ifexp(node: ast.IfExp, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    c = _lower_py_truthy_expr(node.test, env, max_depth - 1)
    t = _lower_py_ast_expr(node.body, env, max_depth=max_depth - 1)
    e = _lower_py_ast_expr(node.orelse, env, max_depth=max_depth - 1)
    return _ir.SmtIte(cond=c, then_expr=t, else_expr=e) if (c and t and e) else None


def _lower_py_fstring(node: ast.JoinedStr, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if (raw_parts := _pg.extract_simple_fstring_parts(node)) is None:
        return None
    if not raw_parts:
        return _ir.SmtConstStr(value="")
    parts: list[_ir.SmtExpr] = []
    for item in raw_parts:
        if isinstance(item, str):
            parts.append(_ir.SmtConstStr(value=item))
            continue
        sub = _lower_py_ast_expr(item, env, max_depth=max_depth - 1)
        if sub is None or _ir.infer_smt_expr_sort(sub) != _S.STRING:
            return None
        parts.append(sub)
    return _ir.fold_binary_chain(_B.STR_CONCAT, parts)


def _lower_py_subscript(node: ast.Subscript, env: _PyExprEnv, max_depth: int) -> _ir.SmtExpr | None:
    if isinstance(node.value, ast.Name) and node.value.id in env.split_lists:
        idx = _pye.extract_numeric_literal(node.slice)
        items = env.split_lists[node.value.id].item_vars
        if isinstance(idx, int) and 0 <= idx < len(items):
            return _ir.SmtVar(name=items[idx], sort=_S.STRING)
        return None
    if (slice_pair := _pg.extract_open_suffix_slice(node)) is None:
        return None
    seq = _lower_py_ast_expr(slice_pair[0], env, max_depth=max_depth - 1)
    low = _lower_py_ast_expr(slice_pair[1], env, max_depth=max_depth - 1)
    sorts = (_ir.infer_smt_expr_sort(seq), _ir.infer_smt_expr_sort(low)) if (seq and low) else None
    return (
        _ir.SmtStrSlice(operand=seq, start=low)
        if (seq and low and sorts == (_S.STRING, _S.INT))
        else None
    )


def _lower_py_name_or_attr(node: ast.Name | ast.Attribute, env: _PyExprEnv) -> _ir.SmtExpr | None:
    if isinstance(node, ast.Name):
        sort = env.var_sorts.get(node.id)
        return _ir.SmtVar(name=node.id, sort=sort) if sort else env.m.constants.get(node.id)
    dotted = dotted_expr_name(node)
    return (env.field_exprs.get(dotted) or env.m.constants.get(dotted)) if dotted else None


def _lower_py_ast_expr(
    node: ast.expr, env: _PyExprEnv, *, max_depth: int = _MAX_AST_DEPTH
) -> _ir.SmtExpr | None:
    if max_depth <= 0:
        return None
    if isinstance(node, ast.Constant):
        return _lower_py_constant(node)
    if isinstance(node, ast.Name | ast.Attribute):
        return _lower_py_name_or_attr(node, env)
    d = max_depth - 1
    match node:
        case ast.JoinedStr():
            return _lower_py_fstring(node, env, d)
        case ast.Subscript():
            return _lower_py_subscript(node, env, d)
        case ast.UnaryOp():
            return _lower_py_unary(node, env, d)
        case ast.BinOp():
            return _lower_py_binop(node, env, d)
        case ast.BoolOp():
            return _lower_py_boolop(node, env, d)
        case ast.Compare():
            return _lower_py_compare(node, env, d)
        case ast.IfExp():
            return _lower_py_ifexp(node, env, d)
        case ast.Call():
            return _lower_builtin_call(node, env, d)
    return None


@_g.jezz_callable
def parse_contract_directive_expr(
    raw_expr: _g.BoundedText,
    var_sorts: Annotated[Mapping[_g.IdentifierStr, _ir.SmtSort], Field(max_length=512)],
) -> _ir.SmtExpr | None:
    """Parse a normalized ``@requires``/``@ensures`` expression safely without ``eval``."""
    try:
        parsed = ast.parse(_pye.normalize_directive_syntax(raw_expr), mode="eval")
    except SyntaxError:
        return None
    return _lower_py_ast_expr(parsed.body, _PyExprEnv(var_sorts=var_sorts))


@_g.jezz_callable
def lower_poly_expr_with_summaries(
    raw_expr: _g.BoundedText,
    var_sorts: Annotated[Mapping[_g.IdentifierStr, _ir.SmtSort], Field(max_length=512)],
    caller_vars: Annotated[Sequence[_ir.SymbolicVar], Field(max_length=512)],
    modular: Annotated[_sum.PyModularLowerSpec, _g.InstanceGuard(_sum.PyModularLowerSpec)],
    sink: Annotated[_sum.SummaryCallSink, _g.InstanceGuard(_sum.SummaryCallSink)],
) -> _ir.SmtExpr | None:
    """Parse and lower a normalized polyglot body expression with verified callee summaries."""
    try:
        parsed = ast.parse(_pye.normalize_directive_syntax(raw_expr), mode="eval")
    except SyntaxError:
        return None
    cv = tuple(caller_vars)
    env = _PyExprEnv(
        var_sorts, extra_vars=sink.extra_vars, caller_vars=cv, modular=modular, sink=sink
    )
    return _lower_py_ast_expr(parsed.body, env)


def _env_for_block(base_env: _PyExprEnv, s: _PyBlockState) -> _PyExprEnv:
    return dataclasses.replace(
        base_env,
        var_sorts=s.local_sorts,
        field_exprs=s.field_exprs,
        opt_exprs=s.opt_exprs,
        split_lists=s.split_lists,
        extra_vars=s.sink.extra_vars,
        sink=s.sink,
    )


def _clone_block_state(s: _PyBlockState, extra_fact: _ir.SmtExpr) -> _PyBlockState:
    sk = s.sink
    sub = dataclasses.replace(
        sk, sym_env=dict(sk.sym_env), path_facts=[*sk.path_facts, extra_fact], pending_stmts=[]
    )
    ls, fe, oe = dict(s.local_sorts), dict(s.field_exprs), dict(s.opt_exprs)
    return _PyBlockState(ls, fe, oe, dict(s.split_lists), dict(s.model_var_types), sub, s.loop)


def _drain_pending(state: _PyBlockState) -> tuple[_ir.SmtStmt, ...]:
    flushed = tuple(state.sink.pending_stmts)
    state.sink.pending_stmts.clear()
    return flushed


def _lower_py_if_stmt(
    stmt: ast.If, state: _PyBlockState, base_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, str]:
    cur_env = _env_for_block(base_env, state)
    if (cond := _lower_py_truthy_expr(stmt.test, cur_env, max_depth - 1)) is None:
        return None, "Branch condition uses unmodeled expression."
    flushed = _drain_pending(state)
    sub_cond = _ir.subst_smt_vars(cond, state.sink.sym_env) or cond
    if not stmt.orelse and stmt.body and _pye.is_pure_raise_guard_body(stmt.body):
        state.sink.path_facts.append(_ir.SmtUnary(op=_U.NOT, operand=sub_cond))
        return (*flushed, _ir.SmtAssume(cond=_ir.SmtUnary(op=_U.NOT, operand=cond))), ""
    then_st = _clone_block_state(state, sub_cond)
    then_stmts, t_err = _lower_py_stmt_block(stmt.body, then_st, base_env, max_depth - 1)
    if then_stmts is None:
        return None, t_err
    else_st = _clone_block_state(state, _ir.SmtUnary(op=_U.NOT, operand=sub_cond))
    else_st.sink.step_counter = then_st.sink.step_counter
    else_stmts, e_err = _lower_py_stmt_block(stmt.orelse, else_st, base_env, max_depth - 1)
    if else_stmts is None:
        return None, e_err
    state.local_sorts.update({**then_st.local_sorts, **else_st.local_sorts})
    for k in set(then_st.sink.sym_env) | set(else_st.sink.sym_env):
        if then_st.sink.sym_env.get(k) != else_st.sink.sym_env.get(k):
            state.sink.sym_env.pop(k, None)
    state.sink.step_counter = else_st.sink.step_counter
    return (*flushed, _ir.SmtBranch(cond=cond, then_body=then_stmts, else_body=else_stmts)), ""


def _lower_guarded_call_pair(
    rhs_ast: ast.expr, cur_env: _PyExprEnv, max_depth: int
) -> tuple[_ir.SmtExpr, _ir.SmtExpr] | None:
    if not isinstance(rhs_ast, ast.Call):
        return None
    spec = cur_env.helpers.get(dotted_expr_name(rhs_ast.func))
    if spec is None or spec.is_total:
        return None
    if (b := _bind_call_params(spec.params, spec.defaults, rhs_ast, cur_env, max_depth)) is None:
        return None
    g_sub = _ir.subst_smt_vars(spec.guard_expr, b, remaining_depth=min(96, max_depth))
    v_sub = _ir.subst_smt_vars(spec.body_expr, b, remaining_depth=min(96, max_depth))
    return (g_sub, v_sub) if (g_sub is not None and v_sub is not None) else None


def _try_lower_split_assign(
    stmt: ast.stmt, state: _PyBlockState, cur_env: _PyExprEnv
) -> tuple[_ir.SmtStmt, ...] | None:
    sk = state.sink
    if (pair_match := _pye.match_maxsplit1_assign(stmt)) is not None:
        lhs_a, lhs_b, src_ast, sep = pair_match
        if (src := _lower_py_ast_expr(src_ast, cur_env)) is None:
            return None
        sk.step_counter += 1
        svars, stmts = _ir.build_maxsplit1_stmts(src, sep, lhs_a, lhs_b, sk.step_counter)
        sk.extra_vars.update({sv.name: sv for sv in svars})
        state.local_sorts[lhs_a] = state.local_sorts[lhs_b] = _S.STRING
        return (*_drain_pending(state), *stmts)
    if (char_match := _pye.match_char_split_assign(stmt)) is not None:
        tgt_name, src_ast, sep_ch = char_match
        if (src := _lower_py_ast_expr(src_ast, cur_env)) is None:
            return None
        sk.step_counter += 1
        binding, svars, stmts = _ir.build_char_split_stmts(src, sep_ch, sk.step_counter)
        state.split_lists[tgt_name] = binding
        sk.extra_vars.update({sv.name: sv for sv in svars})
        return (*_drain_pending(state), *stmts)
    return None


def _try_alias_optional_model_or(
    target_name: str,
    rhs_ast: ast.expr,
    state: _PyBlockState,
    models: Mapping[str, _pye.ModelClassSpec],
) -> bool:
    pair = _pg.match_optional_model_or_pair(rhs_ast)
    mspec = models.get(pair[1]) if pair is not None else None
    if pair is None or mspec is None or state.model_var_types.get(pair[0]) != pair[1]:
        return False
    if not all(f.optional and f.default_expr is None for f in mspec.fields.values()):
        return False
    for fn in mspec.fields:
        for tbl in (state.field_exprs, state.opt_exprs):
            if (val := tbl.get(f"{pair[0]}.{fn}")) is not None:
                tbl[f"{target_name}.{fn}"] = val
    state.model_var_types[target_name] = pair[1]
    return True


def _try_bind_local_model_call(
    target_name: str, call: ast.Call, state: _PyBlockState, cur_env: _PyExprEnv, max_depth: int
) -> tuple[_ir.SmtStmt, ...] | None:
    ctor = _pye.resolve_model_ctor_fields(
        call, cur_env.m.models, lambda n: _lower_py_ast_expr(n, cur_env, max_depth=max_depth - 1)
    )
    if ctor is not None:
        state.model_var_types[target_name] = ctor[0].name
        state.field_exprs.update({f"{target_name}.{fn}": fv for fn, fv in ctor[1].items()})
        return (*_drain_pending(state), *ctor[2])
    if (sr := _lower_summary_call_expr(call, cur_env, max_depth - 1)) and sr.return_model_name:
        state.model_var_types[target_name] = sr.return_model_name
        state.field_exprs.update({f"{target_name}.{fn}": fv for fn, fv in sr.field_exprs.items()})
        return _drain_pending(state)
    return None


def _lower_py_call_return(
    call: ast.Call, state: _PyBlockState, cur_env: _PyExprEnv, max_depth: int
) -> tuple[_ir.SmtStmt, ...] | None:
    ctor = _pye.resolve_model_ctor_fields(
        call, cur_env.m.models, lambda n: _lower_py_ast_expr(n, cur_env, max_depth=max_depth - 1)
    )
    if ctor is not None:
        ret = _ir.SmtReturn(value=_ir.SmtConstBool(value=True), fields=ctor[1])
        return (*_drain_pending(state), *ctor[2], ret)
    if (guarded := _lower_guarded_call_pair(call, cur_env, max_depth - 1)) is not None:
        a_st, r_st = _ir.SmtAssume(cond=guarded[0]), _ir.SmtReturn(value=guarded[1])
        return (*_drain_pending(state), a_st, r_st)
    if (sum_res := _lower_summary_call_expr(call, cur_env, max_depth - 1)) is not None:
        t_b, f_d = _ir.SmtConstBool(value=True), dict(sum_res.field_exprs)
        ret_st = (
            _ir.SmtReturn(value=t_b, fields=f_d)
            if sum_res.return_model_name
            else _ir.SmtReturn(value=sum_res.skolem_expr)
        )
        return (*_drain_pending(state), ret_st)
    return None


def _lower_py_return_stmt(
    stmt: ast.Return, state: _PyBlockState, cur_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, str]:
    if stmt.value is None:
        return None, "Bare return without value is outside symbolic fragment."
    if isinstance(stmt.value, ast.Name) and stmt.value.id in state.model_var_types:
        mspec = cur_env.m.models.get(state.model_var_types[stmt.value.id])
        f_out = {
            fn: fe
            for fn in (mspec.fields if mspec is not None else ())
            if (fe := cur_env.field_exprs.get(f"{stmt.value.id}.{fn}")) is not None
        }
        return (_ir.SmtReturn(value=_ir.SmtConstBool(value=True), fields=f_out),), ""
    if (
        isinstance(stmt.value, ast.Call)
        and (c_ret := _lower_py_call_return(stmt.value, state, cur_env, max_depth)) is not None
    ):
        return c_ret, ""
    val = _lower_py_ast_expr(stmt.value, cur_env, max_depth=max_depth - 1)
    if val is None:
        return None, "Return uses opaque expr."
    return (*_drain_pending(state), _ir.SmtReturn(value=val)), ""


def _lower_py_assign_stmt(
    target_name: str, rhs_ast: ast.expr, state: _PyBlockState, cur_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, str]:
    if _try_alias_optional_model_or(target_name, rhs_ast, state, cur_env.m.models):
        return (), ""
    if (
        isinstance(rhs_ast, ast.Call)
        and (m_st := _try_bind_local_model_call(target_name, rhs_ast, state, cur_env, max_depth))
        is not None
    ):
        return m_st, ""
    sk = state.sink
    if (guarded := _lower_guarded_call_pair(rhs_ast, cur_env, max_depth - 1)) is not None:
        state.local_sorts[target_name] = _ir.infer_smt_expr_sort(guarded[1])
        sk.path_facts.append(_ir.subst_smt_vars(guarded[0], sk.sym_env) or guarded[0])
        sk.sym_env[target_name] = _ir.subst_smt_vars(guarded[1], sk.sym_env) or guarded[1]
        asg = _ir.SmtAssign(target=target_name, value=guarded[1])
        return (*_drain_pending(state), _ir.SmtAssume(cond=guarded[0]), asg), ""
    if (val := _lower_py_ast_expr(rhs_ast, cur_env, max_depth=max_depth - 1)) is None:
        return None, f"Assignment to '{target_name}' uses opaque expression."
    state.local_sorts[target_name] = _ir.infer_smt_expr_sort(val)
    sk.sym_env[target_name] = _ir.subst_smt_vars(val, sk.sym_env) or val
    return (*_drain_pending(state), _ir.SmtAssign(target=target_name, value=val)), ""


def _lower_py_single_stmt(
    stmt: ast.stmt, state: _PyBlockState, base_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, str]:
    if _pye.is_docstring_stmt(stmt):
        return (), ""
    if isinstance(stmt, ast.Raise):
        return (_ir.SmtAssume(cond=_ir.SmtConstBool(value=False)),), ""
    cur_env, sk = _env_for_block(base_env, state), state.sink
    if (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and (guarded := _lower_guarded_call_pair(stmt.value, cur_env, max_depth - 1)) is not None
    ):
        sk.path_facts.append(_ir.subst_smt_vars(guarded[0], sk.sym_env) or guarded[0])
        return (*_drain_pending(state), _ir.SmtAssume(cond=guarded[0])), ""
    if (split_stmts := _try_lower_split_assign(stmt, state, cur_env)) is not None:
        return split_stmts, ""
    if (assign_pair := _pye.extract_assign_name_val(stmt)) is not None:
        guards = _collect_split_bounds_asserts(stmt, state.split_lists)
        asg, err = _lower_py_assign_stmt(assign_pair[0], assign_pair[1], state, cur_env, max_depth)
        return ((*guards, *asg), "") if asg is not None else (None, err)
    if isinstance(stmt, ast.Return):
        guards = _collect_split_bounds_asserts(stmt, state.split_lists)
        ret, err = _lower_py_return_stmt(stmt, state, cur_env, max_depth)
        return ((*guards, *ret), "") if ret is not None else (None, err)
    if isinstance(stmt, ast.If):
        return _lower_py_if_stmt(stmt, state, base_env, max_depth - 1)
    return None, f"Statement '{type(stmt).__name__}' is outside decidable pure fragment."


def _lower_py_stmt_block(
    stmts: Sequence[ast.stmt], state: _PyBlockState, base_env: _PyExprEnv, max_depth: int
) -> tuple[tuple[_ir.SmtStmt, ...] | None, str]:
    if max_depth <= 0:
        return None, "Function nesting exceeded symbolic depth budget."
    out: list[_ir.SmtStmt] = []
    for stmt in stmts:
        state.loop.tick()
        lowered, err = _lower_py_single_stmt(stmt, state, base_env, max_depth - 1)
        if lowered is None:
            return None, err
        out.extend(lowered)
    return tuple(out), ""


def _select_py_body_lowering(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    env: _PyExprEnv,
    p: _pye.CollectedPyParams,
    sink: _sum.SummaryCallSink,
) -> tuple[tuple[_ir.SmtStmt, ...] | None, str]:
    if p.unmodeled:
        return None, f"Parameter '{p.unmodeled}' has composite/non-scalar type."
    if fn.args.vararg is not None or fn.args.kwarg is not None:
        return None, "Variadic *args/**kwargs callable outside decidable SMT fragment."
    ls, fe, oe = dict(env.var_sorts), dict(p.field_exprs), dict(p.opt_exprs)
    st = _PyBlockState(
        ls, fe, oe, {}, dict(p.model_var_types), sink, _g.LoopBudget(max_steps=_MAX_STMT_STEPS)
    )
    return _lower_py_stmt_block(fn.body, st, env, _MAX_AST_DEPTH)


def _maybe_register_pure_helper(
    ctx: CallableContext,
    p: _pye.CollectedPyParams,
    defaults: Mapping[str, _ir.SmtExpr] | None,
    body_stmts: Sequence[_ir.SmtStmt] | None,
    helpers: dict[str, _sum.PureHelperSpec],
) -> None:
    if ctx.enclosing_class or body_stmts is None or defaults is None:
        return
    if p.opt_exprs or p.model_var_types:
        return
    eff, ret_ann = tuple(body_stmts), ctx.node.returns
    is_none_ret = isinstance(ret_ann, ast.Constant) and ret_ann.value is None
    if is_none_ret and (not eff or not isinstance(eff[-1], _ir.SmtReturn)):
        eff = (*eff, _ir.SmtReturn(value=_ir.SmtConstBool(value=True)))
    if (spec := _sum.build_pure_helper_spec(tuple(p.var_sorts), defaults, eff)) is not None:
        helpers[ctx.node.name] = spec


def _make_py_callable_env(
    p: _pye.CollectedPyParams,
    m: _pye.ModuleSmtContext,
    helpers: Mapping[str, _sum.PureHelperSpec],
    sym_aliases: Mapping[str, str],
    strict_int: bool,
) -> _PyExprEnv:
    vs, fe, oe = dict(p.var_sorts), dict(p.field_exprs), dict(p.opt_exprs)
    dl, sl = dict(p.dict_lookups), dict(p.seq_lens)
    return _PyExprEnv(
        vs, m, helpers, fe, oe, dl, sl, sym_aliases=sym_aliases, strict_int_guard=strict_int
    )


@_g.jezz_callable
def lower_py_callable_frame(
    unit: GuardedSourceUnit,
    ctx: _pye.GuardedCallableCtx,
    mod_ctx: Annotated[_pye.ModuleSmtContext, _g.InstanceGuard(_pye.ModuleSmtContext)],
    helpers: Annotated[dict[str, _sum.PureHelperSpec], _g.InstanceGuard(dict)],
    *,
    modular: Annotated[_sum.PyModularLowerSpec, _g.InstanceGuard(_sum.PyModularLowerSpec)]
    | None = None,
) -> LoweredPyCallableFrame:
    """Lower callable parameters, pure body statements, and leading raise guards."""
    fn, sym_aliases = ctx.node, unit.bindings.sym_aliases
    params = _pye.collect_py_callable_params(ctx, mod_ctx)
    scalar_names, sink = tuple(params.var_sorts), _sum.SummaryCallSink({}, [], {}, [], [])
    strict_int = has_strict_call_breaker(fn, sym_aliases)
    core_env = _make_py_callable_env(params, mod_ctx, helpers, sym_aliases, strict_int)
    cv = tuple(params.variables)
    base_env = dataclasses.replace(
        core_env,
        allow_uf_calls=True,
        extra_vars=sink.extra_vars,
        caller_vars=cv,
        modular=modular,
        sink=sink,
    )
    def_env = dataclasses.replace(core_env, var_sorts={})
    defaults = _pye.extract_fn_defaults(fn, lambda n: _lower_py_ast_expr(n, def_env))
    body_stmts, opaque_reason = _select_py_body_lowering(fn, base_env, params, sink)
    if not params.unmodeled and not sink.extra_vars:
        _maybe_register_pure_helper(ctx, params, defaults, body_stmts, helpers)
    enc_cls = ctx.enclosing_class.name if ctx.enclosing_class is not None else ""
    ret_spec = _pye.attach_py_return_signature(
        fn.returns, mod_ctx, params, enclosing_cls_name=enc_cls
    )
    raw_ret = _pye.unwrap_instance_guarded_name(fn.returns) if (fn.returns and not ret_spec) else ""
    cand_mod = enc_cls if (raw_ret == "Self" and enc_cls) else (raw_ret or "")
    ret_model = cand_mod if cand_mod in mod_ctx.models else ""
    pre_env = dataclasses.replace(
        core_env, var_sorts=params.var_sorts, field_exprs=params.field_exprs
    )
    guard_pres = _pye.extract_leading_raise_preconditions(
        fn.body, lambda n: _lower_py_truthy_expr(n, pre_env, _MAX_AST_DEPTH)
    )
    return LoweredPyCallableFrame(
        params,
        scalar_names,
        defaults,
        ret_spec,
        ret_model,
        body_stmts,
        opaque_reason,
        guard_pres,
        sink.extra_vars,
        tuple(sink.summary_calls),
        strict_int,
    )


@_g.jezz_callable
def lower_py_contract_lambda(
    lam_body: Annotated[ast.expr, _g.InstanceGuard(ast.expr)],
    frame: Annotated[LoweredPyCallableFrame, _g.InstanceGuard(LoweredPyCallableFrame)],
    mod_ctx: Annotated[_pye.ModuleSmtContext, _g.InstanceGuard(_pye.ModuleSmtContext)],
    sym_aliases: Annotated[Mapping[_g.IdentifierStr, _g.BoundedText], Field(max_length=50_000)],
    helpers: Annotated[Mapping[str, _sum.PureHelperSpec], _g.InstanceGuard(Mapping)],
    *,
    is_post: bool = False,
) -> _ir.SmtExpr | None:
    """Lower an ``icontract`` precondition or postcondition lambda body into ``SmtExpr``."""
    env = dataclasses.replace(
        _make_py_callable_env(frame.params, mod_ctx, helpers, sym_aliases, frame.strict_int_guard),
        allow_uf_calls=is_post,
        extra_vars=frame.extra_vars if is_post else None,
    )
    return _lower_py_truthy_expr(lam_body, env, _MAX_AST_DEPTH)


@_g.jezz_callable
def lower_py_expr_with_fields(
    expr_ast: Annotated[ast.expr, _g.InstanceGuard(ast.expr)],
    var_sorts: Annotated[Mapping[_g.IdentifierStr, _ir.SmtSort], Field(max_length=512)],
    field_exprs: Annotated[Mapping[_g.BoundedText, _ir.SmtExpr], Field(max_length=512)],
    constants: Annotated[Mapping[_g.BoundedText, _ir.SmtExpr], Field(max_length=512)],
    sym_aliases: Annotated[Mapping[_g.IdentifierStr, _g.BoundedText], Field(max_length=50_000)],
) -> _ir.SmtExpr | None:
    """Lower a Python AST expression against scalar ``var_sorts`` and ``field_exprs``."""
    m = _pye.ModuleSmtContext(constants=dict(constants))
    return _lower_py_ast_expr(
        expr_ast, _PyExprEnv(var_sorts, m, field_exprs=field_exprs, sym_aliases=sym_aliases)
    )


@_g.jezz_callable
def build_py_module_smt_context(unit: GuardedSourceUnit) -> _pye.ModuleSmtContext:
    """Build module-level constants, regexes, enums, and Pydantic model field tables."""
    mod_ctx = _pye.ModuleSmtContext()
    _pye.populate_module_patterns_and_enums(unit.tree, mod_ctx)
    const_t = (_ir.SmtConstInt, _ir.SmtConstReal, _ir.SmtConstBool, _ir.SmtConstStr)
    for stmt in unit.tree.body:
        pair = _pye.extract_assign_name_val(stmt)
        if pair is None or not _pye.is_final_or_upper_const(stmt, pair[0]):
            continue
        if isinstance(low := _lower_py_ast_expr(pair[1], _PyExprEnv({}, mod_ctx)), const_t):
            mod_ctx.constants[pair[0]] = low
    for cls_node in unit.classes:
        _pye.register_model_class_spec(cls_node, mod_ctx)
    return mod_ctx
