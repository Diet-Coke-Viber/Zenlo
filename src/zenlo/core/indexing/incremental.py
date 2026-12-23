"""Deterministic change detection and cached parse snapshots.

The full-scan writer remains authoritative. Incremental scanning avoids
reparsing unchanged files; the graph is rebuilt atomically from the combined
cached + fresh parse results, so results match a clean full scan.
"""

from __future__ import annotations

import json
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from zenlo.core.indexing.languages.base import (
    ParsedEntity,
    ParsedFile,
    ParsedImport,
    ParsedRelation,
    SourceSpan,
)
from zenlo.core.indexing.languages.registry import extractor_for_path
from zenlo.core.indexing.scanner import (
    MAX_SOURCE_BYTES,
    SKIPPED_TOO_LARGE,
    ScannedFile,
    ScanResult,
)
from zenlo.foundation.hashing import sha256_bytes, utc_now_iso

ADAPTERS = "zenlo-incremental"


@dataclass(frozen=True, slots=True)
class FileFacts:
    path: str
    size: int
    mtime_ns: int
    content_hash: str
    readable: bool = True


@dataclass(slots=True)
class ChangeSet:
    new: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    renamed: list[tuple[str, str]] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    ambiguous: list[tuple[str, str]] = field(default_factory=list)
    reason: str = ""

    @property
    def changed_count(self) -> int:
        return (
            len(self.new)
            + len(self.modified)
            + len(self.deleted)
            + len(self.renamed)
            + len(self.ambiguous)
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "new": len(self.new),
            "modified": len(self.modified),
            "deleted": len(self.deleted),
            "renamed": len(self.renamed),
            "unchanged": len(self.unchanged),
            "ambiguous": len(self.ambiguous),
            "reason": self.reason,
        }


# Bump when ParsedFile/ParsedRelation gain fields that older cached snapshots lack.
# 2: cross-file call hints (import_index, call_name, via_attribute).
# 3: bridge command registrations (ParsedFile.commands).
# 4: parameter counts on entities (arity, required_arity).
# 5: structured files report truncation in parse_status/parse_error (P10/P11),
#    so old silent snapshots must be re-parsed instead of reused.
SNAPSHOT_FORMAT = 5


class StaleSnapshotError(ValueError):
    """A cached snapshot was written by an older format; re-parse it quietly."""


def snapshot_to_json(parsed: ParsedFile) -> str:
    payload = asdict(parsed)
    payload["snapshot_format"] = SNAPSHOT_FORMAT
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


# Stored snapshots are zlib-compressed JSON (a BLOB in the TEXT column, which
# SQLite allows by dynamic typing). They dominate project storage on big
# projects, and JSON compresses several-fold. The magic prefix keeps old
# uncompressed TEXT snapshots readable: nothing is lost, no migration needed.
SNAPSHOT_MAGIC = b"ZLS1"


def snapshot_to_storage(parsed: ParsedFile) -> bytes:
    """Compact stored form of a parse snapshot (zlib-compressed JSON)."""
    raw = snapshot_to_json(parsed).encode("utf-8")
    return SNAPSHOT_MAGIC + zlib.compress(raw, 6)


def snapshot_text(payload: object) -> str:
    """Snapshot JSON from either stored form (compressed BLOB or legacy TEXT)."""
    if isinstance(payload, (bytes, bytearray, memoryview)):
        raw = bytes(payload)
        if raw.startswith(SNAPSHOT_MAGIC):
            return zlib.decompress(raw[len(SNAPSHOT_MAGIC) :]).decode("utf-8")
        return raw.decode("utf-8")
    return str(payload)


def snapshot_from_storage(payload: object, relative_path: str) -> ParsedFile:
    return snapshot_from_json(snapshot_text(payload), relative_path)


def snapshot_from_json(raw: str, relative_path: str) -> ParsedFile:
    data = json.loads(raw)
    if data.get("snapshot_format") != SNAPSHOT_FORMAT:
        raise StaleSnapshotError(f"snapshot format {data.get('snapshot_format')!r} is outdated")
    return ParsedFile(
        relative_path=relative_path,
        module_name=data.get("module_name"),
        entities=tuple(_entity(item) for item in data.get("entities", ())),
        imports=tuple(_import(item) for item in data.get("imports", ())),
        parse_status=str(data.get("parse_status", "ok")),
        parse_error=data.get("parse_error"),
        relations=tuple(_relation(item) for item in data.get("relations", ())),
        commands=tuple((str(name), int(index)) for name, index in data.get("commands", ())),
    )


def _span(item: dict[str, Any]) -> SourceSpan:
    return SourceSpan(
        int(item["start_line"]),
        int(item["start_column"]),
        int(item["end_line"]),
        int(item["end_column"]),
    )


def _entity(item: dict[str, Any]) -> ParsedEntity:
    return ParsedEntity(
        str(item["kind"]),
        str(item["name"]),
        str(item["qualified_name"]),
        item.get("parent_index"),
        _span(item["span"]),
        bool(item.get("is_async", False)),
        item.get("arity"),
        item.get("required_arity"),
    )


def _import(item: dict[str, Any]) -> ParsedImport:
    return ParsedImport(
        str(item["module"]),
        item.get("imported_name"),
        item.get("alias"),
        bool(item.get("is_from", False)),
        int(item.get("level", 0)),
        _span(item["span"]),
        _span(item["name_span"]) if item.get("name_span") else None,
    )


def _relation(item: dict[str, Any]) -> ParsedRelation:
    return ParsedRelation(
        str(item["kind"]),
        int(item["source_index"]),
        str(item["target_name"]),
        _span(item["span"]),
        item.get("resolved_index"),
        item.get("import_index"),
        item.get("call_name"),
        bool(item.get("via_attribute", False)),
    )


def collect_facts(root: Path, paths: list[Path]) -> dict[str, FileFacts]:
    facts: dict[str, FileFacts] = {}
    for path in paths:
        rel = path.relative_to(root).as_posix()
        try:
            stat = path.stat()
            data = path.read_bytes()
            facts[rel] = FileFacts(rel, len(data), int(stat.st_mtime_ns), sha256_bytes(data))
        except OSError:
            facts[rel] = FileFacts(rel, 0, 0, "", False)
    return facts


def classify(
    current: dict[str, FileFacts],
    previous: dict[str, tuple[str, int, int]],
) -> ChangeSet:
    changes = ChangeSet()
    current_paths = set(current)
    previous_paths = set(previous)
    changes.new.extend(sorted(current_paths - previous_paths))
    changes.deleted.extend(sorted(previous_paths - current_paths))

    for path in sorted(current_paths & previous_paths):
        old_hash, old_size, _old_mtime = previous[path]
        fact = current[path]
        if old_hash and fact.content_hash == old_hash and old_size == fact.size and fact.readable:
            changes.unchanged.append(path)
        else:
            changes.modified.append(path)

    # Rename detection: unique same-hash+size pair among deleted/new files.
    # Ambiguous hashes (empty files, duplicates) are deliberately left as delete+create.
    deleted_by_hash: dict[tuple[str, int], list[str]] = {}
    for path in changes.deleted:
        old_hash, old_size, _ = previous[path]
        if old_hash and old_size > 0:
            deleted_by_hash.setdefault((old_hash, old_size), []).append(path)
    new_by_hash: dict[tuple[str, int], list[str]] = {}
    for path in changes.new:
        fact = current[path]
        if fact.content_hash and fact.size > 0:
            new_by_hash.setdefault((fact.content_hash, fact.size), []).append(path)

    renamed_pairs: list[tuple[str, str]] = []
    for key, old_paths in deleted_by_hash.items():
        new_paths = new_by_hash.get(key, [])
        if len(old_paths) == 1 and len(new_paths) == 1:
            renamed_pairs.append((old_paths[0], new_paths[0]))
    for old_path, new_path in renamed_pairs:
        changes.renamed.append((old_path, new_path))
        if old_path in changes.deleted:
            changes.deleted.remove(old_path)
        if new_path in changes.new:
            changes.new.remove(new_path)
    return changes


def build_scan_result(
    root: Path,
    current: dict[str, FileFacts],
    changes: ChangeSet,
    snapshots: dict[str, tuple[object, str]],
    *,
    force_parse: bool = False,
) -> tuple[ScanResult, int, list[str]]:
    """Build a ScanResult from cached snapshots for unchanged files."""
    files: list[ScannedFile] = []
    parsed_count = 0
    warnings: list[str] = []

    for path in sorted(current):
        fact = current[path]
        cached = snapshots.get(path)
        parsed: ParsedFile | None = None
        if fact.size > MAX_SOURCE_BYTES:
            # Same rule as the full scan: recorded with its hash, never parsed.
            files.append(
                ScannedFile(
                    relative_path=path,
                    size_bytes=fact.size,
                    content_hash=fact.content_hash,
                    mtime_ns=fact.mtime_ns,
                    parse_status="warning",
                    parse_error=SKIPPED_TOO_LARGE,
                    parsed=None,
                )
            )
            continue
        needs_parse = force_parse or path not in changes.unchanged or cached is None
        if needs_parse:
            try:
                adapter = extractor_for_path(path)
                if adapter is None:
                    continue
                parsed = adapter.extract(path, (root / path).read_bytes())
            except Exception as exc:  # adapter failure must not abort the whole scan
                parsed = ParsedFile(
                    path, None, (), (), "error", f"extractor failure: {type(exc).__name__}: {exc}"
                )
            parsed_count += 1
        else:
            try:
                parsed = snapshot_from_storage(cached[0] if cached is not None else "", path)
            except (ValueError, KeyError, TypeError) as exc:
                if not isinstance(exc, StaleSnapshotError):
                    warnings.append(f"cache for {path} is invalid ({exc}); reparsing")
                # Reparse fallback must be guarded too: a missing/broken
                # extractor here (e.g. in a frozen build) must degrade this
                # one file to a parse error, never abort the whole scan.
                try:
                    adapter = extractor_for_path(path)
                    if adapter is not None:
                        parsed = adapter.extract(path, (root / path).read_bytes())
                        parsed_count += 1
                except Exception as reparse_exc:
                    parsed = ParsedFile(
                        path,
                        None,
                        (),
                        (),
                        "error",
                        f"extractor failure: {type(reparse_exc).__name__}: {reparse_exc}",
                    )
                    parsed_count += 1
                    warnings.append(f"reparsing {path} after invalid cache failed: {reparse_exc}")
        if parsed is None:
            continue
        files.append(
            ScannedFile(
                relative_path=path,
                size_bytes=fact.size,
                content_hash=fact.content_hash,
                mtime_ns=fact.mtime_ns,
                parse_status=parsed.parse_status,
                parse_error=parsed.parse_error,
                parsed=parsed,
            )
        )
    return ScanResult(tuple(files), tuple(warnings), utc_now_iso()), parsed_count, warnings
