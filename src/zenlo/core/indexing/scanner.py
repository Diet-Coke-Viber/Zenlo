"""Deterministic source discovery and Python extraction.

The scanner reads source files but never writes them. It returns an in-memory
snapshot; the graph writer decides how to persist that snapshot.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from zenlo.core.indexing.languages.base import Extractor, ParsedFile
from zenlo.core.indexing.languages.registry import (
    SUPPORTED_EXTENSIONS,
    extractor_for_path,
)
from zenlo.foundation.errors import ScanError
from zenlo.foundation.hashing import sha256_bytes, utc_now_iso
from zenlo.foundation.paths import is_link_like

PYTHON_EXTENSIONS = frozenset({".py", ".pyi"})  # legacy export, kept for compatibility
# Files above this are recorded (with their hash) but not parsed: a huge
# generated/minified file would cost time and memory for little map value.
MAX_SOURCE_BYTES = 2_000_000
SKIPPED_TOO_LARGE = "skipped: larger than 2 MB"


@dataclass(frozen=True, slots=True)
class ScanOptions:
    include_extensions: tuple[str, ...] = (".py",)
    exclude_dirs: tuple[str, ...] = ()
    exclude_paths: tuple[str, ...] = ()

    def normalized_extensions(self) -> frozenset[str]:
        extensions = tuple(extension.casefold() for extension in self.include_extensions)
        return frozenset(extension for extension in extensions if extension in SUPPORTED_EXTENSIONS)


@dataclass(frozen=True, slots=True)
class ScannedFile:
    relative_path: str
    size_bytes: int
    content_hash: str
    mtime_ns: int
    parse_status: str
    parse_error: str | None
    parsed: ParsedFile | None


@dataclass(frozen=True, slots=True)
class ScanResult:
    files: tuple[ScannedFile, ...]
    warnings: tuple[str, ...]
    started_at: str
    duration_ms: int = 0

    @property
    def failed_count(self) -> int:
        return sum(1 for file in self.files if file.parse_status == "error")

    @property
    def entity_count(self) -> int:
        return sum(len(file.parsed.entities) for file in self.files if file.parsed)

    @property
    def import_count(self) -> int:
        return sum(len(file.parsed.imports) for file in self.files if file.parsed)


def _normalise_prefix(value: str) -> str:
    return value.replace("\\", "/").strip("/").casefold()


def _is_excluded_path(relative_path: str, exclude_paths: tuple[str, ...]) -> bool:
    candidate = relative_path.casefold()
    for prefix in exclude_paths:
        clean = _normalise_prefix(prefix)
        if clean and (candidate == clean or candidate.startswith(clean + "/")):
            return True
    return False


def discover_python_files(root: str | Path, options: ScanOptions) -> list[Path]:
    """Return matching source files in deterministic project-relative order."""
    root_path = Path(root).expanduser().resolve(strict=False)
    if not root_path.is_dir():
        raise ScanError(f"project root is not a directory: {root_path}")
    extensions = options.normalized_extensions()
    if not extensions:
        return []
    excluded_dirs = tuple(name.casefold() for name in options.exclude_dirs)
    exclude_paths = tuple(_normalise_prefix(path) for path in options.exclude_paths if path.strip())

    def _dir_excluded(name: str) -> bool:
        # Exact names, plus a trailing '*' wildcard (e.g. ".venv*" covers
        # .venv312/.venv313) so environment variants never sneak in.
        lowered = name.casefold()
        for pattern in excluded_dirs:
            if pattern.endswith("*"):
                if lowered.startswith(pattern[:-1]):
                    return True
            elif lowered == pattern:
                return True
        return lowered == ".zenlo"

    found: list[tuple[str, Path]] = []
    for current, dirs, files in os.walk(root_path, followlinks=False):
        current_path = Path(current)
        relative_dir = current_path.relative_to(root_path).as_posix()
        kept_dirs: list[str] = []
        for name in sorted(dirs):
            if _dir_excluded(name):
                continue
            absolute = current_path / name
            if is_link_like(absolute):
                continue
            relative = f"{relative_dir}/{name}" if relative_dir else name
            if _is_excluded_path(relative, exclude_paths):
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs

        for name in sorted(files):
            path = current_path / name
            if path.suffix.casefold() not in extensions:
                continue
            if is_link_like(path):
                continue
            relative = path.relative_to(root_path).as_posix()
            if _is_excluded_path(relative, exclude_paths):
                continue
            found.append((relative, path))
    found.sort(key=lambda item: item[0])
    return [path for _, path in found]


def scan_project(
    root: str | Path,
    options: ScanOptions | None = None,
    *,
    extractor: Extractor | None = None,
) -> ScanResult:
    """Discover and parse all Python files under *root*."""
    scan_options = options or ScanOptions()
    root_path = Path(root).expanduser().resolve(strict=False)
    paths = discover_python_files(root_path, scan_options)
    started_at = utc_now_iso()
    clock = time.perf_counter()
    files: list[ScannedFile] = []
    warnings: list[str] = []

    for path in paths:
        relative = path.relative_to(root_path).as_posix()
        try:
            stat = path.stat()
            source = path.read_bytes()
        except FileNotFoundError:
            warnings.append(f"file disappeared during scan: {relative}")
            continue
        except OSError as exc:
            files.append(
                ScannedFile(
                    relative_path=relative,
                    size_bytes=0,
                    content_hash="",
                    mtime_ns=0,
                    parse_status="error",
                    parse_error=f"cannot read file: {exc}",
                    parsed=None,
                )
            )
            continue

        content_hash = sha256_bytes(source)
        if len(source) > MAX_SOURCE_BYTES:
            # Keep the hash: otherwise the file looks changed on every scan.
            warnings.append(f"skipped {relative}: {SKIPPED_TOO_LARGE}")
            files.append(
                ScannedFile(
                    relative_path=relative,
                    size_bytes=len(source),
                    content_hash=content_hash,
                    mtime_ns=int(stat.st_mtime_ns),
                    parse_status="warning",
                    parse_error=SKIPPED_TOO_LARGE,
                    parsed=None,
                )
            )
            continue
        parsed: ParsedFile | None = None
        parse_status = "ok"
        parse_error: str | None = None
        try:
            adapter = extractor or extractor_for_path(path)
            if adapter is None:
                continue
            parsed = adapter.extract(relative, source)
            parse_status = parsed.parse_status
            parse_error = parsed.parse_error
        except Exception as exc:  # A parser bug must not abort the whole scan.
            parse_status = "error"
            parse_error = f"extractor failure: {type(exc).__name__}: {exc}"

        files.append(
            ScannedFile(
                relative_path=relative,
                size_bytes=len(source),
                content_hash=content_hash,
                mtime_ns=int(stat.st_mtime_ns),
                parse_status=parse_status,
                parse_error=parse_error,
                parsed=parsed,
            )
        )

    duration_ms = int((time.perf_counter() - clock) * 1000)
    return ScanResult(
        files=tuple(files),
        warnings=tuple(warnings),
        started_at=started_at,
        duration_ms=duration_ms,
    )
