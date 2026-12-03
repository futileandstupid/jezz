import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest


def _write_json(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _valid_payload() -> dict[str, object]:
    return {
        "plugin_id": "auth-plugin",
        "version_major": 2,
        "timeout_ms": 5000,
        "entrypoints": ["auth:init"],
    }


def test_load_valid_manifest_in_nested_dir(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    _write_json(root / "manifests" / "sample.json", _valid_payload())

    manifest = load_plugin_manifest(root, "manifests/sample.json")

    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "auth-plugin"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("auth:init",)
    assert isinstance(manifest.entrypoints, tuple)


def test_load_valid_intra_root_symlink(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    target = _write_json(root / "real" / "manifest.json", _valid_payload())
    link = root / "alias.json"
    link.symlink_to(target)

    manifest = load_plugin_manifest(root, "alias.json")
    assert manifest.plugin_id == "auth-plugin"


def test_reject_extra_keys(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    payload = _valid_payload()
    payload["unknown_field"] = 123
    _write_json(root / "extra.json", payload)

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "extra.json")


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("version_major", True),
        ("version_major", False),
        ("version_major", "2"),
        ("timeout_ms", True),
        ("timeout_ms", "5000"),
        ("plugin_id", 123),
        ("entrypoints", [123]),
    ],
)
def test_reject_type_coercion(tmp_path: Path, field: str, bad_value: object) -> None:
    root = tmp_path / "workspace"
    payload = _valid_payload()
    payload[field] = bad_value
    _write_json(root / "coerced.json", payload)

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "coerced.json")


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_reject_inf_and_nan(tmp_path: Path, literal: str) -> None:
    root = tmp_path / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    raw = (
        '{"plugin_id": "auth-plugin", '
        f'"version_major": {literal}, '
        '"timeout_ms": 5000, '
        '"entrypoints": ["auth:init"]}'
    )
    (root / "inf_nan.json").write_text(raw, encoding="utf-8")

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "inf_nan.json")


def test_reject_invalid_json_and_utf8(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    (root / "bad_json.json").write_text("{not valid json", encoding="utf-8")
    (root / "bad_utf8.json").write_bytes(b"\xff\xfe\xfd")

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "bad_json.json")

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "bad_utf8.json")


@pytest.mark.parametrize(
    "overrides,should_pass",
    [
        ({"plugin_id": ""}, False),
        ({"plugin_id": "a"}, True),
        ({"plugin_id": "a" * 64}, True),
        ({"plugin_id": "a" * 65}, False),
        ({"version_major": -1}, False),
        ({"version_major": 0}, True),
        ({"version_major": 100}, True),
        ({"version_major": 101}, False),
        ({"timeout_ms": 0}, False),
        ({"timeout_ms": 1}, True),
        ({"timeout_ms": 60_000}, True),
        ({"timeout_ms": 60_001}, False),
        ({"entrypoints": []}, False),
        ({"entrypoints": ["e"]}, True),
        ({"entrypoints": [f"e{i}" for i in range(16)]}, True),
        ({"entrypoints": [f"e{i}" for i in range(17)]}, False),
        ({"entrypoints": [""]}, False),
        ({"entrypoints": ["x" * 128]}, True),
        ({"entrypoints": ["x" * 129]}, False),
    ],
)
def test_field_bounds(overrides: dict[str, object], should_pass: bool) -> None:
    payload = _valid_payload()
    payload.update(overrides)
    raw = json.dumps(payload)

    if should_pass:
        manifest = PluginManifest.model_validate_json(raw)
        assert isinstance(manifest, PluginManifest)
    else:
        with pytest.raises(ValidationError):
            PluginManifest.model_validate_json(raw)


@pytest.mark.parametrize("bad_rel", ["", "bad\x00path.json", "../outside.json", "sub/../../outside.json"])
def test_reject_invalid_and_traversal_paths(tmp_path: Path, bad_rel: str) -> None:
    root = tmp_path / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    _write_json(tmp_path / "outside.json", _valid_payload())

    with pytest.raises(ValueError):
        load_plugin_manifest(root, bad_rel)


def test_reject_outside_absolute_path(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    outside = _write_json(tmp_path / "outside.json", _valid_payload())

    with pytest.raises(ValueError):
        load_plugin_manifest(root, str(outside))


def test_reject_escaping_symlink(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    outside = _write_json(tmp_path / "outside.json", _valid_payload())
    link = root / "escape_link.json"
    link.symlink_to(outside)

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "escape_link.json")


def test_reject_invalid_root_and_non_regular_targets(tmp_path: Path) -> None:
    missing_root = tmp_path / "missing"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing_root, "a.json")

    file_as_root = _write_json(tmp_path / "file.json", _valid_payload())
    with pytest.raises(ValueError):
        load_plugin_manifest(file_as_root, "a.json")

    root = tmp_path / "workspace"
    (root / "subdir").mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "missing.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "subdir")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, ".")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, True, False, 1_048_577])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max_bytes: int) -> None:
    root = tmp_path / "workspace"
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "any.json", max_bytes=bad_max_bytes)


def test_bounded_read_exact_and_exceeded(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    raw_bytes = json.dumps(_valid_payload()).encode("utf-8")
    target = root / "exact.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw_bytes)

    manifest = load_plugin_manifest(root, "exact.json", max_bytes=len(raw_bytes))
    assert manifest.plugin_id == "auth-plugin"

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "exact.json", max_bytes=len(raw_bytes) - 1)


def test_direct_model_validate_json_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "workspace"
    _write_json(root / "sample.json", _valid_payload())

    def _fail_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _fail_json_loads)
    manifest = load_plugin_manifest(root, "sample.json")
    assert manifest.plugin_id == "auth-plugin"
