"""Stage 2 (jezz#16): Two-phase modular callee summaries and polyglot frozen record projection."""

import textwrap
from collections.abc import Sequence
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.codes import (
    ContractObligation,
    ContractProofStatus,
    InspectedUnit,
    SupportedLanguage,
    SymbolicVar,
    discharge_obligation,
    discover_workspace_units,
    parse_go_unit,
    parse_rust_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_workspace_contracts,
)
from jezz.codes.smt import (
    SmtAssert,
    SmtAssume,
    SmtBinary,
    SmtBinaryOp,
    SmtBranch,
    SmtConstBool,
    SmtConstInt,
    SmtReturn,
    SmtSort,
    SmtVar,
)
from jezz.guards import ContainedPath

REPO_ROOT = Path(__file__).resolve().parents[1]


def _status_map(units: Sequence[InspectedUnit]) -> dict[str, ContractProofStatus]:
    rep = prove_workspace_contracts(units)
    return {item.symbol: item.status for item in rep.results}


def test_modular_callee_summary_soundness_and_anti_bootstrapping() -> None:
    """INV-016001: Cross-module Python summaries require PROVED_DEDUCTIVE, entailment, and DAG."""
    leaf_u = parse_source_unit(
        "src/svc/math_leaf.py",
        textwrap.dedent(
            """\
            import icontract

            @icontract.require(lambda lo, hi: lo <= hi)
            @icontract.ensure(lambda lo, hi, result: lo <= result <= hi)
            def clamp_band(x: int, lo: int, hi: int) -> int:
                if x < lo:
                    return lo
                if x > hi:
                    return hi
                return x

            @icontract.ensure(lambda result: result >= 100)
            def opaque_loop_leaf(x: int) -> int:
                acc = 100
                for step in (1, 2):
                    acc += step
                return acc
            """
        ),
    )
    caller_u = parse_source_unit(
        "src/svc/caller.py",
        textwrap.dedent(
            """\
            import icontract
            from svc.math_leaf import clamp_band, opaque_loop_leaf

            @icontract.ensure(lambda result: 10 <= result <= 100)
            def bounded_ticket_fee(raw: int) -> int:
                clamped = clamp_band(raw, 10, 100)
                return clamped

            @icontract.ensure(lambda lo, hi, result: lo <= result <= hi)
            def unentailed_band_caller(raw: int, lo: int, hi: int) -> int:
                return clamp_band(raw, lo, hi)

            @icontract.ensure(lambda result: result >= 50)
            def caller_of_opaque(raw: int) -> int:
                return opaque_loop_leaf(raw)

            @icontract.ensure(lambda result: result > 0)
            def mutual_ping(x: int) -> int:
                return mutual_pong(x)

            @icontract.ensure(lambda result: result > 0)
            def mutual_pong(x: int) -> int:
                return mutual_ping(x)
            """
        ),
    )
    verdicts = _status_map((leaf_u, caller_u))
    assert verdicts["clamp_band"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["bounded_ticket_fee"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["unentailed_band_caller"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["opaque_loop_leaf"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["caller_of_opaque"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["mutual_ping"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["mutual_pong"] == ContractProofStatus.UNPROVED_OPAQUE


def test_polyglot_modular_summaries_across_ts_rust_and_go() -> None:
    """INV-016001: TypeScript, Rust, and Go call sites inline proved summaries iff entailed."""
    ts_leaf = parse_typescript_unit(
        "src/fee_leaf.ts",
        textwrap.dedent(
            """\
            // @requires: amount >= 0
            // @ensures: result >= 0 && result <= amount
            export function capFee(amount: number): number {
              if (amount > 50) {
                return 50;
              }
              return amount;
            }
            """
        ),
    )
    ts_caller = parse_typescript_unit(
        "src/checkout.ts",
        textwrap.dedent(
            """\
            import { capFee } from "./fee_leaf";

            // @requires: subtotal >= 0
            // @ensures: result >= 0 && result <= subtotal
            export function netDiscount(subtotal: number): number {
              const disc = capFee(subtotal);
              return disc;
            }

            // @ensures: result >= 0
            export function unentailedDiscount(subtotal: number): number {
              return capFee(subtotal);
            }
            """
        ),
    )
    rs_leaf = parse_rust_unit(
        "src/bounds.rs",
        textwrap.dedent(
            """\
            // @requires: x >= 0
            // @ensures: result >= 10 && result <= 100
            pub fn clamp_tier(x: i32) -> i32 {
                if x < 10 {
                    return 10;
                }
                if x > 100 {
                    return 100;
                }
                x
            }
            """
        ),
    )
    rs_caller = parse_rust_unit(
        "src/pricing.rs",
        textwrap.dedent(
            """\
            // @requires: score >= 5
            // @ensures: result >= 10
            pub fn apply_tier(score: i32) -> i32 {
                let tier = clamp_tier(score);
                tier
            }

            // @ensures: result >= 10
            pub fn unentailed_tier(score: i32) -> i32 {
                clamp_tier(score)
            }
            """
        ),
    )
    go_leaf = parse_go_unit(
        "pkg/limits.go",
        textwrap.dedent(
            """\
            package pkg

            // @requires: x >= 0
            // @ensures: result >= 1 && result <= 10
            func ClampScore(x int) int {
                if x < 1 {
                    return 1
                }
                if x > 10 {
                    return 10
                }
                return x
            }
            """
        ),
    )
    go_caller = parse_go_unit(
        "pkg/quote.go",
        textwrap.dedent(
            """\
            package pkg

            // @requires: raw >= 0
            // @ensures: result >= 1
            func NormalizeQuote(raw int) int {
                q := ClampScore(raw)
                return q
            }

            // @ensures: result >= 1
            func UnentailedQuote(raw int) int {
                return ClampScore(raw)
            }
            """
        ),
    )
    verdicts = _status_map((ts_leaf, ts_caller, rs_leaf, rs_caller, go_leaf, go_caller))
    assert verdicts["capFee"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["netDiscount"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["unentailedDiscount"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["clamp_tier"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["apply_tier"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["unentailed_tier"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["ClampScore"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["NormalizeQuote"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["UnentailedQuote"] == ContractProofStatus.UNPROVED_OPAQUE


def test_weak_summary_witness_filter_and_global_assert_safety() -> None:
    """INV-016002: Weak callee summaries avoid false counterexamples; global SmtAssert holds."""
    leaf_u = parse_source_unit(
        "src/weak/leaf.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import NonNegativeInt

            @icontract.ensure(lambda result: result >= 0)
            def add_ten_weak(x: NonNegativeInt) -> int:
                if x == 0:
                    return 10
                return x + 10
            """
        ),
    )
    callers_u = parse_source_unit(
        "src/weak/callers.py",
        textwrap.dedent(
            """\
            import icontract
            from jezz.guards import NonNegativeInt
            from weak.leaf import add_ten_weak

            @icontract.ensure(lambda result: result >= 10)
            def true_goal_under_weak_summary(x: NonNegativeInt) -> int:
                y = add_ten_weak(x)
                return y

            @icontract.ensure(lambda result: result >= 50)
            def genuinely_buggy_caller(x: NonNegativeInt) -> int:
                y = add_ten_weak(x)
                return y
            """
        ),
    )
    rep = prove_workspace_contracts((leaf_u, callers_u))
    by_sym = {r.symbol: r for r in rep.results}
    assert by_sym["add_ten_weak"].status == ContractProofStatus.PROVED_DEDUCTIVE
    assert by_sym["true_goal_under_weak_summary"].status == ContractProofStatus.UNPROVED_OPAQUE
    assert by_sym["genuinely_buggy_caller"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert int(by_sym["genuinely_buggy_caller"].counterexample["x"]) < 40

    x_var = SmtVar(name="x", sort=SmtSort.INT)
    r_var = SmtVar(name="result", sort=SmtSort.INT)
    zero = SmtConstInt(value=0)
    masked_assert_ob = ContractObligation(
        obligation_id="ir_test::masked_assert",
        file_path="ir_test.py",
        line=1,
        language=SupportedLanguage.PYTHON,
        symbol="masked_assert",
        variables=(
            SymbolicVar(name="x", sort=SmtSort.INT),
            SymbolicVar(name="result", sort=SmtSort.INT),
        ),
        preconditions=(SmtBinary(op=SmtBinaryOp.GE, left=x_var, right=zero),),
        postconditions=(SmtBinary(op=SmtBinaryOp.GT, left=r_var, right=zero),),
        assertion_count=1,
        body_stmts=(
            SmtAssert(cond=SmtBinary(op=SmtBinaryOp.GT, left=x_var, right=zero)),
            SmtBranch(
                cond=SmtBinary(op=SmtBinaryOp.EQ, left=x_var, right=zero),
                then_body=(SmtAssume(cond=SmtConstBool(value=False)),),
                else_body=(SmtReturn(value=x_var),),
            ),
        ),
    )
    res = discharge_obligation(masked_assert_ob)
    assert res.status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert res.counterexample["x"] == "0"


def _check_python_closed_and_mutable_records() -> None:
    models_u = parse_source_unit(
        "src/rec/models.py",
        textwrap.dedent(
            """\
            from dataclasses import dataclass
            from typing import Annotated, NamedTuple, Self
            from pydantic import BaseModel, ConfigDict, Field, model_validator

            type PositiveScore = Annotated[int, Field(ge=1, le=100)]

            class FrozenBase(BaseModel):
                model_config = ConfigDict(frozen=True)

            class InnerBand(FrozenBase):
                floor: PositiveScore
                ceiling: PositiveScore

                @model_validator(mode="after")
                def _check_order(self) -> Self:
                    if self.floor > self.ceiling:
                        raise ValueError("floor exceeds ceiling")
                    return self

            class OuterPolicy(FrozenBase):
                band: InnerBand
                weight: PositiveScore

            @dataclass(frozen=True)
            class FrozenQuota:
                limit: PositiveScore

            class PairTuple(NamedTuple):
                lo: PositiveScore
                hi: PositiveScore

            class MutableModel(BaseModel):
                score: PositiveScore

            @dataclass
            class MutableQuota:
                limit: PositiveScore
            """
        ),
    )
    ops_u = parse_source_unit(
        "src/rec/ops.py",
        textwrap.dedent(
            """\
            import icontract
            from rec.models import (
                FrozenQuota,
                InnerBand,
                MutableModel,
                MutableQuota,
                OuterPolicy,
                PairTuple,
            )

            @icontract.ensure(lambda result: result >= 2)
            def sum_nested_frozen(policy: OuterPolicy) -> int:
                local_q = FrozenQuota(limit=policy.weight)
                return policy.band.floor + local_q.limit

            @icontract.ensure(lambda result: result >= 2)
            def sum_named_tuple(pair: PairTuple) -> int:
                return pair.lo + pair.hi

            @icontract.ensure(lambda result: result >= 1)
            def reject_mutable_basemodel(m: MutableModel) -> int:
                return m.score

            @icontract.ensure(lambda result: result >= 1)
            def reject_mutable_dataclass(q: MutableQuota) -> int:
                return q.limit

            @icontract.ensure(lambda result: result >= 1)
            def read_band(b: InnerBand) -> int:
                return b.floor
            """
        ),
    )
    verdicts = _status_map((models_u, ops_u))
    assert verdicts["InnerBand._check_order"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["sum_nested_frozen"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["sum_named_tuple"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["read_band"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["reject_mutable_basemodel"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["reject_mutable_dataclass"] == ContractProofStatus.UNPROVED_OPAQUE


def _check_ts_rust_go_closed_and_mutable_records() -> None:
    ts_u = parse_typescript_unit(
        "src/records.ts",
        textwrap.dedent(
            """\
            import { z } from "zod";

            export const ReadonlyFeeSchema = z.object({
              minFee: z.number().int().min(5),
              maxFee: z.number().int().min(10),
            }).readonly();
            export type ReadonlyFee = z.infer<typeof ReadonlyFeeSchema>;

            export const MutableFeeSchema = z.object({
              minFee: z.number().int().min(5),
            });
            export type MutableFee = z.infer<typeof MutableFeeSchema>;

            export interface ReadonlyTier {
              readonly floor: number;
              readonly bonus: number;
            }

            export interface HalfMutableTier {
              readonly floor: number;
              bonus: number;
            }

            // @ensures: result >= 15
            export function totalReadonlyZod(cfg: ReadonlyFee): number {
              return cfg.minFee + cfg.maxFee;
            }

            // @requires: t.floor >= 1 && t.bonus >= 2
            // @ensures: result >= 3
            export function totalReadonlyIface(t: ReadonlyTier): number {
              return t.floor + t.bonus;
            }

            // @ensures: result >= 5
            export function rejectMutableZod(cfg: MutableFee): number {
              return cfg.minFee;
            }

            // @requires: t.floor >= 1
            // @ensures: result >= 1
            export function rejectHalfMutableIface(t: HalfMutableTier): number {
              return t.floor;
            }
            """
        ),
    )
    rs_u = parse_rust_unit(
        "src/records.rs",
        textwrap.dedent(
            """\
            use std::cell::Cell;

            pub struct Limits {
                pub floor: u32,
                pub bonus: u32,
            }

            pub struct CellLimits {
                pub floor: Cell<u32>,
            }

            // @requires: lim.floor <= 1000 && lim.bonus <= 1000
            // @ensures: result >= 0
            pub fn sum_shared_limits(lim: &Limits) -> u32 {
                lim.floor + lim.bonus
            }

            // @requires: lim.floor <= 1000 && lim.bonus <= 1000
            // @ensures: result >= 0
            pub fn sum_owned_limits(lim: Limits) -> u32 {
                lim.floor + lim.bonus
            }

            // @ensures: result >= 0
            pub fn reject_mut_binding(mut lim: Limits) -> u32 {
                lim.floor = 1;
                lim.floor
            }

            // @ensures: result >= 0
            pub fn reject_mut_ref(lim: &mut Limits) -> u32 {
                lim.floor
            }

            // @ensures: result >= 0
            pub fn reject_cell_struct(lim: &CellLimits) -> u32 {
                0
            }
            """
        ),
    )
    go_u = parse_go_unit(
        "pkg/records.go",
        textwrap.dedent(
            """\
            package pkg

            type Quota struct {
                Floor uint32
                Bonus uint32
            }

            // @requires: q.Floor <= 1000 && q.Bonus <= 1000
            // @ensures: result >= 0
            func SumValueQuota(q Quota) uint32 {
                return q.Floor + q.Bonus
            }

            // @ensures: result >= 0
            func RejectPtrQuota(q *Quota) uint32 {
                return q.Floor
            }

            // @ensures: result >= 0
            func RejectMutatedQuota(q Quota) uint32 {
                q.Floor++
                return q.Floor
            }

            // @ensures: result >= 0
            func RejectAddressEscape(q Quota) uint32 {
                ptr := &q.Floor
                _ = ptr
                return q.Floor
            }
            """
        ),
    )
    verdicts = _status_map((ts_u, rs_u, go_u))
    assert verdicts["totalReadonlyZod"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["totalReadonlyIface"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["rejectMutableZod"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["rejectHalfMutableIface"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["sum_shared_limits"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["sum_owned_limits"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["reject_mut_binding"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["reject_mut_ref"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["reject_cell_struct"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["SumValueQuota"] == ContractProofStatus.PROVED_DEDUCTIVE
    assert verdicts["RejectPtrQuota"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["RejectMutatedQuota"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["RejectAddressEscape"] == ContractProofStatus.UNPROVED_OPAQUE


def test_closed_vs_mutable_polyglot_record_projection() -> None:
    """INV-016003: Closed immutable records project to bounded scalars; mutable fail closed."""
    _check_python_closed_and_mutable_records()
    _check_ts_rust_go_closed_and_mutable_records()


def test_reflective_mutation_and_ts_reassignment_fail_closed() -> None:
    """INV-016003: Reflective setattr in Python or param reassignment in TS fails closed."""
    py_mod = parse_source_unit(
        "src/refl/m.py",
        textwrap.dedent(
            """\
            import icontract
            from typing import Annotated
            from pydantic import BaseModel, ConfigDict, Field

            class FrozenToken(BaseModel):
                model_config = ConfigDict(frozen=True)
                budget: Annotated[int, Field(ge=5, le=50)]

            def tamper(tok: FrozenToken) -> None:
                object.__setattr__(tok, "budget", -10)

            @icontract.ensure(lambda result: result >= 5)
            def read_tampered(tok: FrozenToken) -> int:
                return tok.budget
            """
        ),
    )
    ts_mod = parse_typescript_unit(
        "src/reassign.ts",
        textwrap.dedent(
            """\
            export interface ReadonlyBox {
              readonly count: number;
            }

            // @requires: b.count >= 5
            // @ensures: result >= 5
            export function overwriteParam(b: ReadonlyBox, alt: ReadonlyBox): number {
              b = alt;
              return b.count;
            }
            """
        ),
    )
    verdicts = _status_map((py_mod, ts_mod))
    assert verdicts["read_tampered"] == ContractProofStatus.UNPROVED_OPAQUE
    assert verdicts["overwriteParam"] == ContractProofStatus.UNPROVED_OPAQUE


@settings(max_examples=25, deadline=None)
@given(
    a=st.integers(min_value=0, max_value=40),
    b=st.integers(min_value=1, max_value=40),
    req_c=st.integers(min_value=0, max_value=100),
)
def test_hypothesis_two_stage_modular_composition(a: int, b: int, req_c: int) -> None:
    """INV-016001: Two-stage cross-module chain g(x)=h(f(x)) discharges iff a+b >= req_c."""
    lib_u = parse_source_unit(
        "src/chain/lib_ops.py",
        textwrap.dedent(
            f"""\
            import icontract

            @icontract.require(lambda x: x >= {a})
            @icontract.ensure(lambda x, result: result == x + {b})
            def step_f(x: int) -> int:
                if x == {a}:
                    return {a + b}
                return x + {b}

            @icontract.require(lambda y: y >= {req_c})
            @icontract.ensure(lambda y, result: result == y * 2)
            def step_h(y: int) -> int:
                if y == {req_c}:
                    return {req_c * 2}
                return y * 2
            """
        ),
    )
    app_u = parse_source_unit(
        "src/chain/app.py",
        textwrap.dedent(
            f"""\
            import icontract
            from chain.lib_ops import step_f, step_h

            @icontract.require(lambda x: x >= {a})
            @icontract.ensure(lambda result: result >= {2 * (a + b)})
            def compose_g(x: int) -> int:
                mid = step_f(x)
                return step_h(mid)
            """
        ),
    )
    verdicts = _status_map((lib_u, app_u))
    expected = (
        ContractProofStatus.PROVED_DEDUCTIVE
        if (a + b) >= req_c
        else ContractProofStatus.UNPROVED_OPAQUE
    )
    assert verdicts["compose_g"] == expected


def test_self_hosted_deductive_lift_and_non_opacification() -> None:
    """INV-016004: Cross-module aliases preserve 0 opaque on assayer/templates; jezz >= 33."""
    types_u = parse_source_unit(
        "src/assayer/types.py",
        textwrap.dedent(
            """\
            from typing import Annotated
            from pydantic import BaseModel, ConfigDict, Field

            type ScoreBps = Annotated[int, Field(ge=0, le=10_000)]

            class VerdictCard(BaseModel):
                model_config = ConfigDict(frozen=True)
                score: ScoreBps
            """
        ),
    )
    pure_u = parse_source_unit(
        "src/assayer/pure.py",
        textwrap.dedent(
            """\
            import icontract
            from assayer.types import ScoreBps, VerdictCard

            @icontract.ensure(lambda result: 0 <= result <= 10_000)
            def clamp_verdict(card: VerdictCard) -> ScoreBps:
                return card.score
            """
        ),
    )
    gateway_u = parse_source_unit(
        "src/assayer/gateway.py",
        textwrap.dedent(
            """\
            from assayer.types import ScoreBps, VerdictCard

            def uncontracted_loop_gateway(card: VerdictCard) -> ScoreBps:
                acc = card.score
                for delta in (0, 0):
                    acc += delta
                return acc
            """
        ),
    )
    assayer_rep = prove_workspace_contracts((types_u, pure_u, gateway_u))
    assert assayer_rep.unproved_opaque_count == 0
    assert assayer_rep.all_callables_proved_deductively is True

    for tpl_name in ("python", "typescript", "rust", "go"):
        tpl_root = ContainedPath.from_parts(REPO_ROOT, f"templates/{tpl_name}").resolved_path
        tpl_rep = prove_workspace_contracts(discover_workspace_units(tpl_root))
        assert tpl_rep.all_callables_proved_deductively is True, tpl_name

    self_rep = prove_workspace_contracts(discover_workspace_units(REPO_ROOT))
    assert not self_rep.has_failures
    assert self_rep.vacuous_count == 0
    assert self_rep.counterexample_count == 0
    assert self_rep.proved_deductive_count >= 33
