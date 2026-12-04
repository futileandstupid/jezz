"""Falsification tests for artifact_loader manifest loading and containment."""

import json
from pathlib import Path
import tempfile

import icontract
from hypothesis import given
from hypothesis import strategies as st
from jezz.guards import BudgetExceededError
from pydantic import ValidationError
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_ERR_TYPES = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_manifest_text(target: Path, payload: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")


def _assert_rejected_load(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_ERR_TYPES):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_loads_valid_plugin_manifest(tmp_path: Path) -> None:
    """Valid manifest within root_dir and byte budget loads into PluginManifest."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    payload = json.dumps(
        {
            "plugin_id": "alpha-plugin",
            "version_major": 2,
            "timeout_ms": 1500,
            "entrypoints": ["alpha.main:run", "alpha.cli:entry"],
        }
    )
    _write_manifest_text(root_dir / "alpha" / "manifest.json", payload)

    manifest = load_plugin_manifest(root_dir, "alpha/manifest.json")
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "alpha-plugin"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 1500
    assert manifest.entrypoints == ("alpha.main:run", "alpha.cli:entry")


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "root"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    secret_file = outside_dir / "secret.json"
    valid_payload = json.dumps(
        {
            "plugin_id": "escaped",
            "version_major": 1,
            "timeout_ms": 100,
            "entrypoints": ["escaped:run"],
        }
    )
    _write_manifest_text(secret_file, valid_payload)

    (root_dir / "file_link.json").symlink_to(secret_file)
    (root_dir / "dir_link").symlink_to(outside_dir)

    _assert_rejected_load(root_dir, "../outside/secret.json")
    _assert_rejected_load(root_dir, str(secret_file))
    _assert_rejected_load(root_dir, "file_link.json")
    _assert_rejected_load(root_dir, "dir_link/secret.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized manifests, extra keys, and bool/str coercion."""
    root_dir = tmp_path / "root"
    root_dir.mkdir()

    oversized = json.dumps(
        {
            "plugin_id": "oversized-plugin",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["mod:fn"],
        }
    )
    _write_manifest_text(root_dir / "oversized.json", oversized)
    _assert_rejected_load(root_dir, "oversized.json", max_bytes=16)

    invalid_cases: tuple[tuple[str, dict[str, object]], ...] = (
        (
            "extra_key.json",
            {
                "plugin_id": "p1",
                "version_major": 1,
                "timeout_ms": 100,
                "entrypoints": ["a:b"],
                "unexpected": True,
            },
        ),
        (
            "str_coercion.json",
            {
                "plugin_id": "p2",
                "version_major": "1",
                "timeout_ms": 100,
                "entrypoints": ["a:b"],
            },
        ),
        (
            "bool_coercion.json",
            {
                "plugin_id": "p3",
                "version_major": True,
                "timeout_ms": False,
                "entrypoints": ["a:b"],
            },
        ),
        (
            "out_of_bounds.json",
            {
                "plugin_id": "p4",
                "version_major": 101,
                "timeout_ms": 0,
                "entrypoints": [],
            },
        ),
    )
    for filename, body in invalid_cases:
        _write_manifest_text(root_dir / filename, json.dumps(body))
        with pytest.raises(ValidationError):
            load_plugin_manifest(root_dir, filename)


@given(
    plugin_id=st.text(min_size=1, max_size=64),
    version_major=st.integers(min_value=0, max_value=100),
    timeout_ms=st.integers(min_value=1, max_value=60_000),
    entrypoints=st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16),
)
def test_fuzz_valid_manifest_roundtrip(
    plugin_id: str,
    version_major: int,
    timeout_ms: int,
    entrypoints: list[str],
) -> None:
    """Property: any manifest within declared bounds round-trips cleanly."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        payload = json.dumps(
            {
                "plugin_id": plugin_id,
                "version_major": version_major,
                "timeout_ms": timeout_ms,
                "entrypoints": entrypoints,
            }
        )
        _write_manifest_text(root_dir / "manifest.json", payload)
        loaded = load_plugin_manifest(root_dir, "manifest.json", max_bytes=1_048_576)
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == tuple(entrypoints)


@given(
    prefix=st.sampled_from(["..", "sub/../..", "./.."]),
    leaf=st.from_regex(r"[a-z0-9_]{1,12}\.json", fullmatch=True),
)
def test_fuzz_rejects_traversal_paths(prefix: str, leaf: str) -> None:
    """Property: relative paths escaping root_dir are always rejected."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir) / "confined"
        root_dir.mkdir()
        _assert_rejected_load(root_dir, f"{prefix}/{leaf}")
