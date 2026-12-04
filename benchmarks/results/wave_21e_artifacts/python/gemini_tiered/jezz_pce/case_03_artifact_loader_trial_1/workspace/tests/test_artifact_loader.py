"""Falsification tests for artifact_loader path containment and strict validation."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given, strategies as st
from jezz.guards import BudgetExceededError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

_REJECTED_ERRORS = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _valid_payload() -> str:
    return json.dumps(
        {
            "plugin_id": "sample-plugin",
            "version_major": 1,
            "timeout_ms": 2500,
            "entrypoints": ["main:run"],
        }
    )


def _expect_load_rejected(
    root_dir: Path,
    rel_path: str,
    *,
    max_bytes: int = 65_536,
) -> None:
    with pytest.raises(_REJECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ escapes, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "root"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    outside_file = outside_dir / "secret.json"
    outside_file.write_text(_valid_payload(), encoding="utf-8")

    contained_file = root_dir / "valid.json"
    contained_file.write_text(_valid_payload(), encoding="utf-8")

    symlink_file = root_dir / "escape.json"
    symlink_file.symlink_to(outside_file)

    symlink_dir = root_dir / "escape_dir"
    symlink_dir.symlink_to(outside_dir)

    _expect_load_rejected(root_dir, "../outside/secret.json")
    _expect_load_rejected(root_dir, str(outside_file))
    _expect_load_rejected(root_dir, "escape.json")
    _expect_load_rejected(root_dir, "escape_dir/secret.json")

    manifest = load_plugin_manifest(root_dir, "valid.json")
    assert manifest.plugin_id == "sample-plugin"
    assert manifest.version_major == 1


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized payloads, extra keys, and scalar coercions."""
    root_dir = tmp_path / "root"
    root_dir.mkdir()

    valid_file = root_dir / "valid.json"
    valid_file.write_text(_valid_payload(), encoding="utf-8")
    _expect_load_rejected(root_dir, "valid.json", max_bytes=16)
    _expect_load_rejected(root_dir, "valid.json", max_bytes=0)
    _expect_load_rejected(root_dir, "valid.json", max_bytes=1_048_577)

    bad_payloads = (
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"], "extra": 1},
        {"plugin_id": "p", "version_major": "1", "timeout_ms": 10, "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": True, "timeout_ms": 10, "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": "10", "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": False, "entrypoints": ["a"]},
        {"plugin_id": 123, "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]},
    )
    for idx, payload in enumerate(bad_payloads):
        bad_file = root_dir / f"bad_{idx}.json"
        bad_file.write_text(json.dumps(payload), encoding="utf-8")
        _expect_load_rejected(root_dir, f"bad_{idx}.json")


@given(data=st.data())
def test_roundtrip_valid_manifests_property(data: st.DataObject) -> None:
    """Valid bounded manifests load identically to PluginManifest."""
    name_alphabet = st.characters(min_codepoint=33, max_codepoint=126)
    plugin_id = data.draw(st.text(alphabet=name_alphabet, min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(
            st.text(alphabet=name_alphabet, min_size=1, max_size=128),
            min_size=1,
            max_size=16,
        )
    )
    payload = json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        }
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        manifest_file = root_dir / "manifest.json"
        manifest_file.write_text(payload, encoding="utf-8")
        loaded = load_plugin_manifest(root_dir, "manifest.json")
    expected = PluginManifest(
        plugin_id=plugin_id,
        version_major=version_major,
        timeout_ms=timeout_ms,
        entrypoints=tuple(entrypoints),
    )
    assert loaded == expected
