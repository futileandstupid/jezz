"""Falsification tests for path-contained, byte-bounded strict plugin manifest loading."""

import json
import tempfile
from pathlib import Path

import icontract
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest
from jezz.guards import BudgetExceededError

_REJECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)

_VALID_TEXT = st.text(
    alphabet=st.characters(min_codepoint=32, max_codepoint=126),
    min_size=1,
    max_size=64,
)


def _write_manifest(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _valid_payload() -> dict[str, object]:
    return {
        "plugin_id": "sample_plugin",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["main:run"],
    }


def _expect_rejected(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_REJECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_load_plugin_manifest_valid_roundtrip(tmp_path: Path) -> None:
    """Valid manifests within root_dir and max_bytes load into PluginManifest."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    payload = _valid_payload()
    _write_manifest(root_dir / "alpha" / "manifest.json", payload)

    manifest = load_plugin_manifest(root_dir, "alpha/manifest.json")
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "sample_plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("main:run",)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    outside_dir = tmp_path / "outside"
    root_dir.mkdir()
    outside_dir.mkdir()

    outside_file = outside_dir / "secret_manifest.json"
    _write_manifest(outside_file, _valid_payload())

    _expect_rejected(root_dir, "../outside/secret_manifest.json")
    _expect_rejected(root_dir, str(outside_file.resolve()))

    escaping_file_link = root_dir / "link_manifest.json"
    escaping_file_link.symlink_to(outside_file)
    _expect_rejected(root_dir, "link_manifest.json")

    escaping_dir_link = root_dir / "link_dir"
    escaping_dir_link.symlink_to(outside_dir)
    _expect_rejected(root_dir, "link_dir/secret_manifest.json")


@given(
    depth=st.integers(min_value=1, max_value=4),
    segment=st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True),
)
@settings(max_examples=25)
def test_traversal_escape_property(depth: int, segment: str) -> None:
    """INV-001 property: Any relative path climbing above root_dir is rejected."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        root_dir = base / "root"
        outside_dir = base / "outside"
        root_dir.mkdir()
        outside_dir.mkdir()
        _write_manifest(outside_dir / "manifest.json", _valid_payload())

        climb = "/".join([".."] * depth)
        rel_path = f"{segment}/{climb}/../outside/manifest.json"
        _expect_rejected(root_dir, rel_path)


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized manifests, extra keys, and scalar coercion."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()

    _write_manifest(root_dir / "valid.json", _valid_payload())
    _expect_rejected(root_dir, "valid.json", max_bytes=16)
    _expect_rejected(root_dir, "valid.json", max_bytes=0)
    _expect_rejected(root_dir, "valid.json", max_bytes=1_048_577)

    extra_payload = dict(_valid_payload())
    extra_payload["unexpected_key"] = "nope"
    _write_manifest(root_dir / "extra.json", extra_payload)
    _expect_rejected(root_dir, "extra.json")

    coerced_cases: tuple[dict[str, object], ...] = (
        {"plugin_id": "p", "version_major": "1", "timeout_ms": 100, "entrypoints": ["e"]},
        {"plugin_id": "p", "version_major": True, "timeout_ms": 100, "entrypoints": ["e"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": "100", "entrypoints": ["e"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": False, "entrypoints": ["e"]},
        {"plugin_id": 123, "version_major": 1, "timeout_ms": 100, "entrypoints": ["e"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 100, "entrypoints": []},
    )
    for idx, bad_payload in enumerate(coerced_cases):
        name = f"bad_{idx}.json"
        _write_manifest(root_dir / name, bad_payload)
        _expect_rejected(root_dir, name)


@given(data=st.data())
@settings(max_examples=25)
def test_strict_manifest_property_fuzz(data: st.DataObject) -> None:
    """INV-002 property: Valid bounded manifests succeed; out-of-range fields fail."""
    plugin_id = data.draw(_VALID_TEXT)
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(st.lists(_VALID_TEXT, min_size=1, max_size=4))

    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        payload: dict[str, object] = {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        }
        _write_manifest(root_dir / "ok.json", payload)
        loaded = load_plugin_manifest(root_dir, "ok.json")
        assert loaded.plugin_id == plugin_id
        assert loaded.version_major == version_major
        assert loaded.timeout_ms == timeout_ms
        assert loaded.entrypoints == tuple(entrypoints)

        bad_version = data.draw(st.one_of(st.integers(max_value=-1), st.integers(min_value=101)))
        bad_payload = dict(payload)
        bad_payload["version_major"] = bad_version
        _write_manifest(root_dir / "bad_ver.json", bad_payload)
        _expect_rejected(root_dir, "bad_ver.json")
