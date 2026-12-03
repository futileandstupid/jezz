import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def test_load_valid_manifest_without_json_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest_path = tmp_path / "plugins" / "sample" / "manifest.json"
    _write_manifest(
        manifest_path,
        json.dumps(
            {
                "plugin_id": "sample-plugin",
                "version_major": 1,
                "timeout_ms": 5000,
                "entrypoints": ["main:run", "main:cleanup"],
            }
        ),
    )

    def _forbid_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")
    assert manifest.plugin_id == "sample-plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("main:run", "main:cleanup")
    assert isinstance(manifest.entrypoints, tuple)

    with pytest.raises(ValidationError):
        manifest.plugin_id = "mutated"  # type: ignore[misc]


def test_schema_rejects_extra_keys() -> None:
    payload = json.dumps(
        {
            "plugin_id": "sample-plugin",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["main:run"],
            "unknown_key": 123,
        }
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("version_major", True),
        ("version_major", False),
        ("version_major", "1"),
        ("timeout_ms", True),
        ("timeout_ms", False),
        ("timeout_ms", "500"),
    ],
)
def test_schema_rejects_bool_and_str_coercion(field: str, bad_value: object) -> None:
    data: dict[str, object] = {
        "plugin_id": "sample-plugin",
        "version_major": 1,
        "timeout_ms": 500,
        "entrypoints": ["main:run"],
    }
    data[field] = bad_value
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(data))


@pytest.mark.parametrize("bad_literal", ["NaN", "Infinity", "-Infinity"])
def test_schema_rejects_non_finite_floats(bad_literal: str) -> None:
    raw = (
        '{"plugin_id": "sample-plugin", "version_major": '
        + bad_literal
        + ', "timeout_ms": 500, "entrypoints": ["main:run"]}'
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)


def test_schema_field_boundaries() -> None:
    min_valid = PluginManifest.model_validate_json(
        json.dumps(
            {
                "plugin_id": "a",
                "version_major": 0,
                "timeout_ms": 1,
                "entrypoints": ["x"],
            }
        )
    )
    assert min_valid.plugin_id == "a"

    max_valid = PluginManifest.model_validate_json(
        json.dumps(
            {
                "plugin_id": "a" * 64,
                "version_major": 100,
                "timeout_ms": 60_000,
                "entrypoints": ["e" * 128 for _ in range(16)],
            }
        )
    )
    assert len(max_valid.entrypoints) == 16

    invalid_cases: list[dict[str, object]] = [
        {"plugin_id": "", "version_major": 0, "timeout_ms": 1, "entrypoints": ["a"]},
        {"plugin_id": "a" * 65, "version_major": 0, "timeout_ms": 1, "entrypoints": ["a"]},
        {"plugin_id": "a", "version_major": -1, "timeout_ms": 1, "entrypoints": ["a"]},
        {"plugin_id": "a", "version_major": 101, "timeout_ms": 1, "entrypoints": ["a"]},
        {"plugin_id": "a", "version_major": 0, "timeout_ms": 0, "entrypoints": ["a"]},
        {"plugin_id": "a", "version_major": 0, "timeout_ms": 60_001, "entrypoints": ["a"]},
        {"plugin_id": "a", "version_major": 0, "timeout_ms": 1, "entrypoints": []},
        {"plugin_id": "a", "version_major": 0, "timeout_ms": 1, "entrypoints": ["a" for _ in range(17)]},
        {"plugin_id": "a", "version_major": 0, "timeout_ms": 1, "entrypoints": [""]},
        {"plugin_id": "a", "version_major": 0, "timeout_ms": 1, "entrypoints": ["a" * 129]},
    ]
    for case in invalid_cases:
        with pytest.raises(ValidationError):
            PluginManifest.model_validate_json(json.dumps(case))


@pytest.mark.parametrize(
    "bad_rel_path",
    [
        "",
        "a\x00b.json",
        ".",
        "../secret.json",
        "sub/../../secret.json",
        "/etc/passwd",
    ],
)
def test_path_confinement_rejects_traversal_and_invalid_paths(tmp_path: Path, bad_rel_path: str) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, bad_rel_path)


def test_symlink_escape_rejected(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = tmp_path / "secret.json"
    _write_manifest(
        outside_file,
        json.dumps(
            {
                "plugin_id": "outside",
                "version_major": 1,
                "timeout_ms": 100,
                "entrypoints": ["main:run"],
            }
        ),
    )
    symlink_path = root_dir / "link.json"
    symlink_path.symlink_to(outside_file)

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "link.json")


def test_missing_file_and_directory_target_rejected(tmp_path: Path) -> None:
    (tmp_path / "subdir").mkdir()
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "missing.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "subdir")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False])
def test_invalid_max_bytes_rejected(tmp_path: Path, bad_max_bytes: int) -> None:
    _write_manifest(
        tmp_path / "manifest.json",
        json.dumps(
            {
                "plugin_id": "p",
                "version_major": 1,
                "timeout_ms": 10,
                "entrypoints": ["main:run"],
            }
        ),
    )
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max_bytes)


def test_oversized_file_rejected_before_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_manifest(tmp_path / "large.json", b"x" * 1025)

    called = False

    def _spy_validate(cls: type[PluginManifest], /, *args: object, **kwargs: object) -> PluginManifest:
        nonlocal called
        called = True
        raise AssertionError("model_validate_json should not be called")

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(_spy_validate))

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "large.json", max_bytes=1024)
    assert called is False


def test_exact_max_bytes_succeeds(tmp_path: Path) -> None:
    raw = json.dumps(
        {
            "plugin_id": "exact",
            "version_major": 2,
            "timeout_ms": 250,
            "entrypoints": ["main:run"],
        }
    ).encode("utf-8")
    _write_manifest(tmp_path / "exact.json", raw)

    manifest = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(raw))
    assert manifest.plugin_id == "exact"
