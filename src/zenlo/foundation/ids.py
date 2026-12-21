"""Readable public identifiers and derived Python module names.

Internal database keys are integers. Public identifiers are human-readable and
stable for as long as the underlying path or qualified name is stable. They are
the only identifiers exposed by queries and visualizations.
"""

from __future__ import annotations

from pathlib import PurePosixPath


def file_public_id(relative_path: str) -> str:
    """Return the public node identifier for a project file."""
    return f"file:{relative_path}"


def symbol_public_id(relative_path: str, qualified_name: str) -> str:
    """Return the public node identifier for a class or function."""
    return f"sym:{relative_path}#{qualified_name}"


def module_public_id(module_name: str) -> str:
    """Return the public node identifier for a Python module."""
    return f"module:{module_name}"


def module_name_for_path(relative_path: str) -> str | None:
    """Derive a dotted Python module name from a project-relative POSIX path.

    ``pkg/sub/mod.py`` becomes ``pkg.sub.mod`` and ``pkg/sub/__init__.py``
    becomes ``pkg.sub``. A root-level ``__init__.py`` has no unambiguous module
    name, so ``None`` is returned instead of guessing.
    """
    path = PurePosixPath(relative_path)
    if path.suffix != ".py":
        return None
    parts = list(path.parts)
    if not parts:
        return None
    filename = parts[-1]
    if filename == "__init__.py":
        package_parts = parts[:-1]
        return ".".join(package_parts) if package_parts else None
    parts[-1] = path.stem
    return ".".join(part for part in parts if part)
