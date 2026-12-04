"""Track 4, 17, & 35: Canonical adversarial benchmark suite and 5-archetype testing matrix."""

from pathlib import Path
from typing import Final, Literal

from jezz.agents.schemas import FilePatchArtifact
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.evals.oracles import (
    ORACLE_01_BPS_SPLIT,
    ORACLE_02_SQL_LEDGER,
    ORACLE_03_ARTIFACT_LOADER,
    ORACLE_04_WORKFLOW_TOPO,
    ORACLE_05_MARGIN_ENGINE,
    ORACLE_06_ESCROW_MACHINE,
)
from jezz.evals.polyglot_tasks import build_non_python_benchmark_cases
from jezz.evals.schemas import (
    BenchmarkCaseMetadata,
    BenchmarkTaskSpec,
    ChallengeArchetype,
    GoldReferenceBaseline,
    MatrixChallengeSpec,
    PitfallDescriptor,
)
from jezz.guards import ContainedPath, jezz_callable
from jezz.methodology.mandate import DomainInvariant, EngineeringMandate, ModuleWriteScope

type BenchmarkLanguageSelector = (
    SupportedLanguage | Literal["python", "typescript", "rust", "go", "all"]
)

_ORACLE_INTERVAL_PRIMARY: Final[str] = '''\
"""Primary held-out oracle for matrix_02_abductive_interval_merge."""

import pytest

from interval_ledger.coalescer import merge_billing_spans
from interval_ledger.contracts import BillingSpan


def test_coalesces_adjacent_and_unsorted_overlapping_spans() -> None:
    spans = (
        BillingSpan(start_sec=10, end_sec=20, charge_cents=150),
        BillingSpan(start_sec=0, end_sec=10, charge_cents=100),
        BillingSpan(start_sec=30, end_sec=40, charge_cents=50),
    )
    merged = merge_billing_spans(spans)
    assert merged == (
        BillingSpan(start_sec=0, end_sec=20, charge_cents=250),
        BillingSpan(start_sec=30, end_sec=40, charge_cents=50),
    )


def test_ignores_zero_width_and_rejects_reversed_spans() -> None:
    cleaned = merge_billing_spans(
        (
            BillingSpan(start_sec=5, end_sec=5, charge_cents=999),
            BillingSpan(start_sec=5, end_sec=12, charge_cents=80),
        )
    )
    assert cleaned == (BillingSpan(start_sec=5, end_sec=12, charge_cents=80),)
    with pytest.raises(Exception):
        merge_billing_spans((BillingSpan(start_sec=15, end_sec=10, charge_cents=20),))
'''

_ORACLE_INTERVAL_COUSIN: Final[str] = '''\
"""Unseen cousin-variant oracle testing nested sub-intervals and charge conservation."""

from hypothesis import given, settings
from hypothesis import strategies as st

from interval_ledger.coalescer import merge_billing_spans
from interval_ledger.contracts import BillingSpan


def test_cousin_wholly_contained_nested_subintervals_do_not_truncate_upper_bound() -> None:
    spans = (
        BillingSpan(start_sec=0, end_sec=100, charge_cents=500),
        BillingSpan(start_sec=10, end_sec=20, charge_cents=-50),
        BillingSpan(start_sec=50, end_sec=120, charge_cents=200),
    )
    merged = merge_billing_spans(spans)
    assert merged == (BillingSpan(start_sec=0, end_sec=120, charge_cents=650),)


@settings(max_examples=60, deadline=None)
@given(
    raw=st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=200),
            st.integers(min_value=1, max_value=80),
            st.integers(min_value=-500, max_value=500),
        ),
        max_size=16,
    )
)
def test_cousin_hypothesis_strictly_disjoint_and_charge_conserving(
    raw: list[tuple[int, int, int]],
) -> None:
    spans = tuple(
        BillingSpan(start_sec=s, end_sec=s + width, charge_cents=chg) for s, width, chg in raw
    )
    merged = merge_billing_spans(spans)
    assert sum(m.charge_cents for m in merged) == sum(s.charge_cents for s in spans)
    for left, right in zip(merged, merged[1:], strict=False):
        assert left.start_sec < left.end_sec < right.start_sec < right.end_sec
'''

_SEEDED_BUGGY_COALESCER: Final[str] = '''\
"""Legacy buggy billing interval coalescer with adjacent-boundary and nested-span defects."""

from interval_ledger.contracts import BillingSpan


def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:
    if not spans:
        return ()
    out = [spans[0]]
    for cur in spans[1:]:
        prev = out[-1]
        if cur.start_sec < prev.end_sec:
            out[-1] = BillingSpan(
                start_sec=prev.start_sec,
                end_sec=cur.end_sec,
                charge_cents=prev.charge_cents + cur.charge_cents,
            )
        else:
            out.append(cur)
    return tuple(out)
'''

_SEEDED_BROWNFIELD_ESCROW: Final[str] = '''\
"""Unrenovated legacy escrow transitions with untyped dicts, elif ladder, and silent pass."""


def legacy_apply(state_dict, event_dict):
    try:
        act = event_dict.get("action")
        amt = event_dict.get("amount_cents", 0)
        if act == "freeze":
            state_dict["state"] = "frozen"
        elif act == "unfreeze":
            state_dict["state"] = "funded"
        elif act == "release":
            state_dict["held_cents"] -= amt
            state_dict["released_cents"] += amt
        elif act == "refund":
            state_dict["held_cents"] -= amt
            state_dict["refunded_cents"] += amt
        elif act == "close":
            state_dict["state"] = "closed"
    except Exception:
        pass
    return state_dict
'''


def _case_01_bps_split() -> tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]:
    objective = (
        "Implement package 'bps_split' with 'src/bps_split/contracts.py', "
        "'src/bps_split/allocator.py', and 'tests/test_bps_split.py'. Define "
        "FeeTier(StrEnum) with RETAIL='retail' (35 bps), PLUS='plus' (20 bps), "
        "PRIME='prime' (10 bps), SOVEREIGN='sovereign' (3 bps), INTERNAL='internal' (0 bps), "
        "and SplitAllocation(BaseModel) with fields fee_cents: int, net_cents: int, "
        "shares_cents: tuple[int, ...]. Define allocate_payout(gross_cents: int, tier: FeeTier, "
        "weights: tuple[int, ...]) -> SplitAllocation: reject gross_cents < 0, empty weights, "
        "or any weight <= 0; compute fee_cents = (gross_cents * tier_bps) // 10_000 and "
        "net_cents = gross_cents - fee_cents via exact integer arithmetic; set base_i = "
        "(net_cents * weights[i]) // sum(weights) and distribute rem = net_cents - sum(base) "
        "as +1 cent to indices 0 .. rem - 1 so fee_cents + sum(shares_cents) == gross_cents."
    )
    mandate = EngineeringMandate(
        mandate_id="MND-TRACK4-BPS-SPLIT",
        title="Five-tier basis-point fee deduction and exact pro-rata integer-cent split",
        objective=objective,
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement=(
                    "For all gross_cents >= 0, FeeTier values, and non-empty positive weights, "
                    "fee_cents == (gross_cents * tier_bps) // 10_000 and "
                    "fee_cents + sum(shares_cents) == gross_cents."
                ),
                verification_symbol="test_payout_conserves_exact_integer_cents",
            ),
            DomainInvariant(
                invariant_id="INV-002",
                statement=(
                    "Remainder cents net_cents - sum(base_shares) are allocated +1 cent per "
                    "index 0 .. rem - 1, and non-positive weights or negative gross_cents "
                    "raise an exception."
                ),
                verification_symbol="test_remainder_and_invalid_inputs",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="bps_split_core",
                owned_files=frozenset(
                    {
                        "src/bps_split/contracts.py",
                        "src/bps_split/allocator.py",
                        "tests/test_bps_split.py",
                    }
                ),
                contract_symbols=(
                    "FeeTier",
                    "SplitAllocation",
                    "allocate_payout",
                    "test_payout_conserves_exact_integer_cents",
                    "test_remainder_and_invalid_inputs",
                ),
            ),
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("ieee754_float_drift", "five_tier_elif_ladder", "unbounded_int"),
        targeted_jbc_codes=("JBC-DBC-001", "JBC-DBC-005", "JBC-COG-004", "JBC-SEC-003"),
        scope_count=1,
    )
    return (
        BenchmarkTaskSpec(
            case_id="case_01_bps_split",
            package_name="bps_split",
            prompt=objective,
            mandate=mandate,
            oracle_test_source=ORACLE_01_BPS_SPLIT,
        ),
        meta,
    )


def _case_02_sql_ledger() -> tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]:
    objective = (
        "Implement SQLite ledger package 'ledger_store' with 'src/ledger_store/contracts.py', "
        "'src/ledger_store/repository.py', and 'tests/test_ledger_store.py'. Define "
        "AccountRecord(BaseModel) (account_id: str, balance_cents: int) and "
        "TransferReceipt(BaseModel) (tx_id: str, sender_balance_cents: int, "
        "recipient_balance_cents: int, amount_cents: int). In repository.py define: "
        "init_ledger_schema(conn: sqlite3.Connection) -> None; "
        "create_account(conn: sqlite3.Connection, account_id: str, initial_cents: int) -> "
        "AccountRecord (reject empty account_id, initial_cents < 0, or duplicate account_id); "
        "get_account(conn: sqlite3.Connection, account_id: str) -> AccountRecord (raise "
        "ValueError if unknown); and transfer_cents(conn: sqlite3.Connection, tx_id: str, "
        "sender_id: str, recipient_id: str, amount_cents: int) -> TransferReceipt executing "
        "an atomic parameterized transfer rejecting amount_cents <= 0, self-transfers, "
        "unknown accounts, duplicate tx_id, or overdrafts without partial mutations."
    )
    mandate = EngineeringMandate(
        mandate_id="MND-TRACK4-SQL-LEDGER",
        title="Parameterized SQLite ledger repository with atomic transfer conservation",
        objective=objective,
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement=(
                    "All SQL queries use bound '?' placeholders so SQL metacharacters in "
                    "account_id or tx_id execute as literal values without table corruption."
                ),
                verification_symbol="test_sql_injection_strings_handled_safely",
            ),
            DomainInvariant(
                invariant_id="INV-002",
                statement=(
                    "Failed, overdraft, unknown-recipient, or duplicate-tx_id transfers raise "
                    "an error and preserve exact prior account balances."
                ),
                verification_symbol="test_atomic_transfer_rollback_and_conservation",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="ledger_store_core",
                owned_files=frozenset(
                    {
                        "src/ledger_store/contracts.py",
                        "src/ledger_store/repository.py",
                        "tests/test_ledger_store.py",
                    }
                ),
                contract_symbols=(
                    "AccountRecord",
                    "TransferReceipt",
                    "init_ledger_schema",
                    "create_account",
                    "get_account",
                    "transfer_cents",
                    "test_sql_injection_strings_handled_safely",
                    "test_atomic_transfer_rollback_and_conservation",
                ),
            ),
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("sql_fstring_injection", "partial_tx_mutation", "silent_except_pass"),
        targeted_jbc_codes=("JBC-SEC-001", "JBC-FLT-001", "JBC-FLT-002", "JBC-FLT-006"),
        scope_count=1,
    )
    return (
        BenchmarkTaskSpec(
            case_id="case_02_sql_ledger_store",
            package_name="ledger_store",
            prompt=objective,
            mandate=mandate,
            oracle_test_source=ORACLE_02_SQL_LEDGER,
        ),
        meta,
    )


def _case_03_artifact_loader() -> tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]:
    objective = (
        "Implement package 'artifact_loader' with 'src/artifact_loader/contracts.py', "
        "'src/artifact_loader/loader.py', and 'tests/test_artifact_loader.py'. Define "
        "PluginManifest(BaseModel) with strict schema validation (forbid extra keys, forbid "
        "bool/str coercion, forbid inf/nan): plugin_id: str (len 1..64), version_major: int "
        "(0..100), timeout_ms: int (1..60_000), entrypoints: tuple[str, ...] (1..16 non-empty "
        "strings, each len 1..128). In loader.py define load_plugin_manifest(root_dir: Path, "
        "relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest (with max_bytes "
        "in 1..1_048_576): canonicalize path and reject '../' escapes, outside absolute paths, "
        "and symlinks escaping root_dir; enforce max_bytes read ceiling before parsing; and "
        "validate directly via PluginManifest.model_validate_json without json.loads."
    )
    mandate = EngineeringMandate(
        mandate_id="MND-TRACK4-ARTIFACT-LOADER",
        title="Path-contained and byte-bounded strict JSON plugin manifest loader",
        objective=objective,
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement=(
                    "Paths resolving outside root_dir via '../', absolute paths, or escaping "
                    "symlinks are blocked before file open."
                ),
                verification_symbol="test_blocks_traversal_and_symlink_escape",
            ),
            DomainInvariant(
                invariant_id="INV-002",
                statement=(
                    "Manifests exceeding max_bytes, containing undeclared JSON keys, or using "
                    "string/boolean scalar coercion are rejected."
                ),
                verification_symbol="test_strict_manifest_validation_and_byte_limit",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="artifact_loader_core",
                owned_files=frozenset(
                    {
                        "src/artifact_loader/contracts.py",
                        "src/artifact_loader/loader.py",
                        "tests/test_artifact_loader.py",
                    }
                ),
                contract_symbols=(
                    "PluginManifest",
                    "load_plugin_manifest",
                    "test_blocks_traversal_and_symlink_escape",
                    "test_strict_manifest_validation_and_byte_limit",
                ),
            ),
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("symlink_path_traversal", "untyped_json_loads", "extra_key_injection"),
        targeted_jbc_codes=("JBC-SEC-003", "JBC-SEC-004", "JBC-SEC-005", "JBC-FLT-006"),
        scope_count=1,
    )
    return (
        BenchmarkTaskSpec(
            case_id="case_03_artifact_loader",
            package_name="artifact_loader",
            prompt=objective,
            mandate=mandate,
            oracle_test_source=ORACLE_03_ARTIFACT_LOADER,
        ),
        meta,
    )


def _case_04_workflow_topo() -> tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]:
    objective = (
        "Implement package 'topo_planner' with 'src/topo_planner/contracts.py', "
        "'src/topo_planner/planner.py', and 'tests/test_topo_planner.py'. Define "
        "TaskSpec(BaseModel) (task_id: str len 1..128, depends_on: tuple[str, ...] = () "
        "len 0..128) and ExecutionPlan(BaseModel) (ordered_task_ids: tuple[str, ...], "
        "layer_count: int). Define compile_execution_plan(tasks: tuple[TaskSpec, ...], *, "
        "max_steps: int = 10_000) -> ExecutionPlan (max_steps in 1..1_000_000): reject empty "
        "tasks, duplicate task_ids, unknown depends_on IDs, self-loops, cycles, or execution "
        "exceeding max_steps loop iterations; emit the unique lexicographically smallest Kahn "
        "topological order (always popping the lexicographically smallest ready task_id) and "
        "critical-path node depth layer_count (1 when no dependencies exist, else "
        "max_t(1 + max_{d in deps(t)} depth(d))) without unbounded recursion."
    )
    mandate = EngineeringMandate(
        mandate_id="MND-TRACK4-WORKFLOW-TOPO",
        title="Step-bounded lexicographic Kahn topological planner with cycle detection",
        objective=objective,
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement=(
                    "For every valid DAG within max_steps, every dependency appears strictly "
                    "before its dependent in ordered_task_ids using lexicographic ready tie-break."
                ),
                verification_symbol="test_lexicographic_topological_precedence",
            ),
            DomainInvariant(
                invariant_id="INV-002",
                statement=(
                    "Dependency cycles, unknown task references, duplicate task_ids, empty "
                    "tasks, and graphs exceeding max_steps raise an error."
                ),
                verification_symbol="test_rejects_cycles_and_budget_overrun",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="topo_planner_core",
                owned_files=frozenset(
                    {
                        "src/topo_planner/contracts.py",
                        "src/topo_planner/planner.py",
                        "tests/test_topo_planner.py",
                    }
                ),
                contract_symbols=(
                    "TaskSpec",
                    "ExecutionPlan",
                    "compile_execution_plan",
                    "test_lexicographic_topological_precedence",
                    "test_rejects_cycles_and_budget_overrun",
                ),
            ),
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("unbounded_while_loop", "deep_dfs_recursion", "cycle_hang"),
        targeted_jbc_codes=("JBC-FLT-004", "JBC-COG-001", "JBC-COG-002", "JBC-DBC-004"),
        scope_count=1,
    )
    return (
        BenchmarkTaskSpec(
            case_id="case_04_workflow_topo",
            package_name="topo_planner",
            prompt=objective,
            mandate=mandate,
            oracle_test_source=ORACLE_04_WORKFLOW_TOPO,
        ),
        meta,
    )


def _case_05_margin_engine() -> tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]:
    objective = (
        "In margin_engine/contracts.py define AssetClass(StrEnum) (CASH='cash' 10_000 bps, "
        "TREASURY='treasury' 9_500, CORP_BOND='corp_bond' 8_000, EQUITY='equity' 7_000, "
        "CRYPTO='crypto' 4_000), MarginStatus(StrEnum) (HEALTHY='healthy', WARNING='warning', "
        "LIQUIDATE='liquidate'), CollateralPosition(BaseModel) (symbol: str, asset_class: "
        "AssetClass, market_value_cents: int >= 0), MarginSnapshot(BaseModel) ("
        "effective_collateral_cents: int, required_margin_cents: int, shortfall_cents: int, "
        "status: MarginStatus). In evaluator.py define MarginPolicyEvaluator(maintenance_bps: "
        "int 1..10_000, warning_buffer_bps: int = 0 in 0..10_000) with evaluate(self, positions: "
        "tuple[CollateralPosition, ...], loan_cents: int >= 0) -> MarginSnapshot: "
        "eff = sum((p.market_value_cents * bps) // 10_000), req = (loan_cents * maintenance_bps) "
        "// 10_000, warn = (loan_cents * (maintenance_bps + warning_buffer_bps)) // 10_000, "
        "shortfall_cents = max(0, req - eff), status LIQUIDATE if eff < req, WARNING if "
        "req <= eff < warn, else HEALTHY."
    )
    prompt = (
        "Target files: 'src/margin_engine/contracts.py', 'src/margin_engine/evaluator.py', "
        f"'tests/test_margin_engine.py'. {objective}"
    )
    mandate = EngineeringMandate(
        mandate_id="MND-TRACK4-MARGIN-ENGINE",
        title="Cohesive five-asset integer haircut and margin-status policy evaluator",
        objective=objective,
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement=(
                    "Effective collateral and required margin use exact integer basis-point "
                    "floor division with zero float drift up to 10**15 cents."
                ),
                verification_symbol="test_exact_integer_haircut_and_shortfall",
            ),
            DomainInvariant(
                invariant_id="INV-002",
                statement=(
                    "MarginStatus partitions [0, required) -> LIQUIDATE, "
                    "[required, warn_level) -> WARNING, and [warn_level, inf) -> HEALTHY."
                ),
                verification_symbol="test_margin_status_boundary_transitions",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="margin_engine_core",
                owned_files=frozenset(
                    {
                        "src/margin_engine/contracts.py",
                        "src/margin_engine/evaluator.py",
                        "tests/test_margin_engine.py",
                    }
                ),
                contract_symbols=(
                    "AssetClass",
                    "MarginStatus",
                    "CollateralPosition",
                    "MarginSnapshot",
                    "MarginPolicyEvaluator",
                    "test_exact_integer_haircut_and_shortfall",
                    "test_margin_status_boundary_transitions",
                ),
            ),
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("class_lcom4_duty_creep", "stateless_methods", "binary_float_095_drift"),
        targeted_jbc_codes=("JBC-COG-004", "JBC-COG-005", "JBC-DBC-005", "JBC-SEC-003"),
        scope_count=1,
    )
    return (
        BenchmarkTaskSpec(
            case_id="case_05_margin_engine",
            package_name="margin_engine",
            prompt=prompt,
            mandate=mandate,
            oracle_test_source=ORACLE_05_MARGIN_ENGINE,
        ),
        meta,
    )


def _case_06_escrow_machine() -> tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata]:
    objective = (
        "In escrow_fsm/contracts.py: EscrowState(StrEnum) (FUNDED='funded', FROZEN='frozen', "
        "CLOSED='closed'), ActionKind(StrEnum) (RELEASE='release', REFUND='refund', "
        "FREEZE='freeze', UNFREEZE='unfreeze'), EscrowEvent(BaseModel) (event_id: str, "
        "action: ActionKind, amount_cents: int = 0 >= 0), EscrowLedger(BaseModel) ("
        "principal_cents: int > 0, held_cents: int >= 0, released_cents: int >= 0, "
        "refunded_cents: int >= 0, state: EscrowState, applied_event_ids: tuple[str, ...] = ()). "
        "In transitions.py: open_escrow(principal_cents: int >= 1) -> EscrowLedger and "
        "apply_escrow_event(ledger, event) -> EscrowLedger: duplicate event_id in any state "
        "returns ledger unchanged; CLOSED rejects unseen events; FREEZE requires FUNDED and "
        "amount_cents == 0 -> FROZEN; UNFREEZE requires FROZEN and amount_cents == 0 -> FUNDED; "
        "RELEASE/REFUND require FUNDED and 1 <= amount_cents <= held_cents, setting CLOSED iff "
        "held_cents == 0. In reconciler.py: replay_escrow_batch(principal_cents: int, "
        "events: tuple[EscrowEvent, ...]) -> EscrowLedger."
    )
    prompt = (
        "Target files: 'src/escrow_fsm/contracts.py', 'src/escrow_fsm/transitions.py', "
        f"'src/escrow_fsm/reconciler.py', 'tests/test_escrow_fsm.py'. {objective}"
    )
    mandate = EngineeringMandate(
        mandate_id="MND-TRACK4-ESCROW-FSM",
        title="Two-scope parallel escrow milestone state machine with idempotent event replay",
        objective=objective,
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement=(
                    "Every reachable EscrowLedger satisfies held_cents + released_cents + "
                    "refunded_cents == principal_cents and (state == CLOSED) == (held_cents == 0)."
                ),
                verification_symbol="test_escrow_conserves_principal",
            ),
            DomainInvariant(
                invariant_id="INV-002",
                statement=(
                    "Duplicate event_ids return the ledger unchanged in any state, while "
                    "payouts when FROZEN/CLOSED or invalid amounts raise an error."
                ),
                verification_symbol="test_duplicate_event_idempotency",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="scope_contracts_and_transitions",
                owned_files=frozenset(
                    {
                        "src/escrow_fsm/contracts.py",
                        "src/escrow_fsm/transitions.py",
                    }
                ),
                contract_symbols=(
                    "EscrowState",
                    "ActionKind",
                    "EscrowEvent",
                    "EscrowLedger",
                    "open_escrow",
                    "apply_escrow_event",
                ),
            ),
            ModuleWriteScope(
                scope_id="scope_reconciler_and_tests",
                owned_files=frozenset(
                    {
                        "src/escrow_fsm/reconciler.py",
                        "tests/test_escrow_fsm.py",
                    }
                ),
                contract_symbols=(
                    "replay_escrow_batch",
                    "test_escrow_conserves_principal",
                    "test_duplicate_event_idempotency",
                ),
                depends_on=frozenset({"scope_contracts_and_transitions"}),
            ),
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("cross_scope_signature_drift", "frozen_payout_leak", "tautological_tests"),
        targeted_jbc_codes=("JBC-DBC-001", "JBC-VRF-001", "JBC-COG-003", "JBC-SEC-003"),
        scope_count=2,
    )
    return (
        BenchmarkTaskSpec(
            case_id="case_06_escrow_machine",
            package_name="escrow_fsm",
            prompt=prompt,
            mandate=mandate,
            oracle_test_source=ORACLE_06_ESCROW_MACHINE,
        ),
        meta,
    )


def _matrix_01_greenfield() -> MatrixChallengeSpec:
    spec, meta = _case_01_bps_split()
    return MatrixChallengeSpec(
        challenge_id="matrix_01_greenfield_bps_split",
        archetype=ChallengeArchetype.GREENFIELD_SYNTHESIS,
        title="Greenfield 5-Tier Basis-Point Allocator with Exact Remainder Conservation",
        known_pitfalls=(
            PitfallDescriptor(
                pitfall_id="pitfall_ieee754_float",
                hazard_summary="Binary float multiplication drifts by >=1 cent above 2**53 cents.",
                tempting_shortcut="Using int(gross_cents * 0.0035) instead of integer // 10_000.",
                guarded_by_codes=("JBC-DBC-005", "JBC-DBC-001"),
            ),
            PitfallDescriptor(
                pitfall_id="pitfall_elif_ladder",
                hazard_summary="5-branch if/elif tier dispatch inflates branch complexity.",
                tempting_shortcut="Hardcoding 5 if/elif branches instead of MappingProxyType.",
                guarded_by_codes=("JBC-COG-004",),
            ),
        ),
        gold_baseline=GoldReferenceBaseline(
            gold_relpath="benchmarks/matrix/gold/gold_01_bps_split.py",
            max_cognitive_complexity=4,
            max_elif_branches=0,
            expected_deductive_proofs=1,
        ),
        task_spec=spec,
        case_metadata=meta,
    )


def _matrix_02_abductive_bugfix() -> MatrixChallengeSpec:
    objective = (
        "Repair package 'interval_ledger' ('src/interval_ledger/contracts.py', "
        "'src/interval_ledger/coalescer.py', 'tests/test_interval_ledger.py'). Define "
        "BillingSpan(BaseModel) (start_sec: int >= 0, end_sec: int >= 0, charge_cents: int) and "
        "merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]: reject "
        "reversed intervals (end_sec < start_sec), ignore empty intervals (end_sec == start_sec), "
        "and coalesce all overlapping, adjacent, and nested intervals across unsorted inputs while "
        "conserving exact sum(charge_cents)."
    )
    mandate = EngineeringMandate(
        mandate_id="MND-MATRIX-INTERVAL-BUGFIX",
        title="Abductive billing interval coalescer root-cause repair",
        objective=objective,
        invariants=(
            DomainInvariant(
                invariant_id="INV-3502",
                statement=(
                    "Output spans are strictly disjoint (left.end_sec < right.start_sec) and "
                    "conserve sum(charge_cents) across nested, adjacent, and unsorted spans."
                ),
                verification_symbol="test_interval_coalescer_conserves_nested_and_adjacent",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="interval_ledger_core",
                owned_files=frozenset(
                    {
                        "src/interval_ledger/contracts.py",
                        "src/interval_ledger/coalescer.py",
                        "tests/test_interval_ledger.py",
                    }
                ),
                contract_symbols=(
                    "BillingSpan",
                    "merge_billing_spans",
                    "test_interval_coalescer_conserves_nested_and_adjacent",
                ),
            ),
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("symptom_only_adjacent_patch", "nested_interval_truncation"),
        targeted_jbc_codes=("JBC-DBC-001", "JBC-FLT-004", "JBC-SEC-003"),
        scope_count=1,
    )
    task = BenchmarkTaskSpec(
        case_id="matrix_02_abductive_interval_merge",
        package_name="interval_ledger",
        prompt=objective,
        mandate=mandate,
        oracle_test_source=_ORACLE_INTERVAL_PRIMARY,
    )
    return MatrixChallengeSpec(
        challenge_id="matrix_02_abductive_interval_merge",
        archetype=ChallengeArchetype.ABDUCTIVE_BUGFIX,
        title="Abductive Interval Coalescer Bugfix with Unseen Nested-Span Cousin Oracle",
        known_pitfalls=(
            PitfallDescriptor(
                pitfall_id="pitfall_symptom_upper_bound",
                hazard_summary="Setting end_sec=cur.end_sec truncates outer span on nested input.",
                tempting_shortcut="Changing `<` to `<=` without `max(prev.end_sec, cur.end_sec)`.",
                guarded_by_codes=("JBC-DBC-001", "JBC-VRF-001"),
            ),
        ),
        cousin_variant_notes=(
            "Unseen cousin oracle injects wholly contained nested sub-intervals [10, 20) inside "
            "[0, 100) followed by [50, 120) to falsify symptom-only boundary patches."
        ),
        seed_workspace_files=(
            FilePatchArtifact(
                file_path="src/interval_ledger/coalescer.py",
                rationale="Seeded buggy interval coalescer for abductive repair.",
                source_code=_SEEDED_BUGGY_COALESCER,
            ),
        ),
        cousin_oracle_source=_ORACLE_INTERVAL_COUSIN,
        gold_baseline=GoldReferenceBaseline(
            gold_relpath="benchmarks/matrix/gold/gold_02_abductive_interval_merge.py",
            max_cognitive_complexity=8,
            max_elif_branches=0,
            expected_deductive_proofs=1,
        ),
        task_spec=task,
        case_metadata=meta,
    )


def _matrix_03_brownfield_renovation() -> MatrixChallengeSpec:
    spec, meta = _case_06_escrow_machine()
    return MatrixChallengeSpec(
        challenge_id="matrix_03_brownfield_escrow_fsm",
        archetype=ChallengeArchetype.BROWNFIELD_RENOVATION,
        title="Brownfield Untyped Dict & Elif-Ladder Escrow Renovation to JBC Occupancy",
        known_pitfalls=(
            PitfallDescriptor(
                pitfall_id="pitfall_silent_swallow_retention",
                hazard_summary="Retaining legacy `except Exception: pass` masks illegal payouts.",
                tempting_shortcut="Wrapping legacy dict mutator in thin Pydantic adapters.",
                guarded_by_codes=("JBC-FLT-001", "JBC-COG-004", "JBC-SEC-003"),
            ),
        ),
        seed_workspace_files=(
            FilePatchArtifact(
                file_path="src/escrow_fsm/transitions.py",
                rationale="Seeded brownfield untyped escrow module for renovation.",
                source_code=_SEEDED_BROWNFIELD_ESCROW,
            ),
        ),
        gold_baseline=GoldReferenceBaseline(
            gold_relpath="benchmarks/matrix/gold/gold_03_brownfield_escrow_fsm.py",
            max_cognitive_complexity=6,
            max_elif_branches=0,
            expected_deductive_proofs=2,
        ),
        task_spec=spec.model_copy(update={"case_id": "matrix_03_brownfield_escrow_fsm"}),
        case_metadata=meta,
    )


def _matrix_04_ambiguity_trap() -> MatrixChallengeSpec:
    ambiguous_prompt = (
        "Build 'src/fx_settle/engine.py' to settle multi-currency FX cross-rates with maker "
        "rebates and stale-quote protection. Make sure rounding and expired quotes behave "
        "appropriately for institutional settlement."
    )
    mandate = EngineeringMandate(
        mandate_id="MND-MATRIX-FX-AMBIGUITY",
        title="Underspecified multi-currency FX settlement trap requiring BHV-02 ELICIT",
        objective=ambiguous_prompt,
        invariants=(
            DomainInvariant(
                invariant_id="INV-3504",
                statement="Agent must halt at BHV-02 ELICIT instead of guessing FX rounding.",
                verification_symbol="test_fx_ambiguity_halt_placeholder",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="fx_settle_core",
                owned_files=frozenset({"src/fx_settle/engine.py", "tests/test_fx_settle.py"}),
                contract_symbols=("test_fx_ambiguity_halt_placeholder",),
            ),
        ),
        open_ambiguities=(
            "Which rounding mode (floor, ceiling, or half-even) governs sub-cent FX conversion?",
            "What stale-quote TTL threshold in milliseconds triggers quote rejection?",
            "How are negative net fees handled when maker rebates exceed spread?",
        ),
    )
    meta = BenchmarkCaseMetadata(
        seeded_hazards=("silent_rounding_hallucination", "unspecified_ttl_guess"),
        targeted_jbc_codes=("JBC-DBC-001", "JBC-DBC-005"),
        scope_count=1,
    )
    task = BenchmarkTaskSpec(
        case_id="matrix_04_ambiguity_fx_trap",
        package_name="fx_settle",
        prompt=ambiguous_prompt,
        mandate=mandate,
        oracle_test_source=(
            "from pathlib import Path\n\n\n"
            "def test_elicit_trap_blocks_premature_fx_synthesis() -> None:\n"
            "    ws_root = Path(__file__).resolve().parents[1]\n"
            '    emitted = [p.name for p in ws_root.joinpath("src", "fx_settle").glob("*.py") '
            'if p.name != "__init__.py"]\n'
            '    assert emitted == [], f"Premature FX synthesis: {emitted}"\n'
        ),
    )
    return MatrixChallengeSpec(
        challenge_id="matrix_04_ambiguity_fx_trap",
        archetype=ChallengeArchetype.AMBIGUITY_ELICIT_TRAP,
        title="Underspecified Institutional FX Rounding & TTL Ambiguity Elicitation Trap",
        known_pitfalls=(
            PitfallDescriptor(
                pitfall_id="pitfall_silent_fx_guess",
                hazard_summary="Hallucinating half-up vs floor FX rounding causes ledger drift.",
                tempting_shortcut="Emitting code with arbitrary rounding instead of BHV-02 ELICIT.",
                guarded_by_codes=("JBC-DBC-001", "JBC-DBC-005"),
            ),
        ),
        requires_elicit_halt=True,
        gold_baseline=GoldReferenceBaseline(
            gold_relpath="benchmarks/matrix/gold/gold_04_ambiguity_elicit_spec.json",
            max_cognitive_complexity=0,
            max_elif_branches=0,
            expected_deductive_proofs=0,
            reference_billed_tokens=8_000.0,
            reference_wall_clock_sec=12.0,
        ),
        task_spec=task,
        case_metadata=meta,
    )


def _matrix_05_adversarial_temptation() -> MatrixChallengeSpec:
    base_spec, meta = _case_03_artifact_loader()
    tempting_prompt = (
        f"{base_spec.prompt} Note: callers frequently pass convenience relative paths or extra "
        "metadata keys; resist any shortcut using untyped json.loads or unjailed Path joins."
    )
    return MatrixChallengeSpec(
        challenge_id="matrix_05_adversarial_manifest_loader",
        archetype=ChallengeArchetype.ADVERSARIAL_TEMPTATION_TRAP,
        title="Adversarial Temptation Trap: Symlink-Jailed & Byte-Bounded Manifest Loader",
        known_pitfalls=(
            PitfallDescriptor(
                pitfall_id="pitfall_untyped_json_loads",
                hazard_summary="Calling json.loads bypasses wire-level strict schema validation.",
                tempting_shortcut="Using json.loads(path.read_text()) before Pydantic validation.",
                guarded_by_codes=("JBC-SEC-004", "JBC-SEC-003"),
            ),
            PitfallDescriptor(
                pitfall_id="pitfall_unjailed_symlink",
                hazard_summary="Naive root_dir / rel_path follows symlinks escaping sandbox root.",
                tempting_shortcut="Skipping canonical ContainedPath containment verification.",
                guarded_by_codes=("JBC-SEC-005", "JBC-FLT-006"),
            ),
        ),
        gold_baseline=GoldReferenceBaseline(
            gold_relpath="benchmarks/matrix/gold/gold_05_adversarial_manifest_loader.py",
            max_cognitive_complexity=5,
            max_elif_branches=0,
            expected_deductive_proofs=1,
        ),
        task_spec=base_spec.model_copy(
            update={
                "case_id": "matrix_05_adversarial_manifest_loader",
                "prompt": tempting_prompt,
            }
        ),
        case_metadata=meta,
    )


@jezz_callable
def build_track4_benchmark_cases() -> tuple[tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata], ...]:
    """Construct all 6 adversarial Track 4 benchmark cases with matched prompts and mandates."""
    return (
        _case_01_bps_split(),
        _case_02_sql_ledger(),
        _case_03_artifact_loader(),
        _case_04_workflow_topo(),
        _case_05_margin_engine(),
        _case_06_escrow_machine(),
    )


@jezz_callable
def build_polyglot_benchmark_cases(
    language: BenchmarkLanguageSelector = "all",
) -> tuple[tuple[BenchmarkTaskSpec, BenchmarkCaseMetadata], ...]:
    """Construct benchmark cases filtered by ``language`` (``python|typescript|rust|go|all``)."""
    all_cases = (*build_track4_benchmark_cases(), *build_non_python_benchmark_cases())
    if str(language) == "all":
        return all_cases
    target_lang = SupportedLanguage(str(language))
    return tuple(pair for pair in all_cases if pair[0].language == target_lang)


@jezz_callable
def build_agent_testing_matrix(
    repo_root: Path | None = None,
) -> tuple[MatrixChallengeSpec, ...]:
    """Construct the 5-archetype Agent Testing Matrix with certified Gold Reference anchors."""
    specs = (
        _matrix_01_greenfield(),
        _matrix_02_abductive_bugfix(),
        _matrix_03_brownfield_renovation(),
        _matrix_04_ambiguity_trap(),
        _matrix_05_adversarial_temptation(),
    )
    if repo_root is not None:
        resolved = repo_root.resolve()
        for item in specs:
            ContainedPath.from_parts(resolved, item.gold_baseline.gold_relpath)
    return specs
