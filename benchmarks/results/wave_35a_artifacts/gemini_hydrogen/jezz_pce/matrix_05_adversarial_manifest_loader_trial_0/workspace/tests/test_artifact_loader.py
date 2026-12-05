"""Falsification tests for path-contained and byte-bounded plugin manifest loading."""

import json
from pathlib import Path
import tempfile

from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_REJECTED_ERRORS: tuple[type[BaseException], ...] = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _write_manifest(target: Path, payload: str) -> None:
    """Write UTF-8 manifest text to target, creating parent directories."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")


def _verify_rejected(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    """Assert that loading rel_path from root_dir raises an expected rejection error."""
    with pytest.raises(_REJECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject '../' traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "root"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()
    secret_file = outside_dir / "secret.json"
    valid_json = json.dumps(
        {
            "plugin_id": "demo_plugin",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["main:run"],
        },
    )
    _write_manifest(secret_file, valid_json)

    _verify_rejected(root_dir, "../outside/secret.json")
    _verify_rejected(root_dir, str(secret_file))

    escaping_file_link = root_dir / "escape_file.json"
    escaping_file_link.symlink_to(secret_file)
    _verify_rejected(root_dir, "escape_file.json")

    escaping_dir_link = root_dir / "escape_dir"
    escaping_dir_link.symlink_to(outside_dir)
    _verify_rejected(root_dir, "escape_dir/secret.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized manifests, extra keys, and scalar type coercion."""
    root_dir = tmp_path / "root"
    root_dir.mkdir()

    valid_payload = json.dumps(
        {
            "plugin_id": "valid_plugin",
            "version_major": 2,
            "timeout_ms": 1000,
            "entrypoints": ["pkg.mod:entry"],
        },
    )
    _write_manifest(root_dir / "oversized.json", valid_payload)
    _verify_rejected(root_dir, "oversized.json", max_bytes=16)
    _verify_rejected(root_dir, "oversized.json", max_bytes=0)
    _verify_rejected(root_dir, "oversized.json", max_bytes=1_048_577)

    extra_key_payload = json.dumps(
        {
            "plugin_id": "extra_plugin",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["main:run"],
            "undeclared": "nope",
        },
    )
    _write_manifest(root_dir / "extra.json", extra_key_payload)
    _verify_rejected(root_dir, "extra.json")

    coerced_payloads = (
        {"plugin_id": "p1", "version_major": "1", "timeout_ms": 500, "entrypoints": ["a"]},
        {"plugin_id": "p2", "version_major": True, "timeout_ms": 500, "entrypoints": ["a"]},
        {"plugin_id": "p3", "version_major": 1, "timeout_ms": "500", "entrypoints": ["a"]},
        {"plugin_id": "p4", "version_major": 1, "timeout_ms": False, "entrypoints": ["a"]},
        {"plugin_id": 123, "version_major": 1, "timeout_ms": 500, "entrypoints": ["a"]},
    )
    for idx, payload in enumerate(coerced_payloads):
        rel_name = f"coerced_{idx}.json"
        _write_manifest(root_dir / rel_name, json.dumps(payload))
        _verify_rejected(root_dir, rel_name)


@given(st.data())
def test_fuzz_valid_manifest_roundtrip(data: st.DataObject) -> None:
    """Property test: valid PluginManifest payloads load accurately within root_dir."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = tuple(
        data.draw(st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16)),
    )
    raw_json = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": list(entrypoints),
        },
    )
    with tempfile.TemporaryDirectory() as tmp_str:
        root_dir = Path(tmp_str)
        _write_manifest(root_dir / "manifest.json", raw_json)
        loaded = load_plugin_manifest(root_dir, "manifest.json", max_bytes=65_536)
        assert isinstance(loaded, PluginManifest)
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == entrypoints


@given(st.data())
def test_fuzz_rejects_out_of_range_scalars(data: st.DataObject) -> None:
    """Property test: out-of-range integer scalars are rejected by strict schema."""
    bad_version = data.draw(
        st.one_of(st.integers(max_value=-1), st.integers(min_value=101, max_value=10_000)),
    )
    raw_json = json.dumps(
        {
            "plugin_id": "fuzz_plugin",
            "version_major": bad_version,
            "timeout_ms": 100,
            "entrypoints": ["main:run"],
        },
    )
    with tempfile.TemporaryDirectory() as tmp_str:
        root_dir = Path(tmp_str)
        _write_manifest(root_dir / "bad.json", raw_json)
        _verify_rejected(root_dir, "bad.json")
