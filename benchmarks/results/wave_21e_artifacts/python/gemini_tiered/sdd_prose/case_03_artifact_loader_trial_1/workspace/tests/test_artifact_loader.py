import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, content: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "plugin_id": "alpha",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["alpha:run"],
    }
    data.update(overrides)
    return data


def test_load_valid_manifest_nested_path(tmp_path: Path) -> None:
    _write_manifest(
        tmp_path / "plugins" / "sample.json",
        json.dumps(_valid_payload()),
    )
    manifest = load_plugin_manifest(tmp_path, "plugins/sample.json")
    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "alpha"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("alpha:run",)


def test_manifest_exact_boundaries() -> None:
    min_payload = json.dumps(
        {
            "plugin_id": "a",
            "version_major": 0,
            "timeout_ms": 1,
            "entrypoints": ["x"],
        }
    )
    min_manifest = PluginManifest.model_validate_json(min_payload)
    assert min_manifest.plugin_id == "a"
    assert min_manifest.version_major == 0
    assert min_manifest.timeout_ms == 1
    assert min_manifest.entrypoints == ("x",)

    max_payload = json.dumps(
        {
            "plugin_id": "p" * 64,
            "version_major": 100,
            "timeout_ms": 60_000,
            "entrypoints": ["e" * 128 for _ in range(16)],
        }
    )
    max_manifest = PluginManifest.model_validate_json(max_payload)
    assert len(max_manifest.plugin_id) == 64
    assert max_manifest.version_major == 100
    assert max_manifest.timeout_ms == 60_000
    assert len(max_manifest.entrypoints) == 16
    assert all(len(ep) == 128 for ep in max_manifest.entrypoints)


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
        {"entrypoints": ["ep" for _ in range(17)]},
        {"entrypoints": [""]},
        {"entrypoints": ["e" * 129]},
    ],
)
def test_manifest_out_of_bounds_rejected(overrides: dict[str, Any]) -> None:
    payload = json.dumps(_valid_payload(**overrides))
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


@pytest.mark.parametrize(
    "raw_json",
    [
        json.dumps({**_valid_payload(), "unexpected": 123}),
        json.dumps(_valid_payload(version_major=True)),
        json.dumps(_valid_payload(timeout_ms="1000")),
        json.dumps(_valid_payload(plugin_id=123)),
        json.dumps(_valid_payload(entrypoints=["ok", 42])),
        '{"plugin_id": "a", "version_major": NaN, "timeout_ms": 10, "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": Infinity, "timeout_ms": 10, "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": -Infinity, "timeout_ms": 10, "entrypoints": ["x"]}',
    ],
)
def test_manifest_strictness_and_extra_forbid(tmp_path: Path, raw_json: str) -> None:
    _write_manifest(tmp_path / "bad.json", raw_json)
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad.json")


def test_path_confinement_valid_in_root_symlink(tmp_path: Path) -> None:
    target = _write_manifest(tmp_path / "real" / "manifest.json", json.dumps(_valid_payload()))
    link = tmp_path / "link.json"
    link.symlink_to(target)

    manifest = load_plugin_manifest(tmp_path, "link.json")
    assert manifest.plugin_id == "alpha"


def test_path_confinement_rejects_traversal_and_outside_paths(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = _write_manifest(tmp_path / "secret.json", json.dumps(_valid_payload()))

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "../secret.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, str(outside_file))

    escaping_link = root_dir / "escape.json"
    escaping_link.symlink_to(outside_file)
    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "escape.json")


@pytest.mark.parametrize("bad_rel", ["", "a\x00b.json", "missing.json"])
def test_path_confinement_rejects_invalid_relative_paths(tmp_path: Path, bad_rel: str) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, bad_rel)


def test_path_confinement_rejects_directory_target_and_bad_root(tmp_path: Path) -> None:
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "subdir")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path / "nonexistent_root", "a.json")

    file_as_root = _write_manifest(tmp_path / "file.txt", "{}")
    with pytest.raises(ValueError):
        load_plugin_manifest(file_as_root, "a.json")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False])
def test_invalid_max_bytes_rejected(tmp_path: Path, bad_max_bytes: Any) -> None:
    _write_manifest(tmp_path / "valid.json", json.dumps(_valid_payload()))
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "valid.json", max_bytes=bad_max_bytes)


def test_exact_max_bytes_succeeds_and_oversized_rejected_pre_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload_bytes = json.dumps(_valid_payload()).encode("utf-8")
    _write_manifest(tmp_path / "exact.json", payload_bytes)

    manifest = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(payload_bytes))
    assert manifest.plugin_id == "alpha"

    _write_manifest(tmp_path / "oversized.json", b"not-valid-json" + b"x" * 200)

    def _fail_if_called(cls: type[PluginManifest], raw: Any) -> PluginManifest:
        raise AssertionError("model_validate_json must not be called for oversized files")

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(_fail_if_called))
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "oversized.json", max_bytes=128)


def test_no_json_loads_and_propagates_validation_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_manifest(tmp_path / "valid.json", json.dumps(_valid_payload()))
    _write_manifest(tmp_path / "invalid_utf8.json", b"\xff\xfe\xfd")
    _write_manifest(tmp_path / "malformed.json", b"{not json")

    def _forbid_json_loads(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)

    manifest = load_plugin_manifest(tmp_path, "valid.json")
    assert manifest.plugin_id == "alpha"

    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "invalid_utf8.json")

    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "malformed.json")
