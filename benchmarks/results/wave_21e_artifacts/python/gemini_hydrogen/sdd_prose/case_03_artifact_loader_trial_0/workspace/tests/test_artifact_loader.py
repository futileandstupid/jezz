import ast
import inspect
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

import artifact_loader.loader as loader_module
from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, payload: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, bytes):
        path.write_bytes(payload)
    else:
        path.write_text(payload, encoding="utf-8")
    return path


def _valid_json(
    *,
    plugin_id: str = "sample-plugin",
    version_major: int = 1,
    timeout_ms: int = 5000,
    entrypoints: list[str] | None = None,
) -> str:
    if entrypoints is None:
        entrypoints = ["main:run"]
    return json.dumps(
        {
            "plugin_id": plugin_id,
            "version_major": version_major,
            "timeout_ms": timeout_ms,
            "entrypoints": entrypoints,
        }
    )


def test_load_valid_plugin_manifest(tmp_path: Path) -> None:
    _write_manifest(
        tmp_path / "plugins" / "sample" / "manifest.json",
        _valid_json(),
    )

    manifest = load_plugin_manifest(tmp_path, "plugins/sample/manifest.json")

    assert isinstance(manifest, PluginManifest)
    assert manifest.plugin_id == "sample-plugin"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("main:run",)
    assert isinstance(manifest.entrypoints, tuple)


def test_reject_extra_keys() -> None:
    payload = json.dumps(
        {
            "plugin_id": "sample-plugin",
            "version_major": 1,
            "timeout_ms": 5000,
            "entrypoints": ["main:run"],
            "unknown_field": 123,
        }
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


@pytest.mark.parametrize(
    "payload",
    [
        '{"plugin_id": "p", "version_major": true, "timeout_ms": 5000, "entrypoints": ["a"]}',
        '{"plugin_id": "p", "version_major": 1, "timeout_ms": "5000", "entrypoints": ["a"]}',
        '{"plugin_id": 42, "version_major": 1, "timeout_ms": 5000, "entrypoints": ["a"]}',
    ],
)
def test_reject_boolean_and_string_coercion(payload: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_reject_inf_and_nan_literals(literal: str) -> None:
    payload = (
        '{"plugin_id": "p", "version_major": 1, '
        f'"timeout_ms": {literal}, "entrypoints": ["a"]}}'
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


def test_field_boundaries_pass() -> None:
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
    "kwargs",
    [
        {"plugin_id": ""},
        {"plugin_id": "p" * 65},
        {"version_major": -1},
        {"version_major": 101},
        {"timeout_ms": 0},
        {"timeout_ms": 60_001},
        {"entrypoints": []},
        {"entrypoints": ["a" for _ in range(17)]},
        {"entrypoints": [""]},
        {"entrypoints": ["e" * 129]},
    ],
)
def test_field_boundaries_fail(kwargs: dict[str, object]) -> None:
    payload = _valid_json(**kwargs)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(payload)


@pytest.mark.parametrize(
    "relative_path",
    [
        "../outside.json",
        "sub/../../outside.json",
    ],
)
def test_reject_dot_dot_traversal(tmp_path: Path, relative_path: str) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    _write_manifest(tmp_path / "outside.json", _valid_json())

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root_dir, relative_path)


def test_reject_outside_absolute_path(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = _write_manifest(tmp_path / "outside.json", _valid_json())

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root_dir, str(outside_file))


def test_reject_symlink_escaping_root(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_file = _write_manifest(tmp_path / "outside.json", _valid_json())

    symlink_path = root_dir / "escape_link.json"
    symlink_path.symlink_to(outside_file)

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root_dir, "escape_link.json")


def test_allow_symlink_inside_root(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    target_file = _write_manifest(root_dir / "real" / "manifest.json", _valid_json())
    symlink_path = root_dir / "alias.json"
    symlink_path.symlink_to(target_file)

    manifest = load_plugin_manifest(root_dir, "alias.json")
    assert manifest.plugin_id == "sample-plugin"


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False, "1024"])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max_bytes: object) -> None:
    _write_manifest(tmp_path / "manifest.json", _valid_json())
    with pytest.raises(ValueError):
        load_plugin_manifest(
            tmp_path,
            "manifest.json",
            max_bytes=bad_max_bytes,  # type: ignore[arg-type]
        )


def test_exact_max_bytes_succeeds(tmp_path: Path) -> None:
    payload = _valid_json().encode("utf-8")
    _write_manifest(tmp_path / "exact.json", payload)

    manifest = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(payload))
    assert manifest.plugin_id == "sample-plugin"


def test_exceeding_max_bytes_fails_before_model_validate_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _valid_json().encode("utf-8")
    limit = len(payload) - 1
    _write_manifest(tmp_path / "large.json", payload)

    called = False

    def _fail_if_called(*args: object, **kwargs: object) -> PluginManifest:
        nonlocal called
        called = True
        raise AssertionError("model_validate_json should not be called")

    monkeypatch.setattr(PluginManifest, "model_validate_json", _fail_if_called)

    with pytest.raises(ValueError, match="exceeds max_bytes"):
        load_plugin_manifest(tmp_path, "large.json", max_bytes=limit)

    assert called is False


def test_no_json_loads_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_manifest(tmp_path / "manifest.json", _valid_json())

    def _forbid_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)

    manifest = load_plugin_manifest(tmp_path, "manifest.json")
    assert manifest.plugin_id == "sample-plugin"

    source = inspect.getsource(loader_module)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "json" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module != "json"


def test_fault_handling_missing_and_invalid_targets(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_plugin_manifest(tmp_path / "missing_root", "manifest.json")

    file_as_root = _write_manifest(tmp_path / "not_a_dir", "{}")
    with pytest.raises(NotADirectoryError):
        load_plugin_manifest(file_as_root, "manifest.json")

    root_dir = tmp_path / "root"
    root_dir.mkdir()

    with pytest.raises(FileNotFoundError):
        load_plugin_manifest(root_dir, "does_not_exist.json")

    (root_dir / "subdir").mkdir()
    with pytest.raises(ValueError, match="regular file"):
        load_plugin_manifest(root_dir, "subdir")

    with pytest.raises(ValueError, match="non-empty string"):
        load_plugin_manifest(root_dir, "")

    _write_manifest(root_dir / "bad_utf8.json", b"\xff\xfe\xfd")
    with pytest.raises(ValidationError):
        load_plugin_manifest(root_dir, "bad_utf8.json")

    _write_manifest(root_dir / "malformed.json", "{not valid json")
    with pytest.raises(ValidationError):
        load_plugin_manifest(root_dir, "malformed.json")
