import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _valid_payload() -> dict[str, object]:
    return {
        "plugin_id": "sample-plugin",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["sample:run"],
    }


def test_load_valid_manifest_root_and_nested(tmp_path: Path) -> None:
    _write_manifest(tmp_path / "manifest.json", _valid_payload())
    _write_manifest(
        tmp_path / "plugins" / "sample" / "manifest.json",
        {
            "plugin_id": "nested-plugin",
            "version_major": 2,
            "timeout_ms": 1500,
            "entrypoints": ["nested:start", "nested:stop"],
        },
    )

    top = load_plugin_manifest(tmp_path, "manifest.json")
    assert top == PluginManifest(
        plugin_id="sample-plugin",
        version_major=1,
        timeout_ms=5000,
        entrypoints=("sample:run",),
    )
    assert isinstance(top.entrypoints, tuple)

    nested = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")
    assert nested.plugin_id == "nested-plugin"
    assert nested.entrypoints == ("nested:start", "nested:stop")
    assert isinstance(nested.entrypoints, tuple)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": 100, "entrypoints": ["a:b"], "extra": 1}',
        '{"plugin_id": "p", "version_major": true, "timeout_ms": 100, "entrypoints": ["a:b"]}',
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": false, "entrypoints": ["a:b"]}',
        '{"plugin_id": "p", "version_major": "1", "timeout_ms": 100, "entrypoints": ["a:b"]}',
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": "1000", "entrypoints": ["a:b"]}',
        '{"plugin_id": "p", "version_major": 1.0, "timeout_ms": 100, "entrypoints": ["a:b"]}',
        '{"plugin_id": "p", "version_major": NaN, "timeout_ms": 100, "entrypoints": ["a:b"]}',
        '{"plugin_id": "p", "version_major": Infinity, "timeout_ms": 100, "entrypoints": ["a:b"]}',
        '{"plugin_id": "p", "version_major": -Infinity, "timeout_ms": 100, "entrypoints": ["a:b"]}',
    ],
)
def test_strict_schema_rejects_extra_coercion_and_inf_nan(raw_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


def test_field_boundaries() -> None:
    min_manifest = PluginManifest.model_validate_json(
        json.dumps(
            {
                "plugin_id": "a",
                "version_major": 0,
                "timeout_ms": 1,
                "entrypoints": ["x"],
            }
        )
    )
    assert min_manifest.plugin_id == "a"

    max_manifest = PluginManifest.model_validate_json(
        json.dumps(
            {
                "plugin_id": "p" * 64,
                "version_major": 100,
                "timeout_ms": 60_000,
                "entrypoints": ["e" * 128 for _ in range(16)],
            }
        )
    )
    assert len(max_manifest.entrypoints) == 16


@pytest.mark.parametrize(
    "override",
    [
        {"plugin_id": ""},
        {"plugin_id": "p" * 65},
        {"version_major": -1},
        {"version_major": 101},
        {"timeout_ms": 0},
        {"timeout_ms": 60_001},
        {"entrypoints": []},
        {"entrypoints": ["e" for _ in range(17)]},
        {"entrypoints": [""]},
        {"entrypoints": ["e" * 129]},
    ],
)
def test_field_out_of_bounds_rejected(override: dict[str, object]) -> None:
    payload = _valid_payload()
    payload.update(override)
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


def test_root_dir_and_regular_file_validation(tmp_path: Path) -> None:
    missing_root = tmp_path / "missing"
    with pytest.raises(ValueError, match="root_dir"):
        load_plugin_manifest(missing_root, "manifest.json")

    file_root = tmp_path / "file_root.json"
    file_root.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="not a directory"):
        load_plugin_manifest(file_root, "manifest.json")

    root = tmp_path / "root"
    root.mkdir()
    (root / "subdir").mkdir()

    with pytest.raises(ValueError, match="could not be resolved"):
        load_plugin_manifest(root, "nonexistent.json")

    with pytest.raises(ValueError, match="not a regular file"):
        load_plugin_manifest(root, "subdir")

    with pytest.raises(ValueError, match="escapes root_dir"):
        load_plugin_manifest(root, ".")


def test_path_containment_and_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_manifest(tmp_path / "secret.json", _valid_payload())
    inside = _write_manifest(root / "real.json", _valid_payload())

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "")

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "manifest\x00.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(root, str(outside))

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "../secret.json")

    escaping_link = root / "escape_link.json"
    escaping_link.symlink_to(outside)
    with pytest.raises(ValueError, match="escapes root_dir"):
        load_plugin_manifest(root, "escape_link.json")

    internal_link = root / "internal_link.json"
    internal_link.symlink_to(inside)
    loaded = load_plugin_manifest(root, "internal_link.json")
    assert loaded.plugin_id == "sample-plugin"


def test_max_bytes_bounds_and_read_ceiling(tmp_path: Path) -> None:
    manifest_path = _write_manifest(tmp_path / "manifest.json", _valid_payload())
    exact_size = len(manifest_path.read_bytes())

    for invalid_max in (True, False, 0, -1, 1_048_577):
        with pytest.raises(ValueError, match="max_bytes"):
            load_plugin_manifest(tmp_path, "manifest.json", max_bytes=invalid_max)

    loaded = load_plugin_manifest(tmp_path, "manifest.json", max_bytes=exact_size)
    assert loaded.plugin_id == "sample-plugin"

    oversized_bad = tmp_path / "oversized_bad.json"
    oversized_bad.write_bytes(b"{" * 101)
    with pytest.raises(ValueError, match="exceeds max_bytes") as exc_info:
        load_plugin_manifest(tmp_path, "oversized_bad.json", max_bytes=100)
    assert not isinstance(exc_info.value, ValidationError)


def test_malformed_json_and_invalid_utf8(tmp_path: Path) -> None:
    (tmp_path / "truncated.json").write_bytes(b'{"plugin_id": "abc"')
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "truncated.json")

    (tmp_path / "bad_utf8.json").write_bytes(b"\xff\xfe\xfd")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad_utf8.json")
