"""Path resolution and confinement helpers.

All project-relative paths stored in the database use forward slashes so that a
database produced on Windows is readable on other platforms. Comparisons against
the project root are case-insensitive on Windows.
"""

from __future__ import annotations

import os
from pathlib import Path

from zenlo.foundation.errors import PathSecurityError, ProjectNotFoundError

ZENLO_DIR_NAME = ".zenlo"
CONFIG_FILE_NAME = "zenlo.toml"
DATABASE_FILE_NAME = "zenlo.db"


def resolve_root(path: str | os.PathLike[str]) -> Path:
    """Resolve a user-supplied project directory without requiring existence."""
    return Path(path).expanduser().resolve(strict=False)


def is_link_like(path: str | os.PathLike[str]) -> bool:
    """Return True for symbolic links and Windows junctions."""
    raw = str(path)
    if os.path.islink(raw):
        return True
    is_junction = getattr(os.path, "isjunction", None)
    return bool(is_junction and is_junction(raw))


def is_within(child: str | os.PathLike[str], parent: str | os.PathLike[str]) -> bool:
    """Return True when *child* is *parent* or lives below it.

    Uses ``commonpath`` with normalised case on Windows, which rejects ``..``
    traversal and different drives. Callers should resolve symlinks first when
    the distinction matters.
    """
    child_path = os.path.normcase(os.path.abspath(str(child)))
    parent_path = os.path.normcase(os.path.abspath(str(parent)))
    try:
        return os.path.commonpath([child_path, parent_path]) == parent_path
    except ValueError:
        return False


def safe_join(root: str | os.PathLike[str], *parts: str) -> Path:
    """Join path parts under *root*, rejecting escape attempts."""
    root_path = Path(root)
    candidate = root_path.joinpath(*parts).resolve(strict=False)
    if not is_within(candidate, root_path.resolve(strict=False)):
        raise PathSecurityError(f"path escapes allowed root: {candidate} is outside {root_path}")
    return candidate


def normalize_relative_path(path: str | os.PathLike[str], root: str | os.PathLike[str]) -> str:
    """Return a confined, forward-slash project-relative path.

    The path is resolved first so that symlink and junction traversal outside
    the project is rejected rather than stored.
    """
    root_path = Path(root).resolve(strict=False)
    candidate = Path(path).resolve(strict=False)
    if not is_within(candidate, root_path) or candidate == root_path:
        raise PathSecurityError(f"path is not a project file: {path}")
    relative = candidate.relative_to(root_path)
    return relative.as_posix()


def find_project_root(start: str | os.PathLike[str] = ".") -> Path:
    """Walk upward until an initialised ``.zenlo`` project is found."""
    current = Path(start).expanduser()
    if current.is_file():
        current = current.parent
    current = current.resolve(strict=False)
    for candidate in (current, *current.parents):
        zenlo_dir = candidate / ZENLO_DIR_NAME
        if (zenlo_dir / CONFIG_FILE_NAME).is_file() and (zenlo_dir / DATABASE_FILE_NAME).is_file():
            return candidate
    raise ProjectNotFoundError(
        f"no ZENLO project found at or above {current}; run 'zenlo init' first"
    )
