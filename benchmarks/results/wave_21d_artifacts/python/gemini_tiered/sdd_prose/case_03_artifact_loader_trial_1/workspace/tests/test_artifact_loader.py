import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _valid_payload(
    *,
    plugin_id: str = "acme-auth",
    version_major: int = 1,
    timeout_ms: int = 5000,
    entrypoints: list[str] | None = None,
) -> str:
    data = {
        "plugin_id": plugin_id,
        "version_major": version_major,
        "timeout_ms": timeout_ms,
        "entrypoints": ["acme.auth:main"] if entrypoints is None else entrypoints,
    }
    return json.dumps(data)


def test_load_valid_manifest_nested_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _write_text(root / "plugins/sample/manifest.json", _valid_payload())

    manifest = load_plugin_manifest(root, "plugins/sample/manifest.json")

    assert manifest.plugin_id == "acme-auth"
    assert manifest.version_major == 1
    assert manifest.timeout_ms == 5000
    assert manifest.entrypoints == ("acme.auth:main",)
    assert isinstance(manifest.entrypoints, tuple)


def test_load_valid_manifest_in_root_symlink(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    real_file = _write_text(root / "real/manifest.json", _valid_payload())
    alias = root / "alias.json"
    alias.symlink_to(real_file)

    manifest = load_plugin_manifest(root, "alias.json")
    assert manifest.plugin_id == "acme-auth"


def test_boundary_values_min_and_max(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()

    min_payload = _valid_payload(
        plugin_id="a",
        version_major=0,
        timeout_ms=1,
        entrypoints=["x"],
    )
    _write_text(root / "min.json", min_payload)
    min_manifest = load_plugin_manifest(
        root,
        "min.json",
        max_bytes=len(min_payload.encode("utf-8")),
    )
    assert min_manifest.plugin_id == "a"
    assert min_manifest.version_major == 0
    assert min_manifest.timeout_ms == 1
    assert min_manifest.entrypoints == ("x",)

    max_payload = _valid_payload(
        plugin_id="p" * 64,
        version_major=100,
        timeout_ms=60_000,
        entrypoints=["e" * 128 for _ in range(16)],
    )
    _write_text(root / "max.json", max_payload)
    max_manifest = load_plugin_manifest(root, "max.json", max_bytes=1_048_576)
    assert len(max_manifest.plugin_id) == 64
    assert max_manifest.version_major == 100
    assert max_manifest.timeout_ms == 60_000
    assert len(max_manifest.entrypoints) == 16
    assert all(len(ep) == 128 for ep in max_manifest.entrypoints)


def test_max_bytes_lower_bound_one_accepted(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _write_text(root / "tiny.json", "{")

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "tiny.json", max_bytes=1)


def test_reject_extra_keys(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _write_text(
        root / "extra.json",
        '{"plugin_id":"a","version_major":1,"timeout_ms":10,"entrypoints":["x"],"unexpected":true}',
    )

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "extra.json")


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"plugin_id":"a","version_major":true,"timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":"1","timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1.0,"timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":false,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":"10","entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":10.0,"entrypoints":["x"]}',
        '{"plugin_id":123,"version_major":1,"timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":NaN,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":Infinity,"timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":-Infinity,"timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"","version_major":1,"timeout_ms":10,"entrypoints":["x"]}',
        f'{{"plugin_id":"{"a" * 65}","version_major":1,"timeout_ms":10,"entrypoints":["x"]}}',
        '{"plugin_id":"a","version_major":-1,"timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":101,"timeout_ms":10,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":0,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":60001,"entrypoints":["x"]}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":10,"entrypoints":[]}',
        f'{{"plugin_id":"a","version_major":1,"timeout_ms":10,"entrypoints":{json.dumps(["x"] * 17)}}}',
        '{"plugin_id":"a","version_major":1,"timeout_ms":10,"entrypoints":[""]}',
        f'{{"plugin_id":"a","version_major":1,"timeout_ms":10,"entrypoints":["{ "e" * 129 }"]}}',
        "{not valid json",
    ],
)
def test_strict_schema_rejections(raw_json: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate_json(raw_json)


def test_reject_invalid_utf8_bytes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "bad_utf8.json").write_bytes(b"\xff\xfe\x00")

    with pytest.raises(ValidationError):
        load_plugin_manifest(root, "bad_utf8.json")


def test_reject_traversal_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _write_text(tmp_path / "secret.json", _valid_payload())

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "../secret.json")


def test_reject_outside_absolute_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_text(tmp_path / "outside.json", _valid_payload())

    with pytest.raises(ValueError, match="absolute"):
        load_plugin_manifest(root, str(outside))


def test_reject_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = _write_text(tmp_path / "outside.json", _valid_payload())
    link = root / "link.json"
    link.symlink_to(outside)

    with pytest.raises(ValueError, match="escapes"):
        load_plugin_manifest(root, "link.json")


def test_reject_symlink_loop(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    a = root / "a.json"
    b = root / "b.json"
    a.symlink_to(b)
    b.symlink_to(a)

    with pytest.raises(ValueError):
        load_plugin_manifest(root, "a.json")


def test_reject_invalid_paths_and_root_dir(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "subdir").mkdir()
    file_root = _write_text(tmp_path / "not_a_dir.txt", "hi")

    with pytest.raises(ValueError):
        load_plugin_manifest(tmp_path / "missing", "manifest.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(file_root, "manifest.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "manifest.json\x00.txt")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "missing.json")
    with pytest.raises(ValueError):
        load_plugin_manifest(root, "subdir")


@pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False])
def test_reject_invalid_max_bytes(tmp_path: Path, bad_max_bytes: int) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _write_text(root / "manifest.json", _valid_payload())

    with pytest.raises(ValueError, match="max_bytes"):
        load_plugin_manifest(root, "manifest.json", max_bytes=bad_max_bytes)


def test_enforce_max_bytes_before_json_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    payload = _valid_payload()
    _write_text(root / "large.json", payload)
    limit = len(payload.encode("utf-8")) - 1

    called = False

    def _fail_if_called(*args: object, **kwargs: object) -> PluginManifest:
        nonlocal called
        called = True
        raise AssertionError("model_validate_json should not be called")

    monkeypatch.setattr(PluginManifest, "model_validate_json", _fail_if_called)

    with pytest.raises(ValueError, match="exceeds max_bytes"):
        load_plugin_manifest(root, "large.json", max_bytes=limit)

    assert called is False


def test_direct_model_validate_json_without_json_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    _write_text(root / "manifest.json", _valid_payload())

    def _forbid_json_loads(*args: object, **kwargs: object) -> object:
        raise AssertionError("json.loads must not be called")

    monkeypatch.setattr(json, "loads", _forbid_json_loads)

    manifest = load_plugin_manifest(root, "manifest.json")
    assert manifest.plugin_id == "acme-auth"
