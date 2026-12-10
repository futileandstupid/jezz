"""Thread-safe Z3 verification condition solver and proof report sealer (Track 27)."""

import hashlib
import operator
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Annotated, Final, Self

import icontract
import z3
from pydantic import BaseModel, Field, model_validator

import jezz.codes.polyglot_ir as _pir
import jezz.codes.smt.ir as _ir
import jezz.guards as _g
from jezz.codes.permits import SealDigestStr

_MAX_SYMBOLIC_DEPTH: Final[int] = 96
_MAX_STMT_BUDGET: Final[int] = 4_096
_MAX_REGEX_LEN: Final[int] = 512
_ROUND_LANDMARKS: Final[tuple[int, ...]] = (-2, -1, 0, 1, 2)
_UNSUPPORTED_META: Final[frozenset[str]] = frozenset(".*+?()[]{}|")
_WS_RANGES: Final[tuple[str, ...]] = ("\x09\x0d", "\x1c\x20", "\u2000\u200a", "\u2028\u2029")
_WS_SINGLES: Final[tuple[str, ...]] = ("\x85", "\xa0", "\u1680", "\u202f", "\u205f", "\u3000")


@icontract.ensure(lambda result: 10 <= result <= 30_000)
@_g.jezz_callable
def clamp_solver_timeout_ms(requested_ms: _g.BoundedInt) -> _ir.BoundedSolverTimeoutMs:
    """Clamp ``requested_ms`` into the statutory ``[10, 30_000]`` ms Z3 solver budget."""
    return min(max(requested_ms, 10), 30_000)


@icontract.ensure(lambda result: result.startswith("sha256:") and len(result) == 71)
@_g.jezz_callable
def compute_smt_proof_digest(
    results: Annotated[Sequence[_ir.ObligationProofResult], Field(max_length=50_000)],
) -> SealDigestStr:
    """Compute canonical SHA-256 commitment over sorted ``(obligation_id, status)`` pairs."""
    ordered = sorted(results, key=lambda item: item.obligation_id)
    payload = "\x00".join(f"{item.obligation_id}:{item.status.value}" for item in ordered)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SmtProofReport(BaseModel):
    """Whole-workspace or scoped polyglot Z3 contract verification ledger."""

    model_config = _g.STRICT_FROZEN_CONFIG
    schema_version: _g.IdentifierStr = _ir.SMT_SCHEMA_VERSION
    total_obligations: _g.NonNegativeInt
    proved_deductive_count: _g.NonNegativeInt
    schema_non_vacuous_count: _g.NonNegativeInt = 0
    unproved_opaque_count: _g.NonNegativeInt = 0
    vacuous_count: _g.NonNegativeInt
    counterexample_count: _g.NonNegativeInt
    has_failures: bool
    proof_digest: SealDigestStr
    results: Annotated[
        tuple[_ir.ObligationProofResult, ...], _g.WIRE_TUPLE_VALIDATOR, Field(max_length=50_000)
    ] = ()

    @model_validator(mode="after")
    def _validate_counts_and_digest(self) -> Self:
        c = self
        ok_cnt = c.proved_deductive_count + c.schema_non_vacuous_count + c.unproved_opaque_count
        expected = ok_cnt + c.vacuous_count + c.counterexample_count
        if self.total_obligations != len(self.results) or self.total_obligations != expected:
            raise ValueError("SmtProofReport summary counts mismatch results cardinality.")
        if self.has_failures != ((self.vacuous_count + self.counterexample_count) > 0):
            raise ValueError("SmtProofReport.has_failures contradicts failure counts.")
        if self.proof_digest != compute_smt_proof_digest(self.results):
            raise ValueError("SmtProofReport.proof_digest mismatches canonical obligation digest.")
        return self

    @property
    def all_callables_proved_deductively(self) -> bool:
        """Return True iff >= 1 callable proved deductively, 0 failures, and 0 opaque callables."""
        return not (self.has_failures or self.unproved_opaque_count) and bool(
            self.proved_deductive_count
        )

    @_g.jezz_callable
    def to_markdown(self) -> _g.SourceCodeText:
        """Render a structured Markdown summary of polyglot SMT contract obligations."""
        ok_v = (
            "VERIFIED_DEDUCTIVE" if self.all_callables_proved_deductively else "NON_VACUOUS_PARTIAL"
        )
        verdict = "FAILED" if self.has_failures else ok_v
        lines = [
            f"# Polyglot SMT Contract Proof Report (`{verdict}`)",
            f"- **Total Obligations:** `{self.total_obligations}`",
            f"- **Proved Deductive (`UNSAT`):** `{self.proved_deductive_count}`",
            f"- **Schema Domains Non-Vacuous (`SAT`):** `{self.schema_non_vacuous_count}`",
            "- **Unproved Opaque Callables (`SAT` contract, body unproved):** "
            f"`{self.unproved_opaque_count}`",
            f"- **Vacuous Contracts (`UNSAT(P)` / `UNSAT(P ∧ Q)`):** `{self.vacuous_count}`",
            f"- **Counterexamples Found (`SAT` witness):** `{self.counterexample_count}`",
            f"- **Proof Digest:** `{self.proof_digest}`",
        ]
        if self.results:
            hdr = "| Symbol | Language | Status | Pre / Post | Detail |"
            sep = "| :--- | :---: | :---: | :---: | :--- |"
            lines.extend(["", "## Obligation Ledger", hdr, sep])
            for it in self.results[:300]:
                w = f" Counterexample: `{it.counterexample}`" if it.counterexample else ""
                counts = f"{it.precondition_count}/{it.postcondition_count}"
                row = (
                    f"| `{it.symbol}` (`{it.file_path}:{it.line}`) | `{it.language}` "
                    f"| **`{it.status.upper()}`** | {counts} | {it.detail}{w} |"
                )
                lines.append(row)
        return "\n".join(lines)


@_g.jezz_callable
def seal_proof_report(
    results: Annotated[Sequence[_ir.ObligationProofResult], Field(max_length=50_000)],
) -> SmtProofReport:
    """Aggregate ``results`` counts and seal a canonical ``SmtProofReport``."""
    S, tup = _ir.ContractProofStatus, tuple(results)
    cnt = Counter(r.status for r in tup)
    vac, cex = cnt[S.VACUOUS_CONTRACT], cnt[S.COUNTEREXAMPLE_FOUND]
    return SmtProofReport(
        total_obligations=len(tup),
        proved_deductive_count=cnt[S.PROVED_DEDUCTIVE],
        schema_non_vacuous_count=cnt[S.SCHEMA_NON_VACUOUS],
        unproved_opaque_count=cnt[S.UNPROVED_OPAQUE],
        vacuous_count=vac,
        counterexample_count=cex,
        has_failures=(vac + cex) > 0,
        proof_digest=compute_smt_proof_digest(tup),
        results=tup,
    )


@dataclass
class _Z3LowerEnv:
    z3_vars: dict[str, z3.ExprRef]
    ctx: z3.Context
    ucar: _pir.UnicodeAlphabetMap
    language: _pir.SupportedLanguage = _pir.SupportedLanguage.PYTHON
    is_schema_check: bool = False
    side_constraints: list[z3.BoolRef] = field(default_factory=list)
    round_cache: dict[tuple[str, int], z3.ExprRef] = field(default_factory=dict)
    strip_cache: dict[str, z3.SeqRef] = field(default_factory=dict)
    len_cache: dict[str, tuple[z3.SeqRef, z3.ArithRef]] = field(default_factory=dict)


def _subst_expr(
    expr: _ir.SmtExpr, env: Mapping[str, _ir.SmtExpr], budget: _g.RecursionBudget
) -> tuple[_ir.SmtExpr, _ir.SmtExpr]:
    with budget:
        return _ir.subst_smt_expr_with_safety(expr, env, remaining_depth=_MAX_SYMBOLIC_DEPTH)


def _register_z3_var(var: _ir.SymbolicVar, env: _Z3LowerEnv) -> z3.ExprRef:
    if (existing := env.z3_vars.get(var.name)) is not None:
        return existing
    S = _ir.SmtSort
    builders = {S.INT: z3.Int, S.REAL: z3.Real, S.BOOL: z3.Bool, S.STRING: z3.String}
    env.z3_vars[var.name] = created = builders[var.sort](var.name, env.ctx)
    return created


def _as_bool(term: z3.ExprRef) -> z3.BoolRef:
    if isinstance(term, z3.BoolRef):
        return term
    raise ValueError(f"Expected boolean Z3 expression, got '{term}'.")


def _as_seq(term: z3.ExprRef) -> z3.SeqRef:
    if isinstance(term, z3.SeqRef):
        return term
    raise ValueError(f"Expected string Z3 expression, got '{term}'.")


def _as_arith_pair(
    left: z3.ExprRef, right: z3.ExprRef, *, force_real: bool = False
) -> tuple[z3.ArithRef, z3.ArithRef]:
    if not isinstance(left, z3.ArithRef) or not isinstance(right, z3.ArithRef):
        raise ValueError(f"Expected numeric Z3 expressions, got '{left}' and '{right}'.")
    if not (force_real or left.is_real() or right.is_real()):
        return left, right
    la = z3.ToReal(left) if left.is_int() else left
    return la, (z3.ToReal(right) if right.is_int() else right)


_B = _ir.SmtBinaryOp
type _ArithFn = Callable[[z3.ArithRef, z3.ArithRef], z3.ArithRef]
type _OrderFn = Callable[[z3.ArithRef, z3.ArithRef], z3.BoolRef]
type _StrFn = Callable[[z3.SeqRef, z3.SeqRef], z3.ExprRef]
_ARITH_BIN_OPS: Final[Mapping[_ir.SmtBinaryOp, _ArithFn]] = MappingProxyType(
    {_B.ADD: operator.add, _B.SUB: operator.sub, _B.MUL: operator.mul, _B.TRUEDIV: operator.truediv}
)
_ORDER_BIN_OPS: Final[Mapping[_ir.SmtBinaryOp, _OrderFn]] = MappingProxyType(
    {_B.LT: operator.lt, _B.LE: operator.le, _B.GT: operator.gt, _B.GE: operator.ge}
)
_STR_BIN_OPS: Final[Mapping[_ir.SmtBinaryOp, _StrFn]] = MappingProxyType(
    {
        _B.STR_CONCAT: lambda a, b: z3.Concat(a, b),
        _B.STR_PREFIX: lambda a, b: z3.PrefixOf(b, a),
        _B.STR_SUFFIX: lambda a, b: z3.SuffixOf(b, a),
        _B.STR_CONTAINS: lambda a, b: z3.Contains(a, b),
    }
)


def _lower_py_int_divmod_z3(
    op: _ir.SmtBinaryOp, lhs: z3.ExprRef, rhs: z3.ExprRef, ctx: z3.Context
) -> z3.ExprRef:
    if not (isinstance(lhs, z3.ArithRef) and isinstance(rhs, z3.ArithRef)):
        raise ValueError("Expected numeric operands for '//' or '%'.")
    if lhs.is_real() or rhs.is_real():
        raise ValueError("Floating-point '//' or '%' is outside decidable SMT fragment.")
    zero = z3.IntVal(0, ctx)
    if op == _B.FLOORDIV:
        return z3.If(rhs >= zero, lhs / rhs, (-lhs) / (-rhs), ctx)
    return z3.If(rhs >= zero, lhs % rhs, -((-lhs) % (-rhs)), ctx)


def _lower_binary_z3(
    op: _ir.SmtBinaryOp, lhs: z3.ExprRef, rhs: z3.ExprRef, ctx: z3.Context
) -> z3.ExprRef:
    if op in {_B.FLOORDIV, _B.MOD}:
        return _lower_py_int_divmod_z3(op, lhs, rhs, ctx)
    if (arith_fn := _ARITH_BIN_OPS.get(op)) is not None:
        la, ra = _as_arith_pair(lhs, rhs, force_real=(op == _B.TRUEDIV))
        return arith_fn(la, ra)
    if (order_fn := _ORDER_BIN_OPS.get(op)) is not None:
        la, ra = _as_arith_pair(lhs, rhs)
        return order_fn(la, ra)
    if (str_fn := _STR_BIN_OPS.get(op)) is not None:
        return str_fn(_as_seq(lhs), _as_seq(rhs))
    if op in {_B.EQ, _B.NE}:
        both_num = isinstance(lhs, z3.ArithRef) and isinstance(rhs, z3.ArithRef)
        pair = _as_arith_pair(lhs, rhs) if both_num else (lhs, rhs)
        neq = z3.Distinct(pair[0], pair[1])
        return neq if op == _B.NE else z3.Not(neq, ctx)
    lb, rb = _as_bool(lhs), _as_bool(rhs)
    if op == _B.AND:
        return z3.And(lb, rb, ctx)
    return z3.Or(lb, rb, ctx) if op == _B.OR else z3.Implies(lb, rb, ctx)


def _lower_unary_z3(op: _ir.SmtUnaryOp, val: z3.ExprRef, ctx: z3.Context) -> z3.ExprRef:
    if op == _ir.SmtUnaryOp.NOT:
        return z3.Not(_as_bool(val), ctx)
    if not isinstance(val, z3.ArithRef):
        raise ValueError(f"Expected numeric Z3 operand for '{op}', got '{val}'.")
    return -val if op == _ir.SmtUnaryOp.NEG else z3.Abs(val)


def _lower_atom_z3(
    expr: _ir.SmtConstInt | _ir.SmtConstReal | _ir.SmtConstBool | _ir.SmtConstStr | _ir.SmtVar,
    env: _Z3LowerEnv,
) -> z3.ExprRef:
    if isinstance(expr, _ir.SmtConstInt):
        return z3.IntVal(expr.value, env.ctx)
    if isinstance(expr, _ir.SmtConstReal):
        return z3.RealVal(repr(expr.value), env.ctx)
    if isinstance(expr, _ir.SmtConstBool):
        return z3.BoolVal(expr.value, env.ctx)
    if isinstance(expr, _ir.SmtConstStr):
        return z3.StringVal(_pir.encode_unicode_for_z3(expr.value, env.ucar), env.ctx)
    return _register_z3_var(_ir.SymbolicVar(name=expr.name, sort=expr.sort), env)


@dataclass(frozen=True)
class _QuantifiedAtom:
    strict_re: z3.ReRef
    star_re: z3.ReRef
    min_len: int
    max_len: int | None
    next_pos: int


def _step_re_char_range(
    body: str, idx: int, ucar: _pir.UnicodeAlphabetMap, ctx: z3.Context
) -> tuple[z3.ReRef, int]:
    lo_ch, next_idx = _pir.read_regex_escaped_char(body, idx)
    lo_z3 = z3.StringVal(_pir.encode_unicode_for_z3(lo_ch, ucar), ctx)
    if next_idx + 1 < len(body) and body[next_idx] == "-" and body[next_idx + 1] != "]":
        hi_ch, after_hi = _pir.read_regex_escaped_char(body, next_idx + 1)
        return z3.Range(
            lo_z3, z3.StringVal(_pir.encode_unicode_for_z3(hi_ch, ucar), ctx), ctx
        ), after_hi
    return z3.Re(lo_z3, ctx), next_idx


def _parse_re_char_class(
    body: str, pos: int, ucar: _pir.UnicodeAlphabetMap, ctx: z3.Context
) -> tuple[z3.ReRef, int]:
    re_sort = z3.ReSort(z3.StringSort(ctx))
    if body.startswith(r"[\s\S]", pos):
        return z3.AllChar(re_sort), pos + 6
    negated = pos + 1 < len(body) and body[pos + 1] == "^"
    idx = pos + 2 if negated else pos + 1
    parts: list[z3.ReRef] = []
    loop = _g.LoopBudget(max_steps=_MAX_REGEX_LEN)
    while idx < len(body) and body[idx] != "]":
        loop.tick()
        part, idx = _step_re_char_range(body, idx, ucar, ctx)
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
    if q == "{":
        return _parse_re_brace_quant(atom, body, pos)
    return _QuantifiedAtom(atom, atom, 1, 1, pos)


def _parse_re_atom(
    body: str, pos: int, ucar: _pir.UnicodeAlphabetMap, ctx: z3.Context
) -> tuple[z3.ReRef, int]:
    ch = body[pos]
    if ch == "[":
        return _parse_re_char_class(body, pos, ucar, ctx)
    if ch in _UNSUPPORTED_META or ch in {"^", "$"}:
        raise ValueError(f"Unsupported regex metacharacter '{ch}'.")
    lit, next_pos = _pir.read_regex_escaped_char(body, pos)
    return z3.Re(z3.StringVal(_pir.encode_unicode_for_z3(lit, ucar), ctx), ctx), next_pos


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
    if sum(1 for it in items if it.min_len != it.max_len) == 1 and all(
        it.max_len is not None for it in items
    ):
        lo_z = z3.IntVal(sum(it.min_len for it in items), ctx)
        hi_z = z3.IntVal(sum(it.max_len or 0 for it in items), ctx)
        star_re, slen = _join_z3_re_parts([it.star_re for it in items], ctx), z3.Length(target)
        return z3.And(z3.InRe(target, star_re), slen >= lo_z, slen <= hi_z, ctx)
    return z3.InRe(target, _join_z3_re_parts([it.strict_re for it in items], ctx))


def _lower_regex_match_z3(
    seq: z3.SeqRef, pattern: str, env: _Z3LowerEnv, *, fullmatch: bool = False
) -> z3.BoolRef:
    ctx = env.ctx
    body, end_mode = _strip_regex_anchors(pattern, fullmatch=fullmatch)
    items: list[_QuantifiedAtom] = []
    pos, loop = 0, _g.LoopBudget(max_steps=_MAX_REGEX_LEN)
    while pos < len(body):
        loop.tick()
        atom, next_pos = _parse_re_atom(body, pos, env.ucar, ctx)
        q_item = _apply_re_quantifier(atom, body, next_pos)
        items.append(q_item)
        pos = q_item.next_pos
    if end_mode == "strict":
        return _strict_re_body_z3(seq, items, ctx)
    if end_mode == "dollar":
        nl = z3.StringVal("\n", ctx)
        trimmed = z3.SubString(seq, z3.IntVal(0, ctx), z3.Length(seq) - z3.IntVal(1, ctx))
        tail_ok = z3.And(z3.SuffixOf(nl, seq), _strict_re_body_z3(trimmed, items, ctx), ctx)
        return z3.Or(_strict_re_body_z3(seq, items, ctx), tail_ok, ctx)
    strict_parts = [*(it.strict_re for it in items), z3.Full(z3.ReSort(z3.StringSort(ctx)))]
    return z3.InRe(seq, _join_z3_re_parts(strict_parts, ctx))


def _unicode_ws_re(ctx: z3.Context) -> z3.ReRef:
    ranges = [z3.Range(z3.StringVal(p[0], ctx), z3.StringVal(p[1], ctx), ctx) for p in _WS_RANGES]
    singles = [z3.Re(z3.StringVal(ch, ctx), ctx) for ch in _WS_SINGLES]
    return z3.Union(*ranges, *singles)


def _edge_unicode_ws_re(ctx: z3.Context) -> z3.ReRef:
    ws, full = _unicode_ws_re(ctx), z3.Full(z3.ReSort(z3.StringSort(ctx)))
    return z3.Union(z3.Concat(ws, full), z3.Concat(full, ws))


def _lower_str_strip_z3(
    expr: _ir.SmtStrStrip, env: _Z3LowerEnv, budget: _g.RecursionBudget
) -> z3.SeqRef:
    seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
    key = seq.sexpr()
    if (cached := env.strip_cache.get(key)) is not None:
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


def _lower_str_len_z3(
    expr: _ir.SmtLen, env: _Z3LowerEnv, budget: _g.RecursionBudget
) -> z3.ArithRef:
    if env.language == _pir.SupportedLanguage.PYTHON or env.is_schema_check:
        return z3.Length(_as_seq(_lower_z3_expr(expr.operand, env, budget)))
    is_ts = env.language == _pir.SupportedLanguage.TYPESCRIPT
    if isinstance(expr.operand, _ir.SmtConstStr):
        s_val = expr.operand.value
        u_len = len(s_val.encode("utf-16-le")) // 2 if is_ts else len(s_val.encode("utf-8"))
        return z3.IntVal(u_len, env.ctx)
    seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
    key = seq.sexpr()
    if key in env.len_cache:
        return env.len_cache[key][1]
    ctx = env.ctx
    l_var = z3.Int(f"__jezz_ulen_{len(env.len_cache)}", ctx)
    env.len_cache[key] = (seq, l_var)
    cp_len, mult = z3.Length(seq), z3.IntVal(2 if is_ts else 4, ctx)
    hi_1 = z3.StringVal("\uffff" if is_ts else "\x7f", ctx)
    in_one = z3.InRe(seq, z3.Star(z3.Range(z3.StringVal("\x00", ctx), hi_1, ctx)))
    ast_rng = z3.Range(z3.StringVal("\U00010000", ctx), z3.StringVal("\U0002ffff", ctx), ctx)
    c_one = z3.Implies(in_one, l_var <= cp_len, ctx)
    c_ast = z3.Implies(z3.InRe(seq, z3.Star(ast_rng)), l_var >= mult * cp_len, ctx)
    c_min = z3.Implies(z3.Not(in_one, ctx), l_var >= cp_len + z3.IntVal(1, ctx), ctx)
    env.side_constraints.extend((l_var >= cp_len, l_var <= mult * cp_len, c_one, c_ast, c_min))
    return l_var


def _lower_str_slice_z3(
    expr: _ir.SmtStrSlice, env: _Z3LowerEnv, budget: _g.RecursionBudget
) -> z3.ExprRef:
    seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
    raw_idx = _lower_z3_expr(expr.start, env, budget)
    if not isinstance(raw_idx, z3.ArithRef) or not raw_idx.is_int():
        raise ValueError(f"Expected integer slice index, got '{raw_idx}'.")
    zero, seq_len = z3.IntVal(0, env.ctx), z3.Length(seq)
    rel_idx = z3.If(raw_idx < zero, seq_len + raw_idx, raw_idx, env.ctx)
    clamped = z3.If(rel_idx < zero, zero, rel_idx, env.ctx)
    sub = z3.SubString(seq, clamped, seq_len - clamped)
    return z3.If(clamped >= seq_len, z3.StringVal("", env.ctx), sub, env.ctx)


def _lower_round_z3(expr: _ir.SmtRound, env: _Z3LowerEnv, budget: _g.RecursionBudget) -> z3.ExprRef:
    if isinstance(expr.operand, _ir.SmtConstInt | _ir.SmtConstReal):
        return z3.RealVal(repr(round(float(expr.operand.value), expr.ndigits)), env.ctx)
    raw = _lower_z3_expr(expr.operand, env, budget)
    if not isinstance(raw, z3.ArithRef):
        raise ValueError(f"Expected numeric Z3 operand for round(), got '{raw}'.")
    op_real = z3.ToReal(raw) if raw.is_int() else raw
    cache_key = (op_real.sexpr(), expr.ndigits)
    if (cached := env.round_cache.get(cache_key)) is not None:
        return cached
    r_var = z3.Real(f"__jezz_round_{len(env.round_cache)}", env.ctx)
    env.round_cache[cache_key] = r_var
    half_ulp = z3.RealVal(f"1/{2 * (10**expr.ndigits)}", env.ctx)
    env.side_constraints.extend((r_var >= op_real - half_ulp, r_var <= op_real + half_ulp))
    for landmark in _ROUND_LANDMARKS:
        b_val = z3.RealVal(landmark, env.ctx)
        env.side_constraints.append(z3.Implies(op_real >= b_val, r_var >= b_val, env.ctx))
        env.side_constraints.append(z3.Implies(op_real <= b_val, r_var <= b_val, env.ctx))
    return r_var


def _lower_ite_z3(expr: _ir.SmtIte, env: _Z3LowerEnv, budget: _g.RecursionBudget) -> z3.ExprRef:
    cond = _as_bool(_lower_z3_expr(expr.cond, env, budget))
    t_val = _lower_z3_expr(expr.then_expr, env, budget)
    e_val = _lower_z3_expr(expr.else_expr, env, budget)
    if isinstance(t_val, z3.ArithRef) and isinstance(e_val, z3.ArithRef):
        ta, ea = _as_arith_pair(t_val, e_val)
        return z3.If(cond, ta, ea, env.ctx)
    return z3.If(cond, t_val, e_val, env.ctx)


def _match_self_strip_cmp(expr: _ir.SmtBinary) -> _ir.SmtExpr | None:
    if expr.op not in {_B.EQ, _B.NE}:
        return None
    if isinstance(expr.right, _ir.SmtStrStrip) and expr.left == expr.right.operand:
        return expr.left
    if isinstance(expr.left, _ir.SmtStrStrip) and expr.right == expr.left.operand:
        return expr.right
    return None


def _lower_binary_expr_z3(
    expr: _ir.SmtBinary, env: _Z3LowerEnv, budget: _g.RecursionBudget
) -> z3.ExprRef:
    if (strip_target := _match_self_strip_cmp(expr)) is not None:
        seq = _as_seq(_lower_z3_expr(strip_target, env, budget))
        has_edge = z3.InRe(seq, _edge_unicode_ws_re(env.ctx))
        return has_edge if expr.op == _B.NE else z3.Not(has_edge, env.ctx)
    lhs, rhs = _lower_z3_expr(expr.left, env, budget), _lower_z3_expr(expr.right, env, budget)
    return _lower_binary_z3(expr.op, lhs, rhs, env.ctx)


def _lower_seq_or_num_op_z3(
    expr: _ir.SmtLen | _ir.SmtStrSlice | _ir.SmtStrStrip | _ir.SmtRegexMatch | _ir.SmtRound,
    env: _Z3LowerEnv,
    budget: _g.RecursionBudget,
) -> z3.ExprRef:
    if isinstance(expr, _ir.SmtLen):
        return _lower_str_len_z3(expr, env, budget)
    if isinstance(expr, _ir.SmtStrSlice):
        return _lower_str_slice_z3(expr, env, budget)
    if isinstance(expr, _ir.SmtStrStrip):
        return _lower_str_strip_z3(expr, env, budget)
    if isinstance(expr, _ir.SmtRegexMatch):
        seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
        return _lower_regex_match_z3(seq, expr.pattern, env, fullmatch=expr.fullmatch)
    return _lower_round_z3(expr, env, budget)


_ATOM_EXPR_T = (_ir.SmtConstInt, _ir.SmtConstReal, _ir.SmtConstBool, _ir.SmtConstStr, _ir.SmtVar)
_SEQ_NUM_OP_T = (_ir.SmtLen, _ir.SmtStrSlice, _ir.SmtStrStrip, _ir.SmtRegexMatch, _ir.SmtRound)


def _lower_z3_expr(expr: _ir.SmtExpr, env: _Z3LowerEnv, budget: _g.RecursionBudget) -> z3.ExprRef:
    with budget:
        if isinstance(expr, _ATOM_EXPR_T):
            return _lower_atom_z3(expr, env)
        if isinstance(expr, _SEQ_NUM_OP_T):
            return _lower_seq_or_num_op_z3(expr, env, budget)
        if isinstance(expr, _ir.SmtUnary):
            return _lower_unary_z3(expr.op, _lower_z3_expr(expr.operand, env, budget), env.ctx)
        if isinstance(expr, _ir.SmtBinary):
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


def _decode_z3_seq_val(ev: z3.ExprRef, ucar: _pir.UnicodeAlphabetMap) -> str | None:
    if not isinstance(ev, z3.SeqRef) or not ev.is_string_value():
        return None
    return _pir.decode_z3_smtlib_str(ev.as_string(), ucar)


def _clone_z3_env(e: _Z3LowerEnv) -> _Z3LowerEnv:
    zv, sc = dict(e.z3_vars), list(e.side_constraints)
    rc, stc, lc = dict(e.round_cache), dict(e.strip_cache), dict(e.len_cache)
    return _Z3LowerEnv(zv, e.ctx, e.ucar, e.language, e.is_schema_check, sc, rc, stc, lc)


def _extract_witness(
    model: z3.ModelRef, variables: Sequence[_ir.SymbolicVar], env: _Z3LowerEnv
) -> dict[_g.IdentifierStr, _g.BoundedText]:
    witness: dict[str, str] = {}
    for var in variables:
        if var.name == "result" or var.name.startswith(("result__", "__sum")):
            continue
        if (ref := env.z3_vars.get(var.name)) is not None:
            ev = model.eval(ref, model_completion=True)
            decoded = _decode_z3_seq_val(ev, env.ucar) if var.sort == _ir.SmtSort.STRING else None
            witness[var.name] = (repr(decoded) if decoded is not None else str(ev))[:1024]
    return witness


def _model_len_pairs_consistent(model: z3.ModelRef, env: _Z3LowerEnv) -> bool:
    is_ts = env.language == _pir.SupportedLanguage.TYPESCRIPT
    for seq_ref, l_var in env.len_cache.values():
        s_val = _decode_z3_seq_val(model.eval(seq_ref, model_completion=True), env.ucar)
        l_ev = model.eval(l_var, model_completion=True)
        if s_val is None or not isinstance(l_ev, z3.IntNumRef):
            return False
        true_len = len(s_val.encode("utf-16-le")) // 2 if is_ts else len(s_val.encode("utf-8"))
        if l_ev.as_long() != true_len:
            return False
    return True


def _build_result(
    ob: _ir.ContractObligation,
    status: _ir.ContractProofStatus,
    detail: str,
    started: float,
    clock: Callable[[], float],
    witness: Mapping[str, str] | None = None,
) -> _ir.ObligationProofResult:
    elapsed_ms = max(0.0, round((clock() - started) * 1000.0, 3))
    return _ir.ObligationProofResult(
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


def _scan_expr_ucar(
    root: _ir.SmtExpr, lits: list[str], pats: list[str], loop: _g.LoopBudget
) -> None:
    stack: list[_ir.SmtExpr] = [root]
    while stack:
        loop.tick()
        match stack.pop():
            case _ir.SmtConstStr(value=val):
                lits.append(val)
            case _ir.SmtRegexMatch(operand=op, pattern=pat):
                pats.append(pat)
                stack.append(op)
            case (
                _ir.SmtLen(operand=op)
                | _ir.SmtStrStrip(operand=op)
                | _ir.SmtRound(operand=op)
                | _ir.SmtUnary(operand=op)
            ):
                stack.append(op)
            case _ir.SmtStrSlice(operand=op, start=st):
                stack.extend((op, st))
            case _ir.SmtBinary(left=lhs, right=rhs):
                stack.extend((lhs, rhs))
            case _ir.SmtIte(cond=c, then_expr=t, else_expr=e):
                stack.extend((c, t, e))


def _build_obligation_ucar(ob: _ir.ContractObligation) -> _pir.UnicodeAlphabetMap:
    lits: list[str] = []
    pats: list[str] = []
    loop = _g.LoopBudget(max_steps=32_768)
    for expr in (*ob.preconditions, *ob.postconditions):
        _scan_expr_ucar(expr, lits, pats, loop)
    st_stack: list[_ir.SmtStmt] = list(ob.body_stmts or ())
    sc_stack: list[_ir.SummaryCallSpec] = list(ob.summary_calls)
    while sc_stack:
        loop.tick()
        sc = sc_stack.pop()
        for arg_e in sc.arg_bindings.values():
            _scan_expr_ucar(arg_e, lits, pats, loop)
        st_stack.extend(sc.callee_body_stmts)
        sc_stack.extend(sc.callee_nested_calls)
    while st_stack:
        loop.tick()
        match st_stack.pop():
            case _ir.SmtAssign(value=val):
                _scan_expr_ucar(val, lits, pats, loop)
            case _ir.SmtAssume(cond=c) | _ir.SmtAssert(cond=c):
                _scan_expr_ucar(c, lits, pats, loop)
            case _ir.SmtReturn(value=val, fields=fmap):
                for fe in (val, *fmap.values()):
                    _scan_expr_ucar(fe, lits, pats, loop)
            case _ir.SmtBranch(cond=c, then_body=tb, else_body=eb):
                _scan_expr_ucar(c, lits, pats, loop)
                st_stack.extend((*tb, *eb))
    return _pir.build_unicode_alphabet_map(lits, pats)


def _compile_branch_obligations(
    ob: _ir.ContractObligation,
    returns: Sequence[_ir.ReturnBranch],
    init_env: Mapping[str, _ir.SmtExpr],
    env: _Z3LowerEnv,
    rec: _g.RecursionBudget,
) -> tuple[list[z3.BoolRef], list[z3.BoolRef]]:
    reach_guards: list[z3.BoolRef] = []
    violation_disjuncts: list[z3.BoolRef] = []
    for br in returns:
        g_z3 = _as_bool(_lower_z3_expr(br.guard, env, rec))
        reach_guards.append(g_z3)
        post_terms: list[z3.BoolRef] = [_as_bool(_lower_z3_expr(br.well_defined, env, rec))]
        f_env = {f"result__{k}": v for k, v in br.fields.items()}
        sub_env = {**init_env, "result": br.value, **f_env}
        for q_expr in ob.postconditions:
            q_sub, q_safe = _subst_expr(q_expr, sub_env, rec)
            post_terms.append(_as_bool(_lower_z3_expr(_ir.smt_and(q_safe, q_sub), env, rec)))
        violation_disjuncts.append(
            z3.And(g_z3, z3.Not(_conjunction_z3(post_terms, env.ctx), env.ctx), env.ctx)
        )
    return reach_guards, violation_disjuncts


def _resolve_mapped_z3(
    var_name: str, outer_map: Mapping[str, _ir.SmtExpr], env: _Z3LowerEnv, rec: _g.RecursionBudget
) -> z3.ExprRef | None:
    mapped = outer_map.get(var_name)
    return _lower_z3_expr(mapped, env, rec) if mapped is not None else env.z3_vars.get(var_name)


def _eq_z3(
    lhs: z3.ExprRef, rhs: _ir.SmtExpr, env: _Z3LowerEnv, rec: _g.RecursionBudget
) -> z3.BoolRef:
    return _as_bool(_lower_binary_z3(_B.EQ, lhs, _lower_z3_expr(rhs, env, rec), env.ctx))


def _build_callee_witness_env(
    sc: _ir.SummaryCallSpec,
    outer_map: Mapping[str, _ir.SmtExpr],
    env: _Z3LowerEnv,
    rec: _g.RecursionBudget,
    tag: int,
) -> dict[str, _ir.SmtExpr]:
    c_env: dict[str, _ir.SmtExpr] = {}
    for v in sc.callee_vars:
        if v.name == "result" or v.name.startswith("result__"):
            continue
        if v.name in sc.arg_bindings:
            c_env[v.name] = _subst_expr(sc.arg_bindings[v.name], outer_map, rec)[0]
        else:
            w_name = f"__w{tag}_{sc.call_id}_{v.name}"[:200]
            _register_z3_var(_ir.SymbolicVar(name=w_name, sort=v.sort), env)
            c_env[v.name] = _ir.SmtVar(name=w_name, sort=v.sort)
    return c_env


def _compile_summary_call_rel(
    sc: _ir.SummaryCallSpec,
    outer_map: Mapping[str, _ir.SmtExpr],
    env: _Z3LowerEnv,
    rec: _g.RecursionBudget,
    out_terms: list[z3.BoolRef],
    *,
    remaining_depth: int,
) -> bool:
    if remaining_depth <= 0:
        return False
    c_env = _build_callee_witness_env(sc, outer_map, env, rec, remaining_depth)
    t_true = _ir.SmtConstBool(value=True)
    c_st = _ir.exec_smt_stmts(
        sc.callee_body_stmts,
        _ir.BlockExecState(c_env, t_true, t_true, ()),
        rec,
        _g.LoopBudget(max_steps=_MAX_STMT_BUDGET),
        remaining_depth=48,
    )
    if not c_st.returns:
        return False
    sk_ref = _resolve_mapped_z3(sc.skolem_var, outer_map, env, rec)
    br_disj: list[z3.BoolRef] = []
    for br in c_st.returns:
        parts: list[z3.BoolRef] = [_as_bool(_lower_z3_expr(br.guard, env, rec))]
        if sk_ref is not None and not sc.skolem_fields:
            parts.append(_eq_z3(sk_ref, br.value, env, rec))
        for fname, fsk in sc.skolem_fields.items():
            f_val, f_ref = br.fields.get(fname), _resolve_mapped_z3(fsk, outer_map, env, rec)
            if f_val is not None and f_ref is not None:
                parts.append(_eq_z3(f_ref, f_val, env, rec))
        br_disj.append(_conjunction_z3(parts, env.ctx))
    phi_z3 = _disjunction_z3(br_disj, env.ctx)
    r_ref = _resolve_mapped_z3(sc.reach_var, outer_map, env, rec)
    out_terms.append(z3.Implies(_as_bool(r_ref), phi_z3, env.ctx) if r_ref is not None else phi_z3)
    return all(
        _compile_summary_call_rel(
            n_sc, c_env, env, rec, out_terms, remaining_depth=remaining_depth - 1
        )
        for n_sc in sc.callee_nested_calls
    )


def _refine_summary_sat_verdict(
    ob: _ir.ContractObligation,
    pre_z3: z3.BoolRef,
    viol_z3: z3.BoolRef,
    env: _Z3LowerEnv,
    rec: _g.RecursionBudget,
    timeout_ms: int,
) -> tuple[_ir.ContractProofStatus, str, dict[str, str]]:
    S = _ir.ContractProofStatus
    weak_msg = "Callee postcondition summary weaker than caller goal; callable unproved."
    exact_env = _clone_z3_env(env)
    rels: list[z3.BoolRef] = []
    if not all(
        _compile_summary_call_rel(sc, {}, exact_env, rec, rels, remaining_depth=4)
        for sc in ob.summary_calls
    ):
        return S.UNPROVED_OPAQUE, weak_msg, {}
    sol = z3.Solver(ctx=env.ctx)
    sol.set("timeout", timeout_ms)
    sol.add(pre_z3, viol_z3, *rels, *exact_env.side_constraints)
    if sol.check() != z3.sat:
        return S.UNPROVED_OPAQUE, weak_msg, {}
    mdl = sol.model()
    if exact_env.len_cache and not _model_len_pairs_consistent(mdl, exact_env):
        return S.UNPROVED_OPAQUE, "Multi-unit UTF-16/UTF-8 string length over-approximated.", {}
    msg = "Z3 found concrete input violating postcondition or division safety."
    return S.COUNTEREXAMPLE_FOUND, msg, _extract_witness(mdl, ob.variables, exact_env)


def _verify_body_branches(
    ob: _ir.ContractObligation, pre_z3: z3.BoolRef, env: _Z3LowerEnv, timeout_ms: int
) -> tuple[_ir.ContractProofStatus, str, dict[str, str]]:
    S, rec = _ir.ContractProofStatus, _g.RecursionBudget(max_depth=_MAX_SYMBOLIC_DEPTH)
    init_env = {
        v.name: _ir.SmtVar(name=v.name, sort=v.sort)
        for v in ob.variables
        if v.name != "result" and not v.name.startswith("result__")
    }
    t_true, loop = _ir.SmtConstBool(value=True), _g.LoopBudget(max_steps=_MAX_STMT_BUDGET)
    init_st = _ir.BlockExecState(init_env, t_true, t_true, ())
    stmts = ob.body_stmts or ()
    final_st = _ir.exec_smt_stmts(stmts, init_st, rec, loop, remaining_depth=_MAX_SYMBOLIC_DEPTH)
    if not final_st.returns:
        return S.VACUOUS_CONTRACT, "No reachable return branch in body.", {}
    final_safe_z3 = _as_bool(_lower_z3_expr(final_st.safety_cond, env, rec))
    reach_g, viols = _compile_branch_obligations(ob, final_st.returns, init_env, env, rec)
    viols.append(z3.Not(final_safe_z3, env.ctx))
    reach_solver = z3.Solver(ctx=env.ctx)
    reach_solver.set("timeout", timeout_ms)
    reach_solver.add(pre_z3, _disjunction_z3(reach_g, env.ctx), *env.side_constraints)
    if reach_solver.check() == z3.unsat:
        msg_ab = "Every execution path aborts or diverges under preconditions."
        return S.VACUOUS_CONTRACT, msg_ab, {}
    viol_z3 = _disjunction_z3(viols, env.ctx)
    vc_solver = z3.Solver(ctx=env.ctx)
    vc_solver.set("timeout", timeout_ms)
    vc_solver.add(pre_z3, viol_z3, *env.side_constraints)
    verdict = vc_solver.check()
    if verdict == z3.unsat:
        return S.PROVED_DEDUCTIVE, "Z3 proved P ∧ ¬WP(body, Q) is UNSAT across all inputs.", {}
    if verdict == z3.sat:
        if ob.summary_calls:
            return _refine_summary_sat_verdict(ob, pre_z3, viol_z3, env, rec, timeout_ms)
        mdl = vc_solver.model()
        if env.len_cache and not _model_len_pairs_consistent(mdl, env):
            return S.UNPROVED_OPAQUE, "Multi-unit UTF-16/UTF-8 string length over-approximated.", {}
        msg = "Z3 found concrete input violating postcondition or division safety."
        return S.COUNTEREXAMPLE_FOUND, msg, _extract_witness(mdl, ob.variables, env)
    return S.UNPROVED_OPAQUE, f"Z3 returned unknown ({vc_solver.reason_unknown()}).", {}


def _postconditions_contradict_pre(
    ob: _ir.ContractObligation,
    pre_z3: z3.BoolRef,
    env: _Z3LowerEnv,
    rec: _g.RecursionBudget,
    timeout_ms: int,
) -> bool:
    feas_env = _clone_z3_env(env)
    post_terms = [_as_bool(_lower_z3_expr(q, feas_env, rec)) for q in ob.postconditions]
    groups = [[t] for t in post_terms] if ob.body_stmts is not None else [post_terms]
    for grp in groups:
        sol = z3.Solver(ctx=env.ctx)
        sol.set("timeout", timeout_ms)
        sol.add(pre_z3, _conjunction_z3(grp, env.ctx), *feas_env.side_constraints)
        if sol.check() == z3.unsat:
            return True
    return False


def _check_contract_satisfiability(
    ob: _ir.ContractObligation, env: _Z3LowerEnv, rec: _g.RecursionBudget, timeout_ms: int
) -> tuple[z3.BoolRef, _ir.ContractProofStatus | None, str]:
    S = _ir.ContractProofStatus
    pre_z3 = _conjunction_z3(
        [_as_bool(_lower_z3_expr(p, env, rec)) for p in ob.preconditions], env.ctx
    )
    pre_solver = z3.Solver(ctx=env.ctx)
    pre_solver.set("timeout", timeout_ms)
    pre_solver.add(pre_z3, *env.side_constraints)
    pre_chk = pre_solver.check()
    if pre_chk == z3.unsat:
        return pre_z3, S.VACUOUS_CONTRACT, "Preconditions P are unsatisfiable."
    if pre_chk == z3.unknown:
        return pre_z3, S.UNPROVED_OPAQUE, "Precondition check returned unknown."
    if ob.postconditions and _postconditions_contradict_pre(ob, pre_z3, env, rec, timeout_ms):
        return pre_z3, S.VACUOUS_CONTRACT, "Contract P ∧ Q is unsatisfiable."
    return pre_z3, None, ""


@_g.jezz_callable
def prove_entailment_z3(
    premises: Annotated[Sequence[_ir.SmtExpr], Field(max_length=512)],
    goal: _ir.SmtExpr,
    variables: Annotated[Sequence[_ir.SymbolicVar], Field(max_length=512)] = (),
    language: _pir.SupportedLanguage = _pir.SupportedLanguage.PYTHON,
    *,
    timeout_ms: _ir.BoundedSolverTimeoutMs = 100,
) -> bool:
    """Return True iff Z3 proves ``UNSAT(premises ∧ ¬goal)`` within ``timeout_ms``."""
    ctx, rec = z3.Context(), _g.RecursionBudget(max_depth=_MAX_SYMBOLIC_DEPTH)
    try:
        lits: list[str] = []
        pats: list[str] = []
        loop = _g.LoopBudget(max_steps=32_768)
        for expr in (*premises, goal):
            _scan_expr_ucar(expr, lits, pats, loop)
        env = _Z3LowerEnv({}, ctx, _pir.build_unicode_alphabet_map(lits, pats), language)
        for v in variables:
            _register_z3_var(v, env)
        p_terms = [_as_bool(_lower_z3_expr(p, env, rec)) for p in premises]
        neg_goal = z3.Not(_as_bool(_lower_z3_expr(goal, env, rec)), ctx)
        sol = z3.Solver(ctx=ctx)
        sol.set("timeout", timeout_ms)
        sol.add(*p_terms, neg_goal, *env.side_constraints)
        return sol.check() == z3.unsat
    except ValueError, _g.BudgetExceededError, z3.Z3Exception:
        return False


@_g.jezz_callable
def discharge_obligation(
    obligation: _ir.ContractObligation,
    *,
    timeout_ms: _ir.BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> _ir.ObligationProofResult:
    """Discharge one ``ContractObligation`` in an isolated ``z3.Context``."""
    ob, started, ctx = obligation, clock(), z3.Context()
    S, rec = _ir.ContractProofStatus, _g.RecursionBudget(max_depth=_MAX_SYMBOLIC_DEPTH)
    try:
        env = _Z3LowerEnv({}, ctx, _build_obligation_ucar(ob), ob.language, ob.is_schema_obligation)
        for v in ob.variables:
            _register_z3_var(v, env)
        pre_z3, early_st, early_msg = _check_contract_satisfiability(ob, env, rec, timeout_ms)
        if early_st is not None:
            return _build_result(ob, early_st, early_msg, started, clock)
        if ob.is_schema_obligation:
            msg = ob.opaque_reason or "Schema domain bounds satisfiable (non-vacuous)."
            return _build_result(ob, S.SCHEMA_NON_VACUOUS, msg, started, clock)
        has_goals = bool(ob.postconditions) or ob.assertion_count > 0
        if ob.body_stmts is None or ob.has_opaque_postcondition or not has_goals:
            msg = ob.opaque_reason or "Contract satisfiable; body outside decidable fragment."
            return _build_result(ob, S.UNPROVED_OPAQUE, msg, started, clock)
        status, detail, witness = _verify_body_branches(ob, pre_z3, env, timeout_ms)
        return _build_result(ob, status, detail, started, clock, witness)
    except (ValueError, _g.BudgetExceededError, z3.Z3Exception) as exc:
        msg = f"Symbolic evaluation aborted ({exc}); callable body unproved."
        return _build_result(ob, S.UNPROVED_OPAQUE, msg, started, clock)


@_g.jezz_callable
def prove_obligations(
    obligations: Annotated[Sequence[_ir.ContractObligation], Field(max_length=50_000)],
    *,
    timeout_ms: _ir.BoundedSolverTimeoutMs = 500,
    clock: Callable[[], float] = time.perf_counter,
) -> SmtProofReport:
    """Discharge all ``obligations`` deterministically and seal an ``SmtProofReport``."""
    ordered = sorted(obligations, key=lambda item: item.obligation_id)
    res = tuple(discharge_obligation(ob, timeout_ms=timeout_ms, clock=clock) for ob in ordered)
    return seal_proof_report(res)
