"""Thread-safe Z3 verification condition solver and symbolic path evaluator (Track 27)."""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Annotated, Final

import icontract
import z3
from pydantic import Field

from jezz.codes.smt.ir import (
    BoundedSolverTimeoutMs,
    ContractObligation,
    ContractProofStatus,
    ObligationProofResult,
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
    SmtProofReport,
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
    SymbolicVar,
    compute_smt_proof_digest,
)
from jezz.guards import (
    BoundedInt,
    BoundedText,
    BudgetExceededError,
    IdentifierStr,
    LoopBudget,
    RecursionBudget,
    jezz_callable,
)

_MAX_SYMBOLIC_DEPTH: Final[int] = 96
_MAX_STMT_BUDGET: Final[int] = 4_096
_MAX_REGEX_LEN: Final[int] = 512
_ROUND_LANDMARKS: Final[tuple[int, ...]] = (-2, -1, 0, 1, 2)
_SIMPLE_ESCAPES: Final[Mapping[str, str]] = MappingProxyType(
    {"n": "\n", "r": "\r", "t": "\t", "v": "\x0b", "f": "\x0c"}
    | {ch: ch for ch in r"\-[].+*?^$/~_"}
)
_UNSUPPORTED_META: Final[frozenset[str]] = frozenset(
    {".", "|", "(", ")", "[", "]", "{", "}", "*", "+", "?"}
)
_WS_RANGES: Final[tuple[tuple[str, str], ...]] = (
    ("\x09", "\x0d"),
    ("\x1c", "\x20"),
    ("\u2000", "\u200a"),
    ("\u2028", "\u2029"),
)
_WS_SINGLES: Final[tuple[str, ...]] = ("\x85", "\xa0", "\u1680", "\u202f", "\u205f", "\u3000")


@icontract.ensure(lambda result: 10 <= result <= 30_000)
@jezz_callable
def clamp_solver_timeout_ms(requested_ms: BoundedInt) -> BoundedSolverTimeoutMs:
    """Clamp ``requested_ms`` into the statutory ``[10, 30_000]`` ms Z3 solver budget."""
    low = max(requested_ms, 10)
    return min(low, 30_000)


@dataclass(frozen=True)
class _ReturnBranch:
    guard: SmtExpr
    value: SmtExpr
    well_defined: SmtExpr
    fields: Mapping[str, SmtExpr] = MappingProxyType({})


@dataclass(frozen=True)
class _BlockState:
    env: Mapping[str, SmtExpr]
    active_guard: SmtExpr
    safety_cond: SmtExpr
    returns: tuple[_ReturnBranch, ...]


@dataclass
class _Z3LowerEnv:
    z3_vars: Mapping[str, z3.ExprRef]
    ctx: z3.Context
    side_constraints: list[z3.BoolRef] = field(default_factory=list)
    round_cache: dict[tuple[str, int], z3.ExprRef] = field(default_factory=dict)
    strip_cache: dict[str, z3.SeqRef] = field(default_factory=dict)


def _is_const_bool(expr: SmtExpr, expected: bool) -> bool:
    return isinstance(expr, SmtConstBool) and expr.value is expected


def _and_expr(left: SmtExpr, right: SmtExpr) -> SmtExpr:
    if _is_const_bool(left, True):
        return right
    if _is_const_bool(right, True):
        return left
    if _is_const_bool(left, False) or _is_const_bool(right, False):
        return SmtConstBool(value=False)
    return SmtBinary(op=SmtBinaryOp.AND, left=left, right=right)


def _not_expr(expr: SmtExpr) -> SmtExpr:
    if isinstance(expr, SmtConstBool):
        return SmtConstBool(value=not expr.value)
    return SmtUnary(op=SmtUnaryOp.NOT, operand=expr)


def _implies_expr(premise: SmtExpr, conclusion: SmtExpr) -> SmtExpr:
    if _is_const_bool(conclusion, True):
        return SmtConstBool(value=True)
    if isinstance(premise, SmtConstBool):
        return conclusion if premise.value else SmtConstBool(value=True)
    return SmtBinary(op=SmtBinaryOp.IMPLIES, left=premise, right=conclusion)


def _nonzero_guard(divisor: SmtExpr) -> SmtExpr:
    is_real = isinstance(divisor, SmtConstReal | SmtRound) or (
        isinstance(divisor, SmtVar) and divisor.sort == SmtSort.REAL
    )
    zero: SmtExpr = SmtConstReal(value=0.0) if is_real else SmtConstInt(value=0)
    return SmtBinary(op=SmtBinaryOp.NE, left=divisor, right=zero)


def _subst_binary(
    expr: SmtBinary, env: Mapping[str, SmtExpr], budget: RecursionBudget
) -> tuple[SmtExpr, SmtExpr]:
    lhs, l_safe = _subst_expr(expr.left, env, budget)
    rhs, r_safe = _subst_expr(expr.right, env, budget)
    rebuilt = SmtBinary(op=expr.op, left=lhs, right=rhs)
    if expr.op == SmtBinaryOp.AND:
        return rebuilt, _and_expr(l_safe, _implies_expr(lhs, r_safe))
    if expr.op == SmtBinaryOp.OR:
        return rebuilt, _and_expr(l_safe, _implies_expr(_not_expr(lhs), r_safe))
    if expr.op in {SmtBinaryOp.FLOORDIV, SmtBinaryOp.TRUEDIV, SmtBinaryOp.MOD}:
        return rebuilt, _and_expr(_and_expr(l_safe, r_safe), _nonzero_guard(rhs))
    return rebuilt, _and_expr(l_safe, r_safe)


def _subst_unary_like(
    expr: SmtLen | SmtStrStrip | SmtRegexMatch | SmtRound | SmtUnary,
    env: Mapping[str, SmtExpr],
    budget: RecursionBudget,
) -> tuple[SmtExpr, SmtExpr]:
    sub_op, safe = _subst_expr(expr.operand, env, budget)
    if isinstance(expr, SmtLen):
        return SmtLen(operand=sub_op), safe
    if isinstance(expr, SmtStrStrip):
        return SmtStrStrip(operand=sub_op), safe
    if isinstance(expr, SmtRegexMatch):
        return SmtRegexMatch(operand=sub_op, pattern=expr.pattern, fullmatch=expr.fullmatch), safe
    if isinstance(expr, SmtRound):
        return SmtRound(operand=sub_op, ndigits=expr.ndigits), safe
    return SmtUnary(op=expr.op, operand=sub_op), safe


def _subst_str_slice(
    expr: SmtStrSlice, env: Mapping[str, SmtExpr], budget: RecursionBudget
) -> tuple[SmtExpr, SmtExpr]:
    op_sub, op_safe = _subst_expr(expr.operand, env, budget)
    st_sub, st_safe = _subst_expr(expr.start, env, budget)
    return SmtStrSlice(operand=op_sub, start=st_sub), _and_expr(op_safe, st_safe)


def _subst_expr(
    expr: SmtExpr, env: Mapping[str, SmtExpr], budget: RecursionBudget
) -> tuple[SmtExpr, SmtExpr]:
    with budget:
        t_true = SmtConstBool(value=True)
        if isinstance(expr, SmtConstInt | SmtConstReal | SmtConstBool | SmtConstStr):
            return expr, t_true
        if isinstance(expr, SmtVar):
            return env.get(expr.name, expr), t_true
        if isinstance(expr, SmtLen | SmtStrStrip | SmtRegexMatch | SmtRound | SmtUnary):
            return _subst_unary_like(expr, env, budget)
        if isinstance(expr, SmtStrSlice):
            return _subst_str_slice(expr, env, budget)
        if isinstance(expr, SmtBinary):
            return _subst_binary(expr, env, budget)
        cond_e, c_safe = _subst_expr(expr.cond, env, budget)
        then_e, t_safe = _subst_expr(expr.then_expr, env, budget)
        else_e, e_safe = _subst_expr(expr.else_expr, env, budget)
        ite_safe = _and_expr(
            c_safe,
            _and_expr(_implies_expr(cond_e, t_safe), _implies_expr(_not_expr(cond_e), e_safe)),
        )
        return SmtIte(cond=cond_e, then_expr=then_e, else_expr=else_e), ite_safe


def _merge_single_var(
    cond: SmtExpr, t_val: SmtExpr | None, e_val: SmtExpr | None
) -> SmtExpr | None:
    if t_val is None:
        return e_val
    if e_val is None or t_val == e_val:
        return t_val
    return SmtIte(cond=cond, then_expr=t_val, else_expr=e_val)


def _merge_branch_envs(
    cond: SmtExpr, then_state: _BlockState, else_state: _BlockState
) -> dict[str, SmtExpr]:
    keys = sorted(set(then_state.env) | set(else_state.env))
    merged: dict[str, SmtExpr] = {}
    for key in keys:
        chosen = _merge_single_var(cond, then_state.env.get(key), else_state.env.get(key))
        if chosen is not None:
            merged[key] = chosen
    return merged


def _step_assign(stmt: SmtAssign, cur: _BlockState, rec: RecursionBudget) -> _BlockState:
    val, v_safe = _subst_expr(stmt.value, cur.env, rec)
    prior = cur.env.get(stmt.target)
    bound = val if prior is None else SmtIte(cond=cur.active_guard, then_expr=val, else_expr=prior)
    safe = _and_expr(cur.safety_cond, _implies_expr(cur.active_guard, v_safe))
    return _BlockState({**cur.env, stmt.target: bound}, cur.active_guard, safe, cur.returns)


def _step_assume(stmt: SmtAssume, cur: _BlockState, rec: RecursionBudget) -> _BlockState:
    cond_v, c_safe = _subst_expr(stmt.cond, cur.env, rec)
    safe = _and_expr(cur.safety_cond, _implies_expr(cur.active_guard, c_safe))
    return _BlockState(cur.env, _and_expr(cur.active_guard, cond_v), safe, cur.returns)


def _step_assert(stmt: SmtAssert, cur: _BlockState, rec: RecursionBudget) -> _BlockState:
    cond_v, c_safe = _subst_expr(stmt.cond, cur.env, rec)
    safe = _and_expr(cur.safety_cond, _implies_expr(cur.active_guard, _and_expr(c_safe, cond_v)))
    return _BlockState(cur.env, cur.active_guard, safe, cur.returns)


def _step_return(stmt: SmtReturn, cur: _BlockState, rec: RecursionBudget) -> _BlockState:
    ret_v, all_safe = _subst_expr(stmt.value, cur.env, rec)
    sub_fields: dict[str, SmtExpr] = {}
    for fname, fexpr in stmt.fields.items():
        fv, fs = _subst_expr(fexpr, cur.env, rec)
        sub_fields[fname] = fv
        all_safe = _and_expr(all_safe, fs)
    br = _ReturnBranch(cur.active_guard, ret_v, _and_expr(cur.safety_cond, all_safe), sub_fields)
    return _BlockState(cur.env, SmtConstBool(value=False), cur.safety_cond, (*cur.returns, br))


def _exec_branch_stmt(
    stmt: SmtBranch,
    cur: _BlockState,
    rec: RecursionBudget,
    loop: LoopBudget,
    *,
    remaining_depth: int,
) -> _BlockState:
    if remaining_depth <= 0:
        raise BudgetExceededError("Symbolic branch nesting exceeded depth budget.")
    cond_val, cond_safe = _subst_expr(stmt.cond, cur.env, rec)
    base_safe = _and_expr(cur.safety_cond, _implies_expr(cur.active_guard, cond_safe))
    t_init = _BlockState(cur.env, _and_expr(cur.active_guard, cond_val), base_safe, ())
    e_init = _BlockState(cur.env, _and_expr(cur.active_guard, _not_expr(cond_val)), base_safe, ())
    t_st = _exec_stmts(stmt.then_body, t_init, rec, loop, remaining_depth=remaining_depth - 1)
    e_st = _exec_stmts(stmt.else_body, e_init, rec, loop, remaining_depth=remaining_depth - 1)
    closed = _is_const_bool(t_st.active_guard, False) and _is_const_bool(e_st.active_guard, False)
    next_g: SmtExpr = (
        SmtConstBool(value=False)
        if closed
        else SmtBinary(op=SmtBinaryOp.OR, left=t_st.active_guard, right=e_st.active_guard)
    )
    return _BlockState(
        _merge_branch_envs(cond_val, t_st, e_st),
        next_g,
        _and_expr(t_st.safety_cond, e_st.safety_cond),
        (*cur.returns, *t_st.returns, *e_st.returns),
    )


def _step_single_stmt(
    stmt: SmtStmt, cur: _BlockState, rec: RecursionBudget, loop: LoopBudget, *, remaining_depth: int
) -> _BlockState:
    if isinstance(stmt, SmtAssign):
        return _step_assign(stmt, cur, rec)
    if isinstance(stmt, SmtAssume):
        return _step_assume(stmt, cur, rec)
    if isinstance(stmt, SmtAssert):
        return _step_assert(stmt, cur, rec)
    if isinstance(stmt, SmtReturn):
        return _step_return(stmt, cur, rec)
    return _exec_branch_stmt(stmt, cur, rec, loop, remaining_depth=remaining_depth - 1)


def _exec_stmts(
    stmts: Sequence[SmtStmt],
    state: _BlockState,
    rec_budget: RecursionBudget,
    loop_budget: LoopBudget,
    *,
    remaining_depth: int,
) -> _BlockState:
    if remaining_depth <= 0:
        raise BudgetExceededError("Symbolic statement execution exceeded depth budget.")
    cur = state
    for stmt in stmts:
        loop_budget.tick()
        if _is_const_bool(cur.active_guard, False):
            break
        cur = _step_single_stmt(
            stmt, cur, rec_budget, loop_budget, remaining_depth=remaining_depth - 1
        )
    return cur


def _mk_z3_var(var: SymbolicVar, ctx: z3.Context) -> z3.ExprRef:
    builders: dict[SmtSort, Callable[[str, z3.Context], z3.ExprRef]] = {
        SmtSort.INT: z3.Int,
        SmtSort.REAL: z3.Real,
        SmtSort.BOOL: z3.Bool,
        SmtSort.STRING: z3.String,
    }
    return builders[var.sort](var.name, ctx)


def _as_bool(term: z3.ExprRef) -> z3.BoolRef:
    if isinstance(term, z3.BoolRef):
        return term
    msg = f"Expected boolean Z3 expression, got '{term}'."
    raise ValueError(msg)


def _as_seq(term: z3.ExprRef) -> z3.SeqRef:
    if isinstance(term, z3.SeqRef):
        return term
    msg = f"Expected string Z3 expression, got '{term}'."
    raise ValueError(msg)


def _as_arith_pair(
    left: z3.ExprRef, right: z3.ExprRef, *, force_real: bool = False
) -> tuple[z3.ArithRef, z3.ArithRef]:
    if not isinstance(left, z3.ArithRef) or not isinstance(right, z3.ArithRef):
        msg = f"Expected numeric Z3 expressions, got '{left}' and '{right}'."
        raise ValueError(msg)
    if not (force_real or left.is_real() or right.is_real()):
        return left, right
    l_real = z3.ToReal(left) if left.is_int() else left
    r_real = z3.ToReal(right) if right.is_int() else right
    return l_real, r_real


_ARITH_BIN_OPS: Final[Mapping[SmtBinaryOp, Callable[[z3.ArithRef, z3.ArithRef], z3.ArithRef]]] = (
    MappingProxyType(
        {
            SmtBinaryOp.ADD: lambda a, b: a + b,
            SmtBinaryOp.SUB: lambda a, b: a - b,
            SmtBinaryOp.MUL: lambda a, b: a * b,
            SmtBinaryOp.TRUEDIV: lambda a, b: a / b,
        }
    )
)


def _lower_py_int_divmod_z3(
    op: SmtBinaryOp, lhs: z3.ExprRef, rhs: z3.ExprRef, ctx: z3.Context
) -> z3.ExprRef:
    if not (isinstance(lhs, z3.ArithRef) and isinstance(rhs, z3.ArithRef)):
        raise ValueError("Expected numeric operands for '//' or '%'.")
    if lhs.is_real() or rhs.is_real():
        raise ValueError("Floating-point '//' or '%' is outside decidable SMT fragment.")
    zero = z3.IntVal(0, ctx)
    if op == SmtBinaryOp.FLOORDIV:
        return z3.If(rhs >= zero, lhs / rhs, (-lhs) / (-rhs), ctx)
    return z3.If(rhs >= zero, lhs % rhs, -((-lhs) % (-rhs)), ctx)


_ORDER_BIN_OPS: Final[Mapping[SmtBinaryOp, Callable[[z3.ArithRef, z3.ArithRef], z3.BoolRef]]] = (
    MappingProxyType(
        {
            SmtBinaryOp.LT: lambda a, b: a < b,
            SmtBinaryOp.LE: lambda a, b: a <= b,
            SmtBinaryOp.GT: lambda a, b: a > b,
            SmtBinaryOp.GE: lambda a, b: a >= b,
        }
    )
)
_STR_BIN_OPS: Final[Mapping[SmtBinaryOp, Callable[[z3.SeqRef, z3.SeqRef], z3.ExprRef]]] = (
    MappingProxyType(
        {
            SmtBinaryOp.STR_CONCAT: lambda a, b: z3.Concat(a, b),
            SmtBinaryOp.STR_PREFIX: lambda a, b: z3.PrefixOf(b, a),
            SmtBinaryOp.STR_SUFFIX: lambda a, b: z3.SuffixOf(b, a),
            SmtBinaryOp.STR_CONTAINS: lambda a, b: z3.Contains(a, b),
        }
    )
)


def _lower_binary_z3(
    op: SmtBinaryOp, lhs: z3.ExprRef, rhs: z3.ExprRef, ctx: z3.Context
) -> z3.ExprRef:
    if op in {SmtBinaryOp.FLOORDIV, SmtBinaryOp.MOD}:
        return _lower_py_int_divmod_z3(op, lhs, rhs, ctx)
    arith_fn = _ARITH_BIN_OPS.get(op)
    if arith_fn is not None:
        la, ra = _as_arith_pair(lhs, rhs, force_real=(op == SmtBinaryOp.TRUEDIV))
        return arith_fn(la, ra)
    order_fn = _ORDER_BIN_OPS.get(op)
    if order_fn is not None:
        la, ra = _as_arith_pair(lhs, rhs)
        return order_fn(la, ra)
    str_fn = _STR_BIN_OPS.get(op)
    if str_fn is not None:
        return str_fn(_as_seq(lhs), _as_seq(rhs))
    if op in {SmtBinaryOp.EQ, SmtBinaryOp.NE}:
        pair = (
            _as_arith_pair(lhs, rhs)
            if isinstance(lhs, z3.ArithRef) and isinstance(rhs, z3.ArithRef)
            else (lhs, rhs)
        )
        neq = z3.Distinct(pair[0], pair[1])
        return neq if op == SmtBinaryOp.NE else z3.Not(neq, ctx)
    lb, rb = _as_bool(lhs), _as_bool(rhs)
    bool_ops: dict[SmtBinaryOp, Callable[[], z3.BoolRef]] = {
        SmtBinaryOp.AND: lambda: z3.And(lb, rb, ctx),
        SmtBinaryOp.OR: lambda: z3.Or(lb, rb, ctx),
        SmtBinaryOp.IMPLIES: lambda: z3.Implies(lb, rb, ctx),
    }
    return bool_ops[op]()


def _lower_unary_z3(op: SmtUnaryOp, val: z3.ExprRef, ctx: z3.Context) -> z3.ExprRef:
    if op == SmtUnaryOp.NOT:
        return z3.Not(_as_bool(val), ctx)
    if not isinstance(val, z3.ArithRef):
        msg = f"Expected numeric Z3 operand for '{op}', got '{val}'."
        raise ValueError(msg)
    return -val if op == SmtUnaryOp.NEG else z3.Abs(val)


def _lower_atom_z3(
    expr: SmtConstInt | SmtConstReal | SmtConstBool | SmtConstStr | SmtVar,
    z3_vars: Mapping[str, z3.ExprRef],
    ctx: z3.Context,
) -> z3.ExprRef:
    if isinstance(expr, SmtConstInt):
        return z3.IntVal(expr.value, ctx)
    if isinstance(expr, SmtConstReal):
        return z3.RealVal(repr(expr.value), ctx)
    if isinstance(expr, SmtConstBool):
        return z3.BoolVal(expr.value, ctx)
    if isinstance(expr, SmtConstStr):
        if any(ord(ch) > 0x2FFFF for ch in expr.value):
            raise ValueError("String literal exceeds Z3 0x2FFFF Unicode alphabet.")
        return z3.StringVal(expr.value, ctx)
    existing = z3_vars.get(expr.name)
    if existing is not None:
        return existing
    return _mk_z3_var(SymbolicVar(name=expr.name, sort=expr.sort), ctx)


@dataclass(frozen=True)
class _QuantifiedAtom:
    strict_re: z3.ReRef
    star_re: z3.ReRef
    min_len: int
    max_len: int | None
    next_pos: int


def _read_regex_char(body: str, pos: int) -> tuple[str, int]:
    ch = body[pos]
    if ch != "\\":
        return ch, pos + 1
    if pos + 1 >= len(body):
        raise ValueError("Trailing backslash in regex pattern.")
    esc = body[pos + 1]
    if esc == "x" and pos + 4 <= len(body):
        return chr(int(body[pos + 2 : pos + 4], 16)), pos + 4
    mapped = _SIMPLE_ESCAPES.get(esc)
    if mapped is None:
        raise ValueError(f"Unsupported regex escape '\\{esc}'.")
    return mapped, pos + 2


def _step_re_char_range(body: str, idx: int, ctx: z3.Context) -> tuple[z3.ReRef, int]:
    lo_ch, next_idx = _read_regex_char(body, idx)
    if next_idx + 1 < len(body) and body[next_idx] == "-" and body[next_idx + 1] != "]":
        hi_ch, after_hi = _read_regex_char(body, next_idx + 1)
        return z3.Range(z3.StringVal(lo_ch, ctx), z3.StringVal(hi_ch, ctx), ctx), after_hi
    return z3.Re(z3.StringVal(lo_ch, ctx), ctx), next_idx


def _parse_re_char_class(body: str, pos: int, ctx: z3.Context) -> tuple[z3.ReRef, int]:
    re_sort = z3.ReSort(z3.StringSort(ctx))
    if body.startswith(r"[\s\S]", pos):
        return z3.AllChar(re_sort), pos + 6
    negated = pos + 1 < len(body) and body[pos + 1] == "^"
    idx = pos + 2 if negated else pos + 1
    parts: list[z3.ReRef] = []
    loop = LoopBudget(max_steps=_MAX_REGEX_LEN)
    while idx < len(body) and body[idx] != "]":
        loop.tick()
        part, idx = _step_re_char_range(body, idx, ctx)
        parts.append(part)
    if idx >= len(body) or body[idx] != "]" or not parts:
        raise ValueError("Empty or unterminated character class in regex.")
    atom = parts[0] if len(parts) == 1 else z3.Union(*parts)
    return (z3.Diff(z3.AllChar(re_sort), atom) if negated else atom), idx + 1


def _parse_re_brace_quant(atom: z3.ReRef, body: str, pos: int) -> _QuantifiedAtom:
    close = body.find("}", pos + 1)
    if close < 0:
        raise ValueError("Unterminated '{m,n}' quantifier in regex.")
    spec = body[pos + 1 : close]
    lo_s, hi_s = spec.split(",", maxsplit=1) if "," in spec else (spec, spec)
    lo_n, hi_n = int(lo_s), int(hi_s)
    if lo_n < 0 or hi_n < lo_n or hi_n > _MAX_REGEX_LEN:
        raise ValueError("Out-of-range '{m,n}' quantifier in regex.")
    loop_re = z3.Loop(atom, lo_n, hi_n)
    return _QuantifiedAtom(
        loop_re, loop_re if lo_n == hi_n else z3.Star(atom), lo_n, hi_n, close + 1
    )


def _apply_re_quantifier(atom: z3.ReRef, body: str, pos: int) -> _QuantifiedAtom:
    if pos >= len(body):
        return _QuantifiedAtom(atom, atom, 1, 1, pos)
    q = body[pos]
    if q == "*":
        return _QuantifiedAtom(z3.Star(atom), z3.Star(atom), 0, None, pos + 1)
    if q == "+":
        return _QuantifiedAtom(z3.Plus(atom), z3.Plus(atom), 1, None, pos + 1)
    if q == "?":
        return _QuantifiedAtom(z3.Option(atom), z3.Star(atom), 0, 1, pos + 1)
    return (
        _parse_re_brace_quant(atom, body, pos)
        if q == "{"
        else _QuantifiedAtom(atom, atom, 1, 1, pos)
    )


def _parse_re_atom(body: str, pos: int, ctx: z3.Context) -> tuple[z3.ReRef, int]:
    ch = body[pos]
    if ch == "[":
        return _parse_re_char_class(body, pos, ctx)
    if ch in _UNSUPPORTED_META or ch in {"^", "$"}:
        raise ValueError(f"Unsupported regex metacharacter '{ch}'.")
    lit, next_pos = _read_regex_char(body, pos)
    return z3.Re(z3.StringVal(lit, ctx), ctx), next_pos


def _strip_regex_anchors(pattern: str, *, fullmatch: bool) -> tuple[str, str]:
    if not pattern or len(pattern) > _MAX_REGEX_LEN:
        raise ValueError("Regex pattern exceeds solver length bounds.")
    body = pattern[1:] if pattern.startswith("^") else pattern.removeprefix(r"\A")
    if body.endswith("$") and (len(body[:-1]) - len(body[:-1].rstrip("\\"))) % 2 == 0:
        return body[:-1], ("strict" if fullmatch else "dollar")
    if body.endswith((r"\Z", r"\z")) and (len(body[:-2]) - len(body[:-2].rstrip("\\"))) % 2 == 0:
        return body[:-2], "strict"
    return body, ("strict" if fullmatch else "prefix")


def _join_z3_re_parts(parts: Sequence[z3.ReRef], ctx: z3.Context) -> z3.ReRef:
    if not parts:
        return z3.Re(z3.StringVal("", ctx), ctx)
    return parts[0] if len(parts) == 1 else z3.Concat(*parts)


def _strict_re_body_z3(
    target: z3.SeqRef, items: Sequence[_QuantifiedAtom], ctx: z3.Context
) -> z3.BoolRef:
    var_steps = sum(1 for it in items if it.min_len != it.max_len)
    if var_steps == 1 and all(it.max_len is not None for it in items):
        lo_total = sum(it.min_len for it in items)
        hi_total = sum(it.max_len or 0 for it in items)
        star_re = _join_z3_re_parts([it.star_re for it in items], ctx)
        seq_len = z3.Length(target)
        return z3.And(
            z3.InRe(target, star_re),
            seq_len >= z3.IntVal(lo_total, ctx),
            seq_len <= z3.IntVal(hi_total, ctx),
            ctx,
        )
    return z3.InRe(target, _join_z3_re_parts([it.strict_re for it in items], ctx))


def _lower_regex_match_z3(
    seq: z3.SeqRef, pattern: str, ctx: z3.Context, *, fullmatch: bool = False
) -> z3.BoolRef:
    body, end_mode = _strip_regex_anchors(pattern, fullmatch=fullmatch)
    items: list[_QuantifiedAtom] = []
    pos = 0
    loop = LoopBudget(max_steps=_MAX_REGEX_LEN)
    while pos < len(body):
        loop.tick()
        atom, next_pos = _parse_re_atom(body, pos, ctx)
        q_item = _apply_re_quantifier(atom, body, next_pos)
        items.append(q_item)
        pos = q_item.next_pos
    if end_mode == "strict":
        return _strict_re_body_z3(seq, items, ctx)
    if end_mode == "dollar":
        nl = z3.StringVal("\n", ctx)
        trimmed = z3.SubString(seq, z3.IntVal(0, ctx), z3.Length(seq) - z3.IntVal(1, ctx))
        return z3.Or(
            _strict_re_body_z3(seq, items, ctx),
            z3.And(z3.SuffixOf(nl, seq), _strict_re_body_z3(trimmed, items, ctx), ctx),
            ctx,
        )
    strict_parts = [*(it.strict_re for it in items), z3.Full(z3.ReSort(z3.StringSort(ctx)))]
    return z3.InRe(seq, _join_z3_re_parts(strict_parts, ctx))


def _unicode_ws_re(ctx: z3.Context) -> z3.ReRef:
    ranges = [z3.Range(z3.StringVal(lo, ctx), z3.StringVal(hi, ctx), ctx) for lo, hi in _WS_RANGES]
    singles = [z3.Re(z3.StringVal(ch, ctx), ctx) for ch in _WS_SINGLES]
    return z3.Union(*ranges, *singles)


def _edge_unicode_ws_re(ctx: z3.Context) -> z3.ReRef:
    ws = _unicode_ws_re(ctx)
    full = z3.Full(z3.ReSort(z3.StringSort(ctx)))
    return z3.Union(z3.Concat(ws, full), z3.Concat(full, ws))


def _lower_str_strip_z3(expr: SmtStrStrip, env: _Z3LowerEnv, budget: RecursionBudget) -> z3.SeqRef:
    seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
    key = seq.sexpr()
    cached = env.strip_cache.get(key)
    if cached is not None:
        return cached
    idx = len(env.strip_cache)
    lead = z3.String(f"__jezz_strip_l_{idx}", env.ctx)
    res = z3.String(f"__jezz_strip_r_{idx}", env.ctx)
    trail = z3.String(f"__jezz_strip_t_{idx}", env.ctx)
    env.strip_cache[key] = res
    ws_star = z3.Star(_unicode_ws_re(env.ctx))
    eq_cat = z3.Not(z3.Distinct(seq, z3.Concat(lead, res, trail)), env.ctx)
    no_edge = z3.Not(z3.InRe(res, _edge_unicode_ws_re(env.ctx)), env.ctx)
    env.side_constraints.extend((eq_cat, z3.InRe(lead, ws_star), z3.InRe(trail, ws_star), no_edge))
    return res


def _lower_str_slice_z3(expr: SmtStrSlice, env: _Z3LowerEnv, budget: RecursionBudget) -> z3.ExprRef:
    seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
    raw_idx = _lower_z3_expr(expr.start, env, budget)
    if not isinstance(raw_idx, z3.ArithRef) or not raw_idx.is_int():
        msg = f"Expected integer slice index, got '{raw_idx}'."
        raise ValueError(msg)
    zero = z3.IntVal(0, env.ctx)
    seq_len = z3.Length(seq)
    rel_idx = z3.If(raw_idx < zero, seq_len + raw_idx, raw_idx, env.ctx)
    clamped = z3.If(rel_idx < zero, zero, rel_idx, env.ctx)
    return z3.If(
        clamped >= seq_len,
        z3.StringVal("", env.ctx),
        z3.SubString(seq, clamped, seq_len - clamped),
        env.ctx,
    )


def _lower_round_z3(expr: SmtRound, env: _Z3LowerEnv, budget: RecursionBudget) -> z3.ExprRef:
    if isinstance(expr.operand, SmtConstInt | SmtConstReal):
        folded = round(float(expr.operand.value), expr.ndigits)
        return z3.RealVal(repr(folded), env.ctx)
    raw = _lower_z3_expr(expr.operand, env, budget)
    if not isinstance(raw, z3.ArithRef):
        msg = f"Expected numeric Z3 operand for round(), got '{raw}'."
        raise ValueError(msg)
    op_real = z3.ToReal(raw) if raw.is_int() else raw
    cache_key = (op_real.sexpr(), expr.ndigits)
    cached = env.round_cache.get(cache_key)
    if cached is not None:
        return cached
    r_var = z3.Real(f"__jezz_round_{len(env.round_cache)}", env.ctx)
    env.round_cache[cache_key] = r_var
    half_ulp = z3.RealVal(f"1/{2 * (10**expr.ndigits)}", env.ctx)
    env.side_constraints.append(r_var >= op_real - half_ulp)
    env.side_constraints.append(r_var <= op_real + half_ulp)
    for landmark in _ROUND_LANDMARKS:
        b_val = z3.RealVal(landmark, env.ctx)
        env.side_constraints.append(z3.Implies(op_real >= b_val, r_var >= b_val, env.ctx))
        env.side_constraints.append(z3.Implies(op_real <= b_val, r_var <= b_val, env.ctx))
    return r_var


def _lower_ite_z3(expr: SmtIte, env: _Z3LowerEnv, budget: RecursionBudget) -> z3.ExprRef:
    cond = _as_bool(_lower_z3_expr(expr.cond, env, budget))
    t_val = _lower_z3_expr(expr.then_expr, env, budget)
    e_val = _lower_z3_expr(expr.else_expr, env, budget)
    if isinstance(t_val, z3.ArithRef) and isinstance(e_val, z3.ArithRef):
        ta, ea = _as_arith_pair(t_val, e_val)
        return z3.If(cond, ta, ea, env.ctx)
    return z3.If(cond, t_val, e_val, env.ctx)


def _match_self_strip_cmp(expr: SmtBinary) -> SmtExpr | None:
    if expr.op not in {SmtBinaryOp.EQ, SmtBinaryOp.NE}:
        return None
    if isinstance(expr.right, SmtStrStrip) and expr.left == expr.right.operand:
        return expr.left
    if isinstance(expr.left, SmtStrStrip) and expr.right == expr.left.operand:
        return expr.right
    return None


def _lower_binary_expr_z3(expr: SmtBinary, env: _Z3LowerEnv, budget: RecursionBudget) -> z3.ExprRef:
    strip_target = _match_self_strip_cmp(expr)
    if strip_target is not None:
        seq = _as_seq(_lower_z3_expr(strip_target, env, budget))
        has_edge = z3.InRe(seq, _edge_unicode_ws_re(env.ctx))
        return has_edge if expr.op == SmtBinaryOp.NE else z3.Not(has_edge, env.ctx)
    lhs = _lower_z3_expr(expr.left, env, budget)
    rhs = _lower_z3_expr(expr.right, env, budget)
    return _lower_binary_z3(expr.op, lhs, rhs, env.ctx)


def _lower_seq_or_num_op_z3(
    expr: SmtLen | SmtStrSlice | SmtStrStrip | SmtRegexMatch | SmtRound,
    env: _Z3LowerEnv,
    budget: RecursionBudget,
) -> z3.ExprRef:
    if isinstance(expr, SmtLen):
        return z3.Length(_as_seq(_lower_z3_expr(expr.operand, env, budget)))
    if isinstance(expr, SmtStrSlice):
        return _lower_str_slice_z3(expr, env, budget)
    if isinstance(expr, SmtStrStrip):
        return _lower_str_strip_z3(expr, env, budget)
    if isinstance(expr, SmtRegexMatch):
        seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
        return _lower_regex_match_z3(seq, expr.pattern, env.ctx, fullmatch=expr.fullmatch)
    return _lower_round_z3(expr, env, budget)


def _lower_z3_expr(expr: SmtExpr, env: _Z3LowerEnv, budget: RecursionBudget) -> z3.ExprRef:
    with budget:
        if isinstance(expr, SmtConstInt | SmtConstReal | SmtConstBool | SmtConstStr | SmtVar):
            return _lower_atom_z3(expr, env.z3_vars, env.ctx)
        if isinstance(expr, SmtLen | SmtStrSlice | SmtStrStrip | SmtRegexMatch | SmtRound):
            return _lower_seq_or_num_op_z3(expr, env, budget)
        if isinstance(expr, SmtUnary):
            return _lower_unary_z3(expr.op, _lower_z3_expr(expr.operand, env, budget), env.ctx)
        if isinstance(expr, SmtBinary):
            return _lower_binary_expr_z3(expr, env, budget)
        return _lower_ite_z3(expr, env, budget)


def _conjunction_z3(terms: Sequence[z3.BoolRef], ctx: z3.Context) -> z3.BoolRef:
    if not terms:
        return z3.BoolVal(True, ctx)
    return terms[0] if len(terms) == 1 else z3.And(*terms, ctx)


def _disjunction_z3(terms: Sequence[z3.BoolRef], ctx: z3.Context) -> z3.BoolRef:
    if not terms:
        return z3.BoolVal(False, ctx)
    return terms[0] if len(terms) == 1 else z3.Or(*terms, ctx)


def _extract_witness(
    model: z3.ModelRef, variables: Sequence[SymbolicVar], z3_vars: Mapping[str, z3.ExprRef]
) -> dict[IdentifierStr, BoundedText]:
    witness: dict[str, str] = {}
    for var in variables:
        if var.name == "result" or var.name.startswith("result__"):
            continue
        ref = z3_vars.get(var.name)
        if ref is not None:
            witness[var.name] = str(model.eval(ref, model_completion=True))[:1024]
    return witness


def _build_result(
    ob: ContractObligation,
    status: ContractProofStatus,
    detail: str,
    started: float,
    clock: Callable[[], float],
    witness: Mapping[str, str] | None = None,
) -> ObligationProofResult:
    elapsed_ms = max(0.0, round((clock() - started) * 1000.0, 3))
    return ObligationProofResult(
        obligation_id=ob.obligation_id,
        file_path=ob.file_path,
        line=ob.line,
        language=ob.language,
        symbol=ob.symbol,
        status=status,
        precondition_count=len(ob.preconditions),
        postcondition_count=len(ob.postconditions) + ob.assertion_count,
        counterexample=dict(witness) if witness else {},
        solver_duration_ms=elapsed_ms,
        detail=detail[:1024],
    )


def _compile_branch_obligations(
    ob: ContractObligation,
    returns: Sequence[_ReturnBranch],
    init_env: Mapping[str, SmtExpr],
    env: _Z3LowerEnv,
    rec: RecursionBudget,
) -> tuple[list[z3.BoolRef], list[z3.BoolRef]]:
    reach_guards: list[z3.BoolRef] = []
    violation_disjuncts: list[z3.BoolRef] = []
    for br in returns:
        g_z3 = _as_bool(_lower_z3_expr(br.guard, env, rec))
        safe_z3 = _as_bool(_lower_z3_expr(br.well_defined, env, rec))
        reach_guards.append(g_z3)
        post_terms: list[z3.BoolRef] = [safe_z3]
        field_bindings = {f"result__{k}": v for k, v in br.fields.items()}
        sub_env = {**init_env, "result": br.value, **field_bindings}
        for q_expr in ob.postconditions:
            q_sub, q_safe = _subst_expr(q_expr, sub_env, rec)
            post_terms.append(_as_bool(_lower_z3_expr(_and_expr(q_safe, q_sub), env, rec)))
        violation_disjuncts.append(
            z3.And(g_z3, z3.Not(_conjunction_z3(post_terms, env.ctx), env.ctx), env.ctx)
        )
    return reach_guards, violation_disjuncts


def _verify_body_branches(
    ob: ContractObligation, pre_z3: z3.BoolRef, env: _Z3LowerEnv, timeout_ms: int
) -> tuple[ContractProofStatus, str, dict[str, str]]:
    rec = RecursionBudget(max_depth=_MAX_SYMBOLIC_DEPTH)
    init_env = {
        v.name: SmtVar(name=v.name, sort=v.sort)
        for v in ob.variables
        if v.name != "result" and not v.name.startswith("result__")
    }
    init_st = _BlockState(init_env, SmtConstBool(value=True), SmtConstBool(value=True), ())
    final_st = _exec_stmts(
        ob.body_stmts or (),
        init_st,
        rec,
        LoopBudget(max_steps=_MAX_STMT_BUDGET),
        remaining_depth=_MAX_SYMBOLIC_DEPTH,
    )
    if not final_st.returns:
        return ContractProofStatus.VACUOUS_CONTRACT, "No reachable return branch in body.", {}
    reach_guards, violation_disjuncts = _compile_branch_obligations(
        ob, final_st.returns, init_env, env, rec
    )
    reach_solver = z3.Solver(ctx=env.ctx)
    reach_solver.set("timeout", timeout_ms)
    reach_solver.add(pre_z3, _disjunction_z3(reach_guards, env.ctx), *env.side_constraints)
    if reach_solver.check() == z3.unsat:
        msg = "Every execution path aborts or diverges under declared preconditions."
        return ContractProofStatus.VACUOUS_CONTRACT, msg, {}
    vc_solver = z3.Solver(ctx=env.ctx)
    vc_solver.set("timeout", timeout_ms)
    vc_solver.add(pre_z3, _disjunction_z3(violation_disjuncts, env.ctx), *env.side_constraints)
    verdict = vc_solver.check()
    if verdict == z3.unsat:
        msg = "Z3 proved P ∧ ¬WP(body, Q) is UNSAT across all inputs."
        return ContractProofStatus.PROVED_DEDUCTIVE, msg, {}
    if verdict == z3.sat:
        witness = _extract_witness(vc_solver.model(), ob.variables, env.z3_vars)
        msg = "Z3 found concrete input violating postcondition or division safety."
        return ContractProofStatus.COUNTEREXAMPLE_FOUND, msg, witness
    msg = f"Z3 returned unknown ({vc_solver.reason_unknown()}); callable body unproved."
    return ContractProofStatus.UNPROVED_OPAQUE, msg, {}


def _check_contract_satisfiability(
    ob: ContractObligation, env: _Z3LowerEnv, rec: RecursionBudget, timeout_ms: int
) -> tuple[z3.BoolRef, ContractProofStatus | None, str]:
    pre_terms = [_as_bool(_lower_z3_expr(p, env, rec)) for p in ob.preconditions]
    pre_z3 = _conjunction_z3(pre_terms, env.ctx)
    pre_solver = z3.Solver(ctx=env.ctx)
    pre_solver.set("timeout", timeout_ms)
    pre_solver.add(pre_z3, *env.side_constraints)
    pre_chk = pre_solver.check()
    if pre_chk == z3.unsat:
        return (
            pre_z3,
            ContractProofStatus.VACUOUS_CONTRACT,
            "Preconditions P are unsatisfiable (contradictory input domain).",
        )
    if pre_chk == z3.unknown:
        return (
            pre_z3,
            ContractProofStatus.UNPROVED_OPAQUE,
            "Precondition satisfiability returned unknown; callable body unproved.",
        )
    if ob.postconditions:
        feas_env = _Z3LowerEnv(
            z3_vars=env.z3_vars,
            ctx=env.ctx,
            side_constraints=list(env.side_constraints),
            round_cache=dict(env.round_cache),
            strip_cache=dict(env.strip_cache),
        )
        post_terms = [_as_bool(_lower_z3_expr(q, feas_env, rec)) for q in ob.postconditions]
        feas_solver = z3.Solver(ctx=env.ctx)
        feas_solver.set("timeout", timeout_ms)
        feas_solver.add(pre_z3, _conjunction_z3(post_terms, env.ctx), *feas_env.side_constraints)
        if feas_solver.check() == z3.unsat:
            return (
                pre_z3,
                ContractProofStatus.VACUOUS_CONTRACT,
                "Contract P ∧ Q is unsatisfiable (postconditions contradict preconditions).",
            )
    return pre_z3, None, ""


@jezz_callable
def discharge_obligation(
    obligation: ContractObligation,
    *,
    timeout_ms: BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> ObligationProofResult:
    """Discharge one ``ContractObligation`` in an isolated ``z3.Context``."""
    started = clock()
    ctx = z3.Context()
    rec = RecursionBudget(max_depth=_MAX_SYMBOLIC_DEPTH)
    try:
        z3_vars = {v.name: _mk_z3_var(v, ctx) for v in obligation.variables}
        env = _Z3LowerEnv(z3_vars=z3_vars, ctx=ctx)
        pre_z3, early_status, early_msg = _check_contract_satisfiability(
            obligation, env, rec, timeout_ms
        )
        if early_status is not None:
            return _build_result(obligation, early_status, early_msg, started, clock)
        if obligation.is_schema_obligation:
            reason = obligation.opaque_reason or "Schema domain bounds satisfiable (non-vacuous)."
            return _build_result(
                obligation, ContractProofStatus.SCHEMA_NON_VACUOUS, reason, started, clock
            )
        has_goals = bool(obligation.postconditions) or obligation.assertion_count > 0
        if obligation.body_stmts is None or obligation.has_opaque_postcondition or not has_goals:
            reason = (
                obligation.opaque_reason
                or "Contract satisfiable; callable body outside decidable SMT fragment."
            )
            return _build_result(
                obligation, ContractProofStatus.UNPROVED_OPAQUE, reason, started, clock
            )
        status, detail, witness = _verify_body_branches(obligation, pre_z3, env, timeout_ms)
        return _build_result(obligation, status, detail, started, clock, witness)
    except (ValueError, BudgetExceededError, z3.Z3Exception) as exc:
        return _build_result(
            obligation,
            ContractProofStatus.UNPROVED_OPAQUE,
            f"Symbolic evaluation aborted ({exc}); callable body unproved.",
            started,
            clock,
        )


@jezz_callable
def prove_obligations(
    obligations: Annotated[Sequence[ContractObligation], Field(max_length=50_000)],
    *,
    timeout_ms: BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> SmtProofReport:
    """Discharge all ``obligations`` deterministically and seal an ``SmtProofReport``."""
    ordered = sorted(obligations, key=lambda item: item.obligation_id)
    results = tuple(discharge_obligation(ob, timeout_ms=timeout_ms, clock=clock) for ob in ordered)
    proved = sum(1 for r in results if r.status == ContractProofStatus.PROVED_DEDUCTIVE)
    schemas = sum(1 for r in results if r.status == ContractProofStatus.SCHEMA_NON_VACUOUS)
    unproved = sum(1 for r in results if r.status == ContractProofStatus.UNPROVED_OPAQUE)
    vacuous = sum(1 for r in results if r.status == ContractProofStatus.VACUOUS_CONTRACT)
    cex = sum(1 for r in results if r.status == ContractProofStatus.COUNTEREXAMPLE_FOUND)
    return SmtProofReport(
        total_obligations=len(results),
        proved_deductive_count=proved,
        schema_non_vacuous_count=schemas,
        unproved_opaque_count=unproved,
        vacuous_count=vacuous,
        counterexample_count=cex,
        has_failures=(vacuous + cex) > 0,
        proof_digest=compute_smt_proof_digest(results),
        results=results,
    )
