import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import MAX_ALLOWED_BYTES, load_plugin_manifest


def _valid_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "plugin_id": "sample-plugin",
        "version_major": 1,
        "timeout_ms": 5000,
        "entrypoints": ["main:run"],
    }
    payload.update(overrides)
    return payload


def _valid_json(**overrides: object) -> str:
    return json.dumps(_valid_payload(**overrides))


def test_valid_manifest_loads_within_root(tmp_path: Path) -> None:
    manifest_path = tmp_path / "plugins" / "sample" / "manifest.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(_valid_json(), encoding="utf-8")

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")
    assert manifest.plugin_id == "sample-plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("main:run",)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": 100, "entrypoints": ["x"], "unknown": 1}',
        '{"plugin_id": "a", "version_major": true, "timeout_ms": 100, "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": true, "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": "100", "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": 1.0, "timeout_ms": 100, "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": NaN, "timeout_ms": 100, "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": Infinity, "timeout_ms": 100, "entrypoints": ["x"]}',
        '{"plugin_id": "a", "version_major": -Infinity, "timeout_ms": 100, "entrypoints": ["x"]}',
    ],
)
def test_schema_rejects_extra_keys_coercion_and_non_finite(raw_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


def test_schema_field_boundaries() -> None:
    min_manifest = PluginManifest.model_validate_json(
        _valid_json(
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
        _valid_json(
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
        {"entrypoints": ["e" for _ in range(17)]},
        {"entrypoints": [""]},
        {"entrypoints": ["e" * 129]},
    ],
)
def test_schema_rejects_out_of_bounds_fields(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(_valid_json(**overrides))


@pytest.mark.parametrize("bad_max_bytes", [0, -1, MAX_ALLOWED_BYTES + 1, True, False])
def test_invalid_max_bytes_rejected(tmp_path: Path, bad_max_bytes: object) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(_valid_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max_bytes)  # type: ignore[arg-type]


def test_max_bytes_upper_and_lower_bounds(tmp_path: Path) -> None:
    one_byte = tmp_path / "one.json"
    one_byte.write_bytes(b"{")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "one.json", max_bytes=1)

    two_bytes = tmp_path / "two.json"
    two_bytes.write_bytes(b"{}")
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        load_plugin_manifest(tmp_path, "two.json", max_bytes=1)

    base = _valid_json().encode("utf-8")
    padded = base + b" " * (MAX_ALLOWED_BYTES - len(base))
    max_file = tmp_path / "max.json"
    max_file.write_bytes(padded)
    manifest = load_plugin_manifest(tmp_path, "max.json", max_bytes=MAX_ALLOWED_BYTES)
    assert manifest.plugin_id == "sample-plugin"


@pytest.mark.parametrize(
    "bad_relative_path",
    [
        "",
        ".",
        "../secret.json",
        "a/../../secret.json",
        "/etc/passwd",
        "bad\x00.json",
    ],
)
def test_path_traversal_and_outside_absolute_rejected(
    tmp_path: Path, bad_relative_path: str
) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, bad_relative_path)


def test_symlink_escaping_root_rejected(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = tmp_path / "secret.json"
    outside_file.write_text(_valid_json(), encoding="utf-8")

    escaping_link = root_dir / "link.json"
    escaping_link.symlink_to(outside_file)
    with pytest.raises(ValueError, match="escapes root_dir"):
        load_plugin_manifest(root_dir, "link.json")

    dangling_link = root_dir / "dangling.json"
    dangling_link.symlink_to(tmp_path / "nonexistent_outside.json")
    with pytest.raises(ValueError, match="escapes root_dir"):
        load_plugin_manifest(root_dir, "dangling.json")


def test_missing_and_non_regular_targets_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        load_plugin_manifest(tmp_path, "missing.json")

    subdir = tmp_path / "subdir"
    subdir.mkdir()
    with pytest.raises(ValueError, match="not a regular file"):
        load_plugin_manifest(tmp_path, "subdir")

    with pytest.raises(ValueError, match="Unable to resolve root_dir"):
        load_plugin_manifest(tmp_path / "missing_root", "manifest.json")

    file_as_root = tmp_path / "file_root.json"
    file_as_root.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="not a directory"):
        load_plugin_manifest(file_as_root, "manifest.json")


def test_oversized_file_rejected_before_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _valid_json().encode("utf-8")
    limit = len(payload)
    exact_file = tmp_path / "exact.json"
    exact_file.write_bytes(payload)
    assert load_plugin_manifest(tmp_path, "exact.json", max_bytes=limit).plugin_id == "sample-plugin"

    large_file = tmp_path / "large.json"
    large_file.write_bytes(payload + b" ")

    called = False
    original_validate = PluginManifest.model_validate_json

    def spy_validate(cls: type[PluginManifest], json_data: str | bytes | bytearray) -> PluginManifest:
        nonlocal called
        called = True
        return original_validate(json_data)

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(spy_validate))

    with pytest.raises(ValueError, match="exceeds max_bytes"):
        load_plugin_manifest(tmp_path, "large.json", max_bytes=limit)
    assert not called


def test_direct_model_validate_json_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(_valid_json(), encoding="utf-8")

    def forbidden_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", forbidden_loads)

    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert manifest.plugin_id == "sample-plugin"
