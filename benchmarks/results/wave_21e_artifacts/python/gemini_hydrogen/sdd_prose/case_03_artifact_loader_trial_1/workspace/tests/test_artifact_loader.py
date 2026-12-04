"""Unit tests for artifact_loader."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _valid_payload() -> dict[str, object]:
    return {
        "plugin_id": "auth-plugin",
        "version_major": 2,
        "timeout_ms": 5000,
        "entrypoints": ["auth:init", "auth:run"],
    }


def test_load_valid_manifest_nested(tmp_path: Path) -> None:
    _write_manifest(tmp_path / "plugins" / "sample.json", _valid_payload())
    manifest = load_plugin_manifest(tmp_path, "plugins/sample.json")
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "auth-plugin"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("auth:init", "auth:run")
    assert isinstance(manifest.entrypoints, tuple)


def test_load_manifest_via_internal_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real" / "manifest.json"
    _write_manifest(target, _valid_payload())
    link = tmp_path / "link.json"
    link.symlink_to(target)

    manifest = load_plugin_manifest(tmp_path, "link.json")
    assert manifest.plugin_id == "auth-plugin"


def test_reject_extra_keys(tmp_path: Path) -> None:
    payload = _valid_payload()
    payload["unexpected"] = True
    _write_manifest(tmp_path / "manifest.json", payload)
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "p1", "version_major": true, "timeout_ms": 100, "entrypoints": ["main"]}',
        '{"plugin_id": "p1", "version_major": "1", "timeout_ms": 100, "entrypoints": ["main"]}',
        '{"plugin_id": "p1", "version_major": 1, "timeout_ms": false, "entrypoints": ["main"]}',
        '{"plugin_id": "p1", "version_major": 1, "timeout_ms": "500", "entrypoints": ["main"]}',
    ],
)
def test_reject_bool_and_str_coercion(tmp_path: Path, raw_json: str) -> None:
    (tmp_path / "manifest.json").write_text(raw_json, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "p1", "version_major": NaN, "timeout_ms": 100, "entrypoints": ["main"]}',
        '{"plugin_id": "p1", "version_major": 1, "timeout_ms": Infinity, "entrypoints": ["main"]}',
        '{"plugin_id": "p1", "version_major": 1, "timeout_ms": -Infinity, "entrypoints": ["main"]}',
    ],
)
def test_reject_inf_and_nan(tmp_path: Path, raw_json: str) -> None:
    (tmp_path / "manifest.json").write_text(raw_json, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


def test_reject_invalid_json_and_utf8(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad.json")

    (tmp_path / "bad_utf8.json").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad_utf8.json")


@pytest.mark.parametrize("plugin_id", ["a", "x" * 64])
def test_plugin_id_valid_boundaries(plugin_id: str) -> None:
    payload = _valid_payload()
    payload["plugin_id"] = plugin_id
    manifest = PluginManifest.model_validate_json(json.dumps(payload))
    assert manifest.plugin_id == plugin_id


@pytest.mark.parametrize("plugin_id", ["", "x" * 65])
def test_plugin_id_invalid_boundaries(plugin_id: str) -> None:
    payload = _valid_payload()
    payload["plugin_id"] = plugin_id
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize("version_major", [0, 100])
def test_version_major_valid_boundaries(version_major: int) -> None:
    payload = _valid_payload()
    payload["version_major"] = version_major
    manifest = PluginManifest.model_validate_json(json.dumps(payload))
    assert manifest.version_major == version_major


@pytest.mark.parametrize("version_major", [-1, 101])
def test_version_major_invalid_boundaries(version_major: int) -> None:
    payload = _valid_payload()
    payload["version_major"] = version_major
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize("timeout_ms", [1, 60_000])
def test_timeout_ms_valid_boundaries(timeout_ms: int) -> None:
    payload = _valid_payload()
    payload["timeout_ms"] = timeout_ms
    manifest = PluginManifest.model_validate_json(json.dumps(payload))
    assert manifest.timeout_ms == timeout_ms


@pytest.mark.parametrize("timeout_ms", [0, 60_001])
def test_timeout_ms_invalid_boundaries(timeout_ms: int) -> None:
    payload = _valid_payload()
    payload["timeout_ms"] = timeout_ms
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize(
    "entrypoints",
    [
        ["a"],
        [f"ep{i}" for i in range(16)],
        ["e" * 128],
    ],
)
def test_entrypoints_valid_boundaries(entrypoints: list[str]) -> None:
    payload = _valid_payload()
    payload["entrypoints"] = entrypoints
    manifest = PluginManifest.model_validate_json(json.dumps(payload))
    assert manifest.entrypoints == tuple(entrypoints)


@pytest.mark.parametrize(
    "entrypoints",
    [
        [],
        [f"ep{i}" for i in range(17)],
        [""],
        ["e" * 129],
    ],
)
def test_entrypoints_invalid_boundaries(entrypoints: list[str]) -> None:
    payload = _valid_payload()
    payload["entrypoints"] = entrypoints
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize("rel_path", ["../secret.json", "sub/../../secret.json"])
def test_reject_traversal(tmp_path: Path, rel_path: str) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "sub").mkdir()
    _write_manifest(tmp_path / "secret.json", _valid_payload())
    with pytest.raises(ValueError):
        load_plugin_manifest(root, rel_path)


def test_reject_absolute_paths(tmp_path: Path) -> None:
    inside = tmp_path / "manifest.json"
    _write_manifest(inside, _valid_payload())
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, str(inside))
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "/etc/passwd")


def test_reject_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.json"
    _write_manifest(outside, _valid_payload())
    (root / "escape.json").symlink_to(outside)
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "escape.json")


def test_reject_invalid_root_and_relative_paths(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path / "missing_root", "manifest.json")

    file_as_root = tmp_path / "not_a_dir.json"
    _write_manifest(file_as_root, _valid_payload())
    with pytest.raises(ValueError):
        load_plugin_manifest(file_as_root, "manifest.json")

    (tmp_path / "subdir").mkdir()
    for bad_rel in ("", "bad\x00.json", "missing.json", "subdir", "."):
        with pytest.raises(ValueError):
            load_plugin_manifest(tmp_path, bad_rel)


def test_max_bytes_exact_and_exceeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = json.dumps(_valid_payload()).encode("utf-8")
    target = tmp_path / "manifest.json"
    target.write_bytes(raw)

    manifest = load_plugin_manifest(tmp_path, "manifest.json", max_bytes=len(raw))
    assert manifest.plugin_id == "auth-plugin"

    called = False
    original_validate = PluginManifest.model_validate_json

    def spy_validate(cls: type[PluginManifest], json_data: str | bytes | bytearray) -> PluginManifest:
        nonlocal called
        called = True
        return original_validate(json_data)

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(spy_validate))
    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=len(raw) - 1)
    assert called is False


@pytest.mark.parametrize("bad_max_bytes", [0, -5, 1_048_577, True, False, 1.5])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max_bytes: object) -> None:
    _write_manifest(tmp_path / "manifest.json", _valid_payload())
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max_bytes)  # type: ignore[arg-type]
