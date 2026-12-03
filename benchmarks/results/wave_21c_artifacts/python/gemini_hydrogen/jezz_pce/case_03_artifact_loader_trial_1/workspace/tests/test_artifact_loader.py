"""Falsification tests for path-contained, byte-bounded plugin manifest loading."""

import json
from pathlib import Path
import tempfile

import icontract
from hypothesis import given, strategies as st
import pytest

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest
from jezz.guards import BudgetExceededError

_EXPECTED_ERRORS = (
    ValueError,
    TypeError,
    icontract.ViolationError,
    BudgetExceededError,
)


def _write_manifest(target: Path, payload: dict[str, object]) -> None:
    target.write_text(json.dumps(payload), encoding="utf-8")


def _assert_manifest_rejected(root_dir: Path, rel_path: str, *, max_bytes: int = 65_536) -> None:
    with pytest.raises(_EXPECTED_ERRORS):
        load_plugin_manifest(root_dir, rel_path, max_bytes=max_bytes)


def test_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    """Verify INV-001: traversal, outside absolute paths, and escaping symlinks are blocked."""
    root = tmp_path / "sandbox"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()

    valid_payload: dict[str, object] = {
        "plugin_id": "alpha-plugin",
        "version_major": 1,
        "timeout_ms": 500,
        "entrypoints": ["alpha.run"],
    }
    _write_manifest(root / "valid.json", valid_payload)
    _write_manifest(outside / "secret.json", valid_payload)
    (root / "escape.json").symlink_to(outside / "secret.json")

    loaded = load_plugin_manifest(root, "valid.json")
    assert loaded == PluginManifest(
        plugin_id="alpha-plugin",
        version_major=1,
        timeout_ms=500,
        entrypoints=("alpha.run",),
    )

    _assert_manifest_rejected(root, "../outside/secret.json")
    _assert_manifest_rejected(root, str(outside / "secret.json"))
    _assert_manifest_rejected(root, "escape.json")


def test_strict_manifest_validation_and_byte_limit(tmp_path: Path) -> None:
    """Verify INV-002: byte ceiling, extra keys, and scalar coercion are rejected."""
    base_payload: dict[str, object] = {
        "plugin_id": "beta-plugin",
        "version_major": 2,
        "timeout_ms": 1_000,
        "entrypoints": ["beta.main"],
    }
    _write_manifest(tmp_path / "valid.json", base_payload)
    loaded = load_plugin_manifest(tmp_path, "valid.json", max_bytes=4_096)
    assert loaded.plugin_id == "beta-plugin"
    assert loaded.entrypoints == ("beta.main",)

    _assert_manifest_rejected(tmp_path, "valid.json", max_bytes=16)

    extra_key_payload = dict(base_payload, undeclared_key="nope")
    _write_manifest(tmp_path / "extra.json", extra_key_payload)
    _assert_manifest_rejected(tmp_path, "extra.json")

    str_coercion_payload = dict(base_payload, version_major="2")
    _write_manifest(tmp_path / "str_coercion.json", str_coercion_payload)
    _assert_manifest_rejected(tmp_path, "str_coercion.json")

    bool_coercion_payload = dict(base_payload, timeout_ms=True)
    _write_manifest(tmp_path / "bool_coercion.json", bool_coercion_payload)
    _assert_manifest_rejected(tmp_path, "bool_coercion.json")


@given(
    plugin_id=st.text(min_size=1, max_size=64),
    version_major=st.integers(min_value=0, max_value=100),
    timeout_ms=st.integers(min_value=1, max_value=60_000),
    entrypoints=st.lists(st.text(min_size=1, max_size=128), min_size=1, max_size=16),
)
def test_valid_manifest_roundtrip_hypothesis(
    plugin_id: str,
    version_major: int,
    timeout_ms: int,
    entrypoints: list[str],
) -> None:
    """Falsification test: any in-bounds manifest loads and preserves all fields."""
    payload: dict[str, object] = {
        "plugin_id": plugin_id,
        "version_major": version_major,
        "timeout_ms": timeout_ms,
        "entrypoints": entrypoints,
    }
    with tempfile.TemporaryDirectory() as tmp_dir:
        root = Path(tmp_dir)
        _write_manifest(root / "manifest.json", payload)
        manifest = load_plugin_manifest(root, "manifest.json")
        assert manifest.plugin_id == plugin_id
        assert manifest.version_major == version_major
        assert manifest.timeout_ms == timeout_ms
        assert manifest.entrypoints == tuple(entrypoints)


@given(data=st.data())
def test_invalid_bounds_rejected_hypothesis(data: st.DataObject) -> None:
    """Falsification test: out-of-bounds scalar fields or max_bytes are rejected."""
    bad_version = data.draw(
        st.one_of(st.integers(max_value=-1), st.integers(min_value=101))
    )
    bad_timeout = data.draw(
        st.one_of(st.integers(max_value=0), st.integers(min_value=60_001))
    )
    bad_max_bytes = data.draw(
        st.one_of(st.integers(max_value=0), st.integers(min_value=1_048_577))
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        root = Path(tmp_dir)
        _write_manifest(
            root / "bad_ver.json",
            {
                "plugin_id": "p1",
                "version_major": bad_version,
                "timeout_ms": 100,
                "entrypoints": ["main"],
            },
        )
        _assert_manifest_rejected(root, "bad_ver.json")

        _write_manifest(
            root / "bad_to.json",
            {
                "plugin_id": "p1",
                "version_major": 1,
                "timeout_ms": bad_timeout,
                "entrypoints": ["main"],
            },
        )
        _assert_manifest_rejected(root, "bad_to.json")

        _write_manifest(
            root / "ok.json",
            {
                "plugin_id": "p1",
                "version_major": 1,
                "timeout_ms": 100,
                "entrypoints": ["main"],
            },
        )
        _assert_manifest_rejected(root, "ok.json", max_bytes=bad_max_bytes)
