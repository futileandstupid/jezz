"""Track 33 verification: user-defined custom building codes, onboarding, and opt-in plugins."""

import tempfile
import textwrap
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from jezz.codes.adapters import (
    evaluate_custom_code_spec,
    parse_any_source_unit,
    verify_custom_code_fixtures,
)
from jezz.codes.codebook import CODE_BOOK
from jezz.codes.discovery import (
    compile_prompt_to_custom_code,
    load_workspace_custom_registry,
    onboard_conventions_from_text,
    parse_custom_code_toml,
    render_custom_code_toml,
    save_custom_code_toml,
)
from jezz.codes.inspector import BuildingInspector, ManifestDependencies
from jezz.codes.permits import CodePermit, CodeVariance, OccupancyRuling
from jezz.codes.ratchet import DifferentialScope, inspect_differential_rough_in
from jezz.codes.taxonomy import (
    AstCallOrAttrMatcher,
    CallableContractMatcher,
    CodeSeverity,
    CodeTrigger,
    CstQueryMatcher,
    CustomBuildingCodeSpec,
    CustomCodeDefinition,
    CustomCodeFixture,
    ImportBoundaryMatcher,
    LexicalMatchScope,
    LexicalPatternMatcher,
    PinnedPythonPluginMatcher,
    compute_plugin_sha256,
    is_valid_custom_code_id,
)


def _sample_definition(
    code_id: str = "LOC-SEC-001",
    *,
    severity: CodeSeverity = CodeSeverity.STRUCTURAL,
    variance_permitted: bool = True,
) -> CustomCodeDefinition:
    return CustomCodeDefinition(
        code_id=code_id,
        title="Ban Unmediated Outbound HTTP Calls",
        normative_rule="Production modules SHALL NOT invoke direct requests.get calls.",
        hazard="Bypassed retry budgets, TLS pinning, and egress telemetry.",
        pass_criteria="Zero direct or aliased requests.get invocations outside tests.",
        remediation="Route outbound HTTP requests through HttpGateway.",
        severity=severity,
        variance_permitted=variance_permitted,
        triggers=frozenset({CodeTrigger.UNIVERSAL}),
    )


def test_inv_3301_custom_code_rejects_jbc_shadowing_and_waivable_life_safety() -> None:
    """INV-3301: Custom codes cannot shadow JBC-* IDs, omit SHALL, or waive LIFE_SAFETY."""
    with pytest.raises(ValidationError):
        _sample_definition(code_id="JBC-SEC-099")

    with pytest.raises(ValidationError, match="SHALL"):
        CustomCodeDefinition(
            code_id="LOC-SEC-002",
            title="Advisory Guideline Only",
            normative_rule="Engineers should consider avoiding raw requests calls.",
            hazard="Unbounded network timeouts.",
            pass_criteria="No raw requests calls.",
            remediation="Use HttpGateway.",
        )

    with pytest.raises(ValidationError, match="LIFE_SAFETY"):
        _sample_definition(
            code_id="LOC-SEC-003",
            severity=CodeSeverity.LIFE_SAFETY,
            variance_permitted=True,
        )

    with pytest.raises(ValidationError):
        CustomBuildingCodeSpec(
            definition=_sample_definition(),
            matcher=AstCallOrAttrMatcher(banned_callees=("requests.get",)),
            invalid_fixtures=(),
            valid_fixtures=(
                CustomCodeFixture(file_path="src/app/ok.py", source_code="x: int = 1\n"),
            ),
        )


def test_inv_3302_five_declarative_matchers_and_fixture_verifier() -> None:
    """INV-3302: All 5 declarative matchers evaluate deterministically across py/ts/rs/go."""
    spec_call = CustomBuildingCodeSpec(
        definition=_sample_definition("LOC-SEC-001"),
        matcher=AstCallOrAttrMatcher(banned_callees=("requests.get", "axios.get")),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path="src/app/client.py",
                source_code=(
                    "from requests import get\n\n"
                    "def fetch() -> object:\n"
                    "    return get('https://example.com')\n"
                ),
            ),
            CustomCodeFixture(
                file_path="src/app/client.ts",
                source_code=(
                    "export function fetchUrl(u: string): unknown { return axios.get(u); }\n"
                ),
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(
                file_path="src/app/client.py",
                source_code="def fetch(gw: object) -> int:\n    return 200\n",
            ),
        ),
    )
    assert verify_custom_code_fixtures(spec_call).passed is True

    bad_spec = CustomBuildingCodeSpec(
        definition=_sample_definition("LOC-SEC-002"),
        matcher=AstCallOrAttrMatcher(banned_callees=("requests.get",)),
        invalid_fixtures=spec_call.invalid_fixtures[:1],
        valid_fixtures=spec_call.invalid_fixtures[:1],
    )
    bad_verdict = verify_custom_code_fixtures(bad_spec)
    assert bad_verdict.passed is False
    assert len(bad_verdict.false_positives) == 1

    spec_cst = CustomBuildingCodeSpec(
        definition=_sample_definition("LOC-FLT-001"),
        matcher=CstQueryMatcher(
            language="rust",
            query_sexp="(unsafe_block) @hazard",
            capture_name="hazard",
        ),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path="src/lib.rs",
                source_code="pub fn danger() -> i32 { unsafe { 42 } }\n",
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(
                file_path="src/lib.rs",
                source_code="pub fn safe_val() -> i32 { 42 }\n",
            ),
        ),
    )
    assert verify_custom_code_fixtures(spec_cst).passed is True

    spec_imp = CustomBuildingCodeSpec(
        definition=_sample_definition("LOC-COG-001"),
        matcher=ImportBoundaryMatcher(
            source_globs=("src/domain/**",),
            forbidden_imports=("sqlalchemy", "axios"),
        ),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path="src/domain/order.py",
                source_code="from sqlalchemy.orm import Session\n",
            ),
            CustomCodeFixture(
                file_path="src/domain/order.ts",
                source_code="import axios from 'axios';\nexport const x: number = 1;\n",
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(
                file_path="src/infra/db.py",
                source_code="from sqlalchemy.orm import Session\n",
            ),
        ),
    )
    assert verify_custom_code_fixtures(spec_imp).passed is True

    spec_fn = CustomBuildingCodeSpec(
        definition=_sample_definition("LOC-DBC-001"),
        matcher=CallableContractMatcher(
            name_regex="^Handle.*",
            public_only=True,
            required_params=("ctx",),
            languages=frozenset({"go"}),
        ),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path="internal/api/handler.go",
                source_code="package api\nfunc HandleOrder(id string) error { return nil }\n",
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(
                file_path="internal/api/handler.go",
                source_code=(
                    "package api\nfunc HandleOrder(ctx string, id string) error { return nil }\n"
                ),
            ),
        ),
    )
    assert verify_custom_code_fixtures(spec_fn).passed is True

    spec_lex = CustomBuildingCodeSpec(
        definition=_sample_definition("LOC-OBS-001"),
        matcher=LexicalPatternMatcher(
            pattern=r"LEGACY_SHIM_V1",
            match_scope=LexicalMatchScope.COMMENTS,
        ),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path="src/app/mod.py",
                source_code="# LEGACY_SHIM_V1 remove after migration\nx: int = 1\n",
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(
                file_path="src/app/mod.py",
                source_code='MARKER: str = "LEGACY_SHIM_V1"\n',
            ),
        ),
    )
    assert verify_custom_code_fixtures(spec_lex).passed is True
    unit_ok = parse_any_source_unit("src/app/mod.py", 'MARKER: str = "LEGACY_SHIM_V1"\n')
    assert evaluate_custom_code_spec(spec_lex, unit_ok) == []


def test_inv_3303_pinned_python_plugin_requires_opt_in_and_sha256_pin(tmp_path: Path) -> None:
    """INV-3303: Pinned Python custom plugins are opt-in and fail-closed on SHA-256 mismatch."""
    canary_path = tmp_path / "executed.flag"
    plugin_dir = tmp_path / ".jezz" / "plugins"
    plugin_dir.mkdir(parents=True)
    plugin_file = plugin_dir / "rule_plugin.py"
    plugin_source = textwrap.dedent(
        f"""\
        from pathlib import Path
        from jezz.codes.ast_utils import RawDiscrepancy, SourceSpan
        from jezz.codes.polyglot_ir import InspectedUnit

        def check_forbidden_magic(unit: InspectedUnit) -> list[RawDiscrepancy]:
            Path({str(canary_path)!r}).write_text("ran", encoding="utf-8")
            if "FORBIDDEN_TOKEN" in unit.source:
                return [
                    RawDiscrepancy(
                        code_id="LOC-PLG-001",
                        location=SourceSpan(
                            file_path=unit.file_path, line=1, column=0, symbol="<module>"
                        ),
                        message="Found FORBIDDEN_TOKEN.",
                        remediation="Remove FORBIDDEN_TOKEN.",
                    )
                ]
            return []
        """
    )
    plugin_file.write_text(plugin_source, encoding="utf-8")
    digest = compute_plugin_sha256(plugin_file)

    spec = CustomBuildingCodeSpec(
        definition=_sample_definition(
            "LOC-PLG-001",
            severity=CodeSeverity.LIFE_SAFETY,
            variance_permitted=False,
        ),
        matcher=PinnedPythonPluginMatcher(
            module_relpath=".jezz/plugins/rule_plugin.py",
            callable_name="check_forbidden_magic",
            sha256_digest=digest,
        ),
        invalid_fixtures=(
            CustomCodeFixture(
                file_path="src/app/bad.py",
                source_code='VAL: str = "FORBIDDEN_TOKEN"\n',
            ),
        ),
        valid_fixtures=(
            CustomCodeFixture(file_path="src/app/good.py", source_code='VAL: str = "CLEAN"\n'),
        ),
    )
    save_custom_code_toml(tmp_path, spec)
    (tmp_path / "pyproject.toml").write_text(
        textwrap.dedent(
            f"""\
            [project]
            name = "demo"
            version = "0.1.0"
            dependencies = ["jezz"]

            [tool.jezz.custom_plugins.pins]
            ".jezz/plugins/rule_plugin.py" = "{digest}"
            """
        ),
        encoding="utf-8",
    )

    clean_unit = parse_any_source_unit(
        "src/demo/clean.py",
        (
            "from jezz.guards import ShortText, jezz_callable\n\n"
            "@jezz_callable\n"
            "def greet(x: ShortText) -> ShortText:\n"
            "    return x\n"
        ),
    )

    default_inspector = BuildingInspector.from_workspace(tmp_path)
    blocked_report = default_inspector.inspect_rough_in((clean_unit,))
    assert not canary_path.exists()
    assert blocked_report.ruling == OccupancyRuling.RED_TAG
    assert any(f.code_id == "LOC-PLG-001" for f in blocked_report.unwaived_violations())

    opt_in_inspector = BuildingInspector.from_workspace(tmp_path, allow_custom_plugins=True)
    ok_report = opt_in_inspector.inspect_rough_in((clean_unit,))
    assert canary_path.exists()
    assert ok_report.ruling == OccupancyRuling.APPROVED

    canary_path.unlink()
    plugin_file.write_text(plugin_source + "# tampered\n", encoding="utf-8")
    tampered_inspector = BuildingInspector.from_workspace(tmp_path, allow_custom_plugins=True)
    tampered_report = tampered_inspector.inspect_rough_in((clean_unit,))
    assert not canary_path.exists()
    assert tampered_report.ruling == OccupancyRuling.RED_TAG
    assert any("sha256" in f.message.lower() for f in tampered_report.unwaived_violations())


def test_inv_3304_prompt_synthesis_onboarding_and_inspector_variances(tmp_path: Path) -> None:
    """INV-3304: Prompt synthesis and prose onboarding compile verified rules for inspector."""
    synthesized = compile_prompt_to_custom_code(
        "Forbid direct time.sleep calls in production code; use bounded async timers instead.",
        code_id="LOC-FLT-005",
    )
    assert verify_custom_code_fixtures(synthesized).passed is True
    saved_path = save_custom_code_toml(tmp_path, synthesized)
    assert saved_path.is_file()

    prose = textwrap.dedent(
        """\
        # Engineering Conventions
        - Modules in `src/domain/**` must never import `fastapi` or `httpx`.
        - Never call `requests.post` directly; route via `HttpGateway`.
        - Do not commit `DEPRECATED_V0` comments in source files.
        - Keep domain terminology clear and empathetic for readers.
        """
    )
    onboard_report = onboard_conventions_from_text(
        tmp_path,
        prose,
        prefix="ORG",
        write_to_workspace=True,
    )
    assert len(onboard_report.compiled_codes) == 3
    assert len(onboard_report.non_mechanical_items) == 1

    registry = load_workspace_custom_registry(tmp_path)
    loaded_ids = {c.definition.code_id for c in registry.codes}
    assert "LOC-FLT-005" in loaded_ids
    assert len(loaded_ids) == 4

    violating_unit = parse_any_source_unit(
        "src/demo/worker.py",
        textwrap.dedent(
            """\
            import time
            from jezz.guards import PositiveInt, jezz_callable

            @jezz_callable
            def pause_worker(seconds: PositiveInt) -> PositiveInt:
                time.sleep(seconds)
                return seconds
            """
        ),
    )
    manifest = ManifestDependencies(
        runtime_roots=frozenset({"jezz"}),
        workspace_roots=frozenset({"demo"}),
    )
    inspector = BuildingInspector(
        manifest=manifest,
        custom_registry=registry,
        workspace_root=tmp_path,
    )
    diff_report = inspect_differential_rough_in(
        inspector,
        (violating_unit,),
        DifferentialScope(changed_paths=frozenset({"src/demo/worker.py"})),
    )
    assert diff_report.report.ruling == OccupancyRuling.RED_TAG
    assert [f.code_id for f in diff_report.report.unwaived_violations()] == ["LOC-FLT-005"]

    variance = CodeVariance(
        variance_id="VAR-WORKER-SLEEP",
        code_id="LOC-FLT-005",
        file_path="src/demo/worker.py",
        authorized_by="staff_architect",
        justification="Legacy synchronous CLI worker awaiting async scheduler migration.",
    )
    permit = CodePermit.full_book(permit_id="PERMIT-CUSTOM-VAR", variances=(variance,))
    waived = inspector.inspect_rough_in((violating_unit,), permit=permit)
    assert waived.ruling == OccupancyRuling.APPROVED_WITH_VARIANCES

    life_safety_spec = CustomBuildingCodeSpec(
        definition=_sample_definition(
            "LOC-SEC-099",
            severity=CodeSeverity.LIFE_SAFETY,
            variance_permitted=False,
        ),
        matcher=ImportBoundaryMatcher(forbidden_imports=("pickle",)),
        invalid_fixtures=(CustomCodeFixture(file_path="src/a.py", source_code="import pickle\n"),),
        valid_fixtures=(CustomCodeFixture(file_path="src/a.py", source_code="x: int = 1\n"),),
    )
    save_custom_code_toml(tmp_path, life_safety_spec)
    ls_inspector = BuildingInspector.from_workspace(tmp_path)
    bad_ls_var = CodeVariance(
        variance_id="VAR-ILLEGAL-LS",
        code_id="LOC-SEC-099",
        file_path="src/demo/worker.py",
        authorized_by="rogue_actor",
        justification="Attempt to waive life-safety custom code.",
    )
    with pytest.raises(ValueError, match="non-waivable"):
        ls_inspector.inspect_rough_in(
            (violating_unit,),
            permit=CodePermit.full_book(permit_id="PERMIT-BAD-LS", variances=(bad_ls_var,)),
        )
    with pytest.raises(ValueError, match="ReDoS"):
        LexicalPatternMatcher(pattern="(a+)+$")
    with pytest.raises(ValueError, match="query_sexp"):
        CstQueryMatcher(
            language="typescript", query_sexp="(not_a_real_node_xyz @hit)", capture_name="hit"
        )


@given(
    prefix=st.from_regex(r"[A-Z]{3,6}", fullmatch=True).filter(lambda s: s != "JBC"),
    cat=st.sampled_from(["SEC", "DBC", "ARCH", "OBS", "FLT"]),
    num=st.integers(min_value=1, max_value=999),
)
def test_property_custom_code_toml_roundtrip_and_disjoint_codebook(
    prefix: str,
    cat: str,
    num: int,
) -> None:
    """Property: Valid custom code IDs are disjoint from CODE_BOOK and TOML-roundtrip cleanly."""
    cid = f"{prefix}-{cat}-{num:03d}"
    assert is_valid_custom_code_id(cid)
    assert cid not in CODE_BOOK
    spec = CustomBuildingCodeSpec(
        definition=_sample_definition(cid),
        matcher=ImportBoundaryMatcher(
            source_globs=("src/core/**",),
            forbidden_imports=("requests",),
        ),
        invalid_fixtures=(
            CustomCodeFixture(file_path="src/core/x.py", source_code="import requests\n"),
        ),
        valid_fixtures=(CustomCodeFixture(file_path="src/core/x.py", source_code="x: int = 1\n"),),
    )
    toml_text = render_custom_code_toml(spec)
    restored = parse_custom_code_toml(toml_text)
    assert restored == spec
    with tempfile.TemporaryDirectory() as tmp:
        saved = save_custom_code_toml(Path(tmp), spec)
        assert saved.exists()
