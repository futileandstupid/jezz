"""Falsification tests for artifact_loader manifest loading and containment."""

import json
from pathlib import Path
import tempfile

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_REJECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_text(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def _expect_rejected(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_REJECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Block '../', outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    valid_payload = json.dumps(
        {
            "plugin_id": "alpha-plugin",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["main:run"],
        }
    )
    outside_file = outside_dir / "manifest.json"
    _write_text(outside_file, valid_payload)
    _write_text(root_dir / "valid.json", valid_payload)

    (root_dir / "escape_link.json").symlink_to(outside_file)
    (root_dir / "escape_dir").symlink_to(outside_dir)

    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert loaded.plugin_id == "alpha-plugin"

    _expect_rejected(root_dir, "../outside/manifest.json")
    _expect_rejected(root_dir, str(outside_file.resolve()))
    _expect_rejected(root_dir, "escape_link.json")
    _expect_rejected(root_dir, "escape_dir/manifest.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized payloads, extra keys, and scalar coercions."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    valid_payload = json.dumps(
        {
            "plugin_id": "beta-plugin",
            "version_major": 2,
            "timeout_ms": 1000,
            "entrypoints": ["ep1", "ep2"],
        }
    )
    _write_text(root_dir / "valid.json", valid_payload)
    manifest = load_plugin_manifest(root_dir, "valid.json")
    assert manifest == PluginManifest(
        plugin_id="beta-plugin",
        version_major=2,
        timeout_ms=1000,
        entrypoints=("ep1", "ep2"),
    )

    _expect_rejected(root_dir, "valid.json", max_bytes=len(valid_payload.encode("utf-8")) - 1)
    _expect_rejected(root_dir, "valid.json", max_bytes=0)
    _expect_rejected(root_dir, "valid.json", max_bytes=1_048_577)

    _write_text(
        root_dir / "extra.json",
        json.dumps(
            {
                "plugin_id": "beta",
                "version_major": 1,
                "timeout_ms": 100,
                "entrypoints": ["run"],
                "undeclared": True,
            }
        ),
    )
    _expect_rejected(root_dir, "extra.json")

    _write_text(
        root_dir / "str_coercion.json",
        '{"plugin_id":"beta","version_major":"1","timeout_ms":100,"entrypoints":["run"]}',
    )
    _expect_rejected(root_dir, "str_coercion.json")

    _write_text(
        root_dir / "bool_coercion.json",
        '{"plugin_id":"beta","version_major":true,"timeout_ms":100,"entrypoints":["run"]}',
    )
    _expect_rejected(root_dir, "bool_coercion.json")


@given(
    plugin_id=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=64),
    version_major=st.integers(min_value=0, max_value=100),
    timeout_ms=st.integers(min_value=1, max_value=60_000),
    entrypoints=st.lists(
        st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=32),
        min_size=1,
        max_size=16,
    ),
)
def test_property_valid_manifest_roundtrip(
    plugin_id: str,
    version_major: int,
    timeout_ms: int,
    entrypoints: list[str],
) -> None:
    """Valid bounded manifests round-trip through load_plugin_manifest."""
    payload = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        }
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_text(root_dir / "manifest.json", payload)
        result = load_plugin_manifest(root_dir, "manifest.json")
        assert result.plugin_id == plugin_id
        assert result.version_major == version_major
        assert result.timeout_ms == timeout_ms
        assert result.entrypoints == tuple(entrypoints)


@given(segment=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=16))
def test_property_traversal_segments_rejected(segment: str) -> None:
    """Arbitrary parent-traversal paths are always rejected."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "plugins"
        root_dir.mkdir()
        _expect_rejected(root_dir, f"../{segment}/manifest.json")
