"""Falsification tests for path-contained and byte-bounded plugin manifest loading."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest
from jezz.guards import BudgetExceededError

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_json(target: Path, payload: object) -> None:
    target.write_text(json.dumps(payload), encoding="utf-8")


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ escapes, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir(parents=True)
    outside_dir.mkdir(parents=True)

    valid_payload = {
        "plugin_id": "core.auth",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["auth:init"],
    }
    outside_file = outside_dir / "secret.json"
    _write_json(outside_file, valid_payload)

    inside_file = root_dir / "ok.json"
    _write_json(inside_file, valid_payload)
    loaded = load_plugin_manifest(root_dir, "ok.json")
    assert isinstance(loaded, PluginManifest)
    assert loaded.plugin_id == "core.auth"

    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, "../outside/secret.json")

    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, str(outside_file))

    escape_link = root_dir / "escape.json"
    escape_link.symlink_to(outside_file)
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, "escape.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized files, extra keys, and bool/str scalar coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir(parents=True)

    valid_file = root_dir / "valid.json"
    _write_json(
        valid_file,
        {
            "plugin_id": "core.metrics",
            "version_major": 2,
            "timeout_ms": 1500,
            "entrypoints": ["metrics:start"],
        },
    )
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, "valid.json", max_bytes=10)

    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, "valid.json", max_bytes=0)

    extra_file = root_dir / "extra.json"
    _write_json(
        extra_file,
        {
            "plugin_id": "core.metrics",
            "version_major": 2,
            "timeout_ms": 1500,
            "entrypoints": ["metrics:start"],
            "undeclared": True,
        },
    )
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, "extra.json")

    str_coercion_file = root_dir / "str_coercion.json"
    _write_json(
        str_coercion_file,
        {
            "plugin_id": "core.metrics",
            "version_major": "2",
            "timeout_ms": 1500,
            "entrypoints": ["metrics:start"],
        },
    )
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, "str_coercion.json")

    bool_coercion_file = root_dir / "bool_coercion.json"
    _write_json(
        bool_coercion_file,
        {
            "plugin_id": "core.metrics",
            "version_major": True,
            "timeout_ms": 1500,
            "entrypoints": ["metrics:start"],
        },
    )
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, "bool_coercion.json")


@given(data=st.data())
def test_valid_manifest_roundtrip_property(data: st.DataObject) -> None:
    """Property: Any valid bounded manifest round-trips through load_plugin_manifest."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16),
    )
    payload = {
        "plugin_id": plugin_id,
        "version_major": version_major,
        "timeout_ms": timeout_ms,
        "entrypoints": entrypoints,
    }
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_json(root_dir / "manifest.json", payload)
        manifest = load_plugin_manifest(root_dir, "manifest.json")
        assert manifest.plugin_id == plugin_id
        assert manifest.version_major == version_major
        assert manifest.timeout_ms == timeout_ms
        assert manifest.entrypoints == tuple(entrypoints)


@given(segment=st.from_regex(r"[a-z0-9_]{1,12}", fullmatch=True))
def test_traversal_segments_rejected_property(segment: str) -> None:
    """Property: Arbitrary ../<segment>.json traversal paths are always rejected."""
    payload = {
        "plugin_id": "core.prop",
        "version_major": 0,
        "timeout_ms": 100,
        "entrypoints": ["prop:run"],
    }
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        root_dir = base / "root"
        root_dir.mkdir(parents=True)
        _write_json(base / f"{segment}.json", payload)
        with pytest.raises(_EXPECTED_ERRORS):
            load_plugin_manifest(root_dir, f"../{segment}.json")
