"""Statutory regression and property tests closing Assayer Lens 2 findings (FND-SMT-001..003)."""

import json
from enum import StrEnum
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.agents.caching import PromptCacheMode
from jezz.behaviors.taxonomy import BehaviorKind
from jezz.codes.adapters import parse_any_source_unit
from jezz.codes.complexity import PermitProfile
from jezz.codes.polyglot_ir import SupportedLanguage
from jezz.codes.ratchet import DiffBaseMode
from jezz.codes.smt import ContractProofStatus, prove_workspace_contracts
from jezz.codes.smt.ir import BUILTIN_PYTHON_TYPE_SPECS, SmtConstStr
from jezz.codes.smt.vcgen_py_ext import BUILTIN_ENUM_CONSTANTS, normalize_directive_syntax
from jezz.codes.taxonomy import CodeArticle
from jezz.guards import ContainedPath, is_test_source_path
from jezz.hooks import (
    PreToolDecisionKind,
    PreToolHookConfig,
    evaluate_pretool_hook,
    parse_pretool_hook_json,
    save_active_work_permit,
)
from jezz.methodology.mandate import (
    ActiveWorkPermit,
    DomainInvariant,
    EngineeringMandate,
    ModuleWriteScope,
    WorkPermitPhase,
    WorkPermitSealSpec,
    compute_work_permit_seal,
    partition_permit_paths,
)

_RUST_REM_SRC = """\
// @ensures result >= 0
pub fn bad_rem(x: i64) -> i64 {
    return x % 2;
}




// @ensures result == x
pub fn div_rem_identity(x: i64) -> i64 {
    return (x / 2) * 2 + (x % 2);
}
"""

_GO_REM_SRC = """\
package demo

// @ensures result >= 0
func BadRemGo(x int) int {
    return x % 2
}




// @ensures result == x
func DivRemIdentityGo(x int) int {
    return (x / 2) * 2 + (x % 2)
}
"""

_TS_REM_SRC = """\
// @ensures result >= 0
export function badRemTs(x: bigint): bigint {
    return x % 2;
}
"""


def test_smt_polyglot_truncated_remainder_soundness() -> None:
    """INV-201 (FND-SMT-001): Rust, Go, and TS '%' lowers to dividend-signed truncated remainder."""
    rs_unit = parse_any_source_unit("src/lib.rs", _RUST_REM_SRC)
    go_unit = parse_any_source_unit("pkg/math.go", _GO_REM_SRC)
    ts_unit = parse_any_source_unit("src/rem.ts", _TS_REM_SRC)

    report = prove_workspace_contracts((rs_unit, go_unit, ts_unit))
    by_sym = {res.symbol: res for res in report.results}

    assert by_sym["bad_rem"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["BadRemGo"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["badRemTs"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["div_rem_identity"].status == ContractProofStatus.PROVED_DEDUCTIVE, by_sym[
        "div_rem_identity"
    ]
    assert by_sym["DivRemIdentityGo"].status == ContractProofStatus.PROVED_DEDUCTIVE, by_sym[
        "DivRemIdentityGo"
    ]


def _assert_runtime_enum_smt_parity() -> None:
    enum_classes: tuple[type[StrEnum], ...] = (
        PromptCacheMode,
        PermitProfile,
        DiffBaseMode,
        SupportedLanguage,
        CodeArticle,
        BehaviorKind,
    )
    for cls in enum_classes:
        expected_vals = tuple(member.value for member in cls)
        spec = BUILTIN_PYTHON_TYPE_SPECS[cls.__name__]
        assert set(spec.enum_values) == set(expected_vals), cls.__name__

    for cls in (PromptCacheMode, PermitProfile, DiffBaseMode, SupportedLanguage):
        for member in cls:
            key = f"{cls.__name__}.{member.name}"
            const_expr = BUILTIN_ENUM_CONSTANTS[key]
            assert isinstance(const_expr, SmtConstStr)
            assert const_expr.value == member.value, key


def test_smt_directive_string_literals_and_enum_domain_parity() -> None:
    """INV-202 (FND-SMT-002): Quote-aware directive normalization & runtime StrEnum SMT parity."""
    _assert_runtime_enum_smt_parity()

    raw_directive = r'result === "true" && tag !== "false && !ok" && !("a\"true\"b" === "")'
    normalized = normalize_directive_syntax(raw_directive)
    assert '"true"' in normalized
    assert '"false && !ok"' in normalized
    assert r'"a\"true\"b"' in normalized
    assert " and " in normalized

    ts_src = "\n".join(
        [
            '// @ensures result == "true"',
            "export function buggyUpperTrue(): string {",
            '  return "True";',
            "}",
            "",
            '// @ensures result == "true"',
            "export function validConcatTrue(): string {",
            '  return "tr" + "ue";',
            "}",
            "",
        ]
    )
    py_src = "\n".join(
        [
            "import icontract",
            "from jezz.agents.caching import PromptCacheMode",
            "from jezz.guards import jezz_callable",
            "",
            '@icontract.ensure(lambda mode, result: mode != "prefix-only")',
            "@jezz_callable",
            "def reject_prefix_only(mode: PromptCacheMode) -> bool:",
            "    return True",
            "",
        ]
    )
    ts_unit = parse_any_source_unit("src/flag.ts", ts_src)
    py_unit = parse_any_source_unit("src/cache_bug.py", py_src)
    rep = prove_workspace_contracts((ts_unit, py_unit))
    by_sym = {res.symbol: res for res in rep.results}

    assert by_sym["buggyUpperTrue"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert by_sym["validConcatTrue"].status == ContractProofStatus.PROVED_DEDUCTIVE
    assert by_sym["reject_prefix_only"].status == ContractProofStatus.COUNTEREXAMPLE_FOUND


def _assert_instrument_red_locks_src_tests_helper(tmp_path: Path) -> None:
    ws = ContainedPath.from_parts(tmp_path, "ws_mandate").resolved_path
    ws.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(ws, "pyproject.toml").resolved_path.write_text(
        '[tool.jezz.models]\ndefault = "google:gemini-3.8-flash"\n',
        encoding="utf-8",
    )
    py_tests, py_impls = partition_permit_paths(
        ("src/myapp/core.py", "src/myapp/tests/helper.py", "tests/test_core.py")
    )
    assert py_tests == frozenset({"tests/test_core.py"})
    assert py_impls == frozenset({"src/myapp/core.py", "src/myapp/tests/helper.py"})

    mandate = EngineeringMandate(
        mandate_id="MND-RED-LOCK",
        title="Verify helper module invariants",
        objective="Enforce strict helper bounds across core and helper modules.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement="Helper returns positive integer.",
                verification_symbol="test_helper",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="s1",
                owned_files=frozenset(
                    {"src/myapp/core.py", "src/myapp/tests/helper.py", "tests/test_core.py"}
                ),
                contract_symbols=("helper", "test_helper"),
            ),
        ),
    )
    spec = WorkPermitSealSpec(
        permit_id="PRM-RED-LOCK",
        mandate=mandate,
        head_sha="UNBORN_HEAD",
        phase=WorkPermitPhase.INSTRUMENT_RED,
        require_red_first=True,
        test_files=py_tests,
        impl_files=py_impls,
    )
    permit = ActiveWorkPermit(**spec.model_dump(), permit_seal=compute_work_permit_seal(spec))
    save_active_work_permit(ws, permit)

    edit_prod = json.dumps(
        {
            "toolName": "edit_file",
            "toolArgs": {"Path": "src/myapp/tests/helper.py"},
            "workspacePaths": [str(ws)],
        }
    )
    dec = evaluate_pretool_hook(parse_pretool_hook_json(edit_prod), PreToolHookConfig())
    assert dec.decision == PreToolDecisionKind.DENY


@given(
    prefix_dir=st.sampled_from(
        ["src", "tests", "test", "internal/auth", "pkg/core", "src/myapp/tests", "packages/ui/src"]
    ),
    filename=st.sampled_from(
        [
            "core.py",
            "test_core.py",
            "helper.py",
            "auth.go",
            "auth_test.go",
            "app.ts",
            "app.test.ts",
            "lib.rs",
        ]
    ),
)
@settings(max_examples=50, deadline=None)
def test_property_partition_permit_paths_matches_is_test_source_path(
    prefix_dir: str,
    filename: str,
) -> None:
    """INV-203 (FND-SMT-003): partition_permit_paths agrees 1:1 with guards.is_test_source_path."""
    rel = f"{prefix_dir}/{filename}"
    t_set, i_set = partition_permit_paths((rel,))
    if is_test_source_path(rel):
        assert t_set == frozenset({rel}) and i_set == frozenset()
    else:
        assert t_set == frozenset() and i_set == frozenset({rel})


def test_mandate_partition_locks_src_tests_helper_in_instrument_red(tmp_path: Path) -> None:
    """Companion regression check verifying PreToolUse locks src/**/tests/*.py in RED phase."""
    _assert_instrument_red_locks_src_tests_helper(tmp_path)
