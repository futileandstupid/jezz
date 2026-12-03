"""Unit and security tests for artifact_loader."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_json(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_load_valid_nested_manifest(tmp_path: Path) -> None:
    manifest_file = _write_json(
        tmp_path / "plugins" / "sample" / "manifest.json",
        {
            "plugin_id": "alpha",
            "version_major": 1,
            "timeout_ms": 5000,
            "entrypoints": ["alpha.cli:main"],
        },
    )
    assert manifest_file.exists()

    result = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")
    assert isinstance(result, PluginManifest)
    assert result.plugin_id == "alpha"
    assert result.version_major == 1
    assert result.timeout_ms == 5000
    assert result.entrypoints == ("alpha.cli:main",)
    assert isinstance(result.entrypoints, tuple)


def test_boundary_values_accepted(tmp_path: Path) -> None:
    _write_json(
        tmp_path / "min.json",
        {
            "plugin_id": "a",
            "version_major": 0,
            "timeout_ms": 1,
            "entrypoints": ["x"],
        },
    )
    min_manifest = load_plugin_manifest(tmp_path, "min.json")
    assert min_manifest.plugin_id == "a"
    assert min_manifest.version_major == 0
    assert min_manifest.timeout_ms == 1
    assert min_manifest.entrypoints == ("x",)

    max_entrypoints = ["e" * 128 for _ in range(16)]
    _write_json(
        tmp_path / "max.json",
        {
            "plugin_id": "p" * 64,
            "version_major": 100,
            "timeout_ms": 60_000,
            "entrypoints": max_entrypoints,
        },
    )
    max_manifest = load_plugin_manifest(tmp_path, "max.json")
    assert max_manifest.plugin_id == "p" * 64
    assert max_manifest.version_major == 100
    assert max_manifest.timeout_ms == 60_000
    assert len(max_manifest.entrypoints) == 16
    assert all(len(item) == 128 for item in max_manifest.entrypoints)


def test_reject_extra_unknown_keys(tmp_path: Path) -> None:
    _write_json(
        tmp_path / "extra.json",
        {
            "plugin_id": "alpha",
            "version_major": 1,
            "timeout_ms": 1000,
            "entrypoints": ["alpha:main"],
            "extra_flag": True,
        },
    )
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "extra.json")


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("version_major", True),
        ("version_major", False),
        ("version_major", "1"),
        ("version_major", 1.5),
        ("timeout_ms", True),
        ("timeout_ms", False),
        ("timeout_ms", "1000"),
        ("timeout_ms", 1000.5),
    ],
)
def test_reject_bool_str_float_coercion(field: str, bad_value: object) -> None:
    payload: dict[str, object] = {
        "plugin_id": "alpha",
        "version_major": 1,
        "timeout_ms": 1000,
        "entrypoints": ["alpha:main"],
    }
    payload[field] = bad_value
    raw = json.dumps(payload)
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)


@pytest.mark.parametrize("non_finite", ["NaN", "Infinity", "-Infinity"])
def test_reject_nan_and_infinity(tmp_path: Path, non_finite: str) -> None:
    raw = (
        '{"plugin_id": "alpha", "version_major": '
        + non_finite
        + ', "timeout_ms": 1000, "entrypoints": ["a:b"]}'
    )
    (tmp_path / "nonfinite.json").write_text(raw, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "nonfinite.json")


@pytest.mark.parametrize(
    "payload",
    [
        {"plugin_id": "", "version_major": 1, "timeout_ms": 100, "entrypoints": ["a"]},
        {"plugin_id": "p" * 65, "version_major": 1, "timeout_ms": 100, "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": -1, "timeout_ms": 100, "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": 101, "timeout_ms": 100, "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 0, "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 60_001, "entrypoints": ["a"]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 100, "entrypoints": []},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 100, "entrypoints": ["a"] * 17},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 100, "entrypoints": [""]},
        {"plugin_id": "p", "version_major": 1, "timeout_ms": 100, "entrypoints": ["e" * 129]},
    ],
)
def test_reject_out_of_range_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


def test_reject_malformed_json_propagates_validation_error(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad.json")


def test_reject_invalid_root_dir(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing, "manifest.json")

    file_root = tmp_path / "not_a_dir.txt"
    file_root.write_text("hi", encoding="utf-8")
    with pytest.raises(ValueError):
        load_plugin_manifest(file_root, "manifest.json")


@pytest.mark.parametrize("bad_rel", ["", "manifest\x00.json"])
def test_reject_empty_or_nul_relative_path(tmp_path: Path, bad_rel: str) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, bad_rel)


def test_reject_dotdot_traversal_and_outside_absolute_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_json(
        tmp_path / "outside.json",
        {"plugin_id": "out", "version_major": 1, "timeout_ms": 100, "entrypoints": ["o:m"]},
    )
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "../outside.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, str(outside))


def test_reject_escaping_symlink(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_json(
        tmp_path / "outside.json",
        {"plugin_id": "out", "version_major": 1, "timeout_ms": 100, "entrypoints": ["o:m"]},
    )
    link = root / "link.json"
    link.symlink_to(outside)
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "link.json")


def test_reject_nonexistent_or_directory_target_inside_root(tmp_path: Path) -> None:
    (tmp_path / "subdir").mkdir()
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "missing.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "subdir")


@pytest.mark.parametrize("bad_max", [0, -1, 1_048_577, True, False])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max: int) -> None:
    _write_json(
        tmp_path / "manifest.json",
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 100, "entrypoints": ["a:b"]},
    )
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max)


def test_max_bytes_exact_and_oversize_before_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = json.dumps(
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 100, "entrypoints": ["a:b"]}
    ).encode("utf-8")
    exact_file = tmp_path / "exact.json"
    exact_file.write_bytes(payload)

    loaded = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(payload))
    assert loaded.plugin_id == "a"

    oversize_file = tmp_path / "large.json"
    oversize_file.write_bytes(payload + b" ")

    called = False
    orig_validate = PluginManifest.model_validate_json

    def spy_validate(*args: object, **kwargs: object) -> PluginManifest:
        nonlocal called
        called = True
        return orig_validate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(PluginManifest, "model_validate_json", spy_validate)
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "large.json", max_bytes=len(payload))
    assert called is False


def test_direct_model_validate_json_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_json(
        tmp_path / "manifest.json",
        {"plugin_id": "alpha", "version_major": 1, "timeout_ms": 500, "entrypoints": ["a:b"]},
    )

    def fail_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", fail_json_loads)

    called = False
    orig_validate = PluginManifest.model_validate_json

    def spy_validate(*args: object, **kwargs: object) -> PluginManifest:
        nonlocal called
        called = True
        return orig_validate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(PluginManifest, "model_validate_json", spy_validate)
    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert called is True
    assert manifest.plugin_id == "alpha"
