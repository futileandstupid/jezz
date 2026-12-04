"""Falsification and invariant tests for artifact_loader."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given, strategies as st
from pydantic import ValidationError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest
from jezz.guards import BudgetExceededError

_EXPECTED_REJECTION = (
    ValueError,
    TypeError,
    ValidationError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _write_manifest_file(target: Path, payload_text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload_text, encoding="utf-8")


def _valid_manifest_json(
    plugin_id: str = "sample-plugin",
    version_major: int = 1,
    timeout_ms: int = 500,
    entrypoints: tuple[str, ...] = ("plugin.main:run",),
) -> str:
    return json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": list(entrypoints),
        }
    )


def _assert_rejected(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_EXPECTED_REJECTION):
        load_plugin_manifest(root_dir, relative_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ escapes, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    outside_file = outside_dir / "secret.json"
    _write_manifest_file(outside_file, _valid_manifest_json(plugin_id="outside-secret"))

    valid_file = root_dir / "valid.json"
    _write_manifest_file(valid_file, _valid_manifest_json(plugin_id="inside-ok"))

    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert loaded.plugin_id == "inside-ok"

    _assert_rejected(root_dir, "../outside/secret.json")
    _assert_rejected(root_dir, "nested/../../outside/secret.json")
    _assert_rejected(root_dir, str(outside_file.resolve()))

    file_symlink = root_dir / "escape_file.json"
    file_symlink.symlink_to(outside_file)
    _assert_rejected(root_dir, "escape_file.json")

    dir_symlink = root_dir / "escape_dir"
    dir_symlink.symlink_to(outside_dir)
    _assert_rejected(root_dir, "escape_dir/secret.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized manifests, extra keys, and scalar coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    valid_json = _valid_manifest_json()
    _write_manifest_file(root_dir / "valid.json", valid_json)
    loaded = load_plugin_manifest(root_dir, "valid.json", max_bytes=len(valid_json.encode("utf-8")))
    assert loaded == PluginManifest(
        plugin_id="sample-plugin",
        version_major=1,
        timeout_ms=500,
        entrypoints=("plugin.main:run",),
    )

    _assert_rejected(root_dir, "valid.json", max_bytes=len(valid_json.encode("utf-8")) - 1)
    _assert_rejected(root_dir, "valid.json", max_bytes=0)
    _assert_rejected(root_dir, "valid.json", max_bytes=1_048_577)

    bad_payloads = (
        json.dumps(
            {
                "plugin_id": "sample",
                "version_major": 1,
                "timeout_ms": 100,
                "entrypoints": ["a:b"],
                "unexpected": "extra",
            }
        ),
        json.dumps(
            {
                "plugin_id": "sample",
                "version_major": "1",
                "timeout_ms": 100,
                "entrypoints": ["a:b"],
            }
        ),
        json.dumps(
            {
                "plugin_id": "sample",
                "version_major": True,
                "timeout_ms": 100,
                "entrypoints": ["a:b"],
            }
        ),
        json.dumps(
            {
                "plugin_id": "sample",
                "version_major": 1,
                "timeout_ms": False,
                "entrypoints": ["a:b"],
            }
        ),
        json.dumps(
            {
                "plugin_id": "sample",
                "version_major": 101,
                "timeout_ms": 100,
                "entrypoints": ["a:b"],
            }
        ),
        json.dumps(
            {
                "plugin_id": "sample",
                "version_major": 1,
                "timeout_ms": 0,
                "entrypoints": ["a:b"],
            }
        ),
        json.dumps(
            {
                "plugin_id": "sample",
                "version_major": 1,
                "timeout_ms": 100,
                "entrypoints": [],
            }
        ),
    )

    for idx, payload in enumerate(bad_payloads):
        name = f"bad_{idx}.json"
        _write_manifest_file(root_dir / name, payload)
        _assert_rejected(root_dir, name)


@given(
    plugin_id=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126),
        min_size=1,
        max_size=64,
    ),
    version_major=st.integers(min_value=0, max_value=100),
    timeout_ms=st.integers(min_value=1, max_value=60_000),
    entrypoints=st.lists(
        st.text(
            alphabet=st.characters(min_codepoint=33, max_codepoint=126),
            min_size=1,
            max_size=128,
        ),
        min_size=1,
        max_size=16,
    ),
)
def test_property_valid_manifest_roundtrip(
    plugin_id: str,
    version_major: int,
    timeout_ms: int,
    entrypoints: list[str],
) -> None:
    """Valid PluginManifest payloads within byte limits roundtrip identically."""
    ep_tuple = tuple(entrypoints)
    payload = _valid_manifest_json(
        plugin_id=plugin_id,
        version_major=version_major,
        timeout_ms=timeout_ms,
        entrypoints=ep_tuple,
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_manifest_file(root_dir / "manifest.json", payload)
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert loaded == PluginManifest(
            plugin_id=plugin_id,
            version_major=version_major,
            timeout_ms=timeout_ms,
            entrypoints=ep_tuple,
        )


@given(
    excess=st.integers(min_value=1, max_value=512),
)
def test_property_oversized_payload_rejected(excess: int) -> None:
    """Any manifest whose UTF-8 byte length exceeds max_bytes is rejected."""
    payload = _valid_manifest_json(plugin_id="x" * 32)
    byte_len = len(payload.encode("utf-8"))
    max_bytes = max(1, byte_len - excess)
    if max_bytes >= byte_len:
        return
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_manifest_file(root_dir / "manifest.json", payload)
        _assert_rejected(root_dir, "manifest.json", max_bytes=max_bytes)
