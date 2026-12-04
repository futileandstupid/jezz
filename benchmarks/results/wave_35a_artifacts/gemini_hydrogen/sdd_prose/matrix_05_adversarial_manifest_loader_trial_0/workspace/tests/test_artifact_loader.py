import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _make_manifest_json(**overrides: object) -> str:
    payload: dict[str, object] = {
        "plugin_id": "sample-plugin",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["sample:run"],
    }
    payload.update(overrides)
    return json.dumps(payload)


def test_load_valid_manifest(tmp_path: Path) -> None:
    manifest_path = tmp_path / "plugins" / "sample" / "manifest.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(_make_manifest_json(), encoding="utf-8")

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")

    assert manifest.plugin_id == "sample-plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("sample:run",)
    assert isinstance(manifest.entrypoints, tuple)


def test_rejects_extra_keys(tmp_path: Path) -> None:
    raw = _make_manifest_json(author="alice")
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize(
    "overrides",
    [
        {"version_major": True},
        {"version_major": False},
        {"version_major": "1"},
        {"timeout_ms": True},
        {"timeout_ms": False},
        {"timeout_ms": "5000"},
        {"plugin_id": 123},
        {"entrypoints": [123]},
    ],
)
def test_rejects_type_coercion(overrides: dict[str, object]) -> None:
    raw = _make_manifest_json(**overrides)
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "p", "version_major": NaN, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": Infinity, "entrypoints": ["a"]}',
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": -Infinity, "entrypoints": ["a"]}',
    ],
)
def test_rejects_inf_and_nan(raw_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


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
        {"entrypoints": ["ep" for _ in range(17)]},
        {"entrypoints": [""]},
        {"entrypoints": ["e" * 129]},
    ],
)
def test_rejects_out_of_bounds_fields(overrides: dict[str, object]) -> None:
    raw = _make_manifest_json(**overrides)
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)


def test_accepts_boundary_values() -> None:
    min_manifest = PluginManifest.model_validate_json(
        _make_manifest_json(
            plugin_id="a",
            version_major=0,
            timeout_ms=1,
            entrypoints=["x"],
        )
    )
    assert min_manifest.plugin_id == "a"
    assert min_manifest.version_major == 0
    assert min_manifest.timeout_ms == 1
    assert min_manifest.entrypoints == ("x",)

    max_entrypoints = [f"{i:02d}" + "e" * 126 for i in range(16)]
    max_manifest = PluginManifest.model_validate_json(
        _make_manifest_json(
            plugin_id="a" * 64,
            version_major=100,
            timeout_ms=60_000,
            entrypoints=max_entrypoints,
        )
    )
    assert len(max_manifest.plugin_id) == 64
    assert max_manifest.version_major == 100
    assert max_manifest.timeout_ms == 60_000
    assert len(max_manifest.entrypoints) == 16
    assert all(len(ep) == 128 for ep in max_manifest.entrypoints)


@pytest.mark.parametrize(
    "bad_rel",
    [
        "",
        "bad\x00.json",
        "../outside.json",
        "subdir/../../outside.json",
        "<HOST_PATH>",
    ],
)
def test_rejects_traversal_and_invalid_relative_paths(tmp_path: Path, bad_rel: str) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text(_make_manifest_json(), encoding="utf-8")
    (root / "subdir").mkdir()

    with pytest.raises(ValueError):
        load_plugin_manifest(root, bad_rel)


def test_rejects_absolute_path_inside_tmp_path(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(_make_manifest_json(), encoding="utf-8")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, str(manifest))


def test_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text(_make_manifest_json(), encoding="utf-8")

    escape_link = root / "escape.json"
    escape_link.symlink_to(outside)

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "escape.json")


def test_rejects_missing_file_directory_and_invalid_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "adir").mkdir()

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "missing.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "adir")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path / "nonexistent_root", "manifest.json")

    file_as_root = tmp_path / "file.json"
    file_as_root.write_text(_make_manifest_json(), encoding="utf-8")
    with pytest.raises(ValueError):
        load_plugin_manifest(file_as_root, "manifest.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(str(root), "manifest.json")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_max", [0, -1, 1_048_577, True, False, 1.5])
def test_rejects_invalid_max_bytes(tmp_path: Path, bad_max: object) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(_make_manifest_json(), encoding="utf-8")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max)  # type: ignore[arg-type]


def test_max_bytes_exact_and_overflow_without_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raw_bytes = _make_manifest_json().encode("utf-8")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(raw_bytes)

    exact_result = load_plugin_manifest(tmp_path, "manifest.json", max_bytes=len(raw_bytes))
    assert exact_result.plugin_id == "sample-plugin"

    def _fail_if_called(_data: str | bytes | bytearray) -> PluginManifest:
        raise AssertionError("PluginManifest.model_validate_json should not be called on oversized payload")

    monkeypatch.setattr(PluginManifest, "model_validate_json", _fail_if_called)

    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=len(raw_bytes) - 1)


def test_rejects_invalid_utf8(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(b"\xff\xfe\xfd")

    with pytest.raises(ValueError, match="UTF-8"):
        load_plugin_manifest(tmp_path, "manifest.json")
