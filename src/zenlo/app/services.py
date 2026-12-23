"""Application services shared by the CLI and any future desktop client."""

from __future__ import annotations

import ast
import json
import re
import sqlite3
import threading
import time
from collections import defaultdict, deque
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from zenlo.app.context import ProjectContext
from zenlo.app.memory_services import (
    memory_decisions,
    memory_linked_code,
    memory_linked_memory,
    memory_list,
    memory_requirements,
    memory_suggest,
    memory_tasks,
)
from zenlo.core.export.html_exporter import ExportResult, export_html
from zenlo.core.graph.architecture import (
    DEPENDENCY_EDGE_KINDS as IMPACT_EDGE_KINDS,
)
from zenlo.core.graph.architecture import analyze as analyze_architecture
from zenlo.core.graph.models import (
    EntityRecord,
    FileRecord,
    ImportRecord,
    Neighborhood,
    NodeDetails,
    link_from_metadata,
)
from zenlo.core.graph.writer import GraphWriter, WriteResult
from zenlo.core.indexing.incremental import (
    ChangeSet,
    build_scan_result,
    classify,
    collect_facts,
)
from zenlo.core.indexing.scanner import (
    ScanOptions,
    ScanResult,
    discover_python_files,
)
from zenlo.core.indexing.scanner import (
    scan_project as scan_source_tree,
)
from zenlo.core.memory.store import MemoryStore
from zenlo.foundation.config import PRODUCT_LIMIT_BYTES
from zenlo.foundation.errors import (
    DatabaseError,
    ExportError,
    QueryError,
    StorageBudgetExceeded,
    ZenloError,
)
from zenlo.foundation.hashing import utc_now_iso
from zenlo.foundation.paths import is_within
from zenlo.foundation.redaction import redact


@dataclass(frozen=True, slots=True)
class ScanSummary:
    run_id: int
    files: int
    entities: int
    imports: int
    nodes: int
    edges: int
    unresolved_imports: int
    duration_ms: int
    warnings: tuple[str, ...]
    storage_used_bytes: int
    storage_limit_bytes: int
    incremental: bool = False
    parsed_files: int = 0
    changes: dict[str, object] = field(default_factory=dict)


def scan_project(
    context: ProjectContext,
    *,
    options: ScanOptions | None = None,
    full: bool = False,
) -> ScanSummary:
    """Scan source and replace the graph atomically.

    With ``full=False`` (default), a previous valid index is reused: unchanged
    files are restored from cached parse snapshots and only changed files are
    reparsed. ``full=True`` forces a clean full scan. Both paths use the same
    writer and produce equivalent graphs.
    """
    scan_options = options or ScanOptions(
        include_extensions=context.config.include_extensions,
        exclude_dirs=context.config.exclude_dirs,
        exclude_paths=context.config.exclude_paths,
    )
    started_at = utc_now_iso()
    clock = time.perf_counter()
    cursor = context.database.connection.execute(
        "INSERT INTO indexing_runs (started_at, status) VALUES (?, 'running')",
        (started_at,),
    )
    if cursor.lastrowid is None:
        raise DatabaseError("could not create an indexing run record")
    run_id = int(cursor.lastrowid)
    draft_warnings: list[str] = []

    try:
        changes = ChangeSet()
        parsed_count = 0
        incremental = False
        previous: dict[str, tuple[str, int, int]] = {}
        snapshots: dict[str, tuple[object, str]] = {}
        if not full:
            rows = context.database.query(
                "SELECT path, content_hash, size_bytes, mtime_ns, parse_error FROM files"
            )
            # Size-skipped files have no snapshot by design; re-reading them on
            # every scan would be the only alternative, so they stay unchanged.
            skipped_paths = {
                str(row["path"])
                for row in rows
                if str(row["parse_error"] or "").startswith("skipped: larger than")
            }
            previous = {
                str(row["path"]): (
                    str(row["content_hash"]),
                    int(row["size_bytes"]),
                    int(row["mtime_ns"]),
                )
                for row in rows
            }
            cache_rows = context.database.query(
                "SELECT f.path AS path, s.payload_json AS payload, s.content_hash AS hash "
                "FROM file_snapshots s JOIN files f ON f.id = s.file_id"
            )
            snapshots = {str(row["path"]): (row["payload"], str(row["hash"])) for row in cache_rows}
            # A missing or hash-stale snapshot (e.g. a file that failed to parse
            # last time) must not disable incremental scanning project-wide:
            # only that file is re-parsed, the rest are reused, and the files
            # involved are named in a warning.
            for stale_path in [
                path
                for path, (_payload, snap_hash) in snapshots.items()
                if path in previous and snap_hash != previous[path][0]
            ]:
                del snapshots[stale_path]
            if previous:
                discovered = discover_python_files(context.root, scan_options)
                current = collect_facts(context.root, discovered)
                changes = classify(current, previous)
                touched = {*changes.modified, *changes.new, *changes.deleted}
                if any(
                    path.endswith(".json")
                    and ("tsconfig" in Path(path).name or "jsconfig" in Path(path).name)
                    for path in touched
                ):
                    # Path aliases come from tsconfig/jsconfig: a changed one can
                    # re-resolve imports anywhere, so an incremental scan is not safe.
                    full = True
                    changes.reason = "tsconfig/jsconfig changed"
                missing = sorted(
                    path
                    for path in changes.unchanged
                    if path not in snapshots and path not in skipped_paths
                )
                if missing:
                    moves = set(missing)
                    changes.unchanged = [p for p in changes.unchanged if p not in moves]
                    changes.modified = sorted([*changes.modified, *missing])
                scan_result, parsed_count, cache_warnings = build_scan_result(
                    context.root, current, changes, snapshots
                )
                if missing:
                    shown = ", ".join(missing[:8])
                    extra = f" and {len(missing) - 8} more" if len(missing) > 8 else ""
                    cache_warnings = [
                        *cache_warnings,
                        f"reparsing {len(missing)} file(s) without a usable snapshot: "
                        f"{shown}{extra}",
                    ]
                if not full:
                    changes.reason = "incremental"
                    incremental = True
                    scan_result = ScanResult(
                        scan_result.files,
                        tuple(scan_result.warnings) + tuple(cache_warnings),
                        scan_result.started_at,
                        scan_result.duration_ms,
                    )
        if not incremental:
            changes.reason = "full scan requested" if full else "no valid previous index"
            scan_result = scan_source_tree(context.root, scan_options)
            parsed_count = len(scan_result.files)

        context.database.try_checkpoint()
        with context.storage.reserve(context.storage.wal_reserve_bytes, "store scan snapshot"):
            ceiling = context.storage.database_ceiling()
            if context.storage.database_bytes() > ceiling:
                raise StorageBudgetExceeded(
                    requested=0,
                    available=0,
                    message=(
                        "the database already exceeds the WAL-safe storage ceiling "
                        f"({ceiling} bytes); free space before scanning"
                    ),
                )
            context.database.set_database_ceiling(ceiling)
            write_result: WriteResult = GraphWriter(
                context.database, root=context.root
            ).replace_snapshot(
                scan_result,
                run_id=run_id,
                budget_check=lambda: context.storage.check_budget("store scan snapshot"),
            )
            context.database.try_checkpoint()
        context.storage.check_budget("scan")
        # Keep project memory alive: TODO/FIXME markers become INFERRED,
        # unapproved draft tasks (idempotent - rescanning never duplicates).
        # A failure here must not fail the scan itself.
        try:
            drafted = memory_suggest(context, add=True)
        except ZenloError as exc:
            draft_warnings.append(f"memory drafts skipped: {exc}")
        else:
            if drafted["created"]:
                draft_warnings.append(
                    f"{len(drafted['created'])} memory draft(s) created from TODO markers"
                )
        # Run history must not grow forever: keep only the latest 100 runs.
        with suppress(sqlite3.Error):
            context.database.connection.execute(
                "DELETE FROM indexing_runs WHERE id NOT IN "
                "(SELECT id FROM indexing_runs ORDER BY id DESC LIMIT 100)"
            )
    except BaseException as exc:
        with suppress(sqlite3.Error):
            context.database.connection.execute(
                "UPDATE indexing_runs SET status = 'failed', finished_at = ?, error = ? "
                "WHERE id = ?",
                (utc_now_iso(), f"{type(exc).__name__}: {exc}", run_id),
            )
        raise

    duration_ms = int((time.perf_counter() - clock) * 1000)
    summary = context.storage.summary()
    return ScanSummary(
        run_id=run_id,
        files=write_result.files,
        entities=write_result.entities,
        imports=write_result.imports,
        nodes=write_result.nodes,
        edges=write_result.edges,
        unresolved_imports=write_result.unresolved_imports,
        duration_ms=duration_ms,
        warnings=write_result.warnings + scan_result.warnings + tuple(draft_warnings),
        storage_used_bytes=int(summary["used_bytes"]),
        storage_limit_bytes=int(summary["limit_bytes"]),
        incremental=incremental,
        parsed_files=parsed_count,
        changes=changes.as_dict(),
    )


def _stat_signature(context: ProjectContext, options: ScanOptions) -> dict[str, tuple[int, int]]:
    """(size, mtime_ns) per discovered file — cheap poll without hashing."""
    signature: dict[str, tuple[int, int]] = {}
    for path in discover_python_files(context.root, options):
        try:
            stat = path.stat()
        except OSError:
            continue
        signature[path.relative_to(context.root).as_posix()] = (
            int(stat.st_size),
            int(stat.st_mtime_ns),
        )
    return signature


def _indexed_signature(context: ProjectContext) -> dict[str, tuple[int, int]]:
    rows = context.database.query("SELECT path, size_bytes, mtime_ns FROM files")
    return {str(row["path"]): (int(row["size_bytes"]), int(row["mtime_ns"])) for row in rows}


def _indexed_hashes(context: ProjectContext) -> dict[str, str]:
    rows = context.database.query("SELECT path, content_hash FROM files")
    return {str(row["path"]): str(row["content_hash"]) for row in rows}


def watch_project(
    context: ProjectContext,
    *,
    options: ScanOptions | None = None,
    interval_seconds: float = 2.0,
    stop_event: threading.Event | None = None,
    max_cycles: int | None = None,
    on_scan: Any = None,
    deep_every_cycles: int = 30,
) -> dict[str, Any]:
    """Watch a project and rescan incrementally whenever its files change.

    Stdlib polling (D-051): every tick compares the (size, mtime) signature of
    discovered files with the indexed baseline — no file contents are hashed
    while nothing changed. Every `deep_every_cycles` ticks a deep check also
    compares content hashes, which catches edits that preserve both size and
    mtime (e.g. a same-length edit with timestamps restored) within
    `deep_every_cycles * interval_seconds`. A detected change runs the normal
    incremental `scan_project` (its hash classification decides what really
    changed). An unindexed project is scanned once up front. Returns
    cycle/scan counts; runs until `stop_event` is set, `max_cycles` polls are
    done, or (with neither) the caller interrupts — the CLI catches it.
    """
    scan_options = options or ScanOptions(
        include_extensions=context.config.include_extensions,
        exclude_dirs=context.config.exclude_dirs,
        exclude_paths=context.config.exclude_paths,
    )
    interval = max(0.05, float(interval_seconds))
    deep_every = max(1, int(deep_every_cycles))
    scans = 0
    if not _indexed_signature(context):
        summary = scan_project(context, options=scan_options)
        scans += 1
        if on_scan is not None:
            on_scan(summary)
    baseline = _indexed_signature(context)
    deep_baseline = _indexed_hashes(context)
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        if stop_event is not None and stop_event.is_set():
            break
        cycles += 1
        changed = _stat_signature(context, scan_options) != baseline
        if not changed and cycles % deep_every == 0:
            discovered = discover_python_files(context.root, scan_options)
            facts = collect_facts(context.root, discovered)
            disk_hashes = {path: fact.content_hash for path, fact in facts.items() if fact.readable}
            changed = disk_hashes != deep_baseline
        if changed:
            summary = scan_project(context, options=scan_options)
            scans += 1
            baseline = _indexed_signature(context)
            deep_baseline = _indexed_hashes(context)
            if on_scan is not None:
                on_scan(summary)
        if stop_event is not None:
            if stop_event.wait(interval):
                break
        else:
            time.sleep(interval)
    return {"cycles": cycles, "scans": scans}


def _change_set(context: ProjectContext) -> tuple[dict[str, tuple], ChangeSet, bool]:
    """Compare the indexed files with what is on disk now (read-only)."""
    rows = context.database.query("SELECT path, content_hash, size_bytes, mtime_ns FROM files")
    previous = {
        str(row["path"]): (str(row["content_hash"]), int(row["size_bytes"]), int(row["mtime_ns"]))
        for row in rows
    }
    cache_rows = context.database.query(
        "SELECT f.path AS path FROM file_snapshots s JOIN files f ON f.id = s.file_id"
    )
    cached = {str(row["path"]) for row in cache_rows}
    if not previous:
        return {}, ChangeSet(reason="not indexed"), False
    options = ScanOptions(
        include_extensions=context.config.include_extensions,
        exclude_dirs=context.config.exclude_dirs,
        exclude_paths=context.config.exclude_paths,
    )
    current = collect_facts(context.root, discover_python_files(context.root, options))
    changes = classify(current, previous)
    complete = set(previous) <= cached
    if not complete:
        changes.reason = "incomplete snapshot cache"
    return previous, changes, complete


def _index_state(context: ProjectContext) -> dict[str, Any]:
    previous, changes, complete = _change_set(context)
    if not previous:
        return {"indexed": False, "up_to_date": False, "changes": {}, "reason": "not indexed"}
    return {
        "indexed": True,
        "snapshot_complete": complete,
        # A file without a cached snapshot only means the next scan re-parses
        # it; the stored map is still current while file contents match.
        "up_to_date": changes.changed_count == 0,
        "changes": changes.as_dict(),
    }


def project_status(context: ProjectContext) -> dict[str, Any]:
    project = context.database.get_project()
    storage = context.storage.summary()
    files = context.storage.file_usage()
    stats = context.reader.stats()
    last_run = context.database.last_indexing_run()
    warnings = context.database.get_metadata("last_scan_warnings")
    return {
        "project": project,
        "root": str(context.root),
        "storage": storage,
        "database_file_bytes": files.get("zenlo.db", 0),
        "wal_bytes": files.get("zenlo.db-wal", 0),
        "shm_bytes": files.get("zenlo.db-shm", 0),
        "schema": context.database.schema_info(),
        "stats": stats,
        "last_run": last_run,
        "last_scan_warnings": warnings,
        "index": _index_state(context),
        "memory": MemoryStore(context.database.connection).stats(),
        "integrity": context.database.quick_check(),
        "product_limit_bytes": PRODUCT_LIMIT_BYTES,
    }


def query_files(context: ProjectContext, *, pattern: str | None = None) -> tuple[FileRecord, ...]:
    return context.reader.files(pattern=pattern)


def query_classes(
    context: ProjectContext, *, pattern: str | None = None, file_path: str | None = None
) -> tuple[EntityRecord, ...]:
    return context.reader.classes(pattern=pattern, file_path=file_path)


def query_functions(
    context: ProjectContext, *, pattern: str | None = None, file_path: str | None = None
) -> tuple[EntityRecord, ...]:
    return context.reader.functions(pattern=pattern, file_path=file_path)


def query_imports(
    context: ProjectContext, *, file_path: str | None = None, module: str | None = None
) -> tuple[ImportRecord, ...]:
    return context.reader.imports(file_path=file_path, module=module)


def resolve_node_id(context: ProjectContext, value: str) -> str:
    """Resolve an exact public id, or a plain symbol/file name, to one node id.

    Exact ids always win. A plain name must match exactly one node (by symbol
    simple name, file path, or node label); ambiguity is reported with the
    candidates instead of guessing, so a wrong answer is never silently
    returned for a name shared by several nodes.
    """
    text = str(value or "").strip()
    if not text:
        raise QueryError("missing required argument: id")
    try:
        return context.reader.get_node(text).public_id
    except QueryError:
        pass
    candidates: list[str] = []

    def add(candidate: str) -> None:
        if candidate not in candidates:
            candidates.append(candidate)

    if "/" in text and not text.startswith(("file:", "sym:", "module:")):
        with suppress(QueryError):
            add(context.reader.get_node(f"file:{text}").public_id)
    simple = text.rsplit(".", 1)[-1] if "/" not in text else text
    for row in context.reader.symbols(simple, limit=50):
        if str(row.get("name")) == simple:
            add(str(row["public_id"]))
    if not candidates:
        for hit in query_search(context, text, limit=20, enrich=False):
            pid = str(hit.get("public_id") or "")
            title = str(hit.get("title") or "")
            if title == text or pid == text or pid.endswith(f"#{text}") or pid == f"file:{text}":
                add(pid)
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        shown = []
        for candidate in candidates[:5]:
            with suppress(QueryError):
                node = context.reader.get_node(candidate)
                shown.append(
                    f"{candidate} ({node.file_path}:{node.start_line})"
                    if node.file_path
                    else candidate
                )
        raise QueryError(
            f"ambiguous name {text!r}: matches {len(candidates)} nodes "
            f"({', '.join(shown) or ', '.join(candidates[:5])}); use an exact id"
        )
    raise QueryError(f"graph node not found: {text}")


def query_node(context: ProjectContext, public_id: str) -> NodeDetails:
    return context.reader.node_details(resolve_node_id(context, public_id))


def query_neighbors(
    context: ProjectContext,
    public_id: str,
    *,
    depth: int = 1,
    edge_kinds: tuple[str, ...] | None = None,
) -> Neighborhood:
    return context.reader.neighbors(
        resolve_node_id(context, public_id), depth=depth, edge_kinds=edge_kinds
    )


def export_visualization(
    context: ProjectContext,
    output: str | Path | None = None,
    *,
    focus: str | None = None,
    depth: int = 2,
) -> ExportResult:
    """Export the graph as HTML inside ``.zenlo/exports``.

    ``output`` may be a plain filename, a project-relative path, or an absolute
    path. It must resolve inside ``.zenlo/exports`` so an export can never
    overwrite the database or configuration.
    """
    exports_rel = "exports"
    if output is None:
        relative = f"{exports_rel}/{context.config.export_filename}"
    else:
        candidate = Path(output).expanduser()
        if candidate.is_absolute():
            absolute = candidate.resolve(strict=False)
        elif candidate.parent == Path("."):
            # A bare filename means "inside the exports directory".
            absolute = (context.zenlo_dir / exports_rel / candidate).resolve(strict=False)
        else:
            absolute = (context.root / candidate).resolve(strict=False)
        if not is_within(absolute, context.zenlo_dir / exports_rel) or absolute == (
            context.zenlo_dir / exports_rel
        ):
            raise ExportError(
                "export output must be inside .zenlo/exports/ so the storage budget "
                "and database remain protected"
            )
        relative = absolute.relative_to(context.zenlo_dir).as_posix()
        if not relative.lower().endswith(".html"):
            raise ExportError("export output must end with .html")

    focus_id = resolve_node_id(context, focus) if focus else None
    result = export_html(
        context.database,
        context.storage,
        relative,
        project_name=context.config.name,
        focus_id=focus_id,
        depth=max(0, min(6, int(depth))),
    )
    context.storage.check_budget("export visualization")
    return result


def _docstrings_by_line(source: str) -> dict[int, str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found: dict[int, str] = {}
    for item in ast.walk(tree):
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(item)
            if doc:
                found[item.lineno] = redact(doc.strip().splitlines()[0])[:200]
    return found


def query_search(
    context: ProjectContext,
    text: str,
    *,
    limit: int = 50,
    offset: int = 0,
    enrich: bool = True,
):
    """Full-text search; hits gain file, signature, docstring and a snippet.

    Enrichment reads each hit's source file once (confined to the project root)
    and is skipped entirely when only ids are needed.
    """
    hits = context.reader.fulltext_search(text, limit=limit, offset=offset)
    if not enrich or not hits:
        return hits
    root = context.root.resolve()
    file_cache: dict[str, list[str]] = {}
    doc_cache: dict[str, dict[int, str]] = {}
    enriched: list[dict] = []
    for hit in hits:
        item = dict(hit)
        path = item.get("file")
        line = item.get("start_line")
        item["signature"] = ""
        item["docstring"] = None
        item["snippet"] = ""
        item["is_test"] = _looks_like_test(path)
        if path and line:
            lines = file_cache.get(path)
            if lines is None:
                source_path = (root / str(path)).resolve()
                if is_within(source_path, root) and source_path.is_file():
                    lines = source_path.read_text(encoding="utf-8", errors="replace").splitlines()
                else:
                    lines = []
                file_cache[path] = lines
            if lines and 0 < int(line) <= len(lines):
                start = int(line) - 1
                item["signature"] = redact(lines[start].strip())[:200]
                item["snippet"] = redact(
                    "\n".join(row.strip() for row in lines[start : start + 3])
                )[:400]
                if str(path).endswith((".py", ".pyi")):
                    docs = doc_cache.get(path)
                    if docs is None:
                        docs = _docstrings_by_line("\n".join(lines))
                        doc_cache[path] = docs
                    item["docstring"] = docs.get(int(line))
        enriched.append(item)
    return tuple(enriched)


def query_symbols(
    context: ProjectContext,
    name: str | None = None,
    *,
    kind: str | None = None,
    language: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    return context.reader.symbols(name, kind=kind, language=language, limit=limit, offset=offset)


def query_files_by_language(
    context: ProjectContext,
    *,
    language: str | None = None,
    extension: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    return context.reader.files_by(
        language=language, extension=extension, limit=limit, offset=offset
    )


def query_importers(context: ProjectContext, path: str, *, limit: int = 100):
    return context.reader.importers(path, limit=limit)


def query_unresolved_imports(context: ProjectContext, *, limit: int = 100, offset: int = 0):
    return context.reader.unresolved_imports(limit=limit, offset=offset)


def query_relations(
    context: ProjectContext,
    kind: str,
    *,
    name: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    return context.reader.relations(kind, name=name, limit=limit, offset=offset)


def query_connected(context: ProjectContext, public_id: str, *, limit: int = 100):
    return context.reader.connected(resolve_node_id(context, public_id), limit=limit)


def query_tests(context):
    return context.reader.test_files()


def _relation_side(context, kind: str, name: str, side: str, limit: int = 100):
    # Filter in SQL (not after fetching the first N rows) so every match is found.
    return context.reader.relations(kind, name=name, side=side, limit=limit)


_LINK_RANK = {"same-file": 0, "import-matched": 1, "name-matched": 2, "unresolved": 3}


def _rows_with_link(rows) -> tuple[dict[str, Any], ...]:
    """Replace the numeric edge confidence with how the link was found."""
    converted: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item.pop("confidence", None)
        try:
            metadata = json.loads(item.get("metadata_json") or "{}")
        except (TypeError, ValueError):
            metadata = {}
        link = link_from_metadata(metadata)
        if link is not None:
            item["link"] = link
        converted.append(item)
    return tuple(converted)


def query_callers(context, name: str, *, limit: int = 100):
    return _rows_with_link(_relation_side(context, "calls", name, "target", limit))


def query_callees(context, name: str, *, limit: int = 100):
    return _rows_with_link(_relation_side(context, "calls", name, "source", limit))


def query_subclasses(context, name: str, *, limit: int = 100):
    return _relation_side(context, "inherits", name, "target", limit)


def query_superclasses(context, name: str, *, limit: int = 100):
    return _relation_side(context, "inherits", name, "source", limit)


# ---------------------------------------------------------------------------
# AI-facing read surface: exact code, impact, freshness and task brief
# ---------------------------------------------------------------------------

_BRIEF_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "when",
        "what",
        "where",
        "which",
        "how",
        "does",
        "should",
        "need",
        "needs",
        "want",
        "wants",
        "make",
        "made",
        "change",
        "changes",
        "update",
        "updates",
        "fix",
        "fixes",
        "add",
        "adds",
        "please",
        "can",
        "could",
        "would",
        "will",
        "i",
        "we",
        "you",
        "it",
        "its",
        "is",
        "are",
        "be",
        "been",
        "being",
        "to",
        "of",
        "in",
        "on",
        "at",
        "as",
        "by",
        "or",
        "if",
        "then",
        "than",
        "so",
        "not",
        "no",
        "yes",
        "all",
        "any",
        "some",
        "use",
        "used",
        "using",
        "about",
        "like",
        "just",
        "also",
        "there",
        "here",
        "only",
        "very",
        "really",
        "per",
        "via",
        "thing",
        "things",
        "stuff",
        "code",
        "file",
        "files",
        "way",
        "ways",
        "something",
        "anything",
        "everything",
    }
)


def _stem(word: str) -> str:
    """Light suffix stemming so 'opened' finds 'open' (deliberately simple)."""
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        base = word[:-3]
        return base[:-1] if base[-1:] == base[-2:-1] and len(base) > 3 else base
    if len(word) > 4 and word.endswith("ed"):
        base = word[:-2]
        return base[:-1] if base[-1:] == base[-2:-1] and len(base) > 3 else base
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


_IDENTIFIER_TOKEN = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def _identifier_words(name: str) -> list[str]:
    """Split ``camelCase``, ``snake_case`` and dotted names into lower-case words."""
    words: list[str] = []
    for part in re.split(r"[^A-Za-z0-9]+", name or ""):
        for token in _IDENTIFIER_TOKEN.findall(part):
            token = token.lower()
            if token not in words:
                words.append(token)
    return words


# Small local synonym table: no AI model, no network. A task word in a group
# also matches an identifier or note using any other member of that group.
_BRIEF_SYNONYMS = (
    frozenset({"login", "signin", "sign", "auth", "authenticate"}),
    frozenset({"delete", "remove"}),
    frozenset({"config", "configuration", "settings"}),
)


def _brief_synonyms(word: str) -> set[str]:
    return {member for group in _BRIEF_SYNONYMS if word in group for member in group}


def _brief_terms(task: str) -> list[str]:
    terms: list[str] = []
    for word in re.split(r"[^a-z0-9_]+", (task or "").lower()):
        if len(word) <= 2 or word in _BRIEF_STOPWORDS:
            continue
        stemmed = _stem(word)
        if stemmed not in terms:
            terms.append(stemmed)
    return terms[:10]


def _node_brief(node) -> dict[str, Any]:
    lines = (
        f"{node.start_line}-{node.end_line}"
        if node.start_line and node.end_line and node.end_line != node.start_line
        else node.start_line
    )
    return {
        "id": node.public_id,
        "kind": node.kind,
        "label": node.label,
        "file": node.file_path,
        "lines": lines,
    }


def _python_docstring(source: str, start_line: int) -> str | None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for item in ast.walk(tree):
        if (
            isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and item.lineno == start_line
        ):
            return ast.get_docstring(item)
    return None


def read_symbol(
    context: ProjectContext, public_id: str, *, max_lines: int = 200, around: int = 0
) -> dict[str, Any]:
    """Exact source slice for one node: numbered lines, signature, docstring.

    The file is confined to the project root; a span larger than ``max_lines``
    is cut and reported as truncated.
    """
    details = query_node(context, public_id)
    node = details.node
    if not node.file_path or not node.start_line:
        raise QueryError(f"node has no source span to read: {public_id}")
    root = context.root.resolve()
    path = (root / node.file_path).resolve()
    if not is_within(path, root) or not path.is_file():
        raise QueryError(f"source file is not available inside the project: {node.file_path}")
    raw_source = path.read_text(encoding="utf-8", errors="replace")
    source = redact(raw_source)  # best-effort; line numbers are unchanged
    lines = source.splitlines()
    first = max(1, int(node.start_line) - max(0, int(around)))
    last = min(len(lines), int(node.end_line or node.start_line) + max(0, int(around)))
    slice_lines = lines[first - 1 : last]
    truncated = len(slice_lines) > max_lines
    slice_lines = slice_lines[: max(1, int(max_lines))]
    # Cap single lines too: generated/minified files can have one enormous
    # line, which would otherwise defeat the line limit entirely.
    line_cap = 400
    total_cap = 24000
    numbered: list[dict[str, Any]] = []
    used = 0
    for offset, text in enumerate(slice_lines):
        clipped = text if len(text) <= line_cap else text[:line_cap] + " ..."
        if used + len(clipped) > total_cap:
            truncated = True
            break
        numbered.append({"line": first + offset, "text": clipped})
        used += len(clipped)
    signature = next((row["text"].strip() for row in numbered if row["text"].strip()), "")
    raw_docstring = (
        _python_docstring(raw_source, int(node.start_line))
        if node.file_path.endswith((".py", ".pyi"))
        else None
    )
    docstring = redact(raw_docstring) if raw_docstring is not None else None
    result = {
        **_node_brief(node),
        "signature": signature,
        "docstring": docstring,
        "origin": node.origin,
        "verification": node.verification,
        "confidence": node.confidence,
        "lines": numbered,
        "truncated": truncated,
    }
    if source != raw_source:
        result["redacted"] = True
    return result


_MANAGED_ASSISTANT_FILES = frozenset(
    {
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".cursor/rules/zenlo.mdc",
        ".github/copilot-instructions.md",
        ".opencode/commands/zencontrols.md",
        ".claude/commands/zencontrols.md",
    }
)


def _is_managed_assistant_file(path: str | None) -> bool:
    if not path:
        return False
    normalized = str(path).replace("\\", "/")
    return normalized in _MANAGED_ASSISTANT_FILES or normalized.startswith(
        ".opencode/skills/zenlo/"
    )


_TEST_DIRS = frozenset({"tests", "test", "__tests__"})
_TEST_NAME = re.compile(
    r"^test_.+\.py$|_test\.(py|go)$|\.(test|spec)\.(js|jsx|ts|tsx|mjs|cjs)$|(Test|Tests|IT)\.java$"
)


def _looks_like_test(path: str | None) -> bool:
    if not path:
        return False
    parts = path.replace("\\", "/").split("/")
    if any(part.lower() in _TEST_DIRS for part in parts[:-1]):
        return True
    return _TEST_NAME.search(parts[-1]) is not None


def blind_spots(context: ProjectContext) -> dict[str, Any]:
    """What this map cannot see, said plainly with every answer.

    A short list of known limits (never "safe"): a stale map, files that did not
    parse completely, imports that did not resolve inside the project, and the
    classes of code ZENLO does not analyze at all.
    """
    fresh = project_freshness(context)
    rows = context.database.query(
        "SELECT path, parse_status FROM files WHERE parse_status != 'ok' ORDER BY path LIMIT 20"
    )
    return {
        "map_stale": fresh["stale"],
        "incomplete_files": [str(r["path"]) for r in rows],
        "unresolved_imports": len(context.reader.unresolved_imports(limit=500)),
        "never_analyzed": [
            "dynamic imports and reflection",
            "runtime wiring by frameworks",
            "unsupported file types",
        ],
    }


def query_impact(
    context: ProjectContext,
    public_id: str,
    *,
    depth: int = 2,
    limit: int = 100,
    with_blind_spots: bool = True,
) -> dict[str, Any]:
    """What could break if one node changes: transitive dependents + tests + memory.

    Walks incoming real edges (callers, importers, subclasses, symbol references)
    outward from the node. Read-only; every row keeps how its link was found
    (``link``) and the hop distance so the answer is honest about how direct
    each dependency is.
    """
    depth = max(1, min(4, int(depth)))
    limit = max(1, min(500, int(limit)))
    start = query_node(context, public_id).node
    reached: dict[str, int] = {start.public_id: 0}
    rows: list[dict[str, Any]] = []
    frontier = [start.public_id]
    truncated = False
    for hop in range(1, depth + 1):
        nxt: list[str] = []
        for pid in frontier:
            if len(rows) >= limit:
                truncated = True
                break
            try:
                details = context.reader.node_details(pid)
            except QueryError:
                continue
            for edge in details.incoming:
                if edge.kind not in IMPACT_EDGE_KINDS:
                    continue
                source = edge.source_public_id
                if source in reached:
                    continue
                try:
                    source_node = context.reader.get_node(source)
                except QueryError:
                    continue
                reached[source] = hop
                rows.append(
                    {
                        "id": source,
                        "kind": source_node.kind,
                        "label": source_node.label,
                        "file": source_node.file_path,
                        "hop": hop,
                        "via": edge.kind,
                        "line": edge.start_line,
                        "_confidence": edge.confidence,
                        "_link": link_from_metadata(edge.metadata),
                    }
                )
                nxt.append(source)
        frontier = nxt
        if truncated or not frontier:
            break
    rows.sort(key=lambda row: (row["hop"], -row["_confidence"], row["label"] or "", row["id"]))
    for row in rows:
        row.pop("_confidence", None)
        row["link"] = row.pop("_link", None)
    # Function-level callers first-class: an editor needs "these functions call
    # it (file:line, link)", not only a mixed file/function list.
    callers = [row for row in rows if row["via"] == "calls"]
    test_symbols = sorted({row["id"] for row in rows if _looks_like_test(row["file"])})
    tests = sorted({row["file"] for row in rows if _looks_like_test(row["file"])})
    start_tests: list[str] = (
        [start.file_path] if start.file_path and _looks_like_test(start.file_path) else []
    )
    tests = sorted(set(tests) | set(start_tests))
    memory: list[dict[str, Any]] = []
    seen_memory: set[str] = set()
    for node_id in [start.public_id, *(row["id"] for row in rows if row["hop"] == 1)][:12]:
        try:
            linked = memory_linked_memory(context, node_id)
        except QueryError:
            continue
        for item in linked:
            key = str(item.get("public_id"))
            if key not in seen_memory:
                seen_memory.add(key)
                memory.append(item)
    result: dict[str, Any] = {
        "node": _node_brief(start),
        "affected": rows,
        "callers": callers,
        "tests": tests[:50],
        "test_symbols": test_symbols,
        "memory": memory[:10],
        "truncated": truncated,
    }
    if with_blind_spots:
        result["blind_spots"] = blind_spots(context)
    return result


def project_freshness(context: ProjectContext) -> dict[str, Any]:
    """Is the stored map current with the files on disk? (read-only)"""
    last = context.database.query("SELECT * FROM indexing_runs ORDER BY id DESC LIMIT 1")
    run = dict(last[0]) if last else None
    state = _index_state(context)
    changes = state.get("changes") or {}
    return {
        "last_scan": (
            {
                "started_at": run.get("started_at"),
                "finished_at": run.get("finished_at"),
                "status": run.get("status"),
                "nodes_written": run.get("nodes_written"),
                "edges_written": run.get("edges_written"),
            }
            if run
            else None
        ),
        "indexed": state.get("indexed", False),
        "up_to_date": state.get("up_to_date", False),
        "stale": not state.get("up_to_date", False),
        "changes": changes,
        "hint": (
            "Run `zenlo scan <project>` before trusting answers about edited files."
            if not state.get("up_to_date", False)
            else "The map matches the files on disk."
        ),
    }


def query_hotspots(context: ProjectContext, *, limit: int = 15) -> tuple[dict[str, Any], ...]:
    """Most depended-on nodes in THIS project, ranked by fan-in and test coverage.

    Only internal nodes are ranked (external library modules such as
    ``module:pytest`` have no project file and cannot be edited, so they are
    excluded). Score combines fan-in and missing tests:
    ``fan_in * (1.5 if no test file imports its file else 1.0)``. Git churn is
    deliberately not used: the runtime must not shell out to external tools
    (enforced by the independence tests). Read-only.
    """
    limit = max(1, min(100, int(limit)))
    kinds = tuple(sorted(IMPACT_EDGE_KINDS))
    placeholders = ",".join("?" for _ in kinds)
    fetch = min(500, max(limit * 4, 50))
    rows = context.database.query(
        "SELECT t.public_id AS id, t.kind AS kind, t.label AS label, "
        "f.path AS file_path, COUNT(e.id) AS fan_in "
        "FROM graph_edges e JOIN graph_nodes t ON t.id = e.target_node_id "
        "JOIN files f ON f.id = t.file_id "
        f"WHERE e.kind IN ({placeholders}) "
        "GROUP BY t.id ORDER BY fan_in DESC, t.public_id LIMIT ?",
        (*kinds, fetch),
    )
    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        path = item.pop("file_path", None)
        if not path:
            continue
        try:
            importers = query_importers(context, str(path), limit=50)
        except QueryError:
            importers = ()
        has_test = any(_looks_like_test(str(entry.get("path", ""))) for entry in importers)
        fan_in = int(item.get("fan_in") or 0)
        item["file"] = path
        item["has_test"] = has_test
        item["score"] = round(fan_in * (1.0 if has_test else 1.5), 2)
        item["risk"] = "no test detected" if not has_test else "covered"
        results.append(item)
    results.sort(key=lambda item: (-float(item["score"]), -int(item["fan_in"]), str(item["id"])))
    return tuple(results[:limit])


# ---------------------------------------------------------------------------
# Architecture: overview/report, checks, path and trace
# ---------------------------------------------------------------------------


def _architecture_data(
    context: ProjectContext, layers: tuple[str, ...] | None = None
) -> dict[str, Any]:
    return analyze_architecture(
        context.reader.all_nodes(), context.reader.all_edges(), layers=layers
    )


def architecture_overview(
    context: ProjectContext, *, subsystem_limit: int = 12, hub_limit: int = 10
) -> dict[str, Any]:
    """Deterministic architecture gist: subsystems, direction, entries, hubs.

    Every row is derived from stored nodes/edges (samples and examples are real
    public ids); nothing is inferred beyond what the graph records.
    """
    data = _architecture_data(context)
    direction: dict[tuple[str, str], dict[str, Any]] = {}
    for row in data["dependencies"]:
        source = data["file_subsystems"].get(str(row["source"]))
        target = data["file_subsystems"].get(str(row["target"]))
        if not source or not target or source == target:
            continue
        entry = direction.setdefault(
            (source, target),
            {"from": source, "to": target, "edges": 0, "kinds": set(), "example": row["example"]},
        )
        entry["edges"] += int(row["edges"])
        entry["kinds"].update(row["kinds"])
    by_subsystem: dict[str, list[str]] = {}
    for path, name in data["file_subsystems"].items():
        by_subsystem.setdefault(name, []).append(path)
    subsystems = [
        {
            "name": name,
            "files": len(paths),
            "sample_files": sorted(paths)[:3],
            "depends_on": sorted({target for (source, target) in direction if source == name}),
            "depended_on_by": sorted({source for (source, target) in direction if target == name}),
        }
        for name, paths in by_subsystem.items()
    ]
    subsystems.sort(key=lambda item: (-int(item["files"]), str(item["name"])))
    rows = [
        {**entry, "kinds": tuple(sorted(entry["kinds"]))}
        for _key, entry in sorted(direction.items(), key=lambda pair: (-pair[1]["edges"], pair[0]))
    ]
    state = _index_state(context)
    run = context.database.last_indexing_run()
    return {
        "project": context.config.name,
        "indexed": bool(state.get("indexed")),
        "up_to_date": bool(state.get("up_to_date")),
        "last_scan": str(run["finished_at"]) if run and run.get("finished_at") else None,
        "files": data["files"],
        "dependency_edges": data["dependency_edges"],
        "subsystem_prefix": data["subsystem_prefix"],
        "subsystems": subsystems[: max(1, int(subsystem_limit))],
        "direction": rows[:20],
        "entry_points": list(data["entry_points"]),
        "central": list(data["god_nodes"])[: max(1, int(hub_limit))],
        "cycles": [list(group) for group in data["cycles"]],
        "bidirectional": [list(pair) for pair in data["bidirectional"]],
        "truncated": len(subsystems) > subsystem_limit or len(rows) > 20,
    }


def architecture_markdown(overview: dict[str, Any]) -> str:
    """Render an architecture overview as a self-contained Markdown report."""
    lines = [
        f"# PROJECT REPORT - {overview['project']}",
        "",
        "Derived from the stored ZENLO graph. Every row cites stored nodes/edges "
        "(samples and examples are real public ids); nothing is guessed.",
        "",
        "## At a glance",
        "",
        f"- Files with dependencies: {overview['files']}",
        f"- Dependency edges: {overview['dependency_edges']}",
        f"- Subsystem prefix: `{overview['subsystem_prefix'] or '(none)'}`",
        f"- Last scan: {overview['last_scan'] or 'never'} "
        f"({'current' if overview['up_to_date'] else 'stale - rescan before trusting'})",
        "",
        "## Subsystems",
        "",
        "| Subsystem | Files | Depends on | Depended on by | Sample files |",
        "|---|---|---|---|---|",
    ]
    for item in overview["subsystems"]:
        lines.append(
            f"| {item['name']} | {item['files']} | "
            f"{', '.join(item['depends_on']) or '-'} | "
            f"{', '.join(item['depended_on_by']) or '-'} | "
            f"{'<br>'.join(item['sample_files'])} |"
        )
    lines += ["", "## Direction of dependencies", ""]
    if overview["direction"]:
        for item in overview["direction"]:
            lines.append(
                f"- `{item['from']} -> {item['to']}`: {item['edges']} edge(s) "
                f"({', '.join(item['kinds'])}); e.g. `{item['example']}`"
            )
    else:
        lines.append("- No cross-subsystem dependencies were recorded.")
    lines += ["", "## Entry points (nothing imports them)", ""]
    lines += [
        f"- `{item['file']}` ({item['outgoing']} outgoing dependency edge(s))"
        for item in overview["entry_points"]
    ] or ["- None detected."]
    lines += ["", "## Central nodes (god nodes)", ""]
    lines += [
        f"- `{item['id']}` ({item['kind']}, degree {item['degree']})"
        for item in overview["central"]
    ] or ["- None detected."]
    lines += ["", "## Warnings", ""]
    lines.append(f"- Import cycles: {len(overview['cycles'])}")
    for group in overview["cycles"][:10]:
        lines.append(f"  - {', '.join(group)}")
    lines.append(f"- Bidirectional dependencies: {len(overview['bidirectional'])}")
    for pair in overview["bidirectional"][:10]:
        lines.append(f"  - {pair[0]} <-> {pair[1]}")
    lines.append("- Layering was not checked here (run `zenlo check --layers a,b,c`).")
    return "\n".join(lines) + "\n"


def architecture_checks(
    context: ProjectContext, *, layers: tuple[str, ...] | None = None
) -> dict[str, Any]:
    """Cycle / bidirectional / god-node / optional layer checks (warnings only)."""
    data = _architecture_data(context, layers)
    layer_info = data["layers"]
    violations = layer_info.get("violations", ()) if layer_info.get("checked") else ()
    return {
        "files": data["files"],
        "dependency_edges": data["dependency_edges"],
        "cycles": [{"files": list(group), "size": len(group)} for group in data["cycles"]],
        "bidirectional": [{"a": a, "b": b} for a, b in data["bidirectional"]],
        "god_nodes": list(data["god_nodes"]),
        "layers": layer_info,
        "summary": {
            "cycles": len(data["cycles"]),
            "bidirectional": len(data["bidirectional"]),
            "layer_violations": len(violations) if layer_info.get("checked") else None,
            "warnings": len(data["cycles"]) + len(data["bidirectional"]) + len(violations),
        },
        "note": "Warnings only: ZENLO reports wiring problems and never changes code.",
    }


def query_path(
    context: ProjectContext,
    source: str,
    target: str,
    *,
    max_depth: int = 8,
    edge_kinds: tuple[str, ...] | None = None,
    direction: str = "forward",
) -> dict[str, Any]:
    """Shortest dependency path between two nodes (deterministic BFS).

    ``direction='forward'`` follows outgoing edges (what this calls/imports);
    ``'reverse'`` follows incoming edges (who reaches this).
    """
    start = resolve_node_id(context, source)
    goal = resolve_node_id(context, target)
    max_depth = max(1, min(20, int(max_depth)))
    allowed = frozenset(edge_kinds) if edge_kinds else None
    reverse = direction == "reverse"
    adjacency: dict[str, list[tuple[str, Any]]] = defaultdict(list)
    for edge in context.reader.all_edges():
        if allowed is not None and edge.kind not in allowed:
            continue
        if reverse:
            adjacency[edge.target_public_id].append((edge.source_public_id, edge))
        else:
            adjacency[edge.source_public_id].append((edge.target_public_id, edge))
    for rows in adjacency.values():
        rows.sort(key=lambda pair: (pair[1].kind, pair[0], pair[1].start_line))
    parent: dict[str, tuple[str, Any] | None] = {start: None}
    frontier = [start]
    depth = 0
    found = start == goal
    truncated = False
    while frontier and depth < max_depth and not found:
        next_frontier: list[str] = []
        for node in sorted(frontier):
            for other, edge in adjacency.get(node, ()):
                if other in parent:
                    continue
                if len(parent) >= 50000:
                    truncated = True
                    break
                parent[other] = (node, edge)
                if other == goal:
                    found = True
                    break
                next_frontier.append(other)
            if found or truncated:
                break
        frontier = next_frontier
        depth += 1
    steps: list[dict[str, Any]] = []
    if found and start != goal:
        cursor = goal
        while parent.get(cursor) is not None:
            previous, edge = parent[cursor]  # type: ignore[misc]
            steps.append(
                {
                    "from": previous,
                    "to": cursor,
                    "kind": edge.kind,
                    "line": edge.start_line,
                    "confidence": edge.confidence,
                }
            )
            cursor = previous
        steps.reverse()
    return {
        "found": found,
        "from": start,
        "to": goal,
        "direction": "reverse" if reverse else "forward",
        "hops": len(steps),
        "steps": steps,
        "visited": len(parent),
        "truncated": truncated or (bool(frontier) and not found),
    }


def trace_entry(
    context: ProjectContext,
    entry: str,
    *,
    depth: int = 3,
    limit: int = 200,
    edge_kinds: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Bounded outgoing call/import tree from one entry point (cycle-safe)."""
    start = resolve_node_id(context, entry)
    depth = max(1, min(6, int(depth)))
    limit = max(1, min(1000, int(limit)))
    allowed = frozenset(edge_kinds) if edge_kinds else None
    nodes_by_id = {node.public_id: node for node in context.reader.all_nodes()}
    adjacency: dict[str, list[tuple[str, Any]]] = defaultdict(list)
    for edge in context.reader.all_edges():
        if allowed is not None and edge.kind not in allowed:
            continue
        adjacency[edge.source_public_id].append((edge.target_public_id, edge))
    for pairs in adjacency.values():
        pairs.sort(key=lambda pair: (pair[1].kind, pair[0], pair[1].start_line))
    rows: list[dict[str, Any]] = []
    cycle_edges: list[dict[str, Any]] = []
    seen = {start}
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    truncated = False
    while queue:
        node, level = queue.popleft()
        if level >= depth:
            continue
        for other, edge in adjacency.get(node, ()):
            target = nodes_by_id.get(other)
            row = {
                "id": other,
                "parent": node,
                "depth": level + 1,
                "kind": edge.kind,
                "line": edge.start_line,
                "file": target.file_path if target else None,
                "label": target.label if target else None,
            }
            if other in seen:
                cycle_edges.append(row)
                continue
            if len(rows) >= limit:
                truncated = True
                break
            seen.add(other)
            rows.append(row)
            queue.append((other, level + 1))
        if truncated:
            break
    return {
        "entry": start,
        "depth": depth,
        "rows": rows,
        "cycle_edges": cycle_edges,
        "visited": len(seen),
        "truncated": truncated,
    }


def _memory_brief(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: item.get(key)
        for key in ("public_id", "kind", "title", "status", "approval", "label", "priority")
    }


def _estimated_tokens(value: Any) -> int:
    return max(1, len(json.dumps(value, default=str, sort_keys=True)) // 4)


def _fit_budget(
    payload: dict[str, Any], max_tokens: int, *, order: tuple[str, ...] | None = None
) -> dict[str, Any]:
    """Shrink lowest-value lists until the payload fits (never silently)."""
    budget = max(200, int(max_tokens))
    order = order or (
        "recent_decisions",
        "active_requirements",
        "open_tasks",
        "blocked",
        "unapproved_drafts",
        "changed_files",
        "tests",
    )
    removed = 0
    while _estimated_tokens(payload) > budget:
        for key in order:
            rows = payload.get(key)
            if isinstance(rows, list) and rows:
                payload[key] = rows[:-1]
                removed += 1
                break
        else:
            break
    if removed:
        payload["truncated"] = True
        payload["truncated_rows"] = removed
    else:
        payload["truncated"] = False
    return payload


def session_handoff(context: ProjectContext, *, max_tokens: int = 1500) -> dict[str, Any]:
    """What the next session needs: map state, open work, unconfirmed items, tests, next steps."""
    state = _index_state(context)
    _previous, change_set, _complete = _change_set(context)
    changed_files = sorted(
        {*change_set.modified, *change_set.new, *change_set.deleted}
        | {new for _old, new in change_set.renamed}
    )
    tasks = memory_tasks(context)
    open_tasks = [item for item in tasks if item["status"] not in ("done", "cancelled")]
    blocked = [item for item in tasks if item["status"] == "blocked"]
    requirements = memory_requirements(context)
    active_requirements = [
        item for item in requirements if item["status"] in ("approved", "in_progress", "blocked")
    ]
    drafts = memory_list(context, approval="unapproved", limit=20)
    tests: set[str] = set()
    for path in changed_files[:20]:
        with suppress(QueryError):
            for row in query_importers(context, path, limit=50):
                if _looks_like_test(str(row.get("path", ""))):
                    tests.add(str(row["path"]))
    next_steps: list[str] = []
    if drafts:
        next_steps.append(
            f"Review {len(drafts)} unconfirmed item(s) (AI findings are usable now): "
            "zenlo memory review"
        )
    if changed_files:
        next_steps.append(f"Rescan {len(changed_files)} changed file(s): zenlo scan .")
    if tests:
        next_steps.append("Run affected tests: " + ", ".join(sorted(tests)[:8]))
    if blocked:
        next_steps.append(
            f"{len(blocked)} blocked task(s): zenlo memory list --kind task --status blocked"
        )
    if open_tasks:
        next_steps.append(f"{len(open_tasks)} open task(s): zenlo memory list --kind task")
    if not next_steps:
        next_steps.append("Nothing pending: the map is current and memory is clear.")
    payload: dict[str, Any] = {
        "project": context.config.name,
        "map": {
            "stale": not bool(state.get("up_to_date")),
            "changes": state.get("changes") or {},
        },
        "open_tasks": [_memory_brief(item) for item in open_tasks[:10]],
        "blocked": [_memory_brief(item) for item in blocked[:10]],
        "active_requirements": [_memory_brief(item) for item in active_requirements[:10]],
        "recent_decisions": [_memory_brief(item) for item in memory_decisions(context)[:5]],
        "unapproved_drafts": [_memory_brief(item) for item in drafts],
        "changed_files": changed_files[:50],
        "tests": sorted(tests),
        "next": next_steps,
    }
    return _fit_budget(payload, max_tokens)


def branch_guidance(
    context: ProjectContext, *, paths: list[str] | None = None, limit: int = 50
) -> dict[str, Any]:
    """Propose branch/commit groupings from the change set (never runs git)."""
    _previous, change_set, _complete = _change_set(context)
    root = context.root.resolve()
    if paths:
        selected: list[str] = []
        for raw in paths:
            candidate = Path(raw)
            candidate = (candidate if candidate.is_absolute() else root / candidate).resolve()
            if not is_within(candidate, root):
                raise QueryError(f"path is outside the project: {raw}")
            selected.append(candidate.relative_to(root).as_posix())
    else:
        selected = sorted(
            {*change_set.modified, *change_set.new, *change_set.deleted}
            | {new for _old, new in change_set.renamed}
        )[: max(1, int(limit))]
    groups: dict[str, dict[str, Any]] = {}
    for path in selected:
        rows = context.database.query(
            "SELECT source_public_id AS id FROM memory_relations "
            "WHERE target_public_id = ? ORDER BY source_public_id",
            (f"file:{path}",),
        )
        memory_ids = [str(row["id"]) for row in rows]
        key = memory_ids[0] if memory_ids else (path.split("/")[0] if "/" in path else "(root)")
        group = groups.setdefault(key, {"title": key, "files": [], "memory": set()})
        group["files"].append(path)
        group["memory"].update(memory_ids)
    new_files = set(change_set.new)
    result_groups: list[dict[str, Any]] = []
    for key in sorted(groups):
        group = groups[key]
        files = sorted(group["files"])
        symbols: list[str] = []
        for path in files[:10]:
            for record in [
                *query_classes(context, file_path=path),
                *query_functions(context, file_path=path),
            ][:5]:
                symbols.append(record.public_id)
        tests: set[str] = set()
        for path in files[:10]:
            with suppress(QueryError):
                for row in query_importers(context, path, limit=30):
                    if _looks_like_test(str(row.get("path", ""))):
                        tests.add(str(row["path"]))
        area = re.sub(r"[^a-z0-9]+", "-", (key if key != "(root)" else "project").lower())
        area = area.strip("-")[:40] or "project"
        if files and all(path.endswith((".md", ".txt")) for path in files):
            kind = "docs"
        elif files and all(_looks_like_test(path) for path in files):
            kind = "test"
        elif not any(path in new_files for path in files):
            kind = "fix"
        else:
            kind = "feat"
        result_groups.append(
            {
                "title": group["title"],
                "files": files,
                "symbols": symbols,
                "tests": sorted(tests),
                "memory": sorted(group["memory"]),
                "proposed_branch": f"{kind}/{area}",
                "alternatives": [f"fix/{area}", f"chore/{area}"],
                "suggested_commits": [
                    f"{kind}: update {', '.join(files[:3])}" + (" ..." if len(files) > 3 else "")
                ],
            }
        )
    return {
        "changed_files": selected,
        "groups": result_groups,
        "executed": False,
        "note": "Proposal only: no git command was run and no branch or commit was created.",
    }


def plan_edit(
    context: ProjectContext, public_id: str, *, depth: int = 2, limit: int = 100
) -> dict[str, Any]:
    """Everything to check before changing one symbol, in one evidence-backed call."""
    start = query_node(context, public_id).node
    # Blind spots are added once below, not on every nested impact walk.
    impact = query_impact(
        context, start.public_id, depth=depth, limit=limit, with_blind_spots=False
    )
    signature = ""
    if start.file_path and start.start_line:
        with suppress(QueryError):
            signature = read_symbol(context, start.public_id, max_lines=1)["signature"]
    counts: dict[str, int] = defaultdict(int)
    for row in impact["affected"]:
        counts[str(row["file"])] += 1
    owner_files: list[dict[str, Any]] = []
    if start.file_path:
        owner_files.append(
            {"file": start.file_path, "count": counts.pop(start.file_path, 0), "role": "definition"}
        )
    owner_files.extend(
        {"file": path, "count": count, "role": "dependent"}
        for path, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    )
    direct = len([row for row in impact["callers"] if row["hop"] == 1])
    transitive = max(0, len(impact["affected"]) - direct)
    distinct_files = len({str(row["file"]) for row in impact["affected"]})
    facts = {
        "direct_callers": direct,
        "transitive_dependents": transitive,
        "dependent_files": distinct_files,
        "detected_test_files": len(impact["tests"]),
    }
    fresh = project_freshness(context)
    order = [
        "Review the callers listed.",
        "Check the listed test files.",
        "Rescan the map after editing.",
    ]
    return {
        "node": {**_node_brief(start), "signature": signature},
        "facts": facts,
        "callers": impact["callers"],
        "affected_total": len(impact["affected"]),
        "owner_files": owner_files[:20],
        "tests": {
            "files": impact["tests"],
            "symbols": impact["test_symbols"],
        },
        "memory": impact["memory"],
        "order": order,
        "map": {"stale": fresh["stale"], "changes": fresh["changes"]},
        "truncated": impact["truncated"],
        "blind_spots": blind_spots(context),
    }


def _read_line(context: ProjectContext, path: str, line: int) -> str | None:
    root = context.root.resolve()
    candidate = (root / path).resolve()
    if not is_within(candidate, root) or not candidate.is_file():
        return None
    try:
        lines = redact(candidate.read_text(encoding="utf-8", errors="replace")).splitlines()
    except OSError:
        return None
    return lines[line - 1] if 0 < line <= len(lines) else None


def _disk_entities(
    context: ProjectContext, path: str
) -> tuple[dict[str, tuple[int | None, int | None]], str | None]:
    from zenlo.core.indexing.languages.registry import extractor_for_path
    from zenlo.core.indexing.scanner import MAX_SOURCE_BYTES, SKIPPED_TOO_LARGE

    adapter = extractor_for_path(path)
    if adapter is None:
        return {}, None
    try:
        if (context.root / path).stat().st_size > MAX_SOURCE_BYTES:
            return {}, SKIPPED_TOO_LARGE
    except OSError:
        return {}, "cannot read file"
    try:
        parsed = adapter.extract(path, (context.root / path).read_bytes())
    except Exception as exc:  # a broken file is reported, never fatal
        return {}, f"{type(exc).__name__}: {exc}"
    if parsed.parse_status == "error":
        return {}, parsed.parse_error or "parse error"
    return {
        entity.qualified_name: (entity.arity, entity.required_arity) for entity in parsed.entities
    }, None


def verify_edit(
    context: ProjectContext, public_id: str | None = None, *, limit: int = 100
) -> dict[str, Any]:
    """After an edit: what changed, which old symbols vanished, who still calls them.

    Re-parses changed files from disk (read-only) and compares their symbols with
    the index: removed/renamed symbols and changed parameter counts (arity and
    required arity, from the stored entity metadata) are reported with the
    callers still pointing at them. Full signatures are not compared.
    """
    fresh = project_freshness(context)
    report = what_changed(context, limit=limit)
    changed_files = [*report["changed"]["modified"], *report["changed"]["new"]]
    if public_id:
        node = query_node(context, public_id).node
        changed_files = [node.file_path] if node.file_path else []
    changed_symbols: list[dict[str, Any]] = []
    stale_users: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for path in changed_files[:10]:
        indexed_entities = {
            record.qualified_name
            for record in [
                *query_classes(context, file_path=path),
                *query_functions(context, file_path=path),
            ]
        }
        indexed_counts: dict[str, tuple[int | None, int | None]] = {}
        prefix = f"sym:{path}#"
        for row in context.database.query(
            "SELECT public_id, metadata_json FROM graph_nodes WHERE public_id LIKE ?",
            (prefix + "%",),
        ):
            public_id = str(row["public_id"])
            if not public_id.startswith(prefix):
                continue
            meta = json.loads(str(row["metadata_json"] or "{}"))
            indexed_counts[public_id[len(prefix) :]] = (
                meta.get("arity"),
                meta.get("required_arity"),
            )
        on_disk, error = _disk_entities(context, path)
        removed = sorted(indexed_entities - set(on_disk))
        arity_changed = []
        for name in sorted(indexed_entities & set(on_disk)):
            before = indexed_counts.get(name, (None, None))
            after = on_disk[name]
            if before[0] is None or after[0] is None:
                continue
            if before != after:
                arity_changed.append(
                    {
                        "name": name,
                        "before": {"arity": before[0], "required": before[1]},
                        "after": {"arity": after[0], "required": after[1]},
                    }
                )
        changed_symbols.append(
            {
                "file": path,
                "indexed": len(indexed_entities),
                "on_disk": len(on_disk),
                "removed": removed,
                "added": sorted(set(on_disk) - indexed_entities),
                "arity_changed": arity_changed,
                "parse_error": error,
            }
        )
        flagged: list[tuple[str, str]] = [
            (name, "callee removed or renamed since the last scan") for name in removed
        ]
        for change in arity_changed:
            flagged.append(
                (
                    change["name"],
                    "callee parameter count changed "
                    f"{change['before']['arity']} -> {change['after']['arity']} "
                    "(callers may pass the old number of arguments)",
                )
            )
        for name, reason in flagged:
            target_pid = f"sym:{path}#{name}"
            for row in query_callers(context, name.rsplit(".", 1)[-1], limit=20):
                if str(row.get("target")) != target_pid:
                    continue
                source = str(row.get("source") or "")
                key = (source, target_pid)
                if key in seen:
                    continue
                seen.add(key)
                source_file = source.split(":", 1)[1].split("#", 1)[0] if ":" in source else None
                stale_users.append(
                    {
                        "id": source,
                        "file": source_file,
                        "line": row.get("start_line"),
                        "target": target_pid,
                        "reason": reason,
                        "confidence": "heuristic (index vs disk reparse)",
                    }
                )
    return {
        "map": {"stale": fresh["stale"], "changes": fresh["changes"]},
        "changed": report["changed"],
        "changed_symbols": changed_symbols,
        "stale_users": stale_users[: max(1, int(limit))],
        "tests": report["tests"],
        "truncated": report["truncated"] or len(changed_files) > 10,
        "blind_spots": blind_spots(context),
        "hint": (
            "Update the stale callers and run the listed tests, then `zenlo scan .`."
            if stale_users or changed_files
            else "No files changed since the last scan."
        ),
        "note": (
            "Heuristic: removed/renamed symbols and parameter-count changes are "
            "detected by reparsing changed files; parameter types and call-argument "
            "mismatches are not claimed."
        ),
    }


def onboard(context: ProjectContext, *, max_tokens: int = 1500) -> dict[str, Any]:
    """First-day gist: what the project is, where to start, key files, tests."""
    stats = context.reader.stats()
    fresh = project_freshness(context)
    overview = architecture_overview(context, subsystem_limit=6, hub_limit=8)
    hotspots = query_hotspots(context, limit=8)
    tests_dir = context.root / "tests"
    has_pytest = (
        tests_dir.is_dir()
        or (context.root / "pytest.ini").exists()
        or (context.root / "tox.ini").exists()
    )
    pyproject = context.root / "pyproject.toml"
    if not has_pytest and pyproject.is_file():
        has_pytest = "pytest" in pyproject.read_text(encoding="utf-8", errors="replace")
    reading = ["README.md"]
    reading += [item["file"] for item in overview["entry_points"][:3]]
    reading += [str(item["file"]) for item in hotspots[:3] if item.get("file")]
    payload: dict[str, Any] = {
        "project": context.config.name,
        "map": {
            "files": stats.get("files"),
            "nodes": stats.get("nodes"),
            "edges": stats.get("edges"),
            "stale": fresh["stale"],
        },
        "architecture": {
            "subsystem_prefix": overview["subsystem_prefix"],
            "subsystems": overview["subsystems"],
            "direction": overview["direction"][:6],
            "central": overview["central"],
        },
        "start_here": overview["entry_points"][:6],
        "key_files": hotspots,
        "tests": {
            "framework": "pytest" if has_pytest else None,
            "command": "python -m pytest" if has_pytest else None,
            "dirs": ["tests"] if tests_dir.is_dir() else [],
            "files": len(context.reader.test_files()),
        },
        "commands": {
            "scan": "zenlo scan .",
            "export": "zenlo export .",
            "mcp": "zenlo mcp --project .",
            "doctor": "zenlo doctor --project .",
            "controls": "zenlo controls --project .",
        },
        "reading_order": list(dict.fromkeys(reading)),
    }
    return _fit_budget(payload, max_tokens, order=("key_files", "start_here", "reading_order"))


def project_doctor(context: ProjectContext) -> dict[str, Any]:
    """Health check of one project: database, storage, freshness, links, graph.

    Read-only. Returns checks with ``ok``/``warning``/``error`` statuses and an
    overall ``ok`` (true when no check is an error).
    """
    from zenlo.app.integration import default_engine_command, skill_status

    checks: list[dict[str, str]] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    try:
        info = context.database.schema_info()
        if info["version"] == info["required_version"]:
            add("schema", "ok", f"version {info['version']}")
        else:
            add(
                "schema",
                "error",
                f"on-disk version {info['version']} != required {info['required_version']}",
            )
    except Exception as exc:  # doctor must report, never crash
        add("schema", "error", str(exc))
    try:
        integrity = context.database.quick_check()
        add("integrity", "ok" if integrity == ["ok"] else "error", ", ".join(integrity))
    except Exception as exc:
        add("integrity", "error", str(exc))
    try:
        storage = context.storage.summary()
        used, limit = int(storage["used_bytes"]), int(storage["limit_bytes"])
        share = used / limit if limit else 0.0
        add(
            "storage",
            "warning" if share > 0.85 else "ok",
            f"{used / 1048576:.2f} MiB of {limit / 1048576:.0f} MiB ({share:.0%})",
        )
    except Exception as exc:
        add("storage", "error", str(exc))
    try:
        fresh = project_freshness(context)
        if fresh["stale"]:
            changes = fresh.get("changes") or {}
            counts = ", ".join(
                f"{key} {changes[key]}"
                for key in ("new", "modified", "deleted", "renamed")
                if changes.get(key)
            )
            if counts:
                detail = counts
            elif not fresh.get("indexed"):
                detail = "not indexed yet"
            else:
                detail = changes.get("reason") or "changes detected"
            add("freshness", "warning", f"map may be stale: {detail}")
        else:
            add("freshness", "ok", "map matches the files on disk")
    except Exception as exc:
        add("freshness", "error", str(exc))
    try:
        skills = skill_status(context.root, engine=default_engine_command())
        missing = [name for name, state in skills["targets"].items() if not state["present"]]
        stale = [name for name, state in skills["targets"].items() if state["stale"]]
        foreign = [
            name
            for name, state in skills["targets"].items()
            if state["present"] and not state["managed"]
        ]
        if foreign:
            add("assistant-links", "warning", "not managed by ZENLO: " + ", ".join(foreign))
        elif missing:
            add("assistant-links", "warning", "missing: " + ", ".join(missing))
        elif stale:
            add("assistant-links", "warning", "out of date: " + ", ".join(stale))
        else:
            add("assistant-links", "ok", f"{len(skills['targets'])} targets current")
    except Exception as exc:
        add("assistant-links", "error", str(exc))
    try:
        unresolved = len(context.reader.unresolved_imports(limit=500))
        add(
            "imports",
            "ok" if unresolved == 0 else "warning",
            f"{unresolved} unresolved import(s)" if unresolved else "all imports resolved",
        )
    except Exception as exc:
        add("imports", "error", str(exc))
    try:
        partial = context.database.query(
            "SELECT path, parse_status, parse_error FROM files "
            "WHERE parse_status != 'ok' ORDER BY path LIMIT 20"
        )
        count = context.database.query(
            "SELECT COUNT(*) AS n FROM files WHERE parse_status != 'ok'"
        )[0]["n"]
        if partial:
            detail = ", ".join(
                f"{row['path']} ({row['parse_error'] or row['parse_status']})" for row in partial
            )
            more = f"; and {int(count) - len(partial)} more" if int(count) > len(partial) else ""
            add("partial-files", "warning", detail + more)
        else:
            add("partial-files", "ok", "every file parsed completely")
    except Exception as exc:
        add("partial-files", "error", str(exc))
    try:
        stats = context.reader.stats()
        add("graph", "ok", f"{stats.get('files', 0)} files, {stats.get('nodes', 0)} nodes")
    except Exception as exc:
        add("graph", "error", str(exc))
    try:
        arch = architecture_checks(context)
        arch_summary = arch["summary"]
        add(
            "architecture",
            "warning" if arch_summary["warnings"] else "ok",
            f"{arch_summary['cycles']} cycle(s), {arch_summary['bidirectional']} "
            f"bidirectional pair(s), {len(arch['god_nodes'])} god node(s)",
        )
    except Exception as exc:
        add("architecture", "error", str(exc))

    counts = {
        status: sum(1 for check in checks if check["status"] == status)
        for status in ("ok", "warning", "error")
    }
    return {
        "project": context.config.name,
        "root": str(context.root),
        "ok": counts["error"] == 0,
        "summary": counts,
        "checks": checks,
    }


def what_changed(context: ProjectContext, *, limit: int = 40) -> dict[str, Any]:
    """Post-edit check: files changed since the last scan -> symbols -> their callers.

    For every modified/new file, the file node and its symbols are looked up,
    and direct dependents (callers, importers, subclasses) are listed so an AI
    can see what an edit may have broken. Deleted files are reported as well
    (nothing to inspect there). Read-only; does not rescan.
    """
    limit = max(1, min(200, int(limit)))
    _previous, changes, complete = _change_set(context)
    # Assistant integration files are generated by ZENLO itself; they must not
    # show up as "new files you changed" in the post-edit check.
    managed = _is_managed_assistant_file
    changed_files = [path for path in [*changes.modified, *changes.new] if not managed(path)]
    affected: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    tests: set[str] = set()
    for path in changed_files[:limit]:
        symbols: list[str] = []
        with suppress(QueryError):
            symbols.append(context.reader.get_node(f"file:{path}").public_id)
        for record in (
            *query_classes(context, file_path=path),
            *query_functions(context, file_path=path),
        ):
            symbols.append(record.public_id)
        for symbol in symbols[:8]:
            try:
                rows = query_impact(
                    context, symbol, depth=1, limit=20, with_blind_spots=False
                )["affected"]
            except QueryError:
                continue
            for row in rows:
                key = (row["id"], symbol)
                if key in seen:
                    continue
                seen.add(key)
                affected.append({**row, "changed_symbol": symbol})
                if _looks_like_test(row["file"]):
                    tests.add(row["file"])
    affected.sort(
        key=lambda row: (_LINK_RANK.get(row.get("link") or "", 4), row["hop"], row["id"])
    )
    truncated = len(changed_files) > limit or len(affected) > limit * 3
    return {
        "index_complete": complete,
        "changed": {
            "modified": [p for p in changes.modified if not managed(p)][:limit],
            "new": [p for p in changes.new if not managed(p)][:limit],
            "deleted": [p for p in changes.deleted if not managed(p)][:limit],
            "renamed": [p for p in changes.renamed if not managed(p[0])][:limit],
            "reason": changes.reason,
        },
        "affected_callers": affected[: limit * 3],
        "tests": sorted(tests),
        "truncated": truncated,
        "hint": (
            "Run the listed tests, then `zenlo scan` to refresh the map."
            if changed_files or changes.deleted
            else "No files changed since the last scan."
        ),
        "blind_spots": blind_spots(context),
    }


def brief_context(context: ProjectContext, task: str, *, max_symbols: int = 8) -> dict[str, Any]:
    """One-call context pack for a plain-English task.

    Tokenizes the task, searches the map for each term, ranks the matching
    symbols, and returns each with its location, signature, immediate callers
    and any linked memory. Bounded by ``max_symbols``.
    """
    words = _brief_terms(task)
    scores: dict[str, float] = {}
    matched: dict[str, set[str]] = {}
    kinds: dict[str, str] = {}
    code_suffixes = {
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
    }
    for word in words:
        # Search the word and its synonyms: the index holds real identifiers
        # ("authenticate_user"), not the words a user happens to type.
        family = {word, *_brief_synonyms(word)}
        seen_hits: set[str] = set()
        for search_word in [word, *sorted(family - {word})]:
            hits = [
                hit
                for hit in query_search(context, search_word, limit=50, enrich=False)
                if str(hit["public_id"]) not in seen_hits
            ]
            if search_word != word:
                hits = hits[:6]  # synonym hits are weaker evidence than a literal match
            # Term specificity: a word found almost everywhere ("open", "name")
            # says little about intent; a rare word ("hotspots") says a lot.
            specificity = 1.6 if len(hits) <= 3 else (1.0 if len(hits) <= 15 else 0.55)
            for hit in hits[:12]:
                pid = str(hit["public_id"])
                seen_hits.add(pid)
                kind = str(hit.get("kind") or "")
                file_hint = str(hit.get("file") or "")
                # Code symbols outrank docs: a task is about code, and README or
                # heading hits otherwise win by sheer text volume.
                weight = {
                    "function": 3.0,
                    "method": 3.0,
                    "class": 3.0,
                    "interface": 3.0,
                    "file": 1.0,
                    "heading": 0.1,
                    "module": 0.3,
                }.get(kind, 1.0)
                simple = str(hit.get("title") or "").rsplit("#", 1)[-1].rsplit(".", 1)[-1]
                name_words = set(_identifier_words(simple))
                if word in name_words:
                    weight += 6.0  # exact name word first
                    matched.setdefault(pid, set()).add(f"name:{word}")
                elif family & name_words:
                    weight += 2.5
                    for hit_word in sorted(family & name_words):
                        matched.setdefault(pid, set()).add(f"name:{hit_word}")
                kinds[pid] = kind
                suffix = Path(file_hint).suffix.lower()
                if suffix and suffix not in code_suffixes:
                    weight *= 0.2  # JSON/lock/Markdown keys are noise for a code task
                if _looks_like_test(file_hint):
                    weight *= 0.3  # tests describe the task; they are rarely the edit target
                scores[pid] = scores.get(pid, 0.0) + weight * specificity
                matched.setdefault(pid, set()).add(f"search:{word}")
    # Docstring/body evidence: a symbol whose source text (not just its name)
    # contains the task words is far more likely to be the answer. Only the
    # top candidates are read, once per file.
    root = context.root.resolve()
    file_lines: dict[str, list[str]] = {}
    for pid in sorted(scores, key=lambda p: (-scores[p], p))[:25]:
        try:
            node = context.reader.get_node(pid)
        except QueryError:
            continue
        if node.kind not in ("function", "method", "class", "interface"):
            continue
        if not node.file_path or not node.start_line:
            continue
        lines = file_lines.get(node.file_path)
        if lines is None:
            source_path = (root / node.file_path).resolve()
            lines = (
                redact(source_path.read_text(encoding="utf-8", errors="replace")).splitlines()
                if is_within(source_path, root) and source_path.is_file()
                else []
            )
            file_lines[node.file_path] = lines
        if not lines:
            continue
        end = min(len(lines), int(node.end_line or node.start_line))
        body = "\n".join(lines[int(node.start_line) - 1 : end]).lower()
        evidence = [word for word in words if word and word in body]
        scores[pid] += 3.0 * len(evidence)
        for word in evidence:
            matched.setdefault(pid, set()).add(f"docstring:{word}")
    # Linked notes: a note whose own words match the task pulls the code it is
    # linked to into the results. Note evidence alone is marked weak later.
    def note_terms(text: str) -> set[str]:
        note_words = set(_identifier_words(text))
        return {
            word for word in words if word in note_words or (_brief_synonyms(word) & note_words)
        }

    for note in memory_list(context, limit=200):
        terms = note_terms(f"{note.get('title') or ''} {note.get('description') or ''}")
        if not terms:
            continue
        try:
            linked = memory_linked_code(context, str(note["public_id"]))
        except QueryError:
            continue
        for row in linked:
            code_id = str(row.get("target") or "")
            if not code_id:
                continue
            scores[code_id] = scores.get(code_id, 0.0) + 2.0 * len(terms)
            for word in terms:
                matched.setdefault(code_id, set()).add(f"note:{word}")
    ranked_all = sorted(scores, key=lambda pid: (-scores[pid], pid))
    # Diversity: at most two symbols per file, so one huge generated file
    # cannot fill the whole brief.
    ranked: list[str] = []
    per_file: dict[str, int] = {}
    for pid in ranked_all:
        try:
            file_hint = context.reader.get_node(pid).file_path or ""
        except QueryError:
            continue
        if per_file.get(file_hint, 0) >= 2:
            continue
        per_file[file_hint] = per_file.get(file_hint, 0) + 1
        ranked.append(pid)
        if len(ranked) >= max(1, min(30, max_symbols)):
            break
    entries: list[dict[str, Any]] = []
    for pid in ranked:
        try:
            details = context.reader.node_details(pid)
        except QueryError:
            continue
        node = details.node
        callers = sorted(
            {edge.source_public_id for edge in details.incoming if edge.kind in IMPACT_EDGE_KINDS}
        )[:3]
        signature = ""
        if node.file_path and node.start_line:
            try:
                signature = read_symbol(context, pid, max_lines=1)["signature"]
            except QueryError:
                signature = ""
        matched_on = sorted(matched.get(pid, set()))
        entries.append(
            {
                **_node_brief(node),
                "signature": signature,
                "matched": len(matched_on),
                "matched_on": matched_on,
                # Nothing matched the symbol's name or its docstring: only
                # search text or a linked note did, so trust it less.
                "weak_match": not any(
                    item.startswith(("name:", "docstring:")) for item in matched_on
                ),
                "score": round(scores.get(pid, 0.0), 2),
                "callers": callers,
            }
        )
    return {
        "task": task,
        "terms": words,
        "symbols": entries,
        "note": (
            "No symbols matched the task terms; try a shorter or more specific task."
            if not entries
            else None
        ),
    }
