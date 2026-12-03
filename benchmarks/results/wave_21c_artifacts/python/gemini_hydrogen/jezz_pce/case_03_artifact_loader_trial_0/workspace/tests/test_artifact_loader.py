"""Falsification and invariant test suite for artifact_loader."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError
from pydantic import ValidationError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_VALID_NAME_CHARS: str = "abcdefghijklmnopqrstuvwxyz0123456789_-"


def _write_manifest(target: Path, payload: dict[str, object]) -> None:
    """Write a JSON payload to target path."""
    target.write_text(json.dumps(payload), encoding="utf-8")


def _valid_payload() -> dict[str, object]:
    """Return a baseline valid plugin manifest payload."""
    return {
        "plugin_id": "sample_plugin",
        "version_major": 1,
        "timeout_ms": 500,
        "entrypoints": ["main:run"],
    }


def _assert_manifest_rejected(
    root_dir: Path,
    rel_path: str,
    *,
    max_bytes: int = 65_536,
) -> None:
    """Assert that loading the manifest raises an expected rejection error."""
    with pytest.raises((ValueError, TypeError, ValidationError, icontract.ViolationError, BudgetExceededError)):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Block '../' traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    outside_file = tmp_path / "outside.json"
    _write_manifest(outside_file, _valid_payload())

    _assert_manifest_rejected(root_dir, "../outside.json")
    _assert_manifest_rejected(root_dir, str(outside_file))

    escaping_link = root_dir / "escape.json"
    escaping_link.symlink_to(outside_file)
    _assert_manifest_rejected(root_dir, "escape.json")

    valid_file = root_dir / "valid.json"
    _write_manifest(valid_file, _valid_payload())
    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert loaded.plugin_id == "sample_plugin"
    assert loaded.version_major == 1


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized manifests, extra keys, and scalar coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    extra_key_file = root_dir / "extra.json"
    extra_payload = _valid_payload()
    extra_payload["unexpected"] = "value"
    _write_manifest(extra_key_file, extra_payload)
    _assert_manifest_rejected(root_dir, "extra.json")

    bool_coercion_file = root_dir / "bool_coercion.json"
    bool_payload = _valid_payload()
    bool_payload["version_major"] = True
    _write_manifest(bool_coercion_file, bool_payload)
    _assert_manifest_rejected(root_dir, "bool_coercion.json")

    str_coercion_file = root_dir / "str_coercion.json"
    str_payload = _valid_payload()
    str_payload["timeout_ms"] = "500"
    _write_manifest(str_coercion_file, str_payload)
    _assert_manifest_rejected(root_dir, "str_coercion.json")

    oversized_file = root_dir / "oversized.json"
    _write_manifest(oversized_file, _valid_payload())
    _assert_manifest_rejected(root_dir, "oversized.json", max_bytes=10)


@given(data=st.data())
@settings(max_examples=25)
def test_roundtrip_valid_manifests_property(data: st.DataObject) -> None:
    """Property: Any valid PluginManifest within bounds loads identically."""
    plugin_id = data.draw(st.text(alphabet=_VALID_NAME_CHARS, min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = tuple(
        data.draw(
            st.lists(
                st.text(alphabet=_VALID_NAME_CHARS, min_size=1, max_size=128),
                min_size=1,
                max_size=16,
            ),
        ),
    )
    manifest = PluginManifest(
        plugin_id=plugin_id,
        version_major=version_major,
        timeout_ms=timeout_ms,
        entrypoints=entrypoints,
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        manifest_file = root_dir / "manifest.json"
        manifest_file.write_text(manifest.model_dump_json(), encoding="utf-8")
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert loaded == manifest


@given(
    traversal_depth=st.integers(min_value=1, max_value=5),
    bad_max_bytes=st.integers(min_value=-100, max_value=0),
)
@settings(max_examples=20)
def test_traversal_and_invalid_max_bytes_property(
    traversal_depth: int,
    bad_max_bytes: int,
) -> None:
    """Property: Traversal prefixes and non-positive max_bytes are always rejected."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        valid_file = root_dir / "manifest.json"
        _write_manifest(valid_file, _valid_payload())
        rel_traversal = "../" * traversal_depth + "manifest.json"
        _assert_manifest_rejected(root_dir, rel_traversal)
        _assert_manifest_rejected(root_dir, "manifest.json", max_bytes=bad_max_bytes)
