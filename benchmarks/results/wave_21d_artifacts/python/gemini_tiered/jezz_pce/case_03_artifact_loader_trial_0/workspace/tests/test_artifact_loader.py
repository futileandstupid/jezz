"""Falsification tests for strict path-contained and byte-bounded manifest loading."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings, strategies as st
from jezz.guards import BudgetExceededError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _assert_manifest_rejected(
    root_dir: Path,
    rel_path: str,
    *,
    max_bytes: int = 65_536,
) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """Verify traversal, absolute paths, and escaping symlinks are rejected."""
    root = tmp_path / "root"
    root.mkdir()
    (root / "sub").mkdir()
    outside = tmp_path / "outside.json"
    valid_json = json.dumps(
        {
            "plugin_id": "sample_plugin",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["run"],
        }
    )
    outside.write_text(valid_json, encoding="utf-8")
    (root / "manifest.json").write_text(valid_json, encoding="utf-8")

    loaded = load_plugin_manifest(root, "manifest.json")
    assert isinstance(loaded, PluginManifest)
    assert loaded.plugin_id == "sample_plugin"

    _assert_manifest_rejected(root, "../outside.json")
    _assert_manifest_rejected(root, "sub/../../outside.json")
    _assert_manifest_rejected(root, str(outside.resolve()))

    escaping_file = root / "escape.json"
    escaping_file.symlink_to(outside)
    _assert_manifest_rejected(root, "escape.json")

    escaping_dir = root / "escape_dir"
    escaping_dir.symlink_to(tmp_path)
    _assert_manifest_rejected(root, "escape_dir/outside.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """Verify byte limits, extra keys, and scalar coercion are rejected."""
    root = tmp_path / "root"
    root.mkdir()
    base_payload = {
        "plugin_id": "strict_plugin",
        "version_major": 2,
        "timeout_ms": 1_000,
        "entrypoints": ["init", "execute"],
    }
    valid_file = root / "valid.json"
    valid_file.write_text(json.dumps(base_payload), encoding="utf-8")
    size_bytes = len(valid_file.read_bytes())

    _assert_manifest_rejected(root, "valid.json", max_bytes=size_bytes - 1)
    _assert_manifest_rejected(root, "valid.json", max_bytes=0)
    _assert_manifest_rejected(root, "valid.json", max_bytes=1_048_577)

    invalid_jsons: tuple[str, ...] = (
        json.dumps({**base_payload, "extra_key": True}),
        json.dumps({**base_payload, "version_major": "2"}),
        json.dumps({**base_payload, "version_major": True}),
        json.dumps({**base_payload, "timeout_ms": "1000"}),
        json.dumps({**base_payload, "timeout_ms": False}),
        json.dumps({**base_payload, "version_major": 101}),
        json.dumps({**base_payload, "timeout_ms": 0}),
        json.dumps({**base_payload, "entrypoints": []}),
        json.dumps({**base_payload, "plugin_id": ""}),
    )
    for idx, raw_json in enumerate(invalid_jsons):
        bad_name = f"bad_{idx}.json"
        (root / bad_name).write_text(raw_json, encoding="utf-8")
        _assert_manifest_rejected(root, bad_name)


@given(data=st.data())
@settings(max_examples=25)
def test_valid_manifest_roundtrip_property(data: st.DataObject) -> None:
    """Verify valid manifests within bounds load without coercion."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16)
    )
    raw_json = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        }
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        (root / "manifest.json").write_text(raw_json, encoding="utf-8")
        loaded = load_plugin_manifest(root, "manifest.json")
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == tuple(entrypoints)


@given(
    rel_path=st.sampled_from(
        [
            "../secret.json",
            "../../secret.json",
            "sub/../../secret.json",
            "./../secret.json",
        ]
    )
)
@settings(max_examples=10)
def test_traversal_segments_rejected_property(rel_path: str) -> None:
    """Verify parent traversal segments never escape root_dir."""
    raw_json = json.dumps(
        {
            "plugin_id": "prop_plugin",
            "version_major": 0,
            "timeout_ms": 1,
            "entrypoints": ["main"],
        }
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)
        root = base / "root"
        root.mkdir()
        (root / "sub").mkdir()
        (base / "secret.json").write_text(raw_json, encoding="utf-8")
        _assert_manifest_rejected(root, rel_path)
