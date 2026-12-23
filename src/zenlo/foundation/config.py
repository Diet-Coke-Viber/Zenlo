"""Project configuration stored in ``.zenlo/zenlo.toml``.

TOML is parsed with the standard library. Rendering is deliberately small and
deterministic; ZENLO does not need a general-purpose TOML writer.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from zenlo.foundation.errors import ConfigError
from zenlo.foundation.hashing import utc_now_iso
from zenlo.foundation.paths import CONFIG_FILE_NAME, ZENLO_DIR_NAME

PRODUCT_LIMIT_BYTES = 104_857_600  # 100 MiB, the product-wide hard cap.
# Keep in sync with core.indexing.languages.registry.EXTENSION_LANGUAGE.
DEFAULT_INCLUDE_EXTENSIONS: tuple[str, ...] = (
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".go",
    ".java",
    ".rs",
    ".ini",
    ".xml",
    ".example",
    ".txt",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".md",
    ".markdown",
)
DEFAULT_EXPORT_FILENAME = "zenlo-graph.html"
DEFAULT_EXCLUDE_DIRS = (
    ".zenlo",
    ".git",
    ".hg",
    ".svn",
    ".venv",
    ".venv*",  # .venv312, .venv313, ... (wildcard suffix)
    "venv",
    "venv*",
    "env",
    "__pycache__",
    "node_modules",
    "build",
    "dist",
    "target",  # Rust/Java/Maven build output
    ".opencode",
    ".claude",
    ".cursor",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    ".idea",
    ".vscode",
)
DEFAULT_EXCLUDE_PATHS = ("research/upstream_staging",)


@dataclass(frozen=True, slots=True)
class ProjectConfig:
    """Validated configuration for one project."""

    name: str
    created_at: str
    zenlo_version: str
    limit_bytes: int = PRODUCT_LIMIT_BYTES
    include_extensions: tuple[str, ...] = DEFAULT_INCLUDE_EXTENSIONS
    exclude_dirs: tuple[str, ...] = DEFAULT_EXCLUDE_DIRS
    exclude_paths: tuple[str, ...] = DEFAULT_EXCLUDE_PATHS
    export_filename: str = DEFAULT_EXPORT_FILENAME

    def with_limit(self, limit_bytes: int) -> ProjectConfig:
        """Return a copy with a safer limit; the product cap can never be raised."""
        return replace(self, limit_bytes=min(limit_bytes, PRODUCT_LIMIT_BYTES))


def default_config(
    name: str,
    *,
    zenlo_version: str = "2.0.0",
    created_at: str | None = None,
    limit_bytes: int = PRODUCT_LIMIT_BYTES,
) -> ProjectConfig:
    clean_name = name.strip()
    if not clean_name:
        raise ConfigError("project name must not be empty")
    if limit_bytes <= 0:
        raise ConfigError("storage limit must be positive")
    return ProjectConfig(
        name=clean_name,
        created_at=created_at or utc_now_iso(),
        zenlo_version=zenlo_version,
        limit_bytes=min(limit_bytes, PRODUCT_LIMIT_BYTES),
    )


def _string_list(value: Any, field: str, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{field} must be an array of strings")
    cleaned = tuple(item.strip() for item in value if item.strip())
    return cleaned or default


def load_config(path: str | Path) -> ProjectConfig:
    """Load and validate a project configuration file."""
    config_path = Path(path)
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"configuration file not found: {config_path}") from exc
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"cannot read configuration file {config_path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {config_path}: {exc}") from exc

    project = raw.get("project")
    storage = raw.get("storage", {})
    scanner = raw.get("scanner", {})
    export = raw.get("export", {})
    if not isinstance(project, dict):
        raise ConfigError(f"{config_path}: missing [project] table")
    if (
        not isinstance(storage, dict)
        or not isinstance(scanner, dict)
        or not isinstance(export, dict)
    ):
        raise ConfigError(f"{config_path}: configuration sections must be tables")

    name = project.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"{config_path}: [project].name must be a non-empty string")
    created_at = project.get("created_at")
    if not isinstance(created_at, str) or not created_at.strip():
        raise ConfigError(f"{config_path}: [project].created_at must be a string")
    zenlo_version = project.get("zenlo_version", "unknown")
    if not isinstance(zenlo_version, str):
        raise ConfigError(f"{config_path}: [project].zenlo_version must be a string")

    limit = storage.get("limit_bytes", PRODUCT_LIMIT_BYTES)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        raise ConfigError(f"{config_path}: [storage].limit_bytes must be a positive integer")
    # A project file can request less space, but it can never raise the hard cap.
    effective_limit = min(limit, PRODUCT_LIMIT_BYTES)

    extensions = _string_list(
        scanner.get("include_extensions"), "include_extensions", DEFAULT_INCLUDE_EXTENSIONS
    )
    for extension in extensions:
        if not extension.startswith("."):
            raise ConfigError("include_extensions entries must start with a dot")
    exclude_dirs = _string_list(scanner.get("exclude_dirs"), "exclude_dirs", DEFAULT_EXCLUDE_DIRS)
    exclude_paths = _string_list(
        scanner.get("exclude_paths"), "exclude_paths", DEFAULT_EXCLUDE_PATHS
    )

    export_filename = export.get("default_filename", DEFAULT_EXPORT_FILENAME)
    if not isinstance(export_filename, str) or not export_filename.strip():
        raise ConfigError(f"{config_path}: [export].default_filename must be a string")
    export_filename = export_filename.strip()
    if "/" in export_filename or "\\" in export_filename or export_filename in {".", ".."}:
        raise ConfigError(f"{config_path}: [export].default_filename must be a plain filename")
    if not export_filename.lower().endswith(".html"):
        raise ConfigError(f"{config_path}: [export].default_filename must end with .html")

    return ProjectConfig(
        name=name.strip(),
        created_at=created_at.strip(),
        zenlo_version=zenlo_version,
        limit_bytes=effective_limit,
        include_extensions=extensions,
        exclude_dirs=exclude_dirs,
        exclude_paths=exclude_paths,
        export_filename=export_filename,
    )


def _toml_string(value: str) -> str:
    # JSON string escaping is a valid subset of TOML basic-string escaping here.
    return json.dumps(value, ensure_ascii=False)


def render_config(config: ProjectConfig) -> str:
    """Render a deterministic TOML document for *config*."""

    def array(values: tuple[str, ...]) -> str:
        return "[" + ", ".join(_toml_string(value) for value in values) + "]"

    return "\n".join(
        [
            "# ZENLO project configuration. Generated by 'zenlo init'.",
            "# The storage limit is capped at 104857600 bytes (100 MiB) by the engine.",
            "",
            "[project]",
            f"name = {_toml_string(config.name)}",
            f"created_at = {_toml_string(config.created_at)}",
            f"zenlo_version = {_toml_string(config.zenlo_version)}",
            "",
            "[storage]",
            f"limit_bytes = {config.limit_bytes}",
            "",
            "[scanner]",
            f"include_extensions = {array(config.include_extensions)}",
            f"exclude_dirs = {array(config.exclude_dirs)}",
            f"exclude_paths = {array(config.exclude_paths)}",
            "",
            "[export]",
            f"default_filename = {_toml_string(config.export_filename)}",
            "",
        ]
    )


def config_path_for(project_root: str | Path) -> Path:
    return Path(project_root) / ZENLO_DIR_NAME / CONFIG_FILE_NAME
