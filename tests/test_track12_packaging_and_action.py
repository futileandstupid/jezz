"""Track 12: Release v0.2.0 metadata parity and reusable composite GitHub Action verification."""

import os
import re
import shutil
import subprocess
import sys
import tarfile
import textwrap
import tomllib
import zipfile
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from jezz import __version__
from jezz.behaviors import BehaviorGraph, build_greenfield_contract_first_graph
from jezz.codes import (
    CodePermit,
    GateAttestation,
    GateKind,
    build_workspace_inspector,
    compute_units_digest,
    discover_workspace_units,
    issue_certificate,
)
from jezz.guards import ContainedPath, read_bounded_text
from jezz.mcp_server import SERVER_VERSION
from jezz.methodology import (
    DomainInvariant,
    EngineeringDossier,
    EngineeringMandate,
    ModuleWriteScope,
    audit_pce_dossier,
)

_HOST_ROOT_TOKENS = ("/" + "Users" + "/", "/" + "home" + "/", "C:" + "\\\\")
_RAW_INPUT_INTERP_RE = re.compile(r"\$\{\{\s*inputs\.")

_SAMPLE_CALC_GO = textwrap.dedent(
    """\
    package cigate

    import "errors"

    var ErrNegativeAmount = errors.New("negative amount")

    func DoubleCents(amount int64) (int64, error) {
        if amount < 0 || amount > 1_000_000_000 {
            return 0, ErrNegativeAmount
        }
        return amount * 2, nil
    }
    """
)

_SAMPLE_CALC_TEST_GO = textwrap.dedent(
    """\
    package cigate

    import "testing"

    func TestDoubleCents(t *testing.T) {
        got, err := DoubleCents(25)
        if err != nil || got != 50 {
            t.Fatalf("expected 50, got %d (%v)", got, err)
        }
    }
    """
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _extract_composite_gate_script(action_text: str) -> str:
    marker = "      run: |\n"
    idx = action_text.find(marker)
    assert idx != -1, "Missing composite gate run block in action.yml"
    raw_block = action_text[idx + len(marker) :]
    lines = [line[8:] if line.startswith("        ") else line for line in raw_block.splitlines()]
    return "\n".join(lines) + "\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ("git", "-C", str(repo), *args),
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _seed_go_git_repo_and_dossier(tmp_path: Path) -> tuple[Path, Path]:
    ws = ContainedPath.from_parts(tmp_path, "target_repo").resolved_path
    ws.mkdir(parents=True, exist_ok=True)
    ContainedPath.from_parts(ws, "go.mod").resolved_path.write_text(
        "module example.com/cigate\n\ngo 1.24\n",
        encoding="utf-8",
    )
    ContainedPath.from_parts(ws, "calc.go").resolved_path.write_text(
        _SAMPLE_CALC_GO,
        encoding="utf-8",
    )
    ContainedPath.from_parts(ws, "calc_test.go").resolved_path.write_text(
        _SAMPLE_CALC_TEST_GO,
        encoding="utf-8",
    )
    _git(ws, "init", "-b", "main")
    _git(ws, "config", "user.email", "ci@jezz.local")
    _git(ws, "config", "user.name", "Jezz CI")
    _git(ws, "add", "go.mod")
    _git(ws, "commit", "-m", "chore: init go.mod")
    _git(ws, "add", "calc.go", "calc_test.go")
    _git(ws, "commit", "-m", "feat: add JBC-clean calc package")

    units = discover_workspace_units(ws)
    inspector = build_workspace_inspector(ws, units)
    permit = CodePermit.full_book(permit_id="PERMIT-CI-GATE-12")
    atts = (
        GateAttestation(
            gate_kind=GateKind.STATIC_TYPES,
            tool_name="go-vet",
            passed=True,
            exit_code=0,
            checks_executed=2,
            duration_ms=4.0,
            peak_memory_kb=512,
            summary="go vet clean",
        ),
        GateAttestation(
            gate_kind=GateKind.DYNAMIC_SUITE,
            tool_name="go-test",
            passed=True,
            exit_code=0,
            checks_executed=1,
            duration_ms=6.0,
            peak_memory_kb=512,
            summary="PASS",
        ),
    )
    final_rep = inspector.inspect_final(units, permit=permit, attestations=atts)
    cert = issue_certificate(
        final_rep,
        artifact_digest=compute_units_digest(units),
    )
    graph: BehaviorGraph = build_greenfield_contract_first_graph()
    mandate = EngineeringMandate(
        mandate_id="MND-CI-GATE-12",
        title="Verify composite GitHub Action gate and dossier audit",
        objective="Ensure DoubleCents rejects out-of-bounds inputs and doubles valid cents.",
        invariants=(
            DomainInvariant(
                invariant_id="INV-001",
                statement="DoubleCents doubles valid non-negative integer cents.",
                verification_symbol="TestDoubleCents",
            ),
        ),
        write_scopes=(
            ModuleWriteScope(
                scope_id="scope_calc",
                owned_files=frozenset({"calc.go", "calc_test.go"}),
                contract_symbols=("DoubleCents",),
            ),
        ),
    )
    dossier = EngineeringDossier(
        mandate=mandate,
        permit=permit,
        behavior_graph=graph,
        mutated_files=frozenset({"calc.go", "calc_test.go"}),
        inspection_report=final_rep,
        certificate=cert,
    )
    assert audit_pce_dossier(dossier, units).is_occupancy_sealed
    dossier_file = ContainedPath.from_parts(tmp_path, "dossier.json").resolved_path
    dossier_file.write_text(dossier.model_dump_json(indent=2), encoding="utf-8")
    return ws, dossier_file


def test_release_version_and_pyproject_metadata_parity() -> None:
    from jezz.plugin import classify_shell_command

    root = _repo_root()
    pyproject = tomllib.loads(read_bounded_text(ContainedPath.from_parts(root, "pyproject.toml")))
    project = pyproject["project"]
    assert project["name"] == "jezz"
    assert project["version"] == __version__
    assert __version__ == "0.9.2"
    assert __version__ == SERVER_VERSION
    assert project["requires-python"] == ">=3.14"
    assert project["scripts"]["jezz"] == "jezz.cli:main"
    urls = project["urls"]
    assert "https://github.com/futileandstupid/jezz" in urls["Repository"]

    citation = read_bounded_text(ContainedPath.from_parts(root, "CITATION.cff"))
    bp_pkg = read_bounded_text(
        ContainedPath.from_parts(root, "packages/jezz-blueprint/package.json")
    )
    assert 'version: "0.9.2"' in citation
    assert '"version": "0.9.2"' in bp_pkg

    rel_ok = "gh release create v0.9.2 --target main --title 'jezz v0.9.2' --notes-file notes.md"
    assert classify_shell_command(rel_ok)[0] is True
    assert classify_shell_command("gh release view v0.9.2") == (False, (), False)
    assert classify_shell_command("gh release create v0.9.2 .env")[0] is True
    assert classify_shell_command("gh release delete v0.9.2")[0] is True


def test_composite_github_action_and_workflow_dogfood_hygiene() -> None:
    root = _repo_root()
    action_txt = read_bounded_text(ContainedPath.from_parts(root, "action.yml"))
    workflow_txt = read_bounded_text(
        ContainedPath.from_parts(root, ".github/workflows/jbc-gate.yml")
    )

    assert 'using: "composite"' in action_txt
    for required_input in (
        "working-directory:",
        "mode:",
        "base-ref:",
        "language:",
        "permit:",
        "as-of:",
        "dossier:",
        "python-version:",
    ):
        assert required_input in action_txt
    assert "inspect-exit-code:" in action_txt
    assert "audit-exit-code:" in action_txt
    assert not any(tok in action_txt for tok in _HOST_ROOT_TOKENS)
    assert not any(tok in workflow_txt for tok in _HOST_ROOT_TOKENS)

    script_body = _extract_composite_gate_script(action_txt)
    assert _RAW_INPUT_INTERP_RE.search(script_body) is None
    assert "uses: ./" in workflow_txt

    release_txt = read_bounded_text(ContainedPath.from_parts(root, ".github/workflows/release.yml"))
    pyproject = tomllib.loads(read_bounded_text(ContainedPath.from_parts(root, "pyproject.toml")))
    assert pyproject["tool"]["jezz"]["gates"]["timeout_sec"] == 900.0
    assert "--final --gate-timeout 900" in workflow_txt
    assert "--final --gate-timeout 900" in release_txt
    assert not any(tok in release_txt for tok in _HOST_ROOT_TOKENS)


def test_composite_action_gate_script_end_to_end_differential_and_dossier(
    tmp_path: Path,
) -> None:
    root = _repo_root()
    action_txt = read_bounded_text(ContainedPath.from_parts(root, "action.yml"))
    script_file = ContainedPath.from_parts(tmp_path, "run_gate.sh").resolved_path
    script_file.write_text(_extract_composite_gate_script(action_txt), encoding="utf-8")
    ws, dossier_file = _seed_go_git_repo_and_dossier(tmp_path)

    gh_out = ContainedPath.from_parts(tmp_path, "gh_output.txt").resolved_path
    gh_sum = ContainedPath.from_parts(tmp_path, "gh_summary.md").resolved_path
    gh_out.write_text("", encoding="utf-8")
    gh_sum.write_text("", encoding="utf-8")

    env = {
        **os.environ,
        "JEZZ_ACTION_PATH": str(root),
        "JEZZ_PYTHON_VERSION": "3.14",
        "JEZZ_WORKDIR": str(ws),
        "JEZZ_MODE": "both",
        "JEZZ_BASE_REF": "HEAD~1",
        "JEZZ_EVENT_NAME": "push",
        "JEZZ_PR_BASE_REF": "",
        "JEZZ_LANGUAGES": "go",
        "JEZZ_PERMIT": "",
        "JEZZ_AS_OF": "",
        "JEZZ_DOSSIER": str(dossier_file),
        "GITHUB_OUTPUT": str(gh_out),
        "GITHUB_STEP_SUMMARY": str(gh_sum),
    }
    proc = subprocess.run(
        ("bash", str(script_file)),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=45,
    )
    assert proc.returncode == 0, f"Action failed: {proc.stderr}\n{proc.stdout}"
    out_kv = gh_out.read_text(encoding="utf-8")
    summary_md = gh_sum.read_text(encoding="utf-8")
    assert "inspect_rc=0" in out_kv
    assert "audit_rc=0" in out_kv
    assert "OCCUPANCY_SEALED" in summary_md


@given(
    salt=st.from_regex(r"[A-Za-z0-9_]{1,16}", fullmatch=True),
)
def test_property_units_digest_changes_under_any_source_mutation(salt: str) -> None:
    from jezz.codes import parse_go_unit

    baseline = parse_go_unit("calc.go", _SAMPLE_CALC_GO)
    mutated = parse_go_unit("calc.go", f"{_SAMPLE_CALC_GO}\n// {salt}\n")
    assert compute_units_digest((baseline,)) != compute_units_digest((mutated,))


def test_release_workflow_oidc_slsa_and_34_symbol_parity() -> None:
    """INV-018001: release.yml matches Gate 6 34-symbol Z3 proofs, keyless OIDC, and SLSA assets."""
    root = _repo_root()
    gate_txt = read_bounded_text(ContainedPath.from_parts(root, ".github/workflows/jbc-gate.yml"))
    rel_txt = read_bounded_text(ContainedPath.from_parts(root, ".github/workflows/release.yml"))
    gate_syms = set(re.findall(r"--symbol\s+([A-Za-z0-9_.]+)", gate_txt))
    rel_syms = set(re.findall(r"--symbol\s+([A-Za-z0-9_.]+)", rel_txt))
    assert len(gate_syms) >= 34
    assert rel_syms == gate_syms

    for required_token in (
        "if: vars.ENABLE_PYPI_PUBLISH == 'true'",
        "name: pypi",
        "id-token: write",
        "uv publish --trusted-publishing always dist/*",
        "actions/attest-build-provenance@",
        "dist-npm/*.tgz",
        "uvx --no-cache --from",
        "attach-release-assets:",
        "gh release upload",
        "SHA256SUMS.txt",
        '(cd packages/jezz-blueprint && npm pack --pack-destination "$DEST_NPM")',
        'TGZ_ENTRIES="$(tar -tzf "$TGZ_PATH")"',
    ):
        assert required_token in rel_txt, required_token
    assert "npm --prefix packages/jezz-blueprint pack" not in rel_txt
    assert "PYPI_API_TOKEN" not in rel_txt and "TWINE_PASSWORD" not in rel_txt

    getting_started = read_bounded_text(ContainedPath.from_parts(root, "docs/getting-started.md"))
    cli_ref = read_bounded_text(ContainedPath.from_parts(root, "docs/cli-and-mcp-reference.md"))
    assert f"jezz-blueprint-{__version__}.tgz" in getting_started
    assert "gh attestation verify" in getting_started
    assert "ENABLE_PYPI_PUBLISH" in cli_ref


def _assert_clean_archive_members(names: tuple[str, ...], tpl_prefix: str) -> None:
    forbidden = (
        "node_modules/",
        "__pycache__/",
        ".pytest_cache/",
        ".mypy_cache/",
        ".ruff_cache/",
        ".hypothesis/",
        "/target/",
    )
    bad = [n for n in names if any(tok in n for tok in forbidden)]
    assert not bad, f"Transient artifacts leaked into distribution: {bad[:5]}"
    for lang in ("python", "typescript", "rust", "go"):
        assert any(f"{tpl_prefix}/{lang}/" in n for n in names), (tpl_prefix, lang)


def test_hermetic_wheel_and_sdist_exclude_transient_artifacts(tmp_path: Path) -> None:
    """INV-018002: uv build emits clean wheel/sdist with _templates and hermetic CLI execution."""
    root = _repo_root()
    out_dir = ContainedPath.from_parts(tmp_path, "dist_py").resolved_path
    uv_bin = shutil.which("uv") or "uv"
    proc = subprocess.run(
        (uv_bin, "build", "--out-dir", str(out_dir)),
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"

    whl_path = ContainedPath.from_parts(out_dir, f"jezz-{__version__}-py3-none-any.whl")
    sdist_path = ContainedPath.from_parts(out_dir, f"jezz-{__version__}.tar.gz")
    assert whl_path.resolved_path.is_file() and sdist_path.resolved_path.is_file()

    with zipfile.ZipFile(whl_path.resolved_path) as zf:
        _assert_clean_archive_members(tuple(zf.namelist()), "jezz/_templates")
        unpack_dir = ContainedPath.from_parts(tmp_path, "wheel_site").resolved_path
        zf.extractall(unpack_dir)
    with tarfile.open(sdist_path.resolved_path, "r:gz") as tf:
        _assert_clean_archive_members(tuple(tf.getnames()), "templates")

    scaf_dir = ContainedPath.from_parts(tmp_path, "hermetic_py_svc").resolved_path
    driver = (
        "import pathlib, sys, jezz, jezz.cli; "
        "assert pathlib.Path(jezz.__file__).resolve().is_relative_to("
        "pathlib.Path(sys.argv[1]).resolve()); "
        "raise SystemExit(jezz.cli.main(tuple(sys.argv[2:])))"
    )
    env = {**os.environ, "PYTHONPATH": str(unpack_dir)}
    for cli_args in (
        ("init", str(scaf_dir), "--scaffold", "python"),
        ("inspect", str(scaf_dir)),
        ("prove", str(scaf_dir), "--require-deductive"),
    ):
        run = subprocess.run(
            (sys.executable, "-c", driver, str(unpack_dir), *cli_args),
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert run.returncode == 0, f"{cli_args} failed:\n{run.stdout}\n{run.stderr}"


def test_blueprint_npm_pack_tarball_entrypoints_and_esm_import(tmp_path: Path) -> None:
    """INV-018003: npm pack builds clean ./dist/index.{js,d.ts} tarball importable in Node ESM."""
    root = _repo_root()
    bp_dir = ContainedPath.from_parts(root, "packages/jezz-blueprint").resolved_path
    pack_out = ContainedPath.from_parts(tmp_path, "dist_npm").resolved_path
    pack_out.mkdir(parents=True, exist_ok=True)
    npm_bin = shutil.which("npm") or "npm"
    proc = subprocess.run(
        (npm_bin, "pack", "--pack-destination", str(pack_out)),
        cwd=bp_dir,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"

    tgz = ContainedPath.from_parts(pack_out, f"jezz-blueprint-{__version__}.tgz").resolved_path
    assert tgz.is_file()
    unpack_npm = ContainedPath.from_parts(tmp_path, "npm_unpacked").resolved_path
    unpack_npm.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tgz, "r:gz") as tf:
        names = set(tf.getnames())
        tf.extractall(unpack_npm, filter="data")
    assert {"package/package.json", "package/dist/index.js", "package/dist/index.d.ts"} <= names
    assert not any("tests/" in n or "src/" in n or "node_modules/" in n for n in names), names

    pkg_nm = ContainedPath.from_parts(unpack_npm, "package/node_modules").resolved_path
    pkg_nm.symlink_to(ContainedPath.from_parts(bp_dir, "node_modules").resolved_path)
    node_bin = shutil.which("node") or "node"
    esm_probe = (
        'import { BlueprintGraphSchema, renderCadBundle } from "./package/dist/index.js"; '
        'if (typeof renderCadBundle !== "function" || !BlueprintGraphSchema) process.exit(1);'
    )
    esm_run = subprocess.run(
        (node_bin, "--input-type=module", "-e", esm_probe),
        cwd=unpack_npm,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert esm_run.returncode == 0, f"{esm_run.stdout}\n{esm_run.stderr}"
