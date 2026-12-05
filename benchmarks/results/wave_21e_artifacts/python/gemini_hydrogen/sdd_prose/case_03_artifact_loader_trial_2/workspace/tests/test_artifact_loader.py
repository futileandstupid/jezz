"""Unit tests for artifact_loader."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest

VALID_MANIFEST_DICT = {
    "plugin_id": "sample-plugin",
    "version_major": 1,
    "timeout_ms": 5000,
    "entrypoints": ["main:run"],
}


def _write_manifest(base: Path, rel: str, content: str | bytes) -> Path:
    target = base / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content, encoding="utf-8")
    return target


def test_load_valid_nested_manifest(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "plugins/sample/manifest.json", json.dumps(VALID_MANIFEST_DICT))
    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")
    assert manifest == PluginManifest(
        plugin_id="sample-plugin",
        version_major=1,
        timeout_ms=5000,
        entrypoints=("main:run",),
    )
    assert isinstance(manifest.entrypoints, tuple)


def test_reject_extra_keys(tmp_path: Path) -> None:
    payload = {**VALID_MANIFEST_DICT, "unknown_key": 123}
    _write_manifest(tmp_path, "manifest.json", json.dumps(payload))
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize(
    "bad_json",
    [
        '{"plugin_id": "p", "version_major": true, "timeout_ms": 100, "entrypoints": ["a"]}',
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": "5000", "entrypoints": ["a"]}',
        '{"plugin_id": 123, "version_major": 1, "timeout_ms": 100, "entrypoints": ["a"]}',
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": 100, "entrypoints": [123]}',
    ],
)
def test_reject_strict_type_coercion(bad_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(bad_json)


@pytest.mark.parametrize(
    "bad_json",
    [
        '{"plugin_id": "p", "version_major": NaN, "timeout_ms": 100, "entrypoints": ["a"]}',
        '{"plugin_id": "p", "version_major": Infinity, "timeout_ms": 100, "entrypoints": ["a"]}',
        '{"plugin_id": "p", "version_major": -Infinity, "timeout_ms": 100, "entrypoints": ["a"]}',
    ],
)
def test_reject_inf_nan(bad_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(bad_json)


@pytest.mark.parametrize(
    "override",
    [
        {"plugin_id": ""},
        {"plugin_id": "x" * 65},
        {"version_major": -1},
        {"version_major": 101},
        {"timeout_ms": 0},
        {"timeout_ms": 60_001},
        {"entrypoints": []},
        {"entrypoints": ["a"] * 17},
        {"entrypoints": [""]},
        {"entrypoints": ["e" * 129]},
    ],
)
def test_reject_out_of_bounds_fields(override: dict[str, object]) -> None:
    payload = {**VALID_MANIFEST_DICT, **override}
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize(
    "rel_path",
    [
        "../secret.json",
        "sub/../../secret.json",
        "/etc/passwd",
        "",
    ],
)
def test_reject_path_traversal_and_absolute_and_empty(tmp_path: Path, rel_path: str) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, rel_path)


def test_reject_outside_absolute_tmp_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_manifest(tmp_path, "other.json", json.dumps(VALID_MANIFEST_DICT))
    with pytest.raises(ValueError):
        load_plugin_manifest(root, str(outside))


def test_reject_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside_file = _write_manifest(tmp_path, "secret.json", json.dumps(VALID_MANIFEST_DICT))
    link_path = root / "link.json"
    link_path.symlink_to(outside_file)

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "link.json")


def test_reject_missing_or_directory_target(tmp_path: Path) -> None:
    (tmp_path / "subdir").mkdir()
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "missing.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "subdir")


@pytest.mark.parametrize("bad_max", [0, -1, True, False, 1_048_577, "100"])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max: object) -> None:
    _write_manifest(tmp_path, "manifest.json", json.dumps(VALID_MANIFEST_DICT))
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max)  # type: ignore[arg-type]


def test_enforce_max_bytes_ceiling(tmp_path: Path) -> None:
    raw = json.dumps(VALID_MANIFEST_DICT).encode("utf-8")
    _write_manifest(tmp_path, "manifest.json", raw)
    exact_len = len(raw)

    loaded = load_plugin_manifest(tmp_path, "manifest.json", max_bytes=exact_len)
    assert loaded.plugin_id == "sample-plugin"

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=exact_len - 1)


def test_malformed_json_propagates_validation_error(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "bad.json", "{not valid json")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad.json")


def test_validates_directly_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_manifest(tmp_path, "manifest.json", json.dumps(VALID_MANIFEST_DICT))

    def _forbid_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)
    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert manifest.plugin_id == "sample-plugin"
