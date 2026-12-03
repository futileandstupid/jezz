"""Unit tests for artifact_loader."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _valid_payload() -> dict[str, object]:
    return {
        "plugin_id": "demo-plugin",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["demo:run"],
    }


def test_load_valid_manifest(tmp_path: Path) -> None:
    manifest_path = tmp_path / "plugins" / "demo" / "manifest.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    manifest = load_plugin_manifest(tmp_path, "plugins/demo/manifest.json")

    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "demo-plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("demo:run",)
    assert isinstance(manifest.entrypoints, tuple)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "demo", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["a:b"], "extra_key": 1}',
        '{"plugin_id": "demo", "version_major": true, "timeout_ms": 5000, "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": 1, "timeout_ms": "5000", "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": NaN, "timeout_ms": 5000, "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": Infinity, "timeout_ms": 5000, "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": -Infinity, "timeout_ms": 5000, "entrypoints": ["a:b"]}',
        '{"plugin_id": "", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["a:b"]}',
        json.dumps({"plugin_id": "x" * 65, "version_major": 1, "timeout_ms": 5000, "entrypoints": ["a:b"]}),
        '{"plugin_id": "demo", "version_major": -1, "timeout_ms": 5000, "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": 101, "timeout_ms": 5000, "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": 1, "timeout_ms": 0, "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": 1, "timeout_ms": 60001, "entrypoints": ["a:b"]}',
        '{"plugin_id": "demo", "version_major": 1, "timeout_ms": 5000, "entrypoints": []}',
        json.dumps({"plugin_id": "demo", "version_major": 1, "timeout_ms": 5000, "entrypoints": [f"e:{i}" for i in range(17)]}),
        '{"plugin_id": "demo", "version_major": 1, "timeout_ms": 5000, "entrypoints": [""]}',
        json.dumps({"plugin_id": "demo", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["e" * 129]}),
    ],
)
def test_schema_strictness_rejects_invalid_inputs(raw_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


def test_path_containment_blocks_traversal_and_absolute(tmp_path: Path) -> None:
    outside_file = tmp_path.parent / "secret.json"
    outside_file.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "../secret.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "/etc/passwd")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, str(outside_file))


def test_root_and_target_type_validation(tmp_path: Path) -> None:
    missing_root = tmp_path / "does_not_exist"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing_root, "manifest.json")

    file_as_root = tmp_path / "not_a_dir.json"
    file_as_root.write_text(json.dumps(_valid_payload()), encoding="utf-8")
    with pytest.raises(ValueError):
        load_plugin_manifest(file_as_root, "manifest.json")

    subdir = tmp_path / "subdir"
    subdir.mkdir()
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "subdir")


def test_symlink_escaping_root_is_blocked(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    escape_link = root / "escape_link.json"
    escape_link.symlink_to(outside)

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "escape_link.json")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False])
def test_invalid_max_bytes_rejected(tmp_path: Path, bad_max_bytes: int | bool) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max_bytes)  # type: ignore[arg-type]


def test_oversized_file_rejected_before_model_validate_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"{" + b" " * 1024)
    assert oversized.stat().st_size == 1025

    called = False

    def _fail_if_called(cls: type[PluginManifest], *_args: object, **_kwargs: object) -> PluginManifest:
        nonlocal called
        called = True
        raise AssertionError("model_validate_json should not be called for oversized payloads")

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(_fail_if_called))

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "oversized.json", max_bytes=1024)

    assert not called


def test_json_loads_is_not_called(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    def _forbid_json_loads(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)

    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert manifest.plugin_id == "demo-plugin"
