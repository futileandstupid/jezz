"""Falsification tests for artifact_loader manifest loading and containment."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_VALID_PAYLOAD: dict[str, object] = {
    "plugin_id": "alpha-plugin",
    "version_major": 2,
    "timeout_ms": 1500,
    "entrypoints": ["pkg.mod:run"],
}


def _write_manifest(root_dir: Path, rel_name: str, raw_text: str) -> None:
    target = root_dir / rel_name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(raw_text, encoding="utf-8")


def _expect_rejected(
    root_dir: Path,
    rel_name: str,
    raw_text: str,
    *, max_bytes: int = 65_536,
) -> None:
    _write_manifest(root_dir, rel_name, raw_text)
    with pytest.raises(
        (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)
    ):
        load_plugin_manifest(root_dir, rel_name, max_bytes=max_bytes)


def test_load_plugin_manifest_valid(tmp_path: Path) -> None:
    """Valid contained JSON manifest loads into a frozen PluginManifest."""
    _write_manifest(tmp_path, "plugins/valid.json", json.dumps(_VALID_PAYLOAD))
    manifest = load_plugin_manifest(tmp_path, "plugins/valid.json")
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "alpha-plugin"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 1500
    assert manifest.entrypoints == ("pkg.mod:run",)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject '../' traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = tmp_path / "outside.json"
    outside_file.write_text(json.dumps(_VALID_PAYLOAD), encoding="utf-8")

    escape_link = root_dir / "escape.json"
    escape_link.symlink_to(outside_file)
    dir_link = root_dir / "dir_escape"
    dir_link.symlink_to(tmp_path)

    for bad_rel in (
        "../outside.json",
        str(outside_file),
        "escape.json",
        "dir_escape/outside.json",
    ):
        with pytest.raises((ValueError, icontract.ViolationError)):
            load_plugin_manifest(root_dir, bad_rel)


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized manifests, extra keys, and scalar coercion."""
    valid_json = json.dumps(_VALID_PAYLOAD)
    _expect_rejected(tmp_path, "oversized.json", valid_json, max_bytes=16)

    extra_key_payload = {**_VALID_PAYLOAD, "unexpected": "value"}
    _expect_rejected(tmp_path, "extra.json", json.dumps(extra_key_payload))

    str_version_payload = {**_VALID_PAYLOAD, "version_major": "2"}
    _expect_rejected(tmp_path, "str_ver.json", json.dumps(str_version_payload))

    bool_timeout_payload = {**_VALID_PAYLOAD, "timeout_ms": True}
    _expect_rejected(tmp_path, "bool_to.json", json.dumps(bool_timeout_payload))

    empty_ep_payload = {**_VALID_PAYLOAD, "entrypoints": []}
    _expect_rejected(tmp_path, "empty_ep.json", json.dumps(empty_ep_payload))

    _write_manifest(tmp_path, "valid.json", valid_json)
    for bad_limit in (0, 1_048_577):
        with pytest.raises((ValueError, icontract.ViolationError)):
            load_plugin_manifest(tmp_path, "valid.json", max_bytes=bad_limit)


@given(data=st.data())
def test_valid_manifest_roundtrip_property(data: st.DataObject) -> None:
    """Property: any schema-compliant manifest roundtrips through load_plugin_manifest."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16)
    )
    payload = {
        "plugin_id": plugin_id,
        "version_major": version_major,
        "timeout_ms": timeout_ms,
        "entrypoints": entrypoints,
    }
    with tempfile.TemporaryDirectory() as tmp_str:
        root_dir = Path(tmp_str)
        _write_manifest(root_dir, "manifest.json", json.dumps(payload))
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == tuple(entrypoints)


@given(use_bool=st.booleans(), bad_str=st.text(min_size=1, max_size=12))
def test_rejects_scalar_coercion_property(use_bool: bool, bad_str: str) -> None:
    """Property: boolean or string values for integer fields are always rejected."""
    bad_payload = {
        "plugin_id": "prop-plugin",
        "version_major": use_bool,
        "timeout_ms": bad_str,
        "entrypoints": ["pkg:fn"],
    }
    with tempfile.TemporaryDirectory() as tmp_str:
        root_dir = Path(tmp_str)
        _expect_rejected(root_dir, "bad.json", json.dumps(bad_payload))
