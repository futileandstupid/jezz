"""Deterministic Sonar-style Cognitive Complexity and callable structural metrics."""

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final

import icontract
from pydantic import BaseModel, Field

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    BoundedText,
    BudgetExceededError,
    IdentifierStr,
    InstanceGuard,
    LineNumber,
    LoopBudget,
    NonNegativeInt,
    RecursionBudget,
    jezz_callable,
)

COGNITIVE_COMPLEXITY_LIMIT: Final[int] = 15
STRICT_COGNITIVE_COMPLEXITY_LIMIT: Final[int] = 10
MAX_NESTING_DEPTH_LIMIT: Final[int] = 4
MAX_PARAMETER_COUNT_LIMIT: Final[int] = 6
MAX_STATEMENT_COUNT_LIMIT: Final[int] = 35
STRICT_STATEMENT_COUNT_LIMIT: Final[int] = 30

_MAX_AST_STATEMENT_WALK: Final[int] = 50_000
_MAX_VISITOR_DEPTH: Final[int] = 200


class PermitProfile(StrEnum):
    """Named JBC threshold profiles controlling workmanship and structural ceilings."""

    STANDARD = "standard"
    STRICT_INTERNAL = "strict_internal"


class CodeThresholdOverrides(BaseModel):
    """Optional per-permit numeric overrides for JBC complexity and span limits."""

    model_config = STRICT_FROZEN_CONFIG

    max_cognitive_complexity: Annotated[int, Field(ge=1, le=100)] | None = None
    max_nesting_depth: Annotated[int, Field(ge=1, le=20)] | None = None
    max_parameter_count: Annotated[int, Field(ge=1, le=32)] | None = None
    max_statement_count: Annotated[int, Field(ge=1, le=250)] | None = None


class ResolvedComplexityLimits(BaseModel):
    """Effective JBC-COG-001/002 numeric thresholds after profile and override resolution."""

    model_config = STRICT_FROZEN_CONFIG

    max_cognitive_complexity: Annotated[int, Field(ge=1, le=100)] = COGNITIVE_COMPLEXITY_LIMIT
    max_nesting_depth: Annotated[int, Field(ge=1, le=20)] = MAX_NESTING_DEPTH_LIMIT
    max_parameter_count: Annotated[int, Field(ge=1, le=32)] = MAX_PARAMETER_COUNT_LIMIT
    max_statement_count: Annotated[int, Field(ge=1, le=250)] = MAX_STATEMENT_COUNT_LIMIT


@icontract.ensure(lambda result: result.max_cognitive_complexity >= 1)
@jezz_callable
def resolve_complexity_limits(
    profile: PermitProfile = PermitProfile.STANDARD,
    overrides: CodeThresholdOverrides | None = None,
) -> ResolvedComplexityLimits:
    """Resolve effective JBC-COG-001/002 thresholds from ``profile`` and ``overrides``."""
    is_strict = profile == PermitProfile.STRICT_INTERNAL
    base_cc = STRICT_COGNITIVE_COMPLEXITY_LIMIT if is_strict else COGNITIVE_COMPLEXITY_LIMIT
    base_st = STRICT_STATEMENT_COUNT_LIMIT if is_strict else MAX_STATEMENT_COUNT_LIMIT
    e = overrides or CodeThresholdOverrides()
    return ResolvedComplexityLimits(
        max_cognitive_complexity=base_cc
        if e.max_cognitive_complexity is None
        else e.max_cognitive_complexity,
        max_nesting_depth=MAX_NESTING_DEPTH_LIMIT
        if e.max_nesting_depth is None
        else e.max_nesting_depth,
        max_parameter_count=MAX_PARAMETER_COUNT_LIMIT
        if e.max_parameter_count is None
        else e.max_parameter_count,
        max_statement_count=base_st if e.max_statement_count is None else e.max_statement_count,
    )


class CallableMetrics(BaseModel):
    """Static complexity and structural span measurements for a single callable."""

    model_config = STRICT_FROZEN_CONFIG

    qualname: IdentifierStr
    line: LineNumber
    cognitive_complexity: NonNegativeInt
    max_nesting_depth: NonNegativeInt
    parameter_count: NonNegativeInt
    statement_count: NonNegativeInt


class _CognitiveComplexityVisitor(ast.NodeVisitor):
    """Depth-bounded AST visitor computing SonarSource Cognitive Complexity and nesting."""

    def __init__(self, root_name: str) -> None:
        self.root_name = root_name
        self.score = 0
        self.nesting = 0
        self.max_nesting = 0
        self._budget = RecursionBudget(max_depth=_MAX_VISITOR_DEPTH)

    def visit(self, node: ast.AST) -> None:
        with self._budget:
            super().visit(node)

    def _visit_nested_stmts(self, stmts: Sequence[ast.stmt]) -> None:
        self.nesting += 1
        self.max_nesting = max(self.max_nesting, self.nesting)
        for stmt in stmts:
            self.visit(stmt)
        self.nesting -= 1

    def _visit_structural_block(self, stmts: Sequence[ast.stmt]) -> None:
        self.score += 1 + self.nesting
        self._visit_nested_stmts(stmts)

    def _visit_orelse_chain(self, orelse: Sequence[ast.stmt]) -> None:
        if not orelse:
            return
        first = orelse[0]
        if len(orelse) == 1 and isinstance(first, ast.If):
            self.visit(first.test)
            self.score += 1
            self._visit_nested_stmts(first.body)
            self._visit_orelse_chain(first.orelse)
            return
        self.score += 1
        self._visit_nested_stmts(orelse)

    def visit_If(self, node: ast.If) -> None:
        self.visit(node.test)
        self._visit_structural_block(node.body)
        self._visit_orelse_chain(node.orelse)

    def _visit_for_loop(self, node: ast.For | ast.AsyncFor) -> None:
        self.visit(node.target)
        self.visit(node.iter)
        self._visit_structural_block(node.body)
        if node.orelse:
            self.score += 1
            self._visit_nested_stmts(node.orelse)

    def visit_For(self, node: ast.For) -> None:
        self._visit_for_loop(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self._visit_for_loop(node)

    def visit_While(self, node: ast.While) -> None:
        self.visit(node.test)
        self._visit_structural_block(node.body)
        if node.orelse:
            self.score += 1
            self._visit_nested_stmts(node.orelse)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is not None:
            self.visit(node.type)
        self._visit_structural_block(node.body)

    def visit_Match(self, node: ast.Match) -> None:
        self.visit(node.subject)
        self.score += 1 + self.nesting
        self.nesting += 1
        self.max_nesting = max(self.max_nesting, self.nesting)
        for case in node.cases:
            if case.guard is not None:
                self.visit(case.guard)
            for stmt in case.body:
                self.visit(stmt)
        self.nesting -= 1

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.score += 1 + self.nesting
        self.nesting += 1
        self.max_nesting = max(self.max_nesting, self.nesting)
        self.visit(node.test)
        self.visit(node.body)
        self.visit(node.orelse)
        self.nesting -= 1

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.score += 1
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id == self.root_name:
            self.score += 1
        self.generic_visit(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.nesting += 1
        self.visit(node.body)
        self.nesting -= 1

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_nested_stmts(node.body)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_nested_stmts(node.body)


def _strip_docstring_fast(stmts: Sequence[ast.stmt]) -> Sequence[ast.stmt]:
    has_doc = (
        bool(stmts)
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    )
    return stmts[1:] if has_doc else stmts


@jezz_callable
def strip_leading_docstring(
    stmts: Annotated[Sequence[ast.stmt], InstanceGuard(Sequence)],
) -> Annotated[Sequence[ast.stmt], InstanceGuard(Sequence)]:
    """Return ``stmts`` without a leading string-literal docstring statement, if present."""
    return _strip_docstring_fast(stmts)


def _count_local_statements(stmts: Sequence[ast.stmt]) -> int:
    """Count executable AST statements in ``stmts`` without descending into nested defs."""
    total, stack = 0, list[ast.AST](_strip_docstring_fast(stmts))
    nested = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    stmt_like = (ast.stmt, ast.ExceptHandler, ast.match_case)
    for _ in range(_MAX_AST_STATEMENT_WALK):
        if not stack:
            return total
        current = stack.pop()
        total += int(isinstance(current, ast.stmt))
        if not isinstance(current, nested):
            stack.extend(c for c in ast.iter_child_nodes(current) if isinstance(c, stmt_like))
    raise BudgetExceededError(f"Statement walk exceeded {_MAX_AST_STATEMENT_WALK} steps.")


def _count_params_fast(node: ast.FunctionDef | ast.AsyncFunctionDef, *, is_method: bool) -> int:
    positional = [*node.args.posonlyargs, *node.args.args]
    receiver_offset = int(is_method and bool(positional) and positional[0].arg in {"self", "cls"})
    extra = int(node.args.vararg is not None) + int(node.args.kwarg is not None)
    return (len(positional) - receiver_offset) + len(node.args.kwonlyargs) + extra


type _GFn = Annotated[
    ast.FunctionDef | ast.AsyncFunctionDef, InstanceGuard((ast.FunctionDef, ast.AsyncFunctionDef))
]


@jezz_callable
def count_non_receiver_parameters(node: _GFn, *, is_method: bool) -> NonNegativeInt:
    """Count callable parameters excluding ``self``/``cls`` receiver on class methods."""
    return _count_params_fast(node, is_method=is_method)


@icontract.ensure(lambda result: result.cognitive_complexity >= 0)
@jezz_callable
def compute_callable_metrics(
    node: _GFn, *, qualname: IdentifierStr = "<anonymous>", is_method: bool = False
) -> Annotated[CallableMetrics, InstanceGuard(CallableMetrics)]:
    """Compute Cognitive Complexity, nesting depth, parameter arity, and statement span."""
    visitor = _CognitiveComplexityVisitor(root_name=node.name)
    for stmt in _strip_docstring_fast(node.body):
        visitor.visit(stmt)
    name = (node.name if qualname == "<anonymous>" else qualname)[:256]
    p_cnt, s_cnt = _count_params_fast(node, is_method=is_method), _count_local_statements(node.body)
    return CallableMetrics.model_construct(
        qualname=name,
        line=max(1, node.lineno),
        cognitive_complexity=visitor.score,
        max_nesting_depth=visitor.max_nesting,
        parameter_count=p_cnt,
        statement_count=s_cnt,
    )


@dataclass(frozen=True)
class ContainerBindingSnapshot:
    """Immutable snapshot of statically folded string, dict, and sequence bindings."""

    str_vars: Mapping[str, str]
    dict_vars: Mapping[str, Mapping[str, ast.expr]]
    seq_vars: Mapping[str, tuple[ast.expr, ...]]


@dataclass
class _ContainerAccum:
    str_vars: dict[str, str]
    dict_vars: dict[str, dict[str, ast.expr]]
    seq_lists: dict[str, list[ast.expr]]
    ambiguous: set[str]


def _is_scalar_utf8(val: str) -> bool:
    return val.isascii() or not any(0xD800 <= ord(ch) <= 0xDFFF for ch in val)


def _eval_join_call(
    call: ast.Call, str_vars: Mapping[str, str], remaining_depth: int
) -> str | None:
    if (
        not isinstance(call.func, ast.Attribute)
        or call.func.attr != "join"
        or call.keywords
        or len(call.args) != 1
        or not isinstance(call.args[0], ast.List | ast.Tuple)
    ):
        return None
    d_next = remaining_depth - 1
    sep = _eval_const_str_bounded(call.func.value, str_vars, remaining_depth=d_next)
    items = [
        _eval_const_str_bounded(e, str_vars, remaining_depth=d_next) for e in call.args[0].elts[:64]
    ]
    if sep is None or any(i is None for i in items):
        return None
    return sep.join(i for i in items if i is not None)[:4096]


def _eval_fstring(
    node: ast.JoinedStr, str_vars: Mapping[str, str], remaining_depth: int
) -> str | None:
    parts: list[str] = []
    for val in node.values:
        if isinstance(val, ast.Constant) and isinstance(val.value, str):
            parts.append(val.value)
            continue
        is_plain = (
            isinstance(val, ast.FormattedValue) and val.format_spec is None and val.conversion < 0
        )
        if not is_plain or not isinstance(val, ast.FormattedValue):
            return None
        sub = _eval_const_str_bounded(val.value, str_vars, remaining_depth=remaining_depth - 1)
        if sub is None:
            return None
        parts.append(sub)
    return "".join(parts)[:4096]


def _eval_str_add(node: ast.BinOp, str_vars: Mapping[str, str], remaining_depth: int) -> str | None:
    if not isinstance(node.op, ast.Add):
        return None
    lhs = _eval_const_str_bounded(node.left, str_vars, remaining_depth=remaining_depth - 1)
    rhs = _eval_const_str_bounded(node.right, str_vars, remaining_depth=remaining_depth - 1)
    return (lhs + rhs)[:4096] if (lhs is not None and rhs is not None) else None


def _eval_const_str_bounded(
    expr: ast.expr | None,
    str_vars: Mapping[str, str],
    *,
    remaining_depth: int,
) -> str | None:
    if expr is None or remaining_depth <= 0:
        return None
    if isinstance(expr, ast.Constant):
        return (
            expr.value[:4096]
            if isinstance(expr.value, str) and _is_scalar_utf8(expr.value)
            else None
        )
    if isinstance(expr, ast.Name):
        return str_vars.get(expr.id)
    if isinstance(expr, ast.BinOp):
        return _eval_str_add(expr, str_vars, remaining_depth)
    if isinstance(expr, ast.JoinedStr):
        return _eval_fstring(expr, str_vars, remaining_depth)
    return _eval_join_call(expr, str_vars, remaining_depth) if isinstance(expr, ast.Call) else None


@jezz_callable
def eval_python_const_str(
    expr: Annotated[ast.expr | None, InstanceGuard((ast.expr, type(None)))],
    str_vars: Annotated[Mapping[IdentifierStr, BoundedText], InstanceGuard(Mapping)] = (
        MappingProxyType({})
    ),
) -> BoundedText | None:
    """Fold constant string literals, bound ``str_vars``, ``+`` concat, f-strings, and ``join``."""
    return _eval_const_str_bounded(expr, str_vars, remaining_depth=16)


def _extract_dict_literal(
    rhs: ast.Dict,
    dict_vars: Mapping[str, Mapping[str, ast.expr]],
) -> dict[str, ast.expr] | None:
    out: dict[str, ast.expr] = {}
    for k_node, v_node in zip(rhs.keys, rhs.values, strict=True):
        if k_node is None:
            if not (isinstance(v_node, ast.Name) and v_node.id in dict_vars):
                return None
            out.update(dict_vars[v_node.id])
            continue
        if not (
            isinstance(k_node, ast.Constant)
            and isinstance(k_node.value, str)
            and _is_scalar_utf8(k_node.value)
        ):
            return None
        out[k_node.value] = v_node
    return out


def _extract_dict_entries_raw(
    rhs: ast.expr, dict_vars: Mapping[str, Mapping[str, ast.expr]]
) -> dict[str, ast.expr] | None:
    if isinstance(rhs, ast.Dict):
        return _extract_dict_literal(rhs, dict_vars)
    if (
        isinstance(rhs, ast.Call)
        and isinstance(rhs.func, ast.Name)
        and rhs.func.id == "dict"
        and not rhs.args
    ):
        if any(kw.arg is None or not _is_scalar_utf8(kw.arg) for kw in rhs.keywords):
            return None
        return {kw.arg: kw.value for kw in rhs.keywords if kw.arg is not None}
    return None


@jezz_callable
def extract_dict_expr_entries(
    rhs: Annotated[ast.expr, InstanceGuard(ast.expr)],
    dict_vars: Annotated[
        Mapping[IdentifierStr, Mapping[str, ast.expr]], InstanceGuard(Mapping)
    ] = MappingProxyType({}),
) -> Annotated[dict[str, ast.expr] | None, InstanceGuard((dict, type(None)))]:
    """Extract string-keyed AST entries from ``{...}`` or ``dict(...)`` expressions."""
    return _extract_dict_entries_raw(rhs, dict_vars)


def _resolve_dict_source(
    expr: ast.expr, dict_vars: Mapping[str, Mapping[str, ast.expr]]
) -> dict[str, ast.expr] | None:
    return (
        dict(dict_vars[expr.id])
        if isinstance(expr, ast.Name) and expr.id in dict_vars
        else _extract_dict_entries_raw(expr, dict_vars)
    )


def _extract_list_or_tuple_elts(
    rhs: ast.List | ast.Tuple, seq_lists: Mapping[str, Sequence[ast.expr]]
) -> list[ast.expr]:
    out: list[ast.expr] = []
    for elt in rhs.elts[:64]:
        if not isinstance(elt, ast.Starred):
            out.append(elt)
        elif isinstance(elt.value, ast.Name) and elt.value.id in seq_lists:
            out.extend(seq_lists[elt.value.id][:64])
        else:
            out.append(elt if isinstance(elt.value, ast.Name) else ast.Name("__dyn__", ast.Load()))
    return out[:64]


def _extract_seq_ctor_call(
    call: ast.Call, seq_lists: Mapping[str, Sequence[ast.expr]], remaining_depth: int
) -> list[ast.expr] | None:
    if not (
        isinstance(call.func, ast.Name) and call.func.id in {"list", "tuple"} and not call.keywords
    ):
        return None
    if not call.args:
        return []
    return (
        _extract_seq_expr_elts(call.args[0], seq_lists, remaining_depth=remaining_depth - 1)
        if len(call.args) == 1
        else None
    )


def _extract_seq_expr_elts(
    rhs: ast.expr,
    seq_lists: Mapping[str, Sequence[ast.expr]],
    *,
    remaining_depth: int = 8,
) -> list[ast.expr] | None:
    if remaining_depth <= 0:
        return None
    if isinstance(rhs, ast.List | ast.Tuple):
        return _extract_list_or_tuple_elts(rhs, seq_lists)
    if isinstance(rhs, ast.Name):
        return list(seq_lists[rhs.id][:64]) if rhs.id in seq_lists else None
    if isinstance(rhs, ast.Call):
        return _extract_seq_ctor_call(rhs, seq_lists, remaining_depth)
    if isinstance(rhs, ast.BinOp) and isinstance(rhs.op, ast.Add):
        left = _extract_seq_expr_elts(rhs.left, seq_lists, remaining_depth=remaining_depth - 1)
        right = _extract_seq_expr_elts(rhs.right, seq_lists, remaining_depth=remaining_depth - 1)
        return [*left, *right][:64] if (left is not None and right is not None) else None
    return None


def _invalidate_binding(lhs: str, acc: _ContainerAccum) -> None:
    acc.str_vars.pop(lhs, None)
    acc.dict_vars.pop(lhs, None)
    acc.seq_lists.pop(lhs, None)
    acc.ambiguous.add(lhs)


def _store_or_invalidate_str(lhs: str, val: str, acc: _ContainerAccum) -> None:
    if not _is_scalar_utf8(val) or (lhs in acc.str_vars and acc.str_vars[lhs] != val):
        _invalidate_binding(lhs, acc)
    else:
        acc.str_vars[lhs] = val[:4096]


def _invalidate_with_peers(
    lhs: str, acc: _ContainerAccum, peers: Mapping[str, set[str]] = MappingProxyType({})
) -> None:
    for tgt in (lhs, *peers.get(lhs, ())):
        _invalidate_binding(tgt, acc)


def _extract_assign_rebinds(node: ast.AST) -> list[tuple[str, ast.expr]]:
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
        return [(node.target.id, node.value)]
    if not isinstance(node, ast.Assign):
        return []
    out = [(t.id, node.value) for t in node.targets if isinstance(t, ast.Name)]
    for tgt in node.targets:
        if (
            isinstance(tgt, ast.Tuple | ast.List)
            and isinstance(node.value, ast.Tuple | ast.List)
            and len(tgt.elts) == len(node.value.elts)
        ):
            out.extend(
                (lhs.id, rhs)
                for lhs, rhs in zip(tgt.elts, node.value.elts, strict=True)
                if isinstance(lhs, ast.Name)
            )
    return out


def _record_container_init(lhs: str, rhs: ast.expr, acc: _ContainerAccum) -> None:
    if lhs in acc.ambiguous or not (1 <= len(lhs) <= 256):
        return
    if (folded := _eval_const_str_bounded(rhs, acc.str_vars, remaining_depth=16)) is not None:
        _store_or_invalidate_str(lhs, folded, acc)
        return
    if (seq_elts := _extract_seq_expr_elts(rhs, acc.seq_lists)) is not None:
        if lhs in acc.seq_lists:
            _invalidate_binding(lhs, acc)
        else:
            acc.seq_lists[lhs] = seq_elts
        return
    if (d_entries := _extract_dict_entries_raw(rhs, acc.dict_vars)) is not None:
        if lhs in acc.dict_vars:
            _invalidate_binding(lhs, acc)
        else:
            acc.dict_vars[lhs] = d_entries
        return
    if lhs in acc.str_vars or lhs in acc.dict_vars or lhs in acc.seq_lists:
        _invalidate_binding(lhs, acc)


def _try_dict_key_assign(
    node: ast.AST, acc: _ContainerAccum, peers: Mapping[str, set[str]]
) -> int | None:
    if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
        return None
    tgt = node.targets[0]
    if not (isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name)):
        return None
    name = tgt.value.id
    key = _eval_const_str_bounded(tgt.slice, acc.str_vars, remaining_depth=8)
    if name not in acc.dict_vars or key is None or peers.get(name):
        return None
    cur = acc.dict_vars[name]
    if key in cur and ast.dump(cur[key]) != ast.dump(node.value):
        _invalidate_with_peers(name, acc, peers)
    else:
        cur[key] = node.value
    return id(tgt)


def _apply_aug_mutation(
    node: ast.AugAssign, acc: _ContainerAccum, peers: Mapping[str, set[str]]
) -> None:
    if not isinstance(node.target, ast.Name):
        return
    name = node.target.id
    for peer in peers.get(name, ()):
        _invalidate_binding(peer, acc)
    if isinstance(node.op, ast.Add) and name in acc.seq_lists:
        elts = _extract_seq_expr_elts(node.value, acc.seq_lists)
        extra = elts if elts is not None else [ast.Name(id="__dyn__", ctx=ast.Load())]
        acc.seq_lists[name] = [*acc.seq_lists[name], *extra][:64]
        return
    if isinstance(node.op, ast.BitOr) and name in acc.dict_vars:
        sub_d = _resolve_dict_source(node.value, acc.dict_vars)
        if sub_d is not None:
            acc.dict_vars[name].update(sub_d)
            return
    _invalidate_with_peers(name, acc, peers)


def _eval_const_int(expr: ast.expr) -> int | None:
    if isinstance(expr, ast.Constant) and type(expr.value) is int:
        return expr.value
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.USub):
        op = expr.operand
        return -op.value if isinstance(op, ast.Constant) and type(op.value) is int else None
    return None


def _apply_seq_method(name: str, attr: str, call: ast.Call, acc: _ContainerAccum) -> None:
    if attr == "append" and len(call.args) == 1 and not call.keywords:
        acc.seq_lists[name] = [*acc.seq_lists[name], call.args[0]][:64]
        return
    if attr == "extend" and len(call.args) == 1 and not call.keywords:
        elts = _extract_seq_expr_elts(call.args[0], acc.seq_lists)
        extra = elts if elts is not None else [ast.Name(id="__dyn__", ctx=ast.Load())]
        acc.seq_lists[name] = [*acc.seq_lists[name], *extra][:64]
        return
    if attr == "insert" and len(call.args) == 2 and not call.keywords:
        cur = acc.seq_lists[name]
        idx_val = _eval_const_int(call.args[0])
        if idx_val is None:
            acc.seq_lists[name] = [ast.Name(id="__dyn__", ctx=ast.Load()), *cur][:64]
            return
        pos = max(0, len(cur) + idx_val) if idx_val < 0 else min(len(cur), idx_val)
        acc.seq_lists[name] = [*cur[:pos], call.args[1], *cur[pos:]][:64]
        return
    if attr in {"clear", "pop", "remove", "reverse", "sort", "__setitem__", "__delitem__"}:
        _invalidate_binding(name, acc)


def _apply_dict_method(name: str, attr: str, call: ast.Call, acc: _ContainerAccum) -> None:
    can_merge = (
        attr == "update" and len(call.args) <= 1 and all(kw.arg is not None for kw in call.keywords)
    )
    merged = (
        (_resolve_dict_source(call.args[0], acc.dict_vars) if call.args else {})
        if can_merge
        else None
    )
    if merged is not None:
        acc.dict_vars[name].update(merged)
        acc.dict_vars[name].update({kw.arg: kw.value for kw in call.keywords if kw.arg is not None})
        return
    if attr in {"update", "setdefault", "pop", "popitem", "clear", "__setitem__", "__delitem__"}:
        _invalidate_binding(name, acc)


def _apply_call_mutation(
    call: ast.Call, acc: _ContainerAccum, peers: Mapping[str, set[str]]
) -> None:
    if not (isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)):
        return
    name, attr = call.func.value.id, call.func.attr
    if name in {"list", "dict"} and call.args and isinstance(call.args[0], ast.Name):
        _invalidate_with_peers(call.args[0].id, acc, peers)
        return
    if name in acc.seq_lists or name in acc.dict_vars:
        for peer in peers.get(name, ()):
            _invalidate_binding(peer, acc)
        if name in acc.seq_lists:
            _apply_seq_method(name, attr, call, acc)
        else:
            _apply_dict_method(name, attr, call, acc)


def _extract_scope_param_names(scope_root: ast.AST) -> set[str]:
    if not isinstance(scope_root, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
        return set()
    fn_args = scope_root.args
    names = {a.arg for a in [*fn_args.posonlyargs, *fn_args.args, *fn_args.kwonlyargs]}
    names.update(a.arg for a in (fn_args.vararg, fn_args.kwarg) if a is not None)
    return names


def _collect_mutated_or_rebound(
    nodes: Sequence[ast.AST], *, include_aug_assign: bool
) -> frozenset[str]:
    aug_ids = (
        set()
        if include_aug_assign
        else {id(n.target) for n in nodes if isinstance(n, ast.AugAssign)}
    )
    counts: dict[str, int] = {}
    mut = _extract_scope_param_names(nodes[0]) if nodes else set()
    exc_match = (ast.ExceptHandler, ast.MatchAs)
    glob_types = (ast.Global, ast.Nonlocal)
    for n in nodes:
        if isinstance(n, ast.Name):
            if not isinstance(n.ctx, ast.Load) and id(n) not in aug_ids:
                counts[n.id] = counts.get(n.id, 0) + 1
            continue
        if isinstance(n, ast.Lambda):
            mut.update(_extract_scope_param_names(n))
        elif isinstance(n, exc_match) and n.name:
            mut.add(n.name)
        if isinstance(n, glob_types):
            mut.update(n.names)
    mut.update(k for k, c in counts.items() if c > 1)
    return frozenset(mut)


def _collect_str_pass(pairs: Sequence[tuple[str, ast.expr]], acc: _ContainerAccum) -> None:
    for _ in range(3):
        for lhs, rhs in pairs:
            if lhs in acc.ambiguous or not (1 <= len(lhs) <= 256):
                continue
            val = _eval_const_str_bounded(rhs, acc.str_vars, remaining_depth=16)
            if val is not None:
                _store_or_invalidate_str(lhs, val, acc)
                continue
            if lhs in acc.str_vars and not isinstance(rhs, ast.Name):
                _invalidate_binding(lhs, acc)


def _step_container_rebind(lhs: str, src_name: str, acc: _ContainerAccum) -> None:
    if lhs in acc.ambiguous or not (1 <= len(lhs) <= 256):
        return
    if src_name in acc.str_vars and lhs not in acc.str_vars:
        acc.str_vars[lhs] = acc.str_vars[src_name]
        return
    if src_name in acc.dict_vars and lhs not in acc.dict_vars:
        acc.dict_vars[lhs] = dict(acc.dict_vars[src_name])
        return
    if src_name in acc.seq_lists and lhs not in acc.seq_lists:
        acc.seq_lists[lhs] = list(acc.seq_lists[src_name])
        return
    if lhs in acc.str_vars or lhs in acc.dict_vars or lhs in acc.seq_lists:
        _invalidate_binding(lhs, acc)


def _build_rebind_peers(
    pairs: Sequence[tuple[str, ast.expr]],
) -> tuple[list[tuple[str, str]], dict[str, set[str]]]:
    rebinds: list[tuple[str, str]] = []
    peers: dict[str, set[str]] = {}
    for lhs, rhs in pairs:
        if isinstance(rhs, ast.Name):
            rebinds.append((lhs, rhs.id))
            peers.setdefault(lhs, set()).add(rhs.id)
            peers.setdefault(rhs.id, set()).add(lhs)
    return rebinds, peers


def _step_container_node(
    node: ast.AST, acc: _ContainerAccum, peers: Mapping[str, set[str]], handled_subs: set[int]
) -> None:
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        for lhs, rhs in _extract_assign_rebinds(node):
            if not isinstance(rhs, ast.Name):
                _record_container_init(lhs, rhs, acc)
        if (dict_sub := _try_dict_key_assign(node, acc, peers)) is not None:
            handled_subs.add(dict_sub)
        return
    if isinstance(node, ast.Call):
        _apply_call_mutation(node, acc, peers)
        return
    if isinstance(node, ast.AugAssign):
        _apply_aug_mutation(node, acc, peers)
        return
    if (
        isinstance(node, ast.Subscript)
        and not isinstance(node.ctx, ast.Load)
        and id(node) not in handled_subs
        and isinstance(node.value, ast.Name)
    ):
        _invalidate_with_peers(node.value.id, acc, peers)


def _collect_container_from_acc(
    nodes: Sequence[ast.AST], acc: _ContainerAccum
) -> ContainerBindingSnapshot:
    for k in _collect_mutated_or_rebound(nodes, include_aug_assign=False):
        _invalidate_binding(k, acc)
    assign_types = (ast.Assign, ast.AnnAssign)
    pairs = [p for n in nodes if isinstance(n, assign_types) for p in _extract_assign_rebinds(n)]
    _collect_str_pass(pairs, acc)
    rebinds, peers = _build_rebind_peers(pairs)
    handled_subs: set[int] = set()
    step_types = (ast.Assign, ast.AnnAssign, ast.Subscript, ast.AugAssign, ast.Call)
    for node in nodes:
        if isinstance(node, step_types):
            _step_container_node(node, acc, peers, handled_subs)
    for _ in range(3):
        for lhs, src_name in rebinds:
            _step_container_rebind(lhs, src_name, acc)
    mp = MappingProxyType
    return ContainerBindingSnapshot(
        mp(acc.str_vars),
        mp({k: mp(v) for k, v in acc.dict_vars.items()}),
        mp({k: tuple(v) for k, v in acc.seq_lists.items()}),
    )


type _GuardedSnap = Annotated[ContainerBindingSnapshot, InstanceGuard(ContainerBindingSnapshot)]


@jezz_callable
def collect_python_container_bindings(
    nodes: Annotated[Sequence[ast.AST], InstanceGuard(Sequence)],
) -> _GuardedSnap:
    """Fold constant string, mutated dict, and mutated sequence bindings across ``nodes``."""
    return _collect_container_from_acc(nodes, _ContainerAccum({}, {}, {}, set()))


def _collect_local_shadowed_raw(scope_root: ast.AST, scope_nodes: Sequence[ast.AST]) -> set[str]:
    shadowed = _extract_scope_param_names(scope_root)
    store_del = (ast.Store, ast.Del)
    exc_match, glob_t, imp_t = (
        (ast.ExceptHandler, ast.MatchAs),
        (ast.Global, ast.Nonlocal),
        (ast.Import, ast.ImportFrom),
    )
    for node in scope_nodes:
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, store_del):
                shadowed.add(node.id)
            continue
        if isinstance(node, imp_t):
            shadowed.update(
                it.asname or it.name.partition(".")[0] for it in node.names if it.name != "*"
            )
            continue
        if isinstance(node, ast.Lambda):
            shadowed.update(_extract_scope_param_names(node))
        elif isinstance(node, exc_match) and node.name:
            shadowed.add(node.name)
        if isinstance(node, glob_t):
            shadowed.update(node.names)
    return shadowed


@jezz_callable
def collect_local_shadowed_names(
    scope_root: Annotated[ast.AST, InstanceGuard(ast.AST)],
    scope_nodes: Annotated[Sequence[ast.AST], InstanceGuard(Sequence)],
) -> Annotated[set[str], InstanceGuard(set)]:
    """Return local identifier names bound, imported, or parameterized inside ``scope_nodes``."""
    return _collect_local_shadowed_raw(scope_root, scope_nodes)


@jezz_callable
def iter_python_scope_nodes(
    root: Annotated[ast.AST, InstanceGuard(ast.AST)],
) -> Annotated[tuple[ast.AST, ...], InstanceGuard(tuple)]:
    """Return AST nodes in ``root`` without descending into nested function definitions."""
    stack, out = [root], list[ast.AST]()
    fn_types = (ast.FunctionDef, ast.AsyncFunctionDef)
    budget = LoopBudget(max_steps=200_000)
    while stack:
        budget.tick()
        curr = stack.pop()
        out.append(curr)
        if curr is not root and isinstance(curr, fn_types):
            continue
        children = list(ast.iter_child_nodes(curr))
        children.reverse()
        stack.extend(children)
    return tuple(out)


@jezz_callable
def merge_scoped_container_bindings(
    outer: _GuardedSnap,
    scope_root: Annotated[ast.AST, InstanceGuard(ast.AST)],
    scope_nodes: Annotated[Sequence[ast.AST], InstanceGuard(Sequence)],
    *,
    shadowed: Annotated[set[str] | None, InstanceGuard((set, type(None)))] = None,
) -> _GuardedSnap:
    """Fold ``scope_nodes`` bindings over unshadowed ``outer`` module constants."""
    sh = _collect_local_shadowed_raw(scope_root, scope_nodes) if shadowed is None else shadowed
    acc = _ContainerAccum(
        str_vars={k: v for k, v in outer.str_vars.items() if k not in sh},
        dict_vars={k: dict(v) for k, v in outer.dict_vars.items() if k not in sh},
        seq_lists={k: list(v) for k, v in outer.seq_vars.items() if k not in sh},
        ambiguous=set(),
    )
    return _collect_container_from_acc(scope_nodes, acc)


@jezz_callable
def subst_python_seq_elt(
    elt: Annotated[ast.expr, InstanceGuard(ast.expr)],
    param_subst: Annotated[Mapping[str, ast.expr], InstanceGuard(Mapping)],
) -> Annotated[ast.expr, InstanceGuard(ast.expr)]:
    """Substitute formal parameter references inside a sequence literal element."""
    if (
        isinstance(elt, ast.Starred)
        and isinstance(elt.value, ast.Name)
        and elt.value.id in param_subst
    ):
        return ast.Starred(value=param_subst[elt.value.id], ctx=ast.Load())
    return param_subst[elt.id] if isinstance(elt, ast.Name) and elt.id in param_subst else elt


@jezz_callable
def non_self_param_names(
    fn_node: _GFn, *, is_method: bool = False
) -> Annotated[tuple[str, ...], InstanceGuard(tuple)]:
    """Return positional parameter names of ``fn_node`` excluding leading ``self``/``cls``."""
    raw = [a.arg for a in [*fn_node.args.posonlyargs, *fn_node.args.args]]
    return tuple(raw[1:] if (is_method and raw and raw[0] in {"self", "cls"}) else raw)


@jezz_callable
def matches_private_py_call(
    call: Annotated[ast.Call, InstanceGuard(ast.Call)],
    fn_name: IdentifierStr,
    *,
    is_method: bool = False,
) -> bool:
    """Return True iff ``call`` directly invokes private function or ``self`` method ``fn_name``."""
    if not is_method:
        return isinstance(call.func, ast.Name) and call.func.id == fn_name
    return (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
        and call.func.attr == fn_name
    )


def _collect_assign_non_name_ids(assign_node: ast.Assign, mut: set[str]) -> None:
    for t in assign_node.targets:
        for elt in t.elts if isinstance(t, ast.Tuple | ast.List) else (t,):
            if not isinstance(elt, ast.Name):
                mut.update(sub.id for sub in ast.walk(elt) if isinstance(sub, ast.Name))


def _collect_mutated_names_raw(nodes: Sequence[ast.AST]) -> frozenset[str]:
    mut = set(_collect_mutated_or_rebound(nodes, include_aug_assign=True))
    for n in nodes:
        if isinstance(n, ast.Assign):
            _collect_assign_non_name_ids(n, mut)
    return frozenset(mut)


@jezz_callable
def collect_python_mutated_names(
    nodes: Annotated[Sequence[ast.AST], InstanceGuard(Sequence)],
) -> Annotated[frozenset[str], InstanceGuard(frozenset)]:
    """Return local identifier names mutated or reassigned more than once in ``nodes``."""
    return _collect_mutated_names_raw(nodes)


def _record_call_assign_tgt(
    tgt: ast.expr, call: ast.Call, mut: frozenset[str], out: dict[str, tuple[ast.Call, int | None]]
) -> None:
    if isinstance(tgt, ast.Name) and tgt.id not in mut:
        out[tgt.id] = (call, None)
    elif isinstance(tgt, ast.Tuple):
        for i, e in enumerate(tgt.elts):
            if isinstance(e, ast.Name) and e.id not in mut:
                out[e.id] = (call, i)


type _GOptFrozenset = Annotated[frozenset[str] | None, InstanceGuard((frozenset, type(None)))]


@jezz_callable
def collect_python_call_assigns(
    scope_nodes: Annotated[Sequence[ast.AST], InstanceGuard(Sequence)],
    *,
    mutated: _GOptFrozenset = None,
) -> Annotated[Mapping[str, tuple[ast.Call, int | None]], InstanceGuard(Mapping)]:
    """Map single-assignment local identifiers to their RHS ``(ast.Call, tuple_index)``."""
    eff_mut = _collect_mutated_names_raw(scope_nodes) if mutated is None else mutated
    out: dict[str, tuple[ast.Call, int | None]] = {}
    for n in scope_nodes:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.value, ast.Call):
            _record_call_assign_tgt(n.targets[0], n.value, eff_mut, out)
    return MappingProxyType(out)


def _words(spec: str) -> frozenset[str]:
    return frozenset(spec.split())


TRACKED_BARE_BUILTINS: Final[frozenset[str]] = _words(
    "__builtins__ __import__ breakpoint compile delattr eval exec getattr globals "
    "open print setattr vars"
)
TRACKED_MODULE_ROOTS: Final[frozenset[str]] = _words(
    "_ctypes _pickle asyncio bdb builtins cProfile cffi cloudpickle code codeop contextlib "
    "ctypes dill doctest functools httpx icontract importlib io json jsonpickle marshal "
    "operator os pdb pickle profile pty pydantic re requests runpy shelve shutil socket "
    "subprocess sys tempfile tenacity timeit urllib yaml"
)
DANGEROUS_DYNAMIC_ATTR_MODULES: Final[frozenset[str]] = _words(
    "os subprocess builtins __builtins__ pickle _pickle marshal runpy shelve pty code "
    "codeop ctypes _ctypes cffi timeit bdb pdb cProfile profile dill cloudpickle "
    "jsonpickle yaml asyncio importlib.import_module import_module __import__ "
    "__dynamic_sys_module__"
)
