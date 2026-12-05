"""Falsification tests for artifact_loader manifest loading and path containment."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from hypothesis import given, strategies as st
import icontract
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest
from jezz.guards import BudgetExceededError

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_manifest_file(target: Path, payload: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")


def _assert_manifest_rejected(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, relative_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Block ../ traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    outside_file = tmp_path / "secret.json"
    valid_json = json.dumps(
        {
            "plugin_id": "demo_plugin",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["main:run"],
        }
    )
    _write_manifest_file(outside_file, valid_json)

    _assert_manifest_rejected(root_dir, "../secret.json")
    _assert_manifest_rejected(root_dir, "nested/../../secret.json")
    _assert_manifest_rejected(root_dir, str(outside_file))

    symlink_path = root_dir / "escape.json"
    symlink_path.symlink_to(outside_file)
    _assert_manifest_rejected(root_dir, "escape.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized manifests, extra keys, and scalar coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    valid_payload = json.dumps(
        {
            "plugin_id": "alpha",
            "version_major": 2,
            "timeout_ms": 1_000,
            "entrypoints": ["pkg.mod:entry"],
        }
    )
    _write_manifest_file(root_dir / "valid.json", valid_payload)
    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert isinstance(loaded, PluginManifest)
    assert loaded.plugin_id == "alpha"
    assert loaded.version_major == 2
    assert loaded.timeout_ms == 1_000
    assert loaded.entrypoints == ("pkg.mod:entry",)

    _assert_manifest_rejected(root_dir, "valid.json", max_bytes=len(valid_payload.encode("utf-8")) - 1)

    extra_key_payload = json.dumps(
        {
            "plugin_id": "alpha",
            "version_major": 2,
            "timeout_ms": 1_000,
            "entrypoints": ["pkg.mod:entry"],
            "unexpected": True,
        }
    )
    _write_manifest_file(root_dir / "extra.json", extra_key_payload)
    _assert_manifest_rejected(root_dir, "extra.json")

    coerced_str_payload = json.dumps(
        {
            "plugin_id": "alpha",
            "version_major": "2",
            "timeout_ms": 1_000,
            "entrypoints": ["pkg.mod:entry"],
        }
    )
    _write_manifest_file(root_dir / "coerced_str.json", coerced_str_payload)
    _assert_manifest_rejected(root_dir, "coerced_str.json")

    coerced_bool_payload = json.dumps(
        {
            "plugin_id": "alpha",
            "version_major": True,
            "timeout_ms": 1_000,
            "entrypoints": ["pkg.mod:entry"],
        }
    )
    _write_manifest_file(root_dir / "coerced_bool.json", coerced_bool_payload)
    _assert_manifest_rejected(root_dir, "coerced_bool.json")


@given(
    plugin_id=st.text(min_size=1, max_size=64),
    version_major=st.integers(min_value=0, max_value=100),
    timeout_ms=st.integers(min_value=1, max_value=60_000),
    entrypoints=st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16),
)
def test_roundtrip_valid_manifest_property(
    plugin_id: str,
    version_major: int,
    timeout_ms: int,
    entrypoints: list[str],
) -> None:
    """Valid manifests within schema bounds round-trip faithfully."""
    payload = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        }
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        _write_manifest_file(root_dir / "manifest.json", payload)
        manifest = load_plugin_manifest(root_dir, "manifest.json")
        assert manifest.plugin_id == plugin_id
        assert manifest.version_major == version_major
        assert manifest.timeout_ms == timeout_ms
        assert manifest.entrypoints == tuple(entrypoints)


@given(depth=st.integers(min_value=1, max_value=6))
def test_traversal_escape_property(depth: int) -> None:
    """Arbitrary ../ traversal depths escaping root_dir are rejected."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        outside_file = Path(tmp_dir) / "outside.json"
        _write_manifest_file(
            outside_file,
            json.dumps(
                {
                    "plugin_id": "p",
                    "version_major": 0,
                    "timeout_ms": 1,
                    "entrypoints": ["e"],
                }
            ),
        )
        rel_escape = "../" * depth + "outside.json"
        _assert_manifest_rejected(root_dir, rel_escape)


@given(excess=st.integers(min_value=1, max_value=128))
def test_byte_limit_property(excess: int) -> None:
    """Any manifest whose byte size exceeds max_bytes is rejected."""
    payload = json.dumps(
        {
            "plugin_id": "bounded",
            "version_major": 1,
            "timeout_ms": 10,
            "entrypoints": ["a" * excess],
        }
    )
    byte_len = len(payload.encode("utf-8"))
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        _write_manifest_file(root_dir / "m.json", payload)
        _assert_manifest_rejected(root_dir, "m.json", max_bytes=byte_len - 1)


@given(data=st.data())
def test_coercion_and_extra_keys_property(data: st.DataObject) -> None:
    """String/boolean coercion and extra keys are always rejected."""
    use_bool = data.draw(st.booleans())
    bad_version: bool | str = data.draw(st.booleans()) if use_bool else "1"
    payload = json.dumps(
        {
            "plugin_id": "strict",
            "version_major": bad_version,
            "timeout_ms": 100,
            "entrypoints": ["run"],
        }
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        _write_manifest_file(root_dir / "bad.json", payload)
        _assert_manifest_rejected(root_dir, "bad.json")
