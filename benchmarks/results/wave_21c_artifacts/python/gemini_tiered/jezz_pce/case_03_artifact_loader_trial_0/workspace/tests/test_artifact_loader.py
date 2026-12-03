"""Falsification tests for artifact_loader path containment and strict manifest validation."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_REJECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _expect_load_rejected(
    root_dir: Path,
    rel_path: str,
    *,
    max_bytes: int = 65_536,
) -> None:
    """Assert that loading a manifest raises a containment, budget, or validation error."""
    with pytest.raises(_REJECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def _assert_manifest_fields(
    manifest: PluginManifest,
    plugin_id: str,
    version_major: int,
    timeout_ms: int,
    entrypoints: tuple[str, ...],
) -> None:
    """Assert all PluginManifest fields match expected values."""
    assert manifest.plugin_id == plugin_id
    assert manifest.version_major == version_major
    assert manifest.timeout_ms == timeout_ms
    assert manifest.entrypoints == entrypoints


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    outside_file = tmp_path / "secret.json"
    valid_json = json.dumps(
        {
            "plugin_id": "outside_plugin",
            "version_major": 1,
            "timeout_ms": 1000,
            "entrypoints": ["main:run"],
        }
    )
    outside_file.write_text(valid_json, encoding="utf-8")
    nested_dir = root_dir / "nested"
    nested_dir.mkdir()
    symlink_path = root_dir / "escape.json"
    symlink_path.symlink_to(outside_file)

    _expect_load_rejected(root_dir, "../secret.json")
    _expect_load_rejected(root_dir, "nested/../../secret.json")
    _expect_load_rejected(root_dir, str(outside_file))
    _expect_load_rejected(root_dir, "escape.json")

    contained_file = root_dir / "valid.json"
    contained_file.write_text(valid_json, encoding="utf-8")
    loaded = load_plugin_manifest(root_dir, "valid.json")
    _assert_manifest_fields(loaded, "outside_plugin", 1, 1000, ("main:run",))


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized payloads, extra keys, and bool/str coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    valid_payload = json.dumps(
        {
            "plugin_id": "alpha",
            "version_major": 2,
            "timeout_ms": 500,
            "entrypoints": ["pkg.mod:entry"],
        }
    )
    (root_dir / "valid.json").write_text(valid_payload, encoding="utf-8")
    _expect_load_rejected(root_dir, "valid.json", max_bytes=len(valid_payload.encode("utf-8")) - 1)
    _expect_load_rejected(root_dir, "valid.json", max_bytes=0)
    _expect_load_rejected(root_dir, "valid.json", max_bytes=1_048_577)

    bad_payloads = (
        {"plugin_id": "alpha", "version_major": 2, "timeout_ms": 500, "entrypoints": ["a"], "extra": 1},
        {"plugin_id": "alpha", "version_major": "2", "timeout_ms": 500, "entrypoints": ["a"]},
        {"plugin_id": "alpha", "version_major": True, "timeout_ms": 500, "entrypoints": ["a"]},
        {"plugin_id": "alpha", "version_major": 2, "timeout_ms": "500", "entrypoints": ["a"]},
        {"plugin_id": "alpha", "version_major": 2, "timeout_ms": False, "entrypoints": ["a"]},
        {"plugin_id": 123, "version_major": 2, "timeout_ms": 500, "entrypoints": ["a"]},
    )
    for idx, payload in enumerate(bad_payloads):
        rel_name = f"bad_{idx}.json"
        (root_dir / rel_name).write_text(json.dumps(payload), encoding="utf-8")
        _expect_load_rejected(root_dir, rel_name)


@given(data=st.data())
def test_valid_manifest_roundtrip_property(data: st.DataObject) -> None:
    """Property: Any valid bounded manifest within max_bytes loads without coercion."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = tuple(
        data.draw(st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16))
    )
    payload = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": list(entrypoints),
        }
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        (root_dir / "manifest.json").write_text(payload, encoding="utf-8")
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        _assert_manifest_fields(loaded, plugin_id, version_major, timeout_ms, entrypoints)


@given(
    name=st.from_regex(r"[a-zA-Z0-9_]{1,16}", fullmatch=True),
    depth=st.integers(min_value=1, max_value=4),
)
def test_traversal_escape_property(name: str, depth: int) -> None:
    """Property: Any ../ traversal escaping root_dir is rejected before file open."""
    rel_escape = ("../" * depth) + f"{name}.json"
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        _expect_load_rejected(root_dir, rel_escape)


@given(excess=st.integers(min_value=1, max_value=256))
def test_byte_ceiling_property(excess: int) -> None:
    """Property: Payloads exceeding max_bytes by any positive amount are rejected."""
    payload = json.dumps(
        {
            "plugin_id": "bounded",
            "version_major": 0,
            "timeout_ms": 1,
            "entrypoints": ["ep"],
        }
    )
    payload_len = len(payload.encode("utf-8"))
    max_bytes = max(1, payload_len - excess)
    if max_bytes >= payload_len:
        return
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "root"
        root_dir.mkdir()
        (root_dir / "manifest.json").write_text(payload, encoding="utf-8")
        _expect_load_rejected(root_dir, "manifest.json", max_bytes=max_bytes)
