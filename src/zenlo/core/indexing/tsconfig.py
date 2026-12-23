"""Resolve TypeScript/JavaScript path aliases from tsconfig.json / jsconfig.json."""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path
from typing import Any

_EXTS = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".json")
_TOKEN = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.S)
_TRAILING = re.compile(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])')


def load_jsonc(text: str) -> Any:
    """JSON with comments and trailing commas; strings such as "@/*" stay intact."""
    text = _TOKEN.sub(lambda m: m.group(1) or " ", text.lstrip("\ufeff"))
    return json.loads(_TRAILING.sub(lambda m: m.group(1) or "", text))


def _options(root: Path, config: str, seen: set[str]) -> tuple[str | None, dict, str]:
    """(baseUrl dir, paths, dir that declared paths), all project-relative."""
    if config in seen or config.startswith(".."):
        return None, {}, ""
    seen.add(config)
    try:
        data = load_jsonc((root / config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, {}, ""
    here = posixpath.dirname(config)
    base, paths, paths_dir = None, {}, ""
    parents = data.get("extends") or []
    for parent in [parents] if isinstance(parents, str) else parents:
        if parent.startswith("."):  # package-based "extends" is not followed
            target = posixpath.normpath(posixpath.join(here, parent))
            if not target.endswith(".json"):
                target += ".json"
            found = _options(root, target, seen)
            base = found[0] if found[0] is not None else base
            if found[1]:
                paths, paths_dir = found[1], found[2]
    options = data.get("compilerOptions") or {}
    if "baseUrl" in options:
        base = posixpath.normpath(posixpath.join(here, options["baseUrl"]))
    if "paths" in options:
        paths, paths_dir = options["paths"], here
    return base, paths, paths_dir


def _match_file(stem: str, project_paths: frozenset[str]) -> str | None:
    stem = posixpath.normpath(stem)
    attempts = [stem, *(stem + e for e in _EXTS), *(f"{stem}/index{e}" for e in _EXTS)]
    return next((a for a in attempts if a in project_paths), None)


def resolve_alias(
    root: Path, importer: str, module: str, project_paths: frozenset[str]
) -> tuple[bool, str | None]:
    """(matched an alias rule, project file or None), using the nearest config."""
    folder = posixpath.dirname(importer)
    while True:
        configs = [posixpath.join(folder, n) for n in ("tsconfig.json", "jsconfig.json")]
        config = next((c for c in configs if (root / c).is_file()), None)
        if config or not folder:
            break
        folder = posixpath.dirname(folder)
    if config is None:
        return False, None
    base, paths, paths_dir = _options(root, config, set())
    anchor = base if base is not None else paths_dir
    best: tuple[int, str, list[str]] | None = None
    for pattern, targets in paths.items():
        prefix, star, suffix = pattern.partition("*")
        if star:
            if not (module.startswith(prefix) and module.endswith(suffix)):
                continue
            if len(module) < len(prefix) + len(suffix):
                continue
            captured = module[len(prefix) : len(module) - len(suffix)]
        elif module == pattern:
            captured = ""
        else:
            continue
        if best is None or len(prefix) > best[0]:
            best = (len(prefix), captured, targets)
    if best is not None:
        for target in best[2]:
            found = _match_file(posixpath.join(anchor, target.replace("*", best[1])), project_paths)
            if found:
                return True, found
        return True, None
    if base is not None:  # baseUrl-only import such as "components/Button"
        found = _match_file(posixpath.join(base, module), project_paths)
        if found:
            return True, found
    return False, None
