import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_contract_valid_nominal_and_immutability() -> None:
    raw = json.dumps(
        {
            "plugin_id": "alpha",
            "version_major": 0,
            "timeout_ms": 1,
            "entrypoints": ["alpha:main"],
        }
    )
    manifest = PluginManifest.model_validate_json(raw)
    assert manifest.plugin_id == "alpha"
    assert manifest.version_major == 0
    assert manifest.timeout_ms == 1
    assert manifest.entrypoints == ("alpha:main",)

    with pytest.raises(ValidationError):
        setattr(manifest, "plugin_id", "beta")


def test_contract_exact_upper_boundaries() -> None:
    max_id = "a" * 64
    max_ep = "e" * 128
    raw = json.dumps(
        {
            "plugin_id": max_id,
            "version_major": 100,
            "timeout_ms": 60_000,
            "entrypoints": [max_ep] * 16,
        }
    )
    manifest = PluginManifest.model_validate_json(raw)
    assert manifest.plugin_id == max_id
    assert manifest.version_major == 100
    assert manifest.timeout_ms == 60_000
    assert len(manifest.entrypoints) == 16
    assert all(ep == max_ep for ep in manifest.entrypoints)


def test_contract_rejects_extra_keys() -> None:
    raw = json.dumps(
        {
            "plugin_id": "alpha",
            "version_major": 1,
            "timeout_ms": 100,
            "entrypoints": ["alpha:main"],
            "extra_key": "unexpected",
        }
    )
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "a", "version_major": true, "timeout_ms": 10, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": false, "timeout_ms": 10, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": "1", "timeout_ms": 10, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": 1.0, "timeout_ms": 10, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": true, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": "500", "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": 1, "timeout_ms": 10.5, "entrypoints": ["a:b"]}',
        '{"plugin_id": 123, "version_major": 1, "timeout_ms": 10, "entrypoints": ["a:b"]}',
    ],
)
def test_contract_rejects_coercion(raw_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id": "a", "version_major": NaN, "timeout_ms": 10, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": Infinity, "timeout_ms": 10, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": -Infinity, "timeout_ms": 10, "entrypoints": ["a:b"]}',
        '{"plugin_id": "a", "version_major": 1',
        "not json at all",
    ],
)
def test_contract_rejects_non_finite_and_malformed_json(raw_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


@pytest.mark.parametrize(
    "payload",
    [
        {"plugin_id": "", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a:b"]},
        {"plugin_id": "x" * 65, "version_major": 1, "timeout_ms": 10, "entrypoints": ["a:b"]},
        {"plugin_id": "a", "version_major": -1, "timeout_ms": 10, "entrypoints": ["a:b"]},
        {"plugin_id": "a", "version_major": 101, "timeout_ms": 10, "entrypoints": ["a:b"]},
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 0, "entrypoints": ["a:b"]},
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 60_001, "entrypoints": ["a:b"]},
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 10, "entrypoints": []},
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 10, "entrypoints": ["a:b"] * 17},
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 10, "entrypoints": [""]},
        {"plugin_id": "a", "version_major": 1, "timeout_ms": 10, "entrypoints": ["x" * 129]},
    ],
)
def test_contract_rejects_out_of_range_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(json.dumps(payload))


def test_loader_valid_nested_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _write_manifest(
        root / "plugins" / "alpha" / "manifest.json",
        json.dumps(
            {
                "plugin_id": "alpha",
                "version_major": 0,
                "timeout_ms": 1,
                "entrypoints": ["alpha:main"],
            }
        ),
    )
    manifest = load_plugin_manifest(root, "plugins/alpha/manifest.json")
    assert manifest.plugin_id == "alpha"
    assert manifest.version_major == 0
    assert manifest.timeout_ms == 1
    assert manifest.entrypoints == ("alpha:main",)


def test_loader_rejects_parent_traversal(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _write_manifest(
        tmp_path / "secret.json",
        '{"plugin_id": "s", "version_major": 1, "timeout_ms": 10, "entrypoints": ["s:m"]}',
    )
    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "../secret.json")


def test_loader_rejects_outside_absolute_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_manifest(
        tmp_path / "outside.json",
        '{"plugin_id": "o", "version_major": 1, "timeout_ms": 10, "entrypoints": ["o:m"]}',
    )
    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, str(outside))


def test_loader_rejects_escaping_symlink(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_manifest(
        tmp_path / "outside.json",
        '{"plugin_id": "o", "version_major": 1, "timeout_ms": 10, "entrypoints": ["o:m"]}',
    )
    link = root / "link.json"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "link.json")


def test_loader_allows_internal_symlink(tmp_path: Path) -> None:
    root = tmp_path / "root"
    target = _write_manifest(
        root / "v1" / "manifest.json",
        '{"plugin_id": "v1", "version_major": 1, "timeout_ms": 50, "entrypoints": ["v1:run"]}',
    )
    link = root / "current.json"
    link.symlink_to(target)
    manifest = load_plugin_manifest(root, "current.json")
    assert manifest.plugin_id == "v1"
    assert manifest.entrypoints == ("v1:run",)


def test_loader_rejects_invalid_root_and_paths(tmp_path: Path) -> None:
    missing_root = tmp_path / "missing"
    with pytest.raises(ValueError):
        load_plugin_manifest(missing_root, "manifest.json")

    file_as_root = _write_manifest(tmp_path / "file.txt", "{}")
    with pytest.raises(ValueError):
        load_plugin_manifest(file_as_root, "manifest.json")

    root = tmp_path / "root"
    (root / "subdir").mkdir(parents=True)

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "bad\x00path.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "does_not_exist.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "subdir")


def test_loader_max_bytes_exact_and_exceeded_before_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    raw = '{"plugin_id": "b", "version_major": 1, "timeout_ms": 10, "entrypoints": ["b:m"]}'
    _write_manifest(root / "exact.json", raw)
    exact_size = len(raw.encode("utf-8"))

    manifest = load_plugin_manifest(root, "exact.json", max_bytes=exact_size)
    assert manifest.plugin_id == "b"

    _write_manifest(root / "oversized.json", raw + " ")

    def _fail_if_called(*args: object, **kwargs: object) -> PluginManifest:
        raise AssertionError("model_validate_json must not be called for oversized files")

    monkeypatch.setattr(PluginManifest, "model_validate_json", _fail_if_called)
    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(root, "oversized.json", max_bytes=exact_size)


@pytest.mark.parametrize("bad_max_bytes", [0, -10, 1_048_577, True, False])
def test_loader_rejects_invalid_max_bytes(tmp_path: Path, bad_max_bytes: int) -> None:
    root = tmp_path / "root"
    _write_manifest(
        root / "manifest.json",
        '{"plugin_id": "m", "version_major": 1, "timeout_ms": 10, "entrypoints": ["m:m"]}',
    )
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "manifest.json", max_bytes=bad_max_bytes)


def test_loader_uses_model_validate_json_without_json_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    _write_manifest(
        root / "manifest.json",
        '{"plugin_id": "direct", "version_major": 2, "timeout_ms": 200, "entrypoints": ["d:m"]}',
    )

    def _forbid_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)
    manifest = load_plugin_manifest(root, "manifest.json")
    assert manifest.plugin_id == "direct"
