import json
import math
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "plugin_id": "com.example.sync",
        "version_major": 2,
        "timeout_ms": 5000,
        "entrypoints": ["sync:run", "sync:health"],
    }
    payload.update(overrides)
    return payload


def _write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_load_valid_manifest_happy_path(tmp_path: Path) -> None:
    _write_json(tmp_path / "plugins" / "sample" / "manifest.json", _valid_payload())

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")

    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "com.example.sync"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("sync:run", "sync:health")
    assert isinstance(manifest.entrypoints, tuple)


def test_reject_extra_keys(tmp_path: Path) -> None:
    _write_json(tmp_path / "manifest.json", _valid_payload(unknown_flag=True))

    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize(
    "overrides",
    [
        {"version_major": True},
        {"version_major": False},
        {"version_major": 2.0},
        {"version_major": "2"},
        {"timeout_ms": True},
        {"timeout_ms": 1000.0},
        {"timeout_ms": "1000"},
    ],
)
def test_reject_bool_float_and_str_coercion_for_int_fields(
    tmp_path: Path, overrides: dict[str, Any]
) -> None:
    _write_json(tmp_path / "manifest.json", _valid_payload(**overrides))

    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize("raw_value", ["NaN", "Infinity", "-Infinity"])
def test_reject_non_finite_json_numbers(raw_value: str) -> None:
    raw_json = (
        '{"plugin_id": "com.example.sync", '
        f'"version_major": {raw_value}, '
        '"timeout_ms": 5000, '
        '"entrypoints": ["sync:run"]}'
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


@pytest.mark.parametrize("bad_float", [math.nan, math.inf, -math.inf])
def test_reject_non_finite_direct_validation(bad_float: float) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate(_valid_payload(version_major=bad_float))


@pytest.mark.parametrize(
    "overrides",
    [
        {"plugin_id": ""},
        {"plugin_id": "a" * 65},
        {"version_major": -1},
        {"version_major": 101},
        {"timeout_ms": 0},
        {"timeout_ms": 60_001},
        {"entrypoints": []},
        {"entrypoints": [f"ep:{i}" for i in range(17)]},
        {"entrypoints": [""]},
        {"entrypoints": ["x" * 129]},
    ],
)
def test_reject_field_boundary_violations(overrides: dict[str, Any]) -> None:
    raw_json = json.dumps(_valid_payload(**overrides))
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


@pytest.mark.parametrize(
    "overrides",
    [
        {"plugin_id": "a"},
        {"plugin_id": "a" * 64},
        {"version_major": 0},
        {"version_major": 100},
        {"timeout_ms": 1},
        {"timeout_ms": 60_000},
        {"entrypoints": ["x"]},
        {"entrypoints": ["x" * 128]},
        {"entrypoints": [f"ep:{i}" for i in range(16)]},
    ],
)
def test_accept_field_boundaries(overrides: dict[str, Any]) -> None:
    raw_json = json.dumps(_valid_payload(**overrides))
    manifest = PluginManifest.model_validate_json(raw_json)
    assert isinstance(manifest, PluginManifest)


def test_reject_missing_or_non_directory_root_dir(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing, "manifest.json")

    file_root = _write_json(tmp_path / "file_root.json", _valid_payload())
    with pytest.raises(ValueError):
        load_plugin_manifest(file_root, "manifest.json")


@pytest.mark.parametrize("bad_rel", ["", "bad\x00path.json"])
def test_reject_empty_and_nul_relative_path(tmp_path: Path, bad_rel: str) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, bad_rel)


def test_reject_dot_dot_traversal_escape(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    _write_json(tmp_path / "secret.json", _valid_payload())

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "../secret.json")


def test_reject_outside_absolute_path(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = _write_json(tmp_path / "outside.json", _valid_payload())

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, str(outside_file.resolve()))


def test_reject_escaping_symlink(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = _write_json(tmp_path / "outside.json", _valid_payload())
    escape_link = root_dir / "escape.json"
    escape_link.symlink_to(outside_file)

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "escape.json")


def test_allow_internal_symlink(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    target = _write_json(root_dir / "v1" / "manifest.json", _valid_payload())
    internal_link = root_dir / "current.json"
    internal_link.symlink_to(target)

    manifest = load_plugin_manifest(root_dir, "current.json")
    assert manifest.plugin_id == "com.example.sync"


def test_reject_missing_target_or_directory_target(tmp_path: Path) -> None:
    (tmp_path / "subdir").mkdir()

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "missing.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "subdir")


@pytest.mark.parametrize("bad_max", [0, -1, 1_048_577, True, False, 10.5])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max: Any) -> None:
    _write_json(tmp_path / "manifest.json", _valid_payload())

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max)


def test_exact_max_bytes_succeeds_and_plus_one_fails_before_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw_bytes = json.dumps(_valid_payload()).encode("utf-8")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(raw_bytes)

    exact = load_plugin_manifest(tmp_path, "manifest.json", max_bytes=len(raw_bytes))
    assert exact.plugin_id == "com.example.sync"

    oversized_path = tmp_path / "oversized.json"
    oversized_path.write_bytes(raw_bytes + b" ")

    called = False
    original_validate = PluginManifest.model_validate_json

    def spy_validate(cls: type[PluginManifest], *args: Any, **kwargs: Any) -> PluginManifest:
        nonlocal called
        called = True
        return original_validate(*args, **kwargs)

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(spy_validate))

    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(tmp_path, "oversized.json", max_bytes=len(raw_bytes))

    assert not called


def test_uses_model_validate_json_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_json(tmp_path / "manifest.json", _valid_payload())

    def forbid_json_loads(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", forbid_json_loads)

    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert manifest.plugin_id == "com.example.sync"


def test_malformed_json_raises_validation_error(tmp_path: Path) -> None:
    (tmp_path / "broken.json").write_text("{not valid json", encoding="utf-8")

    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "broken.json")
