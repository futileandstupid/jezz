"""Round 6 Wave 1: Layout-anchored test path classification and Sec001AllowlistPolicy tests."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from jezz.codes import parse_go_unit, parse_rust_unit, parse_source_unit, parse_typescript_unit
from jezz.codes.ast_utils import infer_is_test_file
from jezz.codes.permits import BinaryExecSpec, Sec001AllowlistPolicy
from jezz.guards import is_test_source_path


def _assert_parsed_unit_is_prod(prod_path: str) -> None:
    if prod_path.endswith(".py"):
        assert infer_is_test_file(prod_path) is False
        assert parse_source_unit(prod_path, "X: int = 1\n").is_test_file is False
        return
    if prod_path.endswith(".rs"):
        assert parse_rust_unit(prod_path, "pub fn val() -> i32 { 1 }\n").is_test_file is False
        return
    if prod_path.endswith((".ts", ".tsx")):
        assert (
            parse_typescript_unit(prod_path, "export const x: number = 1;\n").is_test_file is False
        )
        return
    assert (
        parse_go_unit(prod_path, "package ledger\nfunc Val() int { return 1 }\n").is_test_file
        is False
    )


@pytest.mark.parametrize(
    "prod_path",
    [
        "src/ab_test.py",
        "src/conftest.py",
        "src/pkg/ab_test.py",
        "src/pkg/conftest.py",
        "src/pkg/test_runner.py",
        "src/pkg/test/billing.py",
        "src/pkg/tests/shadow_prod.py",
        "packages/member/src/pkg/ab_test.py",
        "packages/member/src/pkg/conftest.py",
        "mypkg/ab_test.py",
        "mypkg/conftest.py",
        "src/ab_test.rs",
        "src/conftest.rs",
        "crates/engine/src/ab_test.rs",
        "src/test/service.ts",
        "src/ab_test.ts",
        "internal/ledger/account.go",
    ],
)
def test_inv_0601_production_paths_never_classify_as_tests(prod_path: str) -> None:
    """INV-0601: Production source roots never classify as test modules."""
    assert is_test_source_path(prod_path) is False
    _assert_parsed_unit_is_prod(prod_path)


@pytest.mark.parametrize(
    "test_path",
    [
        "tests/test_core.py",
        "tests/conftest.py",
        "tests/helpers/fixture_builder.py",
        "test/helpers/sample_case.py",
        "packages/member/tests/test_api.py",
        "pydantic/tests/test_main.py",
        "test_root.py",
        "root_test.py",
        "conftest.py",
        "tests/integration.rs",
        "benches/throughput.rs",
        "crates/engine/tests/smoke_test.rs",
        "src/widget.test.ts",
        "src/escrow.spec.tsx",
        "src/__tests__/helper.ts",
        "tests/escrow.test.ts",
        "internal/ledger/account_test.go",
        "account_test.go",
    ],
)
def test_inv_0601_canonical_test_suites_classify_as_tests(test_path: str) -> None:
    """INV-0601: Dedicated test directories and language-enforced test files return True."""
    assert is_test_source_path(test_path) is True


@settings(max_examples=30, deadline=None)
@given(
    subpkg=st.from_regex(r"[a-z][a-z0-9_]{1,10}", fullmatch=True),
    stem=st.sampled_from(("ab_test.py", "conftest.py", "test_feature.py", "smoke_test.rs")),
)
def test_inv_0601_property_src_rooted_py_and_rs_never_exempt(subpkg: str, stem: str) -> None:
    """Property: any .py or .rs module anywhere under src/ evaluates to non-test."""
    assert is_test_source_path(f"src/{subpkg}/{stem}") is False
    assert is_test_source_path(f"packages/{subpkg}/src/{stem}") is False


def test_inv_0602_sec001_allowlist_policy_accepts_domain_binaries_and_blocks_shells() -> None:
    """INV-0602: Sec001AllowlistPolicy validates ffmpeg/docker and rejects shells/interpreters."""
    policy = Sec001AllowlistPolicy(
        allowed_binaries={
            "ffmpeg": BinaryExecSpec(
                allowed_flags=frozenset({"-y", "-i", "-vn", "-f"}),
                value_flags=frozenset({"-i", "-f"}),
                require_double_dash=False,
            ),
            "docker": BinaryExecSpec(
                allowed_subcommands=frozenset({"inspect", "logs", "ps"}),
                allowed_flags=frozenset({"--format", "--tail"}),
                value_flags=frozenset({"--format", "--tail"}),
                require_double_dash=True,
            ),
        }
    )
    assert "ffmpeg" in policy.allowed_binaries
    assert policy.allowed_binaries["ffmpeg"].require_double_dash is False
    assert policy.allowed_binaries["docker"].require_double_dash is True

    for forbidden in (
        "sh",
        "bash",
        "zsh",
        "cmd.exe",
        "powershell",
        "pwsh",
        "env",
        "sudo",
        "doas",
        "timeout",
        "xargs",
        "python",
        "python3",
        "python3.14",
        "node",
        "bun",
        "deno",
        "npx",
        "uv",
        "perl",
        "ruby",
        "lua",
        "php",
        "awk",
        "sed",
        "find",
        "ssh",
    ):
        with pytest.raises(ValidationError):
            Sec001AllowlistPolicy(allowed_binaries={forbidden: BinaryExecSpec()})

    for bad_flag in ("-c", "--command", "-e", "--eval", "--to-command", "-exec"):
        with pytest.raises(ValidationError):
            BinaryExecSpec(allowed_flags=frozenset({bad_flag}))
