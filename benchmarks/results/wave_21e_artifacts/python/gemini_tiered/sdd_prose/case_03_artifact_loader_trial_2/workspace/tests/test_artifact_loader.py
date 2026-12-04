"""Unit tests for artifact_loader."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, payload: dict[str, object] | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _valid_payload() -> dict[str, object]:
    return {
        "plugin_id": "acme-sync",
        "version_major": 2,
        "timeout_ms": 5000,
        "entrypoints": ["acme.sync:run"],
    }


class TestHappyPathAndBoundaries:
    def test_load_valid_manifest_nested_path(self, tmp_path: Path) -> None:
        root_dir = tmp_path / "workspace"
        _write_manifest(root_dir / "plugins" / "sample" / "manifest.json", _valid_payload())

        manifest = load_plugin_manifest(root_dir, "plugins/sample/manifest.json")
        assert manifest == PluginManifest(
            plugin_id="acme-sync",
            version_major=2,
            timeout_ms=5000,
            entrypoints=("acme.sync:run",),
        )

    @pytest.mark.parametrize(
        "payload",
        [
            {
                "plugin_id": "a",
                "version_major": 0,
                "timeout_ms": 1,
                "entrypoints": ["x"],
            },
            {
                "plugin_id": "p" * 64,
                "version_major": 100,
                "timeout_ms": 60_000,
                "entrypoints": ["e" * 128 for _ in range(16)],
            },
        ],
    )
    def test_boundary_values_accepted(self, tmp_path: Path, payload: dict[str, object]) -> None:
        _write_manifest(tmp_path / "manifest.json", payload)
        manifest = load_plugin_manifest(tmp_path, "manifest.json")
        assert manifest.plugin_id == payload["plugin_id"]
        assert manifest.version_major == payload["version_major"]
        assert manifest.timeout_ms == payload["timeout_ms"]
        assert manifest.entrypoints == tuple(payload["entrypoints"])  # type: ignore[arg-type]

    def test_exact_max_bytes_succeeds(self, tmp_path: Path) -> None:
        raw = json.dumps(_valid_payload()).encode("utf-8")
        manifest_file = tmp_path / "exact.json"
        manifest_file.write_bytes(raw)

        manifest = load_plugin_manifest(tmp_path, "exact.json", max_bytes=len(raw))
        assert manifest.plugin_id == "acme-sync"

    def test_internal_symlink_inside_root_allowed(self, tmp_path: Path) -> None:
        root_dir = tmp_path / "root"
        target = _write_manifest(root_dir / "real" / "manifest.json", _valid_payload())
        link = root_dir / "alias.json"
        link.symlink_to(target)

        manifest = load_plugin_manifest(root_dir, "alias.json")
        assert manifest.plugin_id == "acme-sync"


class TestStrictSchemaRejections:
    def test_reject_extra_keys(self, tmp_path: Path) -> None:
        payload = _valid_payload()
        payload["unknown_field"] = 1
        _write_manifest(tmp_path / "manifest.json", payload)

        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "manifest.json")

    @pytest.mark.parametrize(
        "raw_json",
        [
            '{"plugin_id": "p", "version_major": true, "timeout_ms": 10, "entrypoints": ["a"]}',
            '{"plugin_id": "p", "version_major": false, "timeout_ms": 10, "entrypoints": ["a"]}',
            '{"plugin_id": "p", "version_major": 1, "timeout_ms": "5000", "entrypoints": ["a"]}',
            '{"plugin_id": "p", "version_major": 1.0, "timeout_ms": 10, "entrypoints": ["a"]}',
            '{"plugin_id": "p", "version_major": NaN, "timeout_ms": 10, "entrypoints": ["a"]}',
            '{"plugin_id": "p", "version_major": Infinity, "timeout_ms": 10, "entrypoints": ["a"]}',
            '{"plugin_id": "p", "version_major": -Infinity, "timeout_ms": 10, "entrypoints": ["a"]}',
            "{not valid json",
        ],
    )
    def test_reject_coercions_non_finite_and_malformed_json(
        self, tmp_path: Path, raw_json: str
    ) -> None:
        _write_manifest(tmp_path / "manifest.json", raw_json)
        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "manifest.json")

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
            {"entrypoints": [f"e{i}" for i in range(17)]},
            {"entrypoints": [""]},
            {"entrypoints": ["e" * 129]},
        ],
    )
    def test_reject_out_of_range_fields(
        self, tmp_path: Path, overrides: dict[str, object]
    ) -> None:
        payload = _valid_payload()
        payload.update(overrides)
        _write_manifest(tmp_path / "manifest.json", payload)

        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "manifest.json")


class TestFilesystemContainment:
    @pytest.mark.parametrize(
        "bad_rel",
        [
            "../secret.json",
            "subdir/../../secret.json",
            "",
            "   ",
            "manifest.json\x00.txt",
        ],
    )
    def test_reject_traversal_empty_whitespace_and_nul(self, tmp_path: Path, bad_rel: str) -> None:
        root_dir = tmp_path / "root"
        root_dir.mkdir()
        _write_manifest(tmp_path / "secret.json", _valid_payload())

        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, bad_rel)

    def test_reject_absolute_paths_outside_and_inside(self, tmp_path: Path) -> None:
        root_dir = tmp_path / "root"
        inside = _write_manifest(root_dir / "manifest.json", _valid_payload())
        outside = _write_manifest(tmp_path / "outside.json", _valid_payload())

        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, str(outside.resolve()))
        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, str(inside.resolve()))
        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, "/etc/passwd")

    def test_reject_missing_or_non_directory_root(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist"
        with pytest.raises(ValueError):
            load_plugin_manifest(missing, "manifest.json")

        file_root = _write_manifest(tmp_path / "file_root.json", _valid_payload())
        with pytest.raises(ValueError):
            load_plugin_manifest(file_root, "manifest.json")

    def test_reject_escaping_file_symlink(self, tmp_path: Path) -> None:
        root_dir = tmp_path / "root"
        root_dir.mkdir()
        outside = _write_manifest(tmp_path / "outside.json", _valid_payload())
        (root_dir / "escape.json").symlink_to(outside)

        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, "escape.json")

    def test_reject_escaping_directory_symlink(self, tmp_path: Path) -> None:
        root_dir = tmp_path / "root"
        root_dir.mkdir()
        outside_dir = tmp_path / "outside_dir"
        _write_manifest(outside_dir / "manifest.json", _valid_payload())
        (root_dir / "linked_dir").symlink_to(outside_dir)

        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, "linked_dir/manifest.json")

    def test_reject_escaping_broken_symlink(self, tmp_path: Path) -> None:
        root_dir = tmp_path / "root"
        root_dir.mkdir()
        (root_dir / "broken_escape.json").symlink_to(tmp_path / "nonexistent_outside.json")

        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, "broken_escape.json")

    def test_reject_missing_file_and_directory_target_inside_root(self, tmp_path: Path) -> None:
        root_dir = tmp_path / "root"
        (root_dir / "subdir").mkdir(parents=True)

        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, "missing.json")
        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, "subdir")
        with pytest.raises(ValueError):
            load_plugin_manifest(root_dir, ".")


class TestBoundedReadAndDirectValidation:
    @pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False, 10.5])
    def test_reject_invalid_max_bytes_before_fs_access(
        self, tmp_path: Path, bad_max_bytes: object
    ) -> None:
        missing_root = tmp_path / "nonexistent"
        with pytest.raises(ValueError, match="max_bytes"):
            load_plugin_manifest(missing_root, "manifest.json", max_bytes=bad_max_bytes)  # type: ignore[arg-type]

    def test_reject_oversized_payload_before_model_validate_json(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        oversized_file = tmp_path / "large.json"
        oversized_file.write_bytes(b"{" + b" " * 128)
        assert oversized_file.stat().st_size == 129

        def _fail_if_called(cls: type[PluginManifest], /, *_args: object, **_kwargs: object) -> PluginManifest:
            raise AssertionError("model_validate_json should not be called for oversized payloads")

        monkeypatch.setattr(PluginManifest, "model_validate_json", classmethod(_fail_if_called))

        with pytest.raises(ValueError, match="max_bytes"):
            load_plugin_manifest(tmp_path, "large.json", max_bytes=128)

    def test_reject_default_max_bytes_exceeded(self, tmp_path: Path) -> None:
        oversized_file = tmp_path / "default_large.json"
        oversized_file.write_bytes(b"{" + b" " * 65_536)
        assert oversized_file.stat().st_size == 65_537

        with pytest.raises(ValueError, match="max_bytes"):
            load_plugin_manifest(tmp_path, "default_large.json")

    def test_uses_model_validate_json_without_json_loads(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_manifest(tmp_path / "manifest.json", _valid_payload())

        def _forbid_json_loads(*_args: object, **_kwargs: object) -> object:
            raise AssertionError("json.loads must never be called")

        monkeypatch.setattr(json, "loads", _forbid_json_loads)

        manifest = load_plugin_manifest(tmp_path, "manifest.json")
        assert manifest.plugin_id == "acme-sync"
