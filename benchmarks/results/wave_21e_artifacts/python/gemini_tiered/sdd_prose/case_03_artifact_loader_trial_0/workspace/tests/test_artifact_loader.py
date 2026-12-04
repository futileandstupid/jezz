"""Unit and security boundary tests for artifact_loader."""

import ast
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

import artifact_loader.loader as loader_module
from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def _valid_payload(**overrides: object) -> str:
    data: dict[str, object] = {
        "plugin_id": "acme.sync",
        "version_major": 2,
        "timeout_ms": 5000,
        "entrypoints": ["acme.sync:main"],
    }
    data.update(overrides)
    return json.dumps(data)


def test_load_valid_plugin_manifest(tmp_path: Path) -> None:
    root = tmp_path / "trusted"
    _write_manifest(root / "plugins" / "sample" / "manifest.json", _valid_payload())

    manifest = load_plugin_manifest(root, "plugins/sample/manifest.json")

    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "acme.sync"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("acme.sync:main",)
    assert isinstance(manifest.entrypoints, tuple)


def test_reject_extra_keys(tmp_path: Path) -> None:
    root = tmp_path / "trusted"
    _write_manifest(root / "manifest.json", _valid_payload(unexpected=123))

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "manifest.json")


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "acme", "version_major": true, "timeout_ms": 1000, "entrypoints": ["a"]}',
        '{"plugin_id": "acme", "version_major": 1, "timeout_ms": "1000", "entrypoints": ["a"]}',
        '{"plugin_id": 123, "version_major": 1, "timeout_ms": 1000, "entrypoints": ["a"]}',
        '{"plugin_id": "acme", "version_major": 1, "timeout_ms": 1000, "entrypoints": [123]}',
    ],
)
def test_reject_type_coercion(tmp_path: Path, raw_json: str) -> None:
    root = tmp_path / "trusted"
    _write_manifest(root / "manifest.json", raw_json)

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "manifest.json")


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "acme", "version_major": NaN, "timeout_ms": 1000, "entrypoints": ["a"]}',
        '{"plugin_id": "acme", "version_major": 1, "timeout_ms": Infinity, "entrypoints": ["a"]}',
        '{"plugin_id": "acme", "version_major": 1, "timeout_ms": -Infinity, "entrypoints": ["a"]}',
        "{not valid json",
    ],
)
def test_reject_nan_infinity_and_malformed_json(tmp_path: Path, raw_json: str) -> None:
    root = tmp_path / "trusted"
    _write_manifest(root / "manifest.json", raw_json)

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "manifest.json")


def test_field_boundaries_valid() -> None:
    min_manifest = PluginManifest.model_validate_json(
        _valid_payload(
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

    max_manifest = PluginManifest.model_validate_json(
        _valid_payload(
            plugin_id="p" * 64,
            version_major=100,
            timeout_ms=60_000,
            entrypoints=["e" * 128 for _ in range(16)],
        )
    )
    assert len(max_manifest.plugin_id) == 64
    assert max_manifest.version_major == 100
    assert max_manifest.timeout_ms == 60_000
    assert len(max_manifest.entrypoints) == 16
    assert all(len(item) == 128 for item in max_manifest.entrypoints)


@pytest.mark.parametrize(
    "overrides",
    [
        {"plugin_id": ""},
        {"plugin_id": "p" * 65},
        {"version_major": -1},
        {"version_major": 101},
        {"timeout_ms": 0},
        {"timeout_ms": 60_001},
        {"entrypoints": []},
        {"entrypoints": [f"ep{i}" for i in range(17)]},
        {"entrypoints": [""]},
        {"entrypoints": ["e" * 129]},
    ],
)
def test_field_boundaries_invalid(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(_valid_payload(**overrides))


def test_reject_parent_traversal_escape(tmp_path: Path) -> None:
    root = tmp_path / "trusted"
    root.mkdir()
    _write_manifest(tmp_path / "secret.json", _valid_payload())

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "../secret.json")


def test_reject_outside_absolute_path(tmp_path: Path) -> None:
    root = tmp_path / "trusted"
    root.mkdir()
    outside = _write_manifest(tmp_path / "outside.json", _valid_payload())

    with pytest.raises(ValueError, match="absolute"):
        load_plugin_manifest(root, str(outside))


def test_reject_escaping_symlink(tmp_path: Path) -> None:
    root = tmp_path / "trusted"
    root.mkdir()
    outside = _write_manifest(tmp_path / "outside.json", _valid_payload())
    link = root / "link.json"
    link.symlink_to(outside)

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "link.json")


def test_allow_internal_symlink(tmp_path: Path) -> None:
    root = tmp_path / "trusted"
    target = _write_manifest(root / "v1" / "manifest.json", _valid_payload())
    link = root / "current.json"
    link.symlink_to(target)

    manifest = load_plugin_manifest(root, "current.json")
    assert manifest.plugin_id == "acme.sync"


@pytest.mark.parametrize("bad_rel", ["", "bad\x00.json"])
def test_reject_empty_or_nul_relative_path(tmp_path: Path, bad_rel: str) -> None:
    root = tmp_path / "trusted"
    root.mkdir()

    with pytest.raises(ValueError):
        load_plugin_manifest(root, bad_rel)


def test_invalid_root_dir(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing, "manifest.json")

    file_root = _write_manifest(tmp_path / "file.json", _valid_payload())
    with pytest.raises(ValueError):
        load_plugin_manifest(file_root, "manifest.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(str(tmp_path), "manifest.json")  # type: ignore[arg-type]


def test_missing_target_and_directory_target(tmp_path: Path) -> None:
    root = tmp_path / "trusted"
    (root / "subdir").mkdir(parents=True)

    with pytest.raises(FileNotFoundError):
        load_plugin_manifest(root, "does_not_exist.json")

    with pytest.raises(ValueError, match="regular file"):
        load_plugin_manifest(root, "subdir")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False, "128"])
def test_invalid_max_bytes_raises_value_error(tmp_path: Path, bad_max_bytes: object) -> None:
    root = tmp_path / "trusted"
    _write_manifest(root / "manifest.json", _valid_payload())

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "manifest.json", max_bytes=bad_max_bytes)  # type: ignore[arg-type]


def test_exact_max_bytes_and_oversize_before_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "trusted"
    payload = _valid_payload().encode("utf-8")
    _write_manifest(root / "exact.json", payload)
    _write_manifest(root / "large.json", payload + b" ")

    exact = load_plugin_manifest(root, "exact.json", max_bytes=len(payload))
    assert exact.plugin_id == "acme.sync"

    def _fail_if_called(*args: object, **kwargs: object) -> PluginManifest:
        raise AssertionError("model_validate_json must not be called for oversize files")

    monkeypatch.setattr(PluginManifest, "model_validate_json", _fail_if_called)
    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(root, "large.json", max_bytes=len(payload))


def test_loader_does_not_import_or_call_json_loads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = Path(loader_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "json" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module != "json"
        elif isinstance(node, ast.Attribute):
            assert node.attr != "loads"

    root = tmp_path / "trusted"
    _write_manifest(root / "manifest.json", _valid_payload())

    called = False
    original = PluginManifest.model_validate_json

    def _spy(cls: type[PluginManifest], json_data: str | bytes | bytearray) -> PluginManifest:
        nonlocal called
        called = True
        return original(json_data)

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(_spy))
    manifest = load_plugin_manifest(root, "manifest.json")
    assert called is True
    assert manifest.plugin_id == "acme.sync"
