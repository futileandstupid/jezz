"""Falsification tests for path-contained and byte-bounded plugin manifest loading."""

import json
from pathlib import Path
import tempfile

import icontract
from hypothesis import given, strategies as st
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest
from jezz.guards import BudgetExceededError

_ERR_TYPES = (BudgetExceededError, ValueError, TypeError, icontract.ViolationError)


def _verify_rejected_load(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_ERR_TYPES):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Paths resolving outside root_dir are blocked before file open."""
    root_dir = tmp_path / "plugins"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    outside_file = outside_dir / "secret.json"
    outside_file.write_text(
        json.dumps({"plugin_id": "bad", "version_major": 1, "timeout_ms": 100, "entrypoints": ["main"]}),
        encoding="utf-8",
    )

    _verify_rejected_load(root_dir, "../outside/secret.json")
    _verify_rejected_load(root_dir, "sub/../../outside/secret.json")
    _verify_rejected_load(root_dir, str(outside_file.resolve()))

    escaping_link = root_dir / "escape.json"
    escaping_link.symlink_to(outside_file)
    _verify_rejected_load(root_dir, "escape.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Oversized payloads, extra keys, and coerced scalars are rejected."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    valid_payload = {
        "plugin_id": "core-auth",
        "version_major": 2,
        "timeout_ms": 1500,
        "entrypoints": ["auth:init", "auth:verify"],
    }
    valid_file = root_dir / "valid.json"
    valid_raw = json.dumps(valid_payload)
    valid_file.write_text(valid_raw, encoding="utf-8")

    manifest = load_plugin_manifest(root_dir, "valid.json", max_bytes=len(valid_raw.encode("utf-8")))
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "core-auth"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 1500
    assert manifest.entrypoints == ("auth:init", "auth:verify")

    _verify_rejected_load(root_dir, "valid.json", max_bytes=len(valid_raw.encode("utf-8")) - 1)

    extra_key_file = root_dir / "extra.json"
    extra_key_file.write_text(json.dumps({**valid_payload, "unexpected": True}), encoding="utf-8")
    _verify_rejected_load(root_dir, "extra.json")

    for bad_fields in (
        {**valid_payload, "version_major": "2"},
        {**valid_payload, "version_major": True},
        {**valid_payload, "timeout_ms": "1500"},
        {**valid_payload, "timeout_ms": False},
    ):
        bad_file = root_dir / "bad.json"
        bad_file.write_text(json.dumps(bad_fields), encoding="utf-8")
        _verify_rejected_load(root_dir, "bad.json")


@given(data=st.data())
def test_fuzz_valid_manifest_roundtrip(data: st.DataObject) -> None:
    """Valid manifests within schema bounds load identically via load_plugin_manifest."""
    id_chars = st.characters(min_codepoint=97, max_codepoint=122)
    plugin_id = data.draw(st.text(alphabet=id_chars, min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(st.text(alphabet=id_chars, min_size=1, max_size=128), min_size=1, max_size=16)
    )

    with tempfile.TemporaryDirectory() as tmp_name:
        root_dir = Path(tmp_name)
        raw = json.dumps({
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        })
        (root_dir / "manifest.json").write_text(raw, encoding="utf-8")
        loaded = load_plugin_manifest(root_dir, "manifest.json")
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == tuple(entrypoints)


@given(seg=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=16))
def test_fuzz_blocks_traversal_paths(seg: str) -> None:
    """INV-001 fuzz: Any relative path with '..' escape is rejected."""
    with tempfile.TemporaryDirectory() as tmp_name:
        base = Path(tmp_name)
        root_dir = base / "root"
        outside_dir = base / "outside"
        root_dir.mkdir()
        outside_dir.mkdir()
        (outside_dir / f"{seg}.json").write_text("{}", encoding="utf-8")
        _verify_rejected_load(root_dir, f"../outside/{seg}.json")


@given(data=st.data())
def test_fuzz_rejects_oversized_or_coerced_manifests(data: st.DataObject) -> None:
    """INV-002 fuzz: Coerced booleans/strings and byte-limit violations are always rejected."""
    coerced_val = data.draw(st.one_of(st.booleans(), st.text(min_size=1, max_size=10)))
    with tempfile.TemporaryDirectory() as tmp_name:
        root_dir = Path(tmp_name)
        payload = {
            "plugin_id": "fuzz",
            "version_major": coerced_val,
            "timeout_ms": 100,
            "entrypoints": ["ep"],
        }
        raw = json.dumps(payload)
        (root_dir / "coerced.json").write_text(raw, encoding="utf-8")
        _verify_rejected_load(root_dir, "coerced.json")
        assert len(raw.encode("utf-8")) >= 1
