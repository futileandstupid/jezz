"""JBC v1.3 polyglot tree-sitter CST parsers, manifest loaders, and rule evaluators."""

from jezz.codes.polyglot.cst import (
    CREDENTIAL_LITERAL_RE,
    HARDCODED_FS_PATH_RE,
    collect_split_subscript_pairs,
    extract_cst_comments,
    extract_env_kv_prefix,
    extract_isinstance_bool_var,
    extract_open_suffix_slice,
    extract_re_literal_call,
    extract_round_call_args,
    extract_simple_fstring_parts,
    extract_strip_receiver,
    extract_uf_call_arg_ids,
    has_shell_exec_vector,
    is_sensitive_identifier,
    iter_cst_nodes,
    iter_local_cst_nodes,
    match_optional_model_or_pair,
    node_span,
    node_text,
)
from jezz.codes.polyglot.go import parse_go_unit
from jezz.codes.polyglot.go_hazards import GO_RAW_FS_CALLS, GO_SCOPE_BOUNDARIES
from jezz.codes.polyglot.manifests import (
    GO_STDLIB_ROOTS,
    RUST_BUILTIN_CRATES,
    TS_BUILTIN_MODULES,
    is_go_import_grounded,
    load_cargo_toml_manifest,
    load_go_mod_manifest,
    load_package_json_manifest,
)
from jezz.codes.polyglot.rules import (
    check_polyglot_cog_003,
    check_polyglot_cog_003_for_paths,
    check_polyglot_unit_code,
)
from jezz.codes.polyglot.rust import parse_rust_unit
from jezz.codes.polyglot.rust_hazards import RS_RAW_PATH_SINKS, RS_SCOPE_BOUNDARIES
from jezz.codes.polyglot.ts import parse_typescript_unit
from jezz.codes.polyglot.ts_hazards import TS_RAW_FS_SINKS, TS_SCOPE_BOUNDARIES

__all__ = [
    "CREDENTIAL_LITERAL_RE",
    "GO_RAW_FS_CALLS",
    "GO_SCOPE_BOUNDARIES",
    "GO_STDLIB_ROOTS",
    "HARDCODED_FS_PATH_RE",
    "RS_RAW_PATH_SINKS",
    "RS_SCOPE_BOUNDARIES",
    "RUST_BUILTIN_CRATES",
    "TS_BUILTIN_MODULES",
    "TS_RAW_FS_SINKS",
    "TS_SCOPE_BOUNDARIES",
    "check_polyglot_cog_003",
    "check_polyglot_cog_003_for_paths",
    "check_polyglot_unit_code",
    "collect_split_subscript_pairs",
    "extract_cst_comments",
    "extract_env_kv_prefix",
    "extract_isinstance_bool_var",
    "extract_open_suffix_slice",
    "extract_re_literal_call",
    "extract_round_call_args",
    "extract_simple_fstring_parts",
    "extract_strip_receiver",
    "extract_uf_call_arg_ids",
    "has_shell_exec_vector",
    "is_go_import_grounded",
    "is_sensitive_identifier",
    "iter_cst_nodes",
    "iter_local_cst_nodes",
    "load_cargo_toml_manifest",
    "load_go_mod_manifest",
    "load_package_json_manifest",
    "match_optional_model_or_pair",
    "node_span",
    "node_text",
    "parse_go_unit",
    "parse_rust_unit",
    "parse_typescript_unit",
]
