"""Falsification tests for strict, path-contained plugin manifest loading."""

import json
from pathlib import Path
import tempfile

import icontract
from hypothesis import given, settings, strategies as st
from jezz.guards import BudgetExceededError
from pydantic import ValidationError
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_VALID_PAYLOAD: dict[str, object] = {
    "plugin_id": "core-plugin",
    "version_major": 1,
    "timeout_ms": 500,
    "entrypoints": ["plugin.main"],
}


def _write_json(path: Path, payload: dict[str, object]) -> bytes:
    raw = json.dumps(payload).encode("utf-8")
    path.write_bytes(raw)
    return raw


def _expect_rejected_manifest(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises((ValueError, TypeError, ValidationError, icontract.ViolationError, BudgetExceededError)):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    outside_file = tmp_path / "outside.json"
    _write_json(outside_file, _VALID_PAYLOAD)

    escaping_link = root_dir / "escape.json"
    escaping_link.symlink_to(outside_file)

    _expect_rejected_manifest(root_dir, "../outside.json")
    _expect_rejected_manifest(root_dir, "sub/../../outside.json")
    _expect_rejected_manifest(root_dir, str(outside_file))
    _expect_rejected_manifest(root_dir, "escape.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized payloads, extra keys, and scalar coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    valid_file = root_dir / "valid.json"
    raw = _write_json(valid_file, _VALID_PAYLOAD)
    manifest = load_plugin_manifest(root_dir, "valid.json", max_bytes=len(raw))
    assert manifest.plugin_id == "core-plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 500
    assert manifest.entrypoints == ("plugin.main",)

    _expect_rejected_manifest(root_dir, "valid.json", max_bytes=len(raw) - 1)

    extra_key_file = root_dir / "extra.json"
    _write_json(extra_key_file, {**_VALID_PAYLOAD, "unexpected": "x"})
    _expect_rejected_manifest(root_dir, "extra.json")

    coerced_cases: list[dict[str, object]] = [
        {**_VALID_PAYLOAD, "version_major": "1"},
        {**_VALID_PAYLOAD, "version_major": True},
        {**_VALID_PAYLOAD, "timeout_ms": "500"},
        {**_VALID_PAYLOAD, "timeout_ms": False},
        {**_VALID_PAYLOAD, "plugin_id": 123},
        {**_VALID_PAYLOAD, "entrypoints": "plugin.main"},
    ]
    for idx, bad_payload in enumerate(coerced_cases):
        bad_file = root_dir / f"coerced_{idx}.json"
        _write_json(bad_file, bad_payload)
        _expect_rejected_manifest(root_dir, bad_file.name)


@settings(max_examples=25)
@given(data=st.data())
def test_fuzz_valid_manifests_roundtrip(data: st.DataObject) -> None:
    """Valid manifests within schema bounds load identically."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16),
    )
    payload: dict[str, object] = {
        "plugin_id": plugin_id,
        "version_major": version_major,
        "timeout_ms": timeout_ms,
        "entrypoints": entrypoints,
    }
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_json(root_dir / "manifest.json", payload)
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert loaded == PluginManifest(
            plugin_id=plugin_id,
            version_major=version_major,
            timeout_ms=timeout_ms,
            entrypoints=tuple(entrypoints),
        )


@settings(max_examples=25)
@given(data=st.data())
def test_fuzz_coerced_and_out_of_bounds_scalars(data: st.DataObject) -> None:
    """Out-of-bounds or coerced scalars are rejected by strict validation."""
    bad_version = data.draw(
        st.one_of(
            st.booleans(),
            st.integers(max_value=-1),
            st.integers(min_value=101, max_value=10_000),
            st.text(min_size=1, max_size=8),
        ),
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_json(root_dir / "bad.json", {**_VALID_PAYLOAD, "version_major": bad_version})
        _expect_rejected_manifest(root_dir, "bad.json")
