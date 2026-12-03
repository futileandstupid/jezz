import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "plugin_id": "acme.search",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["run"],
    }
    data.update(overrides)
    return data


def test_load_valid_manifest(tmp_path: Path) -> None:
    manifest_file = tmp_path / "plugins" / "sample" / "manifest.json"
    manifest_file.parent.mkdir(parents=True)
    manifest_file.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "acme.search"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("run",)
    assert isinstance(manifest.entrypoints, tuple)


def test_reject_extra_keys(tmp_path: Path) -> None:
    manifest_file = tmp_path / "manifest.json"
    payload = _valid_payload(unexpected=True)
    manifest_file.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("version_major", True),
        ("version_major", False),
        ("version_major", "1"),
        ("version_major", 1.0),
        ("timeout_ms", True),
        ("timeout_ms", False),
        ("timeout_ms", "5000"),
        ("timeout_ms", 5000.0),
    ],
)
def test_reject_type_coercion_on_int_fields(field: str, bad_value: Any) -> None:
    raw = json.dumps(_valid_payload(**{field: bad_value}))
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_reject_non_finite_numbers(token: str) -> None:
    raw = (
        '{"plugin_id": "acme.search", "version_major": '
        + token
        + ', "timeout_ms": 5000, "entrypoints": ["run"]}'
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)


def test_plugin_id_bounds() -> None:
    PluginManifest.model_validate_json(json.dumps(_valid_payload(plugin_id="a")))
    PluginManifest.model_validate_json(json.dumps(_valid_payload(plugin_id="a" * 64)))

    for invalid in ("", "a" * 65):
        with pytest.raises(ValidationError):
            PluginManifest.model_validate_json(json.dumps(_valid_payload(plugin_id=invalid)))


def test_version_major_bounds() -> None:
    PluginManifest.model_validate_json(json.dumps(_valid_payload(version_major=0)))
    PluginManifest.model_validate_json(json.dumps(_valid_payload(version_major=100)))

    for invalid in (-1, 101):
        with pytest.raises(ValidationError):
            PluginManifest.model_validate_json(
                json.dumps(_valid_payload(version_major=invalid))
            )


def test_timeout_ms_bounds() -> None:
    PluginManifest.model_validate_json(json.dumps(_valid_payload(timeout_ms=1)))
    PluginManifest.model_validate_json(json.dumps(_valid_payload(timeout_ms=60_000)))

    for invalid in (0, 60_001):
        with pytest.raises(ValidationError):
            PluginManifest.model_validate_json(
                json.dumps(_valid_payload(timeout_ms=invalid))
            )


def test_entrypoints_bounds() -> None:
    PluginManifest.model_validate_json(json.dumps(_valid_payload(entrypoints=["a"])))
    PluginManifest.model_validate_json(
        json.dumps(_valid_payload(entrypoints=["a" * 128] * 16))
    )

    for invalid in ([], ["a"] * 17, [""], ["a" * 129]):
        with pytest.raises(ValidationError):
            PluginManifest.model_validate_json(
                json.dumps(_valid_payload(entrypoints=invalid))
            )


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False, "1024"])
def test_invalid_max_bytes_raises_before_fs_access(
    tmp_path: Path, bad_max_bytes: Any
) -> None:
    nonexistent_root = tmp_path / "does_not_exist"
    with pytest.raises(ValueError):
        load_plugin_manifest(nonexistent_root, "manifest.json", max_bytes=bad_max_bytes)


def test_size_ceiling_enforced_before_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = json.dumps(_valid_payload()).encode("utf-8")
    exact_file = tmp_path / "exact.json"
    exact_file.write_bytes(raw)

    loaded = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(raw))
    assert loaded.plugin_id == "acme.search"

    oversized_file = tmp_path / "oversized.json"
    oversized_file.write_bytes(raw + b" ")

    def fail_if_called(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("model_validate_json should not be called for oversized files")

    monkeypatch.setattr(PluginManifest, "model_validate_json", fail_if_called)
    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(tmp_path, "oversized.json", max_bytes=len(raw))


def test_path_confinement_rejects_escapes_and_non_files(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = tmp_path / "secret.json"
    outside_file.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    subdir = root_dir / "subdir"
    subdir.mkdir()

    symlink_escape = root_dir / "escape.json"
    symlink_escape.symlink_to(outside_file)

    for bad_path in (
        "",
        "../secret.json",
        str(outside_file),
        "missing.json",
        "subdir",
        "escape.json",
    ):
        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, bad_path)


def test_validates_directly_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(json.dumps(_valid_payload()), encoding="utf-8")

    def forbid_json_loads(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", forbid_json_loads)
    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert manifest.plugin_id == "acme.search"
