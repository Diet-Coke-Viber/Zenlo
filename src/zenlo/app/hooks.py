"""Managed git hooks that refresh a project's ZENLO map after git changes.

Installed hooks are marker-guarded shell blocks: an existing hook that ZENLO did
not write is never modified, and removal strips only the managed block (deleting
the file when nothing else remains). The block runs the scan quietly and never
fails the git operation.
"""

from __future__ import annotations

import os
import re
from contextlib import suppress
from pathlib import Path
from typing import Any

from zenlo.app.integration import default_engine_command
from zenlo.foundation.errors import ZenloError

HOOK_START = "# zenlo-managed-hook: v1"
HOOK_END = "# zenlo-managed-hook: end"
HOOK_NAMES = ("post-commit", "post-checkout")
_BLOCK = re.compile(r"(?ms)^# zenlo-managed-hook: v1.*?^# zenlo-managed-hook: end[^\n]*\n?")


class HookError(ZenloError):
    """The project is not a git repository or a hook is not ZENLO-managed."""


def _hooks_dir(root: Path) -> Path | None:
    git = Path(root).resolve() / ".git"
    return git / "hooks" if git.is_dir() else None


def hook_block(root: Path, engine: str | None = None) -> str:
    """The managed shell block (forward slashes so Git Bash runs it on Windows)."""
    command = (engine or default_engine_command()).replace("\\", "/")
    project = str(Path(root).resolve()).replace("\\", "/")
    return (
        f"{HOOK_START}\n"
        "# Refresh the ZENLO map after git changes (installed by `zenlo hook install`).\n"
        f'{command} scan "{project}" --json >/dev/null 2>&1 || true\n'
        f"{HOOK_END}\n"
    )


def install_hooks(root: Path, engine: str | None = None) -> dict[str, str]:
    hooks = _hooks_dir(root)
    if hooks is None:
        raise HookError(f"not a git repository: {root} (git init first)")
    hooks.mkdir(parents=True, exist_ok=True)
    expected = hook_block(root, engine)
    results: dict[str, str] = {}
    for name in HOOK_NAMES:
        path = hooks / name
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace")
            if HOOK_START not in text:
                results[name] = "exists (not ZENLO-managed; left untouched)"
                continue
            path.write_text(_BLOCK.sub(expected, text), encoding="utf-8", newline="\n")
            results[name] = "updated"
        else:
            path.write_text("#!/bin/sh\n\n" + expected, encoding="utf-8", newline="\n")
            results[name] = "created"
        with suppress(OSError):
            os.chmod(path, 0o755)
    return results


def remove_hooks(root: Path) -> dict[str, str]:
    hooks = _hooks_dir(root)
    if hooks is None:
        raise HookError(f"not a git repository: {root}")
    results: dict[str, str] = {}
    for name in HOOK_NAMES:
        path = hooks / name
        if not path.exists():
            results[name] = "absent"
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if HOOK_START not in text:
            results[name] = "exists (not ZENLO-managed; left untouched)"
            continue
        remaining = _BLOCK.sub("", text)
        if remaining.strip() in ("", "#!/bin/sh"):
            path.unlink()
            results[name] = "removed"
        else:
            path.write_text(remaining, encoding="utf-8", newline="\n")
            results[name] = "block removed (other content kept)"
    return results


def hooks_status(root: Path, engine: str | None = None) -> dict[str, Any]:
    hooks = _hooks_dir(root)
    if hooks is None:
        return {"git_repository": False, "hooks": {}}
    expected = hook_block(root, engine)
    state: dict[str, dict[str, Any]] = {}
    for name in HOOK_NAMES:
        path = hooks / name
        if not path.exists():
            state[name] = {"present": False, "managed": False, "stale": False}
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        match = _BLOCK.search(text)
        managed = match is not None
        state[name] = {
            "present": True,
            "managed": managed,
            "stale": managed and match.group(0) != expected,
        }
    return {"git_repository": True, "hooks": state}
