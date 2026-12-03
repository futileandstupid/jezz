"""Falsification tests for path-contained and byte-bounded plugin manifest loading."""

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


def _write_manifest(target: Path, payload: dict[str, object]) -> bytes:
    raw = json.dumps(payload).encode("utf-8")
    target.write_bytes(raw)
    return raw


def _expect_rejected(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, relative_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """Reject ../ escapes, outside absolute paths, and escaping symlinks before open."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    secret_file = outside_dir / "secret.json"
    valid_payload: dict[str, object] = {
        "plugin_id": "alpha-plugin",
        "version_major": 1,
        "timeout_ms": 500,
        "entrypoints": ["alpha.main:run"],
    }
    _write_manifest(secret_file, valid_payload)

    _expect_rejected(root_dir, "../outside/secret.json")
    _expect_rejected(root_dir, str(secret_file))

    escape_link = root_dir / "escape.json"
    escape_link.symlink_to(secret_file)
    _expect_rejected(root_dir, "escape.json")

    contained_file = root_dir / "valid.json"
    _write_manifest(contained_file, valid_payload)
    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert isinstance(loaded, PluginManifest)
    assert loaded.plugin_id == "alpha-plugin"


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """Reject byte-limit overruns, undeclared keys, and scalar type coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    valid_file = root_dir / "valid.json"
    raw = _write_manifest(
        valid_file,
        {
            "plugin_id": "beta-plugin",
            "version_major": 2,
            "timeout_ms": 1000,
            "entrypoints": ["beta.main:start"],
        },
    )
    _expect_rejected(root_dir, "valid.json", max_bytes=len(raw) - 1)
    _expect_rejected(root_dir, "valid.json", max_bytes=0)
    _expect_rejected(root_dir, "valid.json", max_bytes=1_048_577)

    extra_key_file = root_dir / "extra.json"
    _write_manifest(
        extra_key_file,
        {
            "plugin_id": "beta-plugin",
            "version_major": 2,
            "timeout_ms": 1000,
            "entrypoints": ["beta.main:start"],
            "unexpected": True,
        },
    )
    _expect_rejected(root_dir, "extra.json")

    str_coercion_file = root_dir / "str_coercion.json"
    _write_manifest(
        str_coercion_file,
        {
            "plugin_id": "beta-plugin",
            "version_major": "2",
            "timeout_ms": 1000,
            "entrypoints": ["beta.main:start"],
        },
    )
    _expect_rejected(root_dir, "str_coercion.json")

    bool_coercion_file = root_dir / "bool_coercion.json"
    _write_manifest(
        bool_coercion_file,
        {
            "plugin_id": "beta-plugin",
            "version_major": True,
            "timeout_ms": 1000,
            "entrypoints": ["beta.main:start"],
        },
    )
    _expect_rejected(root_dir, "bool_coercion.json")


@given(st.data())
def test_valid_manifest_roundtrip_property(data: st.DataObject) -> None:
    """Any schema-compliant JSON manifest inside root_dir loads without loss."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16))

    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        manifest_file = root_dir / "manifest.json"
        _write_manifest(
            manifest_file,
            {
                "plugin_id": plugin_id,
                "version_major": version_major,
                "timeout_ms": timeout_ms,
                "entrypoints": entrypoints,
            },
        )
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == tuple(entrypoints)


@given(padding=st.integers(min_value=1, max_value=256))
def test_byte_limit_ceiling_property(padding: int) -> None:
    """Any manifest whose byte size exceeds max_bytes is rejected before parsing."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        manifest_file = root_dir / "bounded.json"
        raw = _write_manifest(
            manifest_file,
            {
                "plugin_id": "p" * min(padding, 64),
                "version_major": 0,
                "timeout_ms": 1,
                "entrypoints": ["ep"],
            },
        )
        _expect_rejected(root_dir, "bounded.json", max_bytes=len(raw) - 1)
