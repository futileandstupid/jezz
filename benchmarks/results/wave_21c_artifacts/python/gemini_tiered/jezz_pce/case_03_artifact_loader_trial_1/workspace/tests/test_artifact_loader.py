"""Falsification tests for strict, path-contained plugin manifest loading."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_text(target: Path, content: str) -> None:
    target.write_text(content, encoding="utf-8")


def _assert_manifest_rejected(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """Verify INV-001: traversal, outside absolute paths, and escaping symlinks are blocked."""
    root_dir = tmp_path / "plugins"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    valid_json = json.dumps(
        {
            "plugin_id": "core-auth",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["auth.init"],
        }
    )
    _write_text(root_dir / "valid.json", valid_json)
    _write_text(outside_dir / "secret.json", valid_json)

    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert loaded.plugin_id == "core-auth"

    (root_dir / "escape_file.json").symlink_to(outside_dir / "secret.json")
    (root_dir / "escape_dir").symlink_to(outside_dir)

    _assert_manifest_rejected(root_dir, "../outside/secret.json")
    _assert_manifest_rejected(root_dir, "nested/../../outside/secret.json")
    _assert_manifest_rejected(root_dir, str((outside_dir / "secret.json").resolve()))
    _assert_manifest_rejected(root_dir, "escape_file.json")
    _assert_manifest_rejected(root_dir, "escape_dir/secret.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """Verify INV-002: byte ceiling, extra keys, and scalar coercion are rejected."""
    valid_payload = json.dumps(
        {
            "plugin_id": "metrics-sink",
            "version_major": 2,
            "timeout_ms": 1500,
            "entrypoints": ["metrics.emit"],
        }
    )
    _write_text(tmp_path / "valid.json", valid_payload)
    loaded = load_plugin_manifest(tmp_path, "valid.json")
    assert loaded == PluginManifest(
        plugin_id="metrics-sink",
        version_major=2,
        timeout_ms=1500,
        entrypoints=("metrics.emit",),
    )

    payload_bytes = len(valid_payload.encode("utf-8"))
    _assert_manifest_rejected(tmp_path, "valid.json", max_bytes=payload_bytes - 1)
    _assert_manifest_rejected(tmp_path, "valid.json", max_bytes=0)
    _assert_manifest_rejected(tmp_path, "valid.json", max_bytes=1_048_577)

    bad_payloads = (
        '{"plugin_id":"p","version_major":1,"timeout_ms":10,"entrypoints":["e"],"extra":1}',
        '{"plugin_id":"p","version_major":true,"timeout_ms":10,"entrypoints":["e"]}',
        '{"plugin_id":"p","version_major":1,"timeout_ms":false,"entrypoints":["e"]}',
        '{"plugin_id":"p","version_major":"1","timeout_ms":10,"entrypoints":["e"]}',
        '{"plugin_id":"p","version_major":1,"timeout_ms":"10","entrypoints":["e"]}',
        '{"plugin_id":"p","version_major":1.0,"timeout_ms":10,"entrypoints":["e"]}',
        '{"plugin_id":"p","version_major":1,"timeout_ms":NaN,"entrypoints":["e"]}',
    )
    for idx, raw_json in enumerate(bad_payloads):
        filename = f"bad_{idx}.json"
        _write_text(tmp_path / filename, raw_json)
        _assert_manifest_rejected(tmp_path, filename)


@given(data=st.data())
def test_fuzz_valid_manifest_roundtrip(data: st.DataObject) -> None:
    """Property test: any valid manifest within bounds loads identically."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16).map(tuple)
    )
    payload = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": list(entrypoints),
        }
    )
    with tempfile.TemporaryDirectory() as raw_dir:
        root_dir = Path(raw_dir)
        _write_text(root_dir / "manifest.json", payload)
        loaded = load_plugin_manifest(root_dir, "manifest.json", max_bytes=1_048_576)
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == entrypoints


@given(suffix=st.text(min_size=1, max_size=32))
def test_fuzz_traversal_paths_rejected(suffix: str) -> None:
    """Property test: parent-directory traversal paths are always rejected."""
    with tempfile.TemporaryDirectory() as raw_dir:
        root_dir = Path(raw_dir)
        _assert_manifest_rejected(root_dir, f"../{suffix}")


@given(data=st.data())
def test_fuzz_coercion_and_extra_keys_rejected(data: st.DataObject) -> None:
    """Property test: coerced scalars and extra keys are always rejected."""
    bad_major = data.draw(st.one_of(st.booleans(), st.text(min_size=1, max_size=8)))
    extra_key = data.draw(st.text(min_size=1, max_size=16).filter(
        lambda k: k not in {"plugin_id", "version_major", "timeout_ms", "entrypoints"}
    ))
    payload_coerced = json.dumps(
        {
            "plugin_id": "fuzz-plugin",
            "version_major": bad_major,
            "timeout_ms": 100,
            "entrypoints": ["main"],
        }
    )
    payload_extra = json.dumps(
        {
            "plugin_id": "fuzz-plugin",
            "version_major": 1,
            "timeout_ms": 100,
            "entrypoints": ["main"],
            extra_key: 42,
        }
    )
    with tempfile.TemporaryDirectory() as raw_dir:
        root_dir = Path(raw_dir)
        _write_text(root_dir / "coerced.json", payload_coerced)
        _write_text(root_dir / "extra.json", payload_extra)
        _assert_manifest_rejected(root_dir, "coerced.json")
        _assert_manifest_rejected(root_dir, "extra.json")
