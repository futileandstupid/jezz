"""Unit tests for artifact_loader."""

import ast
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifact_loader import PluginManifest, load_plugin_manifest


def _write_manifest(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class TestHappyPathAndBoundaries:
    def test_load_nested_relative_path(self, tmp_path: Path) -> None:
        _write_manifest(
            tmp_path / "plugins" / "alpha" / "manifest.json",
            {
                "plugin_id": "alpha",
                "version_major": 1,
                "timeout_ms": 5000,
                "entrypoints": ["alpha:run"],
            },
        )
        manifest = load_plugin_manifest(tmp_path, "plugins/alpha/manifest.json")
        assert isinstance(manifest, PluginManifest)
        assert manifest.plugin_id == "alpha"
        assert manifest.version_major == 1
        assert manifest.timeout_ms == 5000
        assert manifest.entrypoints == ("alpha:run",)
        assert isinstance(manifest.entrypoints, tuple)

    def test_exact_min_and_max_boundaries(self, tmp_path: Path) -> None:
        _write_manifest(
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

        _write_manifest(
            tmp_path / "max.json",
            {
                "plugin_id": "p" * 64,
                "version_major": 100,
                "timeout_ms": 60_000,
                "entrypoints": ["e" * 128 for _ in range(16)],
            },
        )
        max_manifest = load_plugin_manifest(tmp_path, "max.json")
        assert len(max_manifest.plugin_id) == 64
        assert max_manifest.version_major == 100
        assert max_manifest.timeout_ms == 60_000
        assert len(max_manifest.entrypoints) == 16
        assert all(len(item) == 128 for item in max_manifest.entrypoints)

    def test_exact_max_bytes_succeeds(self, tmp_path: Path) -> None:
        target = _write_manifest(
            tmp_path / "exact.json",
            {
                "plugin_id": "alpha",
                "version_major": 1,
                "timeout_ms": 10,
                "entrypoints": ["a:b"],
            },
        )
        exact_size = target.stat().st_size
        manifest = load_plugin_manifest(tmp_path, "exact.json", max_bytes=exact_size)
        assert manifest.plugin_id == "alpha"

    def test_in_root_symlink_allowed(self, tmp_path: Path) -> None:
        real_file = _write_manifest(
            tmp_path / "real" / "manifest.json",
            {
                "plugin_id": "symlinked",
                "version_major": 2,
                "timeout_ms": 200,
                "entrypoints": ["s:main"],
            },
        )
        alias = tmp_path / "alias.json"
        alias.symlink_to(real_file)

        manifest = load_plugin_manifest(tmp_path, "alias.json")
        assert manifest.plugin_id == "symlinked"


class TestStrictSchemaRejections:
    def test_reject_extra_metadata_key(self, tmp_path: Path) -> None:
        _write_manifest(
            tmp_path / "manifest.json",
            {
                "plugin_id": "alpha",
                "version_major": 1,
                "timeout_ms": 500,
                "entrypoints": ["a:run"],
                "author": "team-x",
            },
        )
        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "manifest.json")

    @pytest.mark.parametrize(
        "field_override",
        [
            {"version_major": True},
            {"version_major": False},
            {"version_major": "1"},
            {"version_major": 1.0},
            {"timeout_ms": True},
            {"timeout_ms": "5000"},
            {"timeout_ms": 5000.0},
            {"plugin_id": 123},
            {"entrypoints": [123]},
            {"entrypoints": "alpha:run"},
        ],
    )
    def test_reject_type_coercion(self, tmp_path: Path, field_override: dict[str, object]) -> None:
        payload: dict[str, object] = {
            "plugin_id": "alpha",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["a:run"],
        }
        payload.update(field_override)
        _write_manifest(tmp_path / "manifest.json", payload)
        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "manifest.json")

    @pytest.mark.parametrize("bad_token", ["NaN", "Infinity", "-Infinity"])
    def test_reject_nan_and_infinity(self, tmp_path: Path, bad_token: str) -> None:
        raw = (
            '{"plugin_id": "alpha", "version_major": '
            + bad_token
            + ', "timeout_ms": 500, "entrypoints": ["a:run"]}'
        )
        (tmp_path / "manifest.json").write_text(raw, encoding="utf-8")
        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "manifest.json")

    @pytest.mark.parametrize(
        "field_override",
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
    def test_reject_out_of_bounds_values(
        self, tmp_path: Path, field_override: dict[str, object]
    ) -> None:
        payload: dict[str, object] = {
            "plugin_id": "alpha",
            "version_major": 1,
            "timeout_ms": 500,
            "entrypoints": ["a:run"],
        }
        payload.update(field_override)
        _write_manifest(tmp_path / "manifest.json", payload)
        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "manifest.json")

    def test_reject_malformed_json_and_invalid_utf8(self, tmp_path: Path) -> None:
        (tmp_path / "bad.json").write_text("{not valid json", encoding="utf-8")
        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "bad.json")

        (tmp_path / "bad_utf8.json").write_bytes(b"\xff\xfe\xfd")
        with pytest.raises(ValidationError):
            load_plugin_manifest(tmp_path, "bad_utf8.json")


class TestPathContainmentAndFilesystemErrors:
    def test_reject_dotdot_traversal(self, tmp_path: Path) -> None:
        root = tmp_path / "root"
        root.mkdir()
        _write_manifest(
            tmp_path / "secret.json",
            {
                "plugin_id": "secret",
                "version_major": 1,
                "timeout_ms": 500,
                "entrypoints": ["s:run"],
            },
        )
        _write_manifest(
            root / "manifest.json",
            {
                "plugin_id": "ok",
                "version_major": 1,
                "timeout_ms": 500,
                "entrypoints": ["ok:run"],
            },
        )
        (root / "sub").mkdir()

        for bad_rel in ("../secret.json", "sub/../../secret.json", "sub/../manifest.json"):
            with pytest.raises(ValueError):
                load_plugin_manifest(root, bad_rel)

    def test_reject_absolute_paths(self, tmp_path: Path) -> None:
        root = tmp_path / "root"
        inside = _write_manifest(
            root / "manifest.json",
            {
                "plugin_id": "inside",
                "version_major": 1,
                "timeout_ms": 500,
                "entrypoints": ["i:run"],
            },
        )
        outside = _write_manifest(
            tmp_path / "outside.json",
            {
                "plugin_id": "outside",
                "version_major": 1,
                "timeout_ms": 500,
                "entrypoints": ["o:run"],
            },
        )
        with pytest.raises(ValueError):
            load_plugin_manifest(root, str(inside))
        with pytest.raises(ValueError):
            load_plugin_manifest(root, str(outside))

    @pytest.mark.parametrize("bad_rel", ["", "manifest.json\x00", "sub\x00/manifest.json"])
    def test_reject_empty_and_null_byte_relative_path(
        self, tmp_path: Path, bad_rel: str
    ) -> None:
        with pytest.raises(ValueError):
            load_plugin_manifest(tmp_path, bad_rel)

    def test_reject_escaping_file_and_dir_symlinks(self, tmp_path: Path) -> None:
        root = tmp_path / "root"
        root.mkdir()
        outside_dir = tmp_path / "outside"
        outside_dir.mkdir()
        outside_file = _write_manifest(
            outside_dir / "secret.json",
            {
                "plugin_id": "secret",
                "version_major": 1,
                "timeout_ms": 500,
                "entrypoints": ["s:run"],
            },
        )

        escape_file_link = root / "escape_file.json"
        escape_file_link.symlink_to(outside_file)
        with pytest.raises(ValueError):
            load_plugin_manifest(root, "escape_file.json")

        escape_dir_link = root / "escape_dir"
        escape_dir_link.symlink_to(outside_dir)
        with pytest.raises(ValueError):
            load_plugin_manifest(root, "escape_dir/secret.json")

    def test_reject_missing_or_invalid_root_and_targets(self, tmp_path: Path) -> None:
        missing_root = tmp_path / "does_not_exist"
        with pytest.raises(ValueError):
            load_plugin_manifest(missing_root, "manifest.json")

        file_as_root = tmp_path / "not_a_dir"
        file_as_root.write_text("{}", encoding="utf-8")
        with pytest.raises(ValueError):
            load_plugin_manifest(file_as_root, "manifest.json")

        with pytest.raises(ValueError):
            load_plugin_manifest(tmp_path, "missing.json")

        subdir = tmp_path / "subdir"
        subdir.mkdir()
        with pytest.raises(ValueError):
            load_plugin_manifest(tmp_path, "subdir")


class TestByteCeilingAndParameterValidation:
    def test_oversized_file_rejected_before_parsing(self, tmp_path: Path) -> None:
        (tmp_path / "oversized.json").write_bytes(b"{" * 200)
        with pytest.raises(ValueError) as exc_info:
            load_plugin_manifest(tmp_path, "oversized.json", max_bytes=100)
        assert not isinstance(exc_info.value, ValidationError)

    @pytest.mark.parametrize("bad_max_bytes", [0, -1, 1_048_577, True, False])
    def test_invalid_max_bytes_rejected_before_fs_access(
        self, tmp_path: Path, bad_max_bytes: int
    ) -> None:
        missing_root = tmp_path / "nonexistent_root"
        with pytest.raises(ValueError, match="max_bytes"):
            load_plugin_manifest(missing_root, "manifest.json", max_bytes=bad_max_bytes)


class TestStaticGovernance:
    def test_loader_uses_model_validate_json_without_json_loads(self) -> None:
        loader_path = Path(__file__).resolve().parents[1] / "src" / "artifact_loader" / "loader.py"
        source = loader_path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        imported_modules: set[str] = set()
        called_attrs: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_modules.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imported_modules.add(node.module)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                called_attrs.add(node.func.attr)

        assert "json" not in imported_modules
        assert "loads" not in called_attrs
        assert "model_validate_json" in called_attrs
