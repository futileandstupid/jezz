"""Falsification test suite for the path-contained plugin manifest loader."""

import json
from pathlib import Path
import tempfile

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

type ExpectedRejection = (
    ValueError | TypeError | icontract.ViolationError | BudgetExceededError
)
_REJECT_ERRORS: tuple[
    type[ValueError | TypeError | icontract.ViolationError | BudgetExceededError],
    ...,
] = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_manifest(
    target: Path,
    *,
    plugin_id: str = "sample-plugin",
    version_major: int | str | bool = 1,
    timeout_ms: int | str | bool = 500,
    entrypoints: list[str] | tuple[str, ...] = ("main",),
) -> str:
    payload = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": list(entrypoints),
        },
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")
    return payload


def _expect_rejected(
    root_dir: Path,
    rel_path: str,
    *,
    max_bytes: int = 65_536,
) -> None:
    with pytest.raises(_REJECT_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """Verify INV-001: traversal, outside absolute paths, and escaping symlinks fail."""
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_file = outside_dir / "secret.json"
    _write_manifest(outside_file, plugin_id="outside-plugin")

    inside_file = root_dir / "plugins" / "valid.json"
    _write_manifest(inside_file, plugin_id="valid-plugin")
    loaded = load_plugin_manifest(root_dir, "plugins/valid.json")
    assert loaded.plugin_id == "valid-plugin"

    _expect_rejected(root_dir, "../outside/secret.json")
    _expect_rejected(root_dir, "plugins/../../outside/secret.json")
    _expect_rejected(root_dir, str(outside_file))

    file_link = root_dir / "escape_file.json"
    file_link.symlink_to(outside_file)
    _expect_rejected(root_dir, "escape_file.json")

    dir_link = root_dir / "escape_dir"
    dir_link.symlink_to(outside_dir)
    _expect_rejected(root_dir, "escape_dir/secret.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """Verify INV-002: byte ceiling, extra keys, and scalar coercions are rejected."""
    root_dir = tmp_path / "root"
    root_dir.mkdir()

    valid_path = root_dir / "valid.json"
    valid_payload = _write_manifest(valid_path)
    _expect_rejected(root_dir, "valid.json", max_bytes=len(valid_payload) - 1)
    _expect_rejected(root_dir, "valid.json", max_bytes=0)
    _expect_rejected(root_dir, "valid.json", max_bytes=1_048_577)

    extra_path = root_dir / "extra.json"
    extra_path.write_text(
        json.dumps(
            {
                "plugin_id": "p1",
                "version_major": 1,
                "timeout_ms": 100,
                "entrypoints": ["run"],
                "undeclared_key": True,
            },
        ),
        encoding="utf-8",
    )
    _expect_rejected(root_dir, "extra.json")

    str_coercion_path = root_dir / "str_coercion.json"
    _write_manifest(str_coercion_path, version_major="1", timeout_ms="500")
    _expect_rejected(root_dir, "str_coercion.json")

    bool_coercion_path = root_dir / "bool_coercion.json"
    _write_manifest(bool_coercion_path, version_major=True, timeout_ms=False)
    _expect_rejected(root_dir, "bool_coercion.json")


@given(st.data())
def test_fuzz_valid_manifest_roundtrip(data: st.DataObject) -> None:
    """Fuzz valid PluginManifest payloads through load_plugin_manifest."""
    id_chars = st.characters(min_codepoint=33, max_codepoint=126)
    plugin_id = data.draw(st.text(alphabet=id_chars, min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    ep_strat = st.text(alphabet=id_chars, min_size=1, max_size=128)
    entrypoints = data.draw(st.lists(ep_strat, min_size=1, max_size=16))

    with tempfile.TemporaryDirectory() as tmp_name:
        root_dir = Path(tmp_name) / "root"
        root_dir.mkdir()
        target = root_dir / "manifest.json"
        _write_manifest(
            target,
            plugin_id=plugin_id,
            version_major=version_major,
            timeout_ms=timeout_ms,
            entrypoints=entrypoints,
        )
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert isinstance(loaded, PluginManifest)
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == tuple(entrypoints)


@given(st.data())
def test_fuzz_traversal_and_invalid_bounds(data: st.DataObject) -> None:
    """Fuzz traversal depth and out-of-bounds manifest fields."""
    depth = data.draw(st.integers(min_value=1, max_value=6))
    traversal = "../" * depth + "outside.json"
    bad_version = data.draw(
        st.one_of(st.integers(max_value=-1), st.integers(min_value=101)),
    )
    bad_timeout = data.draw(
        st.one_of(st.integers(max_value=0), st.integers(min_value=60_001)),
    )

    with tempfile.TemporaryDirectory() as tmp_name:
        base = Path(tmp_name)
        root_dir = base / "root"
        root_dir.mkdir()
        _write_manifest(base / "outside.json")
        _expect_rejected(root_dir, traversal)

        _write_manifest(
            root_dir / "bad_ver.json",
            version_major=bad_version,
        )
        _expect_rejected(root_dir, "bad_ver.json")

        _write_manifest(
            root_dir / "bad_timeout.json",
            timeout_ms=bad_timeout,
        )
        _expect_rejected(root_dir, "bad_timeout.json")
