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
        ok = self.all_callables_proved_deductively
        ok_lbl = "VERIFIED_DEDUCTIVE" if ok else "NON_VACUOUS_PARTIAL"
        verdict = "FAILED" if self.has_failures else ok_lbl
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
                head = f"| `{it.symbol}` (`{it.file_path}:{it.line}`) | `{it.language}` "
                lines.append(f"{head}| **`{it.status.upper()}`** | {counts} | {it.detail}{w} |")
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


type _Rec = _g.RecursionBudget
type _Ucar = _pir.UnicodeAlphabetMap
type _ExprMap = Mapping[str, _ir.SmtExpr]
type _BOp = _ir.SmtBinaryOp
type _CheckPair = tuple[z3.CheckSatResult, z3.Solver]


@dataclass
class _Z3LowerEnv:
    z3_vars: dict[str, z3.ExprRef]
    ctx: z3.Context
    ucar: _Ucar
    language: _pir.SupportedLanguage = _pir.SupportedLanguage.PYTHON
    is_schema_check: bool = False
    lits: tuple[str, ...] = ()
    side_constraints: list[z3.BoolRef] = field(default_factory=list)
    round_cache: dict[tuple[str, int], z3.ExprRef] = field(default_factory=dict)
    strip_cache: dict[str, z3.SeqRef] = field(default_factory=dict)
    len_cache: dict[str, tuple[z3.SeqRef, z3.ArithRef]] = field(default_factory=dict)


def _subst_expr(e: _ir.SmtExpr, env: _ExprMap, budget: _Rec) -> tuple[_ir.SmtExpr, _ir.SmtExpr]:
    with budget:
        return _ir.subst_smt_expr_with_safety(e, env, remaining_depth=_MAX_SYMBOLIC_DEPTH)


def _register_z3_var(var: _ir.SymbolicVar, env: _Z3LowerEnv) -> z3.ExprRef:
    if (existing := env.z3_vars.get(var.name)) is not None:
        return existing
    S = _ir.SmtSort
    builders = {S.INT: z3.Int, S.REAL: z3.Real, S.BOOL: z3.Bool, S.STRING: z3.String}
    env.z3_vars[var.name] = created = builders[var.sort](var.name, env.ctx)
    return created


def _as_bool(term: z3.ExprRef) -> z3.BoolRef:
    if not isinstance(term, z3.BoolRef):
        raise ValueError(f"Expected boolean Z3 expression, got '{term}'.")
    return term


def _as_seq(term: z3.ExprRef) -> z3.SeqRef:
    if not isinstance(term, z3.SeqRef):
        raise ValueError(f"Expected string Z3 expression, got '{term}'.")
    return term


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


def _lower_divmod_z3(op: _BOp, lhs: z3.ExprRef, rhs: z3.ExprRef, ctx: z3.Context) -> z3.ExprRef:
    if not (isinstance(lhs, z3.ArithRef) and isinstance(rhs, z3.ArithRef)):
        raise ValueError("Expected numeric operands for '//' or '%'.")
    if lhs.is_real() or rhs.is_real():
        raise ValueError("Floating-point '//' or '%' is outside decidable SMT fragment.")
    zero = z3.IntVal(0, ctx)
    if op == _B.FLOORDIV:
        return z3.If(rhs >= zero, lhs / rhs, (-lhs) / (-rhs), ctx)
    return z3.If(rhs >= zero, lhs % rhs, -((-lhs) % (-rhs)), ctx)


def _lower_binary_z3(op: _BOp, lhs: z3.ExprRef, rhs: z3.ExprRef, ctx: z3.Context) -> z3.ExprRef:
    if op in {_B.FLOORDIV, _B.MOD}:
        return _lower_divmod_z3(op, lhs, rhs, ctx)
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


type _Atom = _ir.SmtConstInt | _ir.SmtConstReal | _ir.SmtConstBool | _ir.SmtConstStr | _ir.SmtVar


def _lower_atom_z3(expr: _Atom, env: _Z3LowerEnv) -> z3.ExprRef:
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


def _step_re_char_range(b: str, idx: int, ucar: _Ucar, ctx: z3.Context) -> tuple[z3.ReRef, int]:
    lo_ch, next_idx = _pir.read_regex_escaped_char(b, idx)
    lo_z3 = z3.StringVal(_pir.encode_unicode_for_z3(lo_ch, ucar), ctx)
    if next_idx + 1 < len(b) and b[next_idx] == "-" and b[next_idx + 1] != "]":
        hi_ch, after_hi = _pir.read_regex_escaped_char(b, next_idx + 1)
        hi_z3 = z3.StringVal(_pir.encode_unicode_for_z3(hi_ch, ucar), ctx)
        return z3.Range(lo_z3, hi_z3, ctx), after_hi
    return z3.Re(lo_z3, ctx), next_idx


def _parse_re_char_class(b: str, pos: int, ucar: _Ucar, ctx: z3.Context) -> tuple[z3.ReRef, int]:
    re_sort = z3.ReSort(z3.StringSort(ctx))
    if b.startswith(r"[\s\S]", pos):
        return z3.AllChar(re_sort), pos + 6
    negated = pos + 1 < len(b) and b[pos + 1] == "^"
    idx = pos + 2 if negated else pos + 1
    parts, loop = list[z3.ReRef](), _g.LoopBudget(max_steps=_MAX_REGEX_LEN)
    while idx < len(b) and b[idx] != "]":
        loop.tick()
        part, idx = _step_re_char_range(b, idx, ucar, ctx)
        parts.append(part)
    if idx >= len(b) or b[idx] != "]" or not parts:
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
    star_re = loop_re if lo_n == hi_n else z3.Star(atom)
    return _QuantifiedAtom(loop_re, star_re, lo_n, hi_n, close + 1)


def _apply_re_quantifier(atom: z3.ReRef, body: str, pos: int) -> _QuantifiedAtom:
    q = body[pos] if pos < len(body) else ""
    if q == "{":
        return _parse_re_brace_quant(atom, body, pos)
    if q in {"*", "?"}:
        re_s = z3.Star(atom) if q == "*" else z3.Option(atom)
        return _QuantifiedAtom(re_s, z3.Star(atom), 0, (None if q == "*" else 1), pos + 1)
    if q == "+":
        return _QuantifiedAtom(z3.Plus(atom), z3.Plus(atom), 1, None, pos + 1)
    return _QuantifiedAtom(atom, atom, 1, 1, pos)


def _parse_re_atom(body: str, pos: int, ucar: _Ucar, ctx: z3.Context) -> tuple[z3.ReRef, int]:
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


type _QAtoms = Sequence[_QuantifiedAtom]


def _strict_re_body_z3(s: z3.SeqRef, items: _QAtoms, ctx: z3.Context) -> z3.BoolRef:
    if sum(1 for it in items if it.min_len != it.max_len) == 1 and all(
        it.max_len is not None for it in items
    ):
        lo_z = z3.IntVal(sum(it.min_len for it in items), ctx)
        hi_z = z3.IntVal(sum(it.max_len or 0 for it in items), ctx)
        star_re, slen = _join_z3_re_parts([it.star_re for it in items], ctx), z3.Length(s)
        return z3.And(z3.InRe(s, star_re), slen >= lo_z, slen <= hi_z, ctx)
    return z3.InRe(s, _join_z3_re_parts([it.strict_re for it in items], ctx))


def _lower_re_z3(seq: z3.SeqRef, pat: str, env: _Z3LowerEnv, *, full: bool = False) -> z3.BoolRef:
    ctx, items = env.ctx, list[_QuantifiedAtom]()
    body, end_mode = _strip_regex_anchors(pat, fullmatch=full)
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


def _lower_str_strip_z3(expr: _ir.SmtStrStrip, env: _Z3LowerEnv, budget: _Rec) -> z3.SeqRef:
    seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
    if (cached := env.strip_cache.get(key := seq.sexpr())) is not None:
        return cached
    idx = len(env.strip_cache)
    lead, res, trail = (z3.String(f"__jezz_strip_{t}_{idx}", env.ctx) for t in ("l", "r", "t"))
    env.strip_cache[key], ws_star = res, z3.Star(_unicode_ws_re(env.ctx))
    eq_cat = z3.Not(z3.Distinct(seq, z3.Concat(lead, res, trail)), env.ctx)
    no_edge = z3.Not(z3.InRe(res, _edge_unicode_ws_re(env.ctx)), env.ctx)
    env.side_constraints.extend((eq_cat, z3.InRe(lead, ws_star), z3.InRe(trail, ws_star), no_edge))
    return res


def _lower_str_len_z3(expr: _ir.SmtLen, env: _Z3LowerEnv, budget: _Rec) -> z3.ArithRef:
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


def _lower_str_slice_z3(expr: _ir.SmtStrSlice, env: _Z3LowerEnv, budget: _Rec) -> z3.ExprRef:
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
    if expr.op in {_B.EQ, _B.NE}:
        for a, b in ((expr.left, expr.right), (expr.right, expr.left)):
            if isinstance(b, _ir.SmtStrStrip) and a == b.operand:
                return a
    return None


type _SeqNumOp = _ir.SmtLen | _ir.SmtStrSlice | _ir.SmtStrStrip | _ir.SmtRegexMatch | _ir.SmtRound


def _lower_binary_expr_z3(expr: _ir.SmtBinary, env: _Z3LowerEnv, budget: _Rec) -> z3.ExprRef:
    if (strip_target := _match_self_strip_cmp(expr)) is not None:
        seq = _as_seq(_lower_z3_expr(strip_target, env, budget))
        has_edge = z3.InRe(seq, _edge_unicode_ws_re(env.ctx))
        return has_edge if expr.op == _B.NE else z3.Not(has_edge, env.ctx)
    lhs, rhs = _lower_z3_expr(expr.left, env, budget), _lower_z3_expr(expr.right, env, budget)
    return _lower_binary_z3(expr.op, lhs, rhs, env.ctx)


def _lower_seq_or_num_op_z3(expr: _SeqNumOp, env: _Z3LowerEnv, budget: _Rec) -> z3.ExprRef:
    if isinstance(expr, _ir.SmtLen):
        return _lower_str_len_z3(expr, env, budget)
    if isinstance(expr, _ir.SmtStrSlice):
        return _lower_str_slice_z3(expr, env, budget)
    if isinstance(expr, _ir.SmtStrStrip):
        return _lower_str_strip_z3(expr, env, budget)
    if isinstance(expr, _ir.SmtRegexMatch):
        seq = _as_seq(_lower_z3_expr(expr.operand, env, budget))
        return _lower_re_z3(seq, expr.pattern, env, full=expr.fullmatch)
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


def _conjunction_z3(ts: Sequence[z3.BoolRef], ctx: z3.Context) -> z3.BoolRef:
    return z3.BoolVal(True, ctx) if not ts else (ts[0] if len(ts) == 1 else z3.And(*ts, ctx))


def _disjunction_z3(ts: Sequence[z3.BoolRef], ctx: z3.Context) -> z3.BoolRef:
    return z3.BoolVal(False, ctx) if not ts else (ts[0] if len(ts) == 1 else z3.Or(*ts, ctx))


def _decode_z3_seq_val(ev: z3.ExprRef, ucar: _pir.UnicodeAlphabetMap) -> str | None:
    if not isinstance(ev, z3.SeqRef) or not ev.is_string_value():
        return None
    return _pir.decode_z3_smtlib_str(ev.as_string(), ucar)


def _clone_z3_env(e: _Z3LowerEnv) -> _Z3LowerEnv:
    zv, sc = dict(e.z3_vars), list(e.side_constraints)
    rc, stc, lc = dict(e.round_cache), dict(e.strip_cache), dict(e.len_cache)
    return _Z3LowerEnv(zv, e.ctx, e.ucar, e.language, e.is_schema_check, e.lits, sc, rc, stc, lc)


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


def _scan_expr_ucar(e: _ir.SmtExpr, lits: list[str], pats: list[str], loop: _g.LoopBudget) -> None:
    stack: list[_ir.SmtExpr] = [e]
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
            case _ir.SmtIte(cond=c, then_expr=te, else_expr=ee):
                stack.extend((c, te, ee))


def _build_obligation_ucar(ob: _ir.ContractObligation) -> tuple[_Ucar, tuple[str, ...]]:
    lits, pats, loop = list[str](), list[str](), _g.LoopBudget(max_steps=32_768)
    for expr in (*ob.preconditions, *ob.postconditions):
        _scan_expr_ucar(expr, lits, pats, loop)
    st_stack, sc_stack = list(ob.body_stmts or ()), list(ob.summary_calls)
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
    return _pir.build_unicode_alphabet_map(lits, pats), tuple(dict.fromkeys(lits))


def _compile_branch_obligations(
    ob: _ir.ContractObligation, rets: Sequence[_ir.ReturnBranch], i_env: _ExprMap, env: _Z3LowerEnv
) -> tuple[list[z3.BoolRef], list[z3.BoolRef]]:
    rec = _g.RecursionBudget(max_depth=_MAX_SYMBOLIC_DEPTH)
    reach_guards, violation_disjuncts = list[z3.BoolRef](), list[z3.BoolRef]()
    for br in rets:
        g_z3 = _as_bool(_lower_z3_expr(br.guard, env, rec))
        reach_guards.append(g_z3)
        post_terms: list[z3.BoolRef] = [_as_bool(_lower_z3_expr(br.well_defined, env, rec))]
        sub_map = {f"result__{k}": v for k, v in br.fields.items()}
        sub_env = {**i_env, "result": br.value, **sub_map}
        for q_expr in ob.postconditions:
            q_sub, q_safe = _subst_expr(q_expr, sub_env, rec)
            post_terms.append(_as_bool(_lower_z3_expr(_ir.smt_and(q_safe, q_sub), env, rec)))
        violation_disjuncts.extend(z3.And(g_z3, z3.Not(pt, env.ctx), env.ctx) for pt in post_terms)
    return reach_guards, violation_disjuncts


def _resolve_mapped_z3(nm: str, outer: _ExprMap, env: _Z3LowerEnv, rec: _Rec) -> z3.ExprRef | None:
    mapped = outer.get(nm)
    return _lower_z3_expr(mapped, env, rec) if mapped is not None else env.z3_vars.get(nm)


def _build_callee_witness_env(
    sc: _ir.SummaryCallSpec, outer: _ExprMap, env: _Z3LowerEnv, rec: _Rec, tag: int
) -> dict[str, _ir.SmtExpr]:
    c_env: dict[str, _ir.SmtExpr] = {}
    for v in sc.callee_vars:
        if v.name.split("__")[0] == "result":
            continue
        if v.name in sc.arg_bindings:
            c_env[v.name] = _subst_expr(sc.arg_bindings[v.name], outer, rec)[0]
        else:
            w_name = f"__w{tag}_{sc.call_id}_{v.name}"[:200]
            _register_z3_var(_ir.SymbolicVar(name=w_name, sort=v.sort), env)
            c_env[v.name] = _ir.SmtVar(name=w_name, sort=v.sort)
    return c_env


type _SummaryOut = list[z3.BoolRef]


def _compile_summary_call_rel(
    sc: _ir.SummaryCallSpec, out_m: _ExprMap, env: _Z3LowerEnv, out: _SummaryOut, *, max_depth: int
) -> bool:
    if max_depth <= 0:
        return False
    rec = _g.RecursionBudget(max_depth=_MAX_SYMBOLIC_DEPTH)
    c_env = _build_callee_witness_env(sc, out_m, env, rec, max_depth)
    t_b, loop = _ir.SmtConstBool(value=True), _g.LoopBudget(max_steps=_MAX_STMT_BUDGET)
    c_st = _ir.exec_smt_stmts(
        sc.callee_body_stmts, _ir.BlockExecState(c_env, t_b, t_b, ()), rec, loop, remaining_depth=48
    )
    if not c_st.returns:
        return False
    sk_ref, br_disj = _resolve_mapped_z3(sc.skolem_var, out_m, env, rec), list[z3.BoolRef]()
    for br in c_st.returns:
        parts: list[z3.BoolRef] = [_as_bool(_lower_z3_expr(br.guard, env, rec))]
        if sk_ref is not None and not sc.skolem_fields:
            rhs_z3 = _lower_z3_expr(br.value, env, rec)
            parts.append(_as_bool(_lower_binary_z3(_B.EQ, sk_ref, rhs_z3, env.ctx)))
        for fname, fsk in sc.skolem_fields.items():
            f_val, f_ref = br.fields.get(fname), _resolve_mapped_z3(fsk, out_m, env, rec)
            if f_val is not None and f_ref is not None:
                rhs_z3 = _lower_z3_expr(f_val, env, rec)
                parts.append(_as_bool(_lower_binary_z3(_B.EQ, f_ref, rhs_z3, env.ctx)))
        br_disj.append(_conjunction_z3(parts, env.ctx))
    phi_z3 = _disjunction_z3(br_disj, env.ctx)
    r_ref = _resolve_mapped_z3(sc.reach_var, out_m, env, rec)
    out.append(z3.Implies(_as_bool(r_ref), phi_z3, env.ctx) if r_ref is not None else phi_z3)
    return all(
        _compile_summary_call_rel(n, c_env, env, out, max_depth=max_depth - 1)
        for n in sc.callee_nested_calls
    )


def _raw_z3_check(ctx: z3.Context, ms: int, clauses: Sequence[z3.BoolRef]) -> _CheckPair:
    sol = z3.Solver(ctx=ctx)
    sol.set("timeout", ms)
    sol.add(*clauses)
    return sol.check(), sol


def _try_seq_witness(env: _Z3LowerEnv, w_sol: z3.Solver, grp: Sequence[z3.SeqRef]) -> bool:
    s_l = [s for s in env.lits if 0 < len(s) <= 32][:6]
    ext = (*(f"a{s}" for s in s_l), *s_l, *(f"{s}a" for s in s_l), *(f"0{s}a" for s in s_l))
    for c in tuple(dict.fromkeys(("a", "0", "", *ext)))[:20]:
        c_z3 = z3.StringVal(_pir.encode_unicode_for_z3(c, env.ucar), env.ctx)
        if w_sol.check(*(z3.Not(z3.Distinct(v, c_z3), env.ctx) for v in grp)) == z3.sat:
            return True
    return False


def _check_z3_env(env: _Z3LowerEnv, ms: int, *clauses: z3.BoolRef) -> _CheckPair:
    res, sol = _raw_z3_check(env.ctx, ms, clauses)
    if res != z3.unknown:
        return res, sol
    seqs = [(k, v) for k, v in env.z3_vars.items() if isinstance(v, z3.SeqRef)]
    non_sk = [v for k, v in seqs if not k.startswith("__")]
    in_s = [v for k, v in seqs if not k.startswith("__") and k.split("__")[0] != "result"]
    w_sol = z3.Solver(ctx=env.ctx)
    w_sol.set("timeout", min(ms, 25))
    w_sol.add(*clauses)
    grps = (in_s, non_sk) if (in_s and len(in_s) != len(non_sk)) else (non_sk,)
    if any(g and _try_seq_witness(env, w_sol, g) for g in grps):
        return z3.sat, w_sol
    return res, sol


def _expand_not_conj(ch: z3.BoolRef, ctx: z3.Context) -> list[z3.BoolRef] | None:
    cop, kids = ch.decl().name(), ch.children()
    if cop in {"false", "not"}:
        return [] if cop == "false" else [_as_bool(kids[0])]
    if cop == "or":
        return [z3.Not(_as_bool(c), ctx) for c in kids]
    return [_as_bool(kids[0]), z3.Not(_as_bool(kids[1]), ctx)] if cop == "implies" else None


def _flatten_conj(terms: Sequence[z3.BoolRef], ctx: z3.Context) -> list[z3.BoolRef]:
    out, stack, loop = list[z3.BoolRef](), list(reversed(terms)), _g.LoopBudget(max_steps=256)
    while stack:
        loop.tick()
        cur = stack.pop()
        op = cur.decl().name()
        if op == "true":
            continue
        if op == "and":
            stack.extend(reversed([_as_bool(c) for c in cur.children()]))
            continue
        if op == "not" and (sub := _expand_not_conj(_as_bool(cur.children()[0]), ctx)) is not None:
            stack.extend(reversed(sub))
            continue
        out.append(cur)
    return out


def _disj_arms(t: z3.BoolRef, ctx: z3.Context) -> list[z3.BoolRef] | None:
    if (op := t.decl().name()) == "or":
        return [_as_bool(c) for c in t.children()]
    if op == "not" and t.children()[0].decl().name() == "and":
        return [z3.Not(_as_bool(c), ctx) for c in t.children()[0].children()]
    return None


def _split_dnf_clauses(terms: Sequence[z3.BoolRef], ctx: z3.Context) -> list[list[z3.BoolRef]]:
    pending, leaves, loop = [list(terms)], list[list[z3.BoolRef]](), _g.LoopBudget(max_steps=64)
    while pending:
        loop.tick()
        flat = _flatten_conj(pending.pop(), ctx)
        hit = next(
            ((i, a) for i, t in enumerate(flat) if (a := _disj_arms(t, ctx)) is not None), None
        )
        if hit is None or len(pending) + len(leaves) + len(hit[1]) > 17:
            leaves.append(flat)
        else:
            i, arms = hit
            pending.extend([*flat[:i], arm, *flat[i + 1 :]] for arm in reversed(arms))
    return leaves


def _leaf_unsat(ctx: z3.Context, ms: int, atoms: Sequence[z3.BoolRef]) -> bool:
    s0 = [a for a in atoms if not (a.decl().name() == "not" and "suffixof" in a.sexpr())]
    s1 = [a for a in atoms if "in_re" not in a.sexpr() and "in.re" not in a.sexpr()]
    s2 = [a for a in atoms if "suffixof" not in a.sexpr()]
    subs = {tuple(id(a) for a in s): s for s in (s0, s1, s2, list(atoms)) if s}
    return any(_raw_z3_check(ctx, ms, s)[0] == z3.unsat for s in subs.values())


def _refute_unknown_viols(
    env: _Z3LowerEnv, ms: int, pre: z3.BoolRef, viols: Sequence[z3.BoolRef]
) -> bool:
    return all(
        all(
            _leaf_unsat(env.ctx, ms, leaf)
            for leaf in _split_dnf_clauses((pre, v, *env.side_constraints), env.ctx)
        )
        for v in viols
    )


def _refine_summary_sat_verdict(
    ob: _ir.ContractObligation, pre: z3.BoolRef, viol: z3.BoolRef, env: _Z3LowerEnv, ms: int
) -> tuple[_ir.ContractProofStatus, str, dict[str, str]]:
    S = _ir.ContractProofStatus
    weak_msg = "Callee postcondition summary weaker than caller goal; callable unproved."
    exact_env, rels = _clone_z3_env(env), list[z3.BoolRef]()
    if not all(
        _compile_summary_call_rel(sc, {}, exact_env, rels, max_depth=4) for sc in ob.summary_calls
    ):
        return S.UNPROVED_OPAQUE, weak_msg, {}
    chk, sol = _check_z3_env(exact_env, ms, pre, viol, *rels, *exact_env.side_constraints)
    if chk != z3.sat:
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
    in_vars = [v for v in ob.variables if v.name.split("__")[0] != "result"]
    init_env = {v.name: _ir.SmtVar(name=v.name, sort=v.sort) for v in in_vars}
    t_b, loop = _ir.SmtConstBool(value=True), _g.LoopBudget(max_steps=_MAX_STMT_BUDGET)
    init_st = _ir.BlockExecState(init_env, t_b, t_b, ())
    final_st = _ir.exec_smt_stmts(ob.body_stmts or (), init_st, rec, loop, remaining_depth=96)
    if not final_st.returns:
        return S.VACUOUS_CONTRACT, "No reachable return branch in body.", {}
    reach_g, viols = _compile_branch_obligations(ob, final_st.returns, init_env, env)
    viols.append(z3.Not(_as_bool(_lower_z3_expr(final_st.safety_cond, env, rec)), env.ctx))
    reach_z3 = _disjunction_z3(reach_g, env.ctx)
    if _check_z3_env(env, timeout_ms, pre_z3, reach_z3, *env.side_constraints)[0] == z3.unsat:
        msg = "Every execution path aborts or diverges under preconditions."
        return S.VACUOUS_CONTRACT, msg, {}
    viol_z3 = _disjunction_z3(viols, env.ctx)
    verdict, vc_solver = _check_z3_env(env, timeout_ms, pre_z3, viol_z3, *env.side_constraints)
    if verdict == z3.unknown and vc_solver.reason_unknown() != "timeout":
        verdict = z3.unsat if _refute_unknown_viols(env, timeout_ms, pre_z3, viols) else verdict
    if verdict == z3.unsat:
        return S.PROVED_DEDUCTIVE, "Z3 proved P ∧ ¬WP(body, Q) is UNSAT across all inputs.", {}
    if verdict == z3.sat:
        if ob.summary_calls:
            return _refine_summary_sat_verdict(ob, pre_z3, viol_z3, env, timeout_ms)
        mdl = vc_solver.model()
        if env.len_cache and not _model_len_pairs_consistent(mdl, env):
            return S.UNPROVED_OPAQUE, "Multi-unit UTF-16/UTF-8 string length over-approximated.", {}
        msg = "Z3 found concrete input violating postcondition or division safety."
        return S.COUNTEREXAMPLE_FOUND, msg, _extract_witness(mdl, ob.variables, env)
    return S.UNPROVED_OPAQUE, f"Z3 returned unknown ({vc_solver.reason_unknown()}).", {}


def _post_contradicts_pre(
    ob: _ir.ContractObligation, pre: z3.BoolRef, env: _Z3LowerEnv, rec: _g.RecursionBudget, ms: int
) -> bool:
    f_env = _clone_z3_env(env)
    posts = [_as_bool(_lower_z3_expr(q, f_env, rec)) for q in ob.postconditions]
    grps = [[t] for t in posts] if ob.body_stmts is not None else [posts]
    return any(
        _check_z3_env(f_env, ms, pre, _conjunction_z3(g, env.ctx), *f_env.side_constraints)[0]
        == z3.unsat
        for g in grps
    )


def _check_contract_satisfiability(
    ob: _ir.ContractObligation, env: _Z3LowerEnv, rec: _g.RecursionBudget, timeout_ms: int
) -> tuple[z3.BoolRef, _ir.ContractProofStatus | None, str]:
    S = _ir.ContractProofStatus
    pre_z3 = _conjunction_z3(
        [_as_bool(_lower_z3_expr(p, env, rec)) for p in ob.preconditions], env.ctx
    )
    pre_chk, _ = _check_z3_env(env, timeout_ms, pre_z3, *env.side_constraints)
    if pre_chk == z3.unsat:
        return pre_z3, S.VACUOUS_CONTRACT, "Preconditions P are unsatisfiable."
    if pre_chk == z3.unknown:
        return pre_z3, S.UNPROVED_OPAQUE, "Precondition check returned unknown."
    if ob.postconditions and _post_contradicts_pre(ob, pre_z3, env, rec, timeout_ms):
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
        lits, pats, loop = list[str](), list[str](), _g.LoopBudget(max_steps=32_768)
        for expr in (*premises, goal):
            _scan_expr_ucar(expr, lits, pats, loop)
        ucar = _pir.build_unicode_alphabet_map(lits, pats)
        env = _Z3LowerEnv({}, ctx, ucar, language, lits=tuple(dict.fromkeys(lits)))
        for v in variables:
            _register_z3_var(v, env)
        p_terms = [_as_bool(_lower_z3_expr(p, env, rec)) for p in premises]
        neg_goal = z3.Not(_as_bool(_lower_z3_expr(goal, env, rec)), ctx)
        chk, sol = _check_z3_env(env, timeout_ms, *p_terms, neg_goal, *env.side_constraints)
        if chk == z3.unknown and sol.reason_unknown() != "timeout":
            pre_conj = _conjunction_z3(p_terms, ctx)
            return _refute_unknown_viols(env, timeout_ms, pre_conj, (neg_goal,))
        return chk == z3.unsat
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
        ucar, lits = _build_obligation_ucar(ob)
        env = _Z3LowerEnv({}, ctx, ucar, ob.language, ob.is_schema_obligation, lits)
        for v in ob.variables:
            _register_z3_var(v, env)
        pre_z3, early_st, early_msg = _check_contract_satisfiability(ob, env, rec, timeout_ms)
        if early_st is not None:
            return _build_result(ob, early_st, early_msg, started, clock)
        if ob.is_schema_obligation:
            msg = ob.opaque_reason or "Schema domain bounds satisfiable (non-vacuous)."
            return _build_result(ob, S.SCHEMA_NON_VACUOUS, msg, started, clock)
        has_goal = bool(ob.postconditions or ob.assertion_count > 0)
        if ob.body_stmts is None or ob.has_opaque_postcondition or not has_goal:
            msg = ob.opaque_reason or "Contract satisfiable; body outside decidable fragment."
            return _build_result(ob, S.UNPROVED_OPAQUE, msg, started, clock)
        st, det, wit = _verify_body_branches(ob, pre_z3, env, timeout_ms)
        return _build_result(ob, st, det, started, clock, wit)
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
