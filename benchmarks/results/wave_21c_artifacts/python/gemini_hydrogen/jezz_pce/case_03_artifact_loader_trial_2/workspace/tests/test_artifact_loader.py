"""Falsification tests for path-contained and byte-bounded plugin manifest loading."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_REJECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_manifest(target: Path, payload: object) -> None:
    """Write JSON payload to target path."""
    target.write_text(json.dumps(payload), encoding="utf-8")


def _assert_rejected(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    """Assert that loading rel_path from root_dir raises a contract or validation error."""
    with pytest.raises(_REJECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """Verify INV-001: traversal, outside absolute paths, and escaping symlinks are blocked."""
    root_dir = tmp_path / "plugins"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    valid_payload = {
        "plugin_id": "demo-plugin",
        "version_major": 1,
        "timeout_ms": 500,
        "entrypoints": ["demo:run"],
    }
    _write_manifest(root_dir / "valid.json", valid_payload)
    outside_file = outside_dir / "secret.json"
    _write_manifest(outside_file, valid_payload)

    (root_dir / "escape_link.json").symlink_to(outside_file)
    (root_dir / "escape_dir").symlink_to(outside_dir)

    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert loaded.plugin_id == "demo-plugin"
    assert loaded.version_major == 1

    _assert_rejected(root_dir, "../outside/secret.json")
    _assert_rejected(root_dir, str(outside_file))
    _assert_rejected(root_dir, "escape_link.json")
    _assert_rejected(root_dir, "escape_dir/secret.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """Verify INV-002: byte ceiling, extra keys, and scalar coercion are rejected."""
    valid_payload = {
        "plugin_id": "strict-plugin",
        "version_major": 2,
        "timeout_ms": 1500,
        "entrypoints": ["strict:main"],
    }
    _write_manifest(tmp_path / "ok.json", valid_payload)
    loaded = load_plugin_manifest(tmp_path, "ok.json")
    assert loaded.timeout_ms == 1500

    _assert_rejected(tmp_path, "ok.json", max_bytes=10)
    _assert_rejected(tmp_path, "ok.json", max_bytes=0)
    _assert_rejected(tmp_path, "ok.json", max_bytes=1_048_577)

    _write_manifest(tmp_path / "extra.json", {**valid_payload, "undeclared": True})
    _assert_rejected(tmp_path, "extra.json")

    _write_manifest(tmp_path / "bool_major.json", {**valid_payload, "version_major": True})
    _assert_rejected(tmp_path, "bool_major.json")

    _write_manifest(tmp_path / "str_timeout.json", {**valid_payload, "timeout_ms": "1500"})
    _assert_rejected(tmp_path, "str_timeout.json")

    _write_manifest(tmp_path / "int_id.json", {**valid_payload, "plugin_id": 42})
    _assert_rejected(tmp_path, "int_id.json")


@settings(max_examples=25, deadline=None)
@given(data=st.data())
def test_fuzz_valid_manifests_roundtrip(data: st.DataObject) -> None:
    """Fuzz valid PluginManifest payloads through load_plugin_manifest."""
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
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_manifest(root_dir / "manifest.json", payload)
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert loaded == PluginManifest(
            plugin_id=plugin_id,
            version_major=version_major,
            timeout_ms=timeout_ms,
            entrypoints=tuple(entrypoints),
        )


@settings(max_examples=25, deadline=None)
@given(data=st.data())
def test_fuzz_coercion_and_extra_keys_rejected(data: st.DataObject) -> None:
    """Fuzz coerced scalars, out-of-range integers, and extra keys for rejection."""
    bad_variant = data.draw(st.sampled_from(["bool_major", "str_timeout", "extra_key", "oob_major"]))
    payload: dict[str, object] = {
        "plugin_id": "fuzz-plugin",
        "version_major": 1,
        "timeout_ms": 100,
        "entrypoints": ["fuzz:ep"],
    }
    match bad_variant:
        case "bool_major":
            payload["version_major"] = data.draw(st.booleans())
        case "str_timeout":
            payload["timeout_ms"] = str(data.draw(st.integers(min_value=1, max_value=60_000)))
        case "extra_key":
            payload["extra"] = data.draw(st.integers(min_value=0, max_value=10))
        case _:
            payload["version_major"] = data.draw(st.integers(min_value=101, max_value=10_000))

    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_manifest(root_dir / "bad.json", payload)
        _assert_rejected(root_dir, "bad.json")
