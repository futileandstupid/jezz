import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_json(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_load_valid_nested_manifest(tmp_path: Path) -> None:
    manifest_path = tmp_path / "plugins" / "sample" / "manifest.json"
    _write_json(
        manifest_path,
        {
            "plugin_id": "sample-plugin",
            "version_major": 1,
            "timeout_ms": 5000,
            "entrypoints": ["sample:main"],
        },
    )

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "sample-plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("sample:main",)
    assert isinstance(manifest.entrypoints, tuple)


def test_boundary_values_min_and_max(tmp_path: Path) -> None:
    min_file = _write_json(
        tmp_path / "min.json",
        {
            "plugin_id": "a",
            "version_major": 0,
            "timeout_ms": 1,
            "entrypoints": ["x"],
        },
    )
    min_manifest = load_plugin_manifest(tmp_path, min_file.name)
    assert min_manifest.plugin_id == "a"
    assert min_manifest.version_major == 0
    assert min_manifest.timeout_ms == 1
    assert min_manifest.entrypoints == ("x",)

    max_entrypoints = ["e" * 128 for _ in range(16)]
    max_file = _write_json(
        tmp_path / "max.json",
        {
            "plugin_id": "p" * 64,
            "version_major": 100,
            "timeout_ms": 60_000,
            "entrypoints": max_entrypoints,
        },
    )
    max_manifest = load_plugin_manifest(tmp_path, max_file.name)
    assert len(max_manifest.plugin_id) == 64
    assert max_manifest.version_major == 100
    assert max_manifest.timeout_ms == 60_000
    assert len(max_manifest.entrypoints) == 16
    assert all(len(item) == 128 for item in max_manifest.entrypoints)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "ok", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"], "extra_field": 123}',
        '{"plugin_id": "ok", "version_major": true, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": false, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": 1, "timeout_ms": "5000", "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": 1.0, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": 123, "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": 1, "timeout_ms": 10, "entrypoints": [123]}',
        '{"plugin_id": "ok", "version_major": NaN, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": Infinity, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": -Infinity, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]}',
        f'{{"plugin_id": "{"p" * 65}", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]}}',
        '{"plugin_id": "ok", "version_major": -1, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": 101, "timeout_ms": 10, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": 1, "timeout_ms": 0, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": 1, "timeout_ms": 60001, "entrypoints": ["a"]}',
        '{"plugin_id": "ok", "version_major": 1, "timeout_ms": 10, "entrypoints": []}',
        f'{{"plugin_id": "ok", "version_major": 1, "timeout_ms": 10, "entrypoints": {json.dumps(["a"] * 17)}}}',
        '{"plugin_id": "ok", "version_major": 1, "timeout_ms": 10, "entrypoints": [""]}',
        f'{{"plugin_id": "ok", "version_major": 1, "timeout_ms": 10, "entrypoints": ["{"e" * 129}"]}}',
        "{not valid json",
    ],
)
def test_strict_schema_and_json_rejections(tmp_path: Path, raw_json: str) -> None:
    target = tmp_path / "bad.json"
    target.write_text(raw_json, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad.json")


def test_invalid_utf8_raises_validation_error(tmp_path: Path) -> None:
    target = tmp_path / "bad_utf8.json"
    target.write_bytes(b"\xff\xfe\xfd")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad_utf8.json")


def test_rejects_traversal_escapes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "sub").mkdir()
    _write_json(
        tmp_path / "secret.json",
        {"plugin_id": "s", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]},
    )

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "../secret.json")
    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "sub/../../secret.json")


def test_rejects_outside_absolute_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_json(
        tmp_path / "outside.json",
        {"plugin_id": "o", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]},
    )
    with pytest.raises(ValueError, match="relative"):
        load_plugin_manifest(root, str(outside))


def test_rejects_external_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_json(
        tmp_path / "outside.json",
        {"plugin_id": "o", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]},
    )
    link = root / "link.json"
    link.symlink_to(outside)

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "link.json")


def test_allows_internal_symlink(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    target = _write_json(
        root / "real.json",
        {"plugin_id": "internal", "version_major": 2, "timeout_ms": 100, "entrypoints": ["m:run"]},
    )
    link = root / "internal_link.json"
    link.symlink_to(target)

    manifest = load_plugin_manifest(root, "internal_link.json")
    assert manifest.plugin_id == "internal"
    assert manifest.version_major == 2


def test_path_and_root_validation_errors(tmp_path: Path) -> None:
    missing_root = tmp_path / "does_not_exist"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing_root, "a.json")

    file_root = tmp_path / "file_root.txt"
    file_root.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        load_plugin_manifest(file_root, "a.json")

    root = tmp_path / "root"
    root.mkdir()
    (root / "subdir").mkdir()

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "bad\x00path.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, ".")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "subdir")
    with pytest.raises(FileNotFoundError):
        load_plugin_manifest(root, "missing.json")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False, 10.5])
def test_invalid_max_bytes_rejected_before_io(tmp_path: Path, bad_max_bytes: Any) -> None:
    missing_root = tmp_path / "missing"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing_root, "manifest.json", max_bytes=bad_max_bytes)


def test_exact_max_bytes_succeeds_and_plus_one_rejects_before_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = json.dumps(
        {"plugin_id": "exact", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a"]}
    ).encode("utf-8")
    exact_file = tmp_path / "exact.json"
    exact_file.write_bytes(payload)

    manifest = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(payload))
    assert manifest.plugin_id == "exact"

    large_file = tmp_path / "large.json"
    large_file.write_bytes(b"not-json" * 20)

    def fail_if_called(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("model_validate_json must not be called when max_bytes is exceeded")

    monkeypatch.setattr(PluginManifest, "model_validate_json", fail_if_called)
    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(tmp_path, "large.json", max_bytes=10)


def test_direct_model_validate_json_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_json(
        tmp_path / "valid.json",
        {"plugin_id": "direct", "version_major": 3, "timeout_ms": 250, "entrypoints": ["d:main"]},
    )

    def forbid_json_loads(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("json.loads must never be called by load_plugin_manifest")

    monkeypatch.setattr(json, "loads", forbid_json_loads)
    manifest = load_plugin_manifest(tmp_path, "valid.json")
    assert manifest.plugin_id == "direct"
