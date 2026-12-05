"""Falsification tests for path-contained, byte-bounded plugin manifest loading."""

import json
from pathlib import Path
import tempfile

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest
from hypothesis import given, strategies as st
import icontract
from jezz.guards import BudgetExceededError
import pytest

_EXPECTED_ERRORS = (ValueError, TypeError, icontract.ViolationError, BudgetExceededError)


def _write_manifest(target: Path, payload: str) -> None:
    """Write UTF-8 manifest payload to target path."""
    target.write_text(payload, encoding="utf-8")


def _assert_manifest_rejected(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    """Assert that loading the manifest raises a contract, validation, or budget error."""
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """INV-001: Reject ../ traversal, outside absolute paths, and escaping symlinks."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    valid_json = json.dumps({
        "plugin_id": "alpha",
        "version_major": 1,
        "timeout_ms": 500,
        "entrypoints": ["main:run"],
    })
    _write_manifest(root_dir / "valid.json", valid_json)
    loaded = load_plugin_manifest(root_dir, "valid.json")
    assert loaded == PluginManifest(
        plugin_id="alpha",
        version_major=1,
        timeout_ms=500,
        entrypoints=("main:run",),
    )

    outside_file = tmp_path / "outside.json"
    _write_manifest(outside_file, valid_json)
    _assert_manifest_rejected(root_dir, "../outside.json")
    _assert_manifest_rejected(root_dir, str(outside_file))

    escaping_link = root_dir / "escape.json"
    escaping_link.symlink_to(outside_file)
    _assert_manifest_rejected(root_dir, "escape.json")


@given(
    traversal_depth=st.integers(min_value=1, max_value=5),
    filename=st.from_regex(r"[a-z]{1,12}\.json", fullmatch=True),
)
def test_blocks_traversal_fuzz(traversal_depth: int, filename: str) -> None:
    """INV-001 property: Arbitrary parent-traversal depths are blocked."""
    valid_json = json.dumps({
        "plugin_id": "fuzz_plugin",
        "version_major": 0,
        "timeout_ms": 1,
        "entrypoints": ["ep"],
    })
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        root_dir = base / "root"
        root_dir.mkdir()
        _write_manifest(base / filename, valid_json)
        rel_path = ("../" * traversal_depth) + filename
        _assert_manifest_rejected(root_dir, rel_path)


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """INV-002: Reject oversized payloads, extra keys, and coerced scalar types."""
    root_dir = tmp_path / "plugins"
    root_dir.mkdir()
    valid_json = json.dumps({
        "plugin_id": "beta",
        "version_major": 2,
        "timeout_ms": 1000,
        "entrypoints": ["beta:entry"],
    })
    _write_manifest(root_dir / "ok.json", valid_json)
    _assert_manifest_rejected(root_dir, "ok.json", max_bytes=len(valid_json.encode("utf-8")) - 1)
    _assert_manifest_rejected(root_dir, "ok.json", max_bytes=0)
    _assert_manifest_rejected(root_dir, "ok.json", max_bytes=1_048_577)

    extra_key_json = json.dumps({
        "plugin_id": "beta",
        "version_major": 2,
        "timeout_ms": 1000,
        "entrypoints": ["beta:entry"],
        "undeclared": True,
    })
    _write_manifest(root_dir / "extra.json", extra_key_json)
    _assert_manifest_rejected(root_dir, "extra.json")

    bool_coercion_json = json.dumps({
        "plugin_id": "beta",
        "version_major": True,
        "timeout_ms": 1000,
        "entrypoints": ["beta:entry"],
    })
    _write_manifest(root_dir / "bool.json", bool_coercion_json)
    _assert_manifest_rejected(root_dir, "bool.json")

    str_coercion_json = json.dumps({
        "plugin_id": "beta",
        "version_major": 2,
        "timeout_ms": "1000",
        "entrypoints": ["beta:entry"],
    })
    _write_manifest(root_dir / "str.json", str_coercion_json)
    _assert_manifest_rejected(root_dir, "str.json")


@given(st.data())
def test_valid_manifest_roundtrip_property(data: st.DataObject) -> None:
    """Valid bounded manifests roundtrip accurately through load_plugin_manifest."""
    plugin_id = data.draw(st.text(min_size=1, max_size=64))
    version_major = data.draw(st.integers(min_value=0, max_value=100))
    timeout_ms = data.draw(st.integers(min_value=1, max_value=60_000))
    entrypoints = data.draw(
        st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16),
    )
    payload = json.dumps({
        "plugin_id": plugin_id,
        "version_major": version_major,
        "timeout_ms": timeout_ms,
        "entrypoints": entrypoints,
    })
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_manifest(root_dir / "manifest.json", payload)
        manifest = load_plugin_manifest(root_dir, "manifest.json")
        assert manifest.plugin_id == plugin_id
        assert manifest.version_major == version_major
        assert manifest.timeout_ms == timeout_ms
        assert manifest.entrypoints == tuple(entrypoints)


@given(st.data())
def test_invalid_scalar_coercion_property(data: st.DataObject) -> None:
    """INV-002 property: Coerced or out-of-range fields are always rejected."""
    bad_variant = data.draw(st.sampled_from(["bool_timeout", "str_version", "extra_key"]))
    payload_dict: dict[str, object] = {
        "plugin_id": "gamma",
        "version_major": 1,
        "timeout_ms": 100,
        "entrypoints": ["gamma:main"],
    }
    if bad_variant == "bool_timeout":
        payload_dict["timeout_ms"] = data.draw(st.booleans())
    elif bad_variant == "str_version":
        payload_dict["version_major"] = str(data.draw(st.integers(min_value=0, max_value=100)))
    else:
        payload_dict["extra"] = "unexpected"
    payload = json.dumps(payload_dict)
    with tempfile.TemporaryDirectory() as tmp_dir:
        root_dir = Path(tmp_dir)
        _write_manifest(root_dir / "bad.json", payload)
        _assert_manifest_rejected(root_dir, "bad.json")
