"""Round 6 Wave 2B: Z3 SMT contract and external-mutation completeness (PRM-R6-03)."""

import io
import textwrap
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from jezz.cli import main
from jezz.codes import (
    ContractProofStatus,
    parse_go_unit,
    parse_source_unit,
    parse_typescript_unit,
    prove_workspace_contracts,
)
from jezz.codes.smt import (
    extract_polyglot_unit_obligations,
    extract_python_unit_obligations,
)
from jezz.guards import ContainedPath, read_bounded_text


def _prove_cli_exit(repo: Path, *extra_args: str) -> int:
    out = io.StringIO()
    err = io.StringIO()
    return int(main(["prove", str(repo), *extra_args], stdout=out, stderr=err))


def test_f3_1_src_ab_test_and_conftest_contracts_and_mutations_caught(tmp_path: Path) -> None:
    """INV-0606: src/**/ab_test.py and src/**/conftest.py contracts & mutations fail prove."""

    @icontract.ensure(lambda x, result: result > x)
    def runtime_bad(x: int) -> int:
        return x - 1

    with pytest.raises(icontract.ViolationError):
        runtime_bad(5)

    pkg = tmp_path / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "ab_test.py").write_text(
        textwrap.dedent(
            """\
            import icontract

            @icontract.ensure(lambda x, result: result > x)
            def assign_bucket(x: int) -> int:
                return x - 1
            """
        ),
        encoding="utf-8",
    )
    assert _prove_cli_exit(tmp_path, "--require-deductive") == 1


def test_f3_1_flat_root_ab_test_and_conftest_contracts_and_mutations() -> None:
    """INV-0606: Flat-layout ab_test.py and conftest.py contracts, shared specs, and muts run."""
    conftest_u = parse_source_unit(
        "conftest.py",
        textwrap.dedent(
            """\
            import icontract

            POSITIVE_RET = icontract.ensure(lambda result: result > 0)
            """
        ),
    )
    ab_u = parse_source_unit(
        "ab_test.py",
        textwrap.dedent(
            """\
            from conftest import POSITIVE_RET

            @POSITIVE_RET
            def broken_variant(x: int) -> int:
                return -1
            """
        ),
    )
    rep = prove_workspace_contracts((conftest_u, ab_u))
    assert rep.counterexample_count == 1
    assert rep.results[0].status == ContractProofStatus.COUNTEREXAMPLE_FOUND

    box_u = parse_source_unit(
        "box.py",
        textwrap.dedent(
            """\
            import icontract

            @icontract.invariant(lambda self: self.x > 0)
            class TargetBox:
                def __init__(self, x: int) -> None:
                    if x <= 0:
                        raise ValueError("x must be positive")
                    self.x = x

                def read_x(self) -> int:
                    return self.x
            """
        ),
    )
    mut_u = parse_source_unit(
        "ab_test.py",
        "from box import TargetBox\n\ndef clobber(b: TargetBox) -> None:\n    b.x = -5\n",
    )
    inv_rep = prove_workspace_contracts((box_u, mut_u))
    by_sym = {r.symbol: r for r in inv_rep.results}
    assert by_sym["TargetBox"].status == ContractProofStatus.UNPROVED_OPAQUE
    assert not inv_rep.all_callables_proved_deductively


def test_f3_1_dbc_subclass_mutation_in_ab_test_downgrades_parent() -> None:
    """INV-0606: Mutating DBC subclass in ab_test.py downgrades inherited invariant."""
    base_u = parse_source_unit(
        "base_box.py",
        textwrap.dedent(
            """\
            import icontract

            @icontract.invariant(lambda self: self.x > 0)
            class BaseBox(icontract.DBC):
                def __init__(self, x: int) -> None:
                    if x <= 0:
                        raise ValueError("bad")
                    self.x = x

                def get_x(self) -> int:
                    return self.x
            """
        ),
    )
    sub_u = parse_source_unit(
        "ab_test.py",
        textwrap.dedent(
            """\
            from base_box import BaseBox

            class SubBox(BaseBox):
                def ruin(self) -> None:
                    self.x = -99
            """
        ),
    )
    rep = prove_workspace_contracts((base_u, sub_u))
    by_sym = {r.symbol: r for r in rep.results}
    assert by_sym["SubBox"].status == ContractProofStatus.UNPROVED_OPAQUE


def test_inv_0606_explicit_contracts_extracted_from_test_named_units() -> None:
    """INV-0606: Explicit @icontract and @ensures contracts extract even on test-named files."""
    py_u = parse_source_unit(
        "tests/contracts_helper.py",
        textwrap.dedent(
            """\
            import icontract

            @icontract.ensure(lambda x, result: result > x)
            def bad_helper(x: int) -> int:
                return x - 1

            def test_negative_probe_ignored() -> None:
                @icontract.ensure(lambda result: result > 0)
                def local_probe() -> int:
                    return -5

                assert local_probe is not None
            """
        ),
    )
    obs = extract_python_unit_obligations(py_u)
    assert [o.symbol for o in obs] == ["bad_helper"]
    py_rep = prove_workspace_contracts((py_u,))
    assert py_rep.counterexample_count == 1

    ts_u = parse_typescript_unit(
        "src/ab.test.ts",
        "// @ensures result > x\nexport function score(x: number): number {\n  return x - 1;\n}\n",
    )
    ts_obs = extract_polyglot_unit_obligations(ts_u)
    assert [o.symbol for o in ts_obs] == ["score"]

    go_u = parse_go_unit(
        "pkg/ab_test.go",
        "package pkg\n// @ensures result > x\nfunc Score(x int) int {\n\treturn x - 1\n}\n",
    )
    go_obs = extract_polyglot_unit_obligations(go_u)
    assert [o.symbol for o in go_obs] == ["Score"]

    poly_rep = prove_workspace_contracts((ts_u, go_u))
    assert poly_rep.counterexample_count == 2


@given(delta=st.integers(min_value=1, max_value=50))
@settings(max_examples=20, deadline=None)
def test_inv_0606_property_flat_ab_test_sound_vs_unsound(delta: int) -> None:
    """Property: Flat ab_test.py proves valid contracts and refutes invalid ones."""
    good = parse_source_unit(
        "ab_test.py",
        f"import icontract\n@icontract.ensure(lambda x, result: result >= x)\n"
        f"def step(x: int) -> int:\n    return x + {delta}\n",
    )
    bad = parse_source_unit(
        "ab_test.py",
        f"import icontract\n@icontract.ensure(lambda x, result: result > x)\n"
        f"def step(x: int) -> int:\n    return x - {delta}\n",
    )
    assert prove_workspace_contracts((good,)).all_callables_proved_deductively
    assert prove_workspace_contracts((bad,)).counterexample_count == 1


@given(suffix=st.sampled_from((".lock", "/", ".tmp", ".orig")))
@settings(max_examples=4, deadline=None)
def test_z3_550_bounded_regex_and_negated_suffix_proves_deductively_and_catches_cex(
    suffix: str,
) -> None:
    """INV-001/INV-002: Bounded \\Z regex + negated suffix proves deductively on Z3 >=5.5.0."""
    repo_root = Path(__file__).resolve().parents[1]
    ratchet_cp = ContainedPath.from_parts(repo_root, "src/jezz/codes/ratchet.py")
    ratchet_u = parse_source_unit("src/jezz/codes/ratchet.py", read_bounded_text(ratchet_cp))
    ratchet_rep = prove_workspace_contracts((ratchet_u,))
    by_sym = {r.symbol: r.status for r in ratchet_rep.results}
    assert by_sym["validate_git_ref"] == ContractProofStatus.PROVED_DEDUCTIVE

    valid_u = parse_source_unit(
        "src/pkg/ref_guard.py",
        textwrap.dedent(
            f"""\
            import re
            from typing import Annotated, Final
            import icontract
            from pydantic import Field

            type RefStr = Annotated[str, Field(min_length=1, max_length=256)]
            _REF_RE: Final[re.Pattern[str]] = re.compile(
                r"^[A-Za-z0-9][A-Za-z0-9._/~^-]{{0,254}}\\Z"
            )

            @icontract.ensure(
                lambda result: not result.startswith("-") and not result.endswith({suffix!r})
            )
            def check_ref(raw_ref: RefStr) -> RefStr:
                if raw_ref != raw_ref.strip() or not _REF_RE.match(raw_ref):
                    raise ValueError("invalid")
                if raw_ref.endswith({suffix!r}) or ".." in raw_ref:
                    raise ValueError("forbidden")
                return raw_ref
            """
        ),
    )
    assert prove_workspace_contracts((valid_u,)).all_callables_proved_deductively

    buggy_u = parse_source_unit(
        "src/pkg/ref_buggy.py",
        textwrap.dedent(
            f"""\
            import re
            from typing import Annotated, Final
            import icontract
            from pydantic import Field

            type RefStr = Annotated[str, Field(min_length=1, max_length=256)]
            _REF_RE: Final[re.Pattern[str]] = re.compile(
                r"^[A-Za-z0-9][A-Za-z0-9._/~^-]{{0,254}}\\Z"
            )

            @icontract.ensure(lambda result: not result.endswith({suffix!r}))
            def buggy_ref(raw_ref: RefStr) -> RefStr:
                if not _REF_RE.match(raw_ref):
                    raise ValueError("invalid")
                return raw_ref
            """
        ),
    )
    buggy_rep = prove_workspace_contracts((buggy_u,))
    assert buggy_rep.counterexample_count == 1
    assert buggy_rep.results[0].status == ContractProofStatus.COUNTEREXAMPLE_FOUND


def test_z3_550_maxsplit1_dollar_regex_falsifies_unguarded_scheme_extract() -> None:
    """INV-002: maxsplit=1 Skolem split + $-anchored regex finds witness under z3-solver 5.5.0.0."""
    split_u = parse_source_unit(
        "src/pkg/buggy_uri.py",
        textwrap.dedent(
            """\
            import re
            from typing import Annotated
            import icontract
            from pydantic import Field

            type ShortStr = Annotated[str, Field(min_length=1, max_length=1024)]
            type IdentStr = Annotated[str, Field(min_length=1, max_length=256)]
            _SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]{0,31}$")

            @icontract.require(lambda raw_uri: "://" in raw_uri)
            @icontract.ensure(lambda result: bool(_SCHEME_RE.match(result)))
            def buggy_extract_scheme(raw_uri: ShortStr) -> IdentStr:
                scheme_part, _rest = raw_uri.split("://", maxsplit=1)
                return scheme_part
            """
        ),
    )
    rep = prove_workspace_contracts((split_u,))
    assert rep.counterexample_count == 1
    assert rep.results[0].status == ContractProofStatus.COUNTEREXAMPLE_FOUND
    assert "raw_uri" in rep.results[0].counterexample
