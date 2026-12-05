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


def _valid_json(
    *,
    plugin_id: str = "acme.search",
    version_major: int = 2,
    timeout_ms: int = 5000,
    entrypoints: list[str] | None = None,
) -> str:
    if entrypoints is None:
        entrypoints = ["acme.search:run"]
    return json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        }
    )


def test_load_valid_plugin_manifest(tmp_path: Path) -> None:
    _write_manifest(tmp_path / "plugins/sample/manifest.json", _valid_json())

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")

    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "acme.search"
    assert manifest.version_major == 2
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("acme.search:run",)


def test_plugin_manifest_exact_boundary_values() -> None:
    min_payload = _valid_json(
        plugin_id="a",
        version_major=0,
        timeout_ms=1,
        entrypoints=["x"],
    )
    min_manifest = PluginManifest.model_validate_json(min_payload)
    assert min_manifest.plugin_id == "a"
    assert min_manifest.version_major == 0
    assert min_manifest.timeout_ms == 1
    assert min_manifest.entrypoints == ("x",)

    max_entrypoints = ["e" * 128 for _ in range(16)]
    max_payload = _valid_json(
        plugin_id="p" * 64,
        version_major=100,
        timeout_ms=60_000,
        entrypoints=max_entrypoints,
    )
    max_manifest = PluginManifest.model_validate_json(max_payload)
    assert len(max_manifest.plugin_id) == 64
    assert max_manifest.version_major == 100
    assert max_manifest.timeout_ms == 60_000
    assert len(max_manifest.entrypoints) == 16
    assert all(len(item) == 128 for item in max_manifest.entrypoints)


def test_reject_extra_keys(tmp_path: Path) -> None:
    payload = (
        '{"plugin_id": "acme.search", "version_major": 1, '
        '"timeout_ms": 100, "entrypoints": ["ep"], "unexpected": true}'
    )
    _write_manifest(tmp_path / "manifest.json", payload)

    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "manifest.json")


@pytest.mark.parametrize(
    "payload",
    [
        '{"plugin_id": "a", "version_major": true, "timeout_ms": 1, "entrypoints": ["e"]}',
        '{"plugin_id": "a", "version_major": "1", "timeout_ms": 1, "entrypoints": ["e"]}',
        '{"plugin_id": "a", "version_major": 1.0, "timeout_ms": 1, "entrypoints": ["e"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": false, "entrypoints": ["e"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": "1000", "entrypoints": ["e"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": 1000.0, "entrypoints": ["e"]}',
        '{"plugin_id": 123, "version_major": 1, "timeout_ms": 100, "entrypoints": ["e"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": 100, "entrypoints": [123]}',
    ],
)
def test_reject_strict_type_coercions(payload: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_reject_inf_and_nan(token: str) -> None:
    payload = (
        f'{{"plugin_id": "a", "version_major": {token}, '
        '"timeout_ms": 100, "entrypoints": ["e"]}'
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


@pytest.mark.parametrize(
    "payload",
    [
        _valid_json(plugin_id=""),
        _valid_json(plugin_id="p" * 65),
        _valid_json(version_major=-1),
        _valid_json(version_major=101),
        _valid_json(timeout_ms=0),
        _valid_json(timeout_ms=60_001),
        _valid_json(entrypoints=[]),
        _valid_json(entrypoints=["e" for _ in range(17)]),
        _valid_json(entrypoints=[""]),
        _valid_json(entrypoints=["e" * 129]),
    ],
)
def test_reject_out_of_bounds_fields(payload: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


def test_reject_malformed_json(tmp_path: Path) -> None:
    _write_manifest(tmp_path / "bad.json", "{not valid json")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad.json")

    _write_manifest(tmp_path / "bad_utf8.json", b"\xff\xfe\x00")
    with pytest.raises(ValidationError):
        load_plugin_manifest(tmp_path, "bad_utf8.json")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False, 1.5, "64"])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max_bytes: object) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "manifest.json", max_bytes=bad_max_bytes)  # type: ignore[arg-type]


def test_reject_invalid_root_dir(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing, "manifest.json")

    file_root = _write_manifest(tmp_path / "file_root.json", _valid_json())
    with pytest.raises(ValueError):
        load_plugin_manifest(file_root, "manifest.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(str(tmp_path), "manifest.json")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_rel",
    [
        "",
        "manifest\x00.json",
        "<HOST_PATH>",
    ],
)
def test_reject_invalid_relative_path(tmp_path: Path, bad_rel: str) -> None:
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, bad_rel)


def test_reject_inside_absolute_path(tmp_path: Path) -> None:
    target = _write_manifest(tmp_path / "manifest.json", _valid_json())
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, str(target))


def test_reject_parent_traversal_and_sibling_prefix_escape(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    _write_manifest(tmp_path / "secret.json", _valid_json())
    _write_manifest(tmp_path / "root_evil/manifest.json", _valid_json())

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "../secret.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "subdir/../../secret.json")

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "../root_evil/manifest.json")


def test_reject_symlink_escaping_root_dir(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside = _write_manifest(tmp_path / "outside.json", _valid_json())
    escape_link = root_dir / "escape.json"
    escape_link.symlink_to(outside)

    with pytest.raises(ValueError):
        load_plugin_manifest(root_dir, "escape.json")


def test_allow_symlink_inside_root_dir(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    real_file = _write_manifest(root_dir / "real/manifest.json", _valid_json())
    link = root_dir / "link.json"
    link.symlink_to(real_file)

    manifest = load_plugin_manifest(root_dir, "link.json")
    assert manifest.plugin_id == "acme.search"


def test_missing_and_directory_targets(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_plugin_manifest(tmp_path, "missing.json")

    (tmp_path / "subdir").mkdir()
    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, "subdir")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path, ".")


def test_exact_max_bytes_accepted(tmp_path: Path) -> None:
    payload = _valid_json().encode("utf-8")
    _write_manifest(tmp_path / "exact.json", payload)

    manifest = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(payload))
    assert manifest.plugin_id == "acme.search"


def test_exceeding_max_bytes_raises_before_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_manifest(tmp_path / "large.json", b"x" * 129)

    called = False

    def _spy_validate(cls: type[PluginManifest], raw: bytes | str) -> PluginManifest:
        nonlocal called
        called = True
        raise AssertionError("model_validate_json should not be called")

    monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(_spy_validate))

    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(tmp_path, "large.json", max_bytes=128)

    assert called is False


def test_validates_directly_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_manifest(tmp_path / "manifest.json", _valid_json())

    def _forbid_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)

    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert manifest.plugin_id == "acme.search"
