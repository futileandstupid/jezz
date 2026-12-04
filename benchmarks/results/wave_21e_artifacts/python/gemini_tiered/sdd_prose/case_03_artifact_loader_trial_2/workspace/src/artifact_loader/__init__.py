"""Secure, bounded, and strictly typed JSON plugin manifest loader."""

from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
