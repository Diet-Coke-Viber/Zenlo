"""Full-snapshot graph writer for the Batch 2 engine.

Batch 2 deliberately rebuilds the graph inside one transaction. That keeps
deletion, modification, circular imports, and duplicate prevention correct
without pretending to have an incremental indexer. Incremental updates belong
to a later phase.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zenlo.core.indexing.incremental import (
    SNAPSHOT_FORMAT,
    snapshot_text,
    snapshot_to_storage,
)
from zenlo.core.indexing.languages.registry import language_for_path
from zenlo.core.indexing.python_parser import (
    EXTRACTOR_NAME,
    EXTRACTOR_VERSION,
    ParsedFile,
    ParsedImport,
    SourceSpan,
)
from zenlo.core.indexing.scanner import ScannedFile, ScanResult
from zenlo.core.indexing.tsconfig import resolve_alias
from zenlo.core.memory.store import KINDS, rebuild_memory_graph
from zenlo.core.storage.database import Database
from zenlo.foundation.errors import GraphError
from zenlo.foundation.hashing import utc_now_iso
from zenlo.foundation.ids import file_public_id, module_public_id, symbol_public_id

FILESYSTEM_EXTRACTOR = "zenlo-filesystem"


def _source_root_alias(
    relative_path: str, module_name: str, project_paths: frozenset[str]
) -> str | None:
    """Import-style module name for files below a non-package source root (e.g. ``src/``).

    Walks up from the file's directory while ``__init__.py`` exists; the remaining
    leading directories are source roots and are dropped from the dotted name.
    """
    if not relative_path.endswith((".py", ".pyi")):
        return None
    dirs = relative_path.split("/")[:-1]
    depth = len(dirs)
    while depth > 0 and "/".join(dirs[:depth]) + "/__init__.py" in project_paths:
        depth -= 1
    if depth == 0:
        return None
    parts = module_name.split(".")
    if len(parts) <= depth:
        return None
    return ".".join(parts[depth:])


FILESYSTEM_VERSION = "1"
RESOLVER_EXTRACTOR = "zenlo-resolver"
RESOLVER_VERSION = "0.1.0"
SEARCH_DOCS_LIMIT = 50_000
RELATION_LIMIT = 20_000

LANGUAGE_EXTRACTORS = {
    "python": ("tree-sitter-python", EXTRACTOR_VERSION),
    "javascript": ("zenlo-js-ts", "tree-sitter-javascript:0.25.0"),
    "typescript": ("zenlo-js-ts", "tree-sitter-typescript:0.23.2"),
    "tsx": ("zenlo-js-ts", "tree-sitter-typescript:0.23.2"),
    "json": ("zenlo-json", "stdlib"),
    "toml": ("zenlo-toml", "stdlib"),
    "yaml": ("zenlo-yaml", "zenlo-subset"),
    "markdown": ("zenlo-markdown", "zenlo-headings"),
}


def _is_test_path(path: str) -> bool:
    name = Path(path).name.casefold()
    parts = {part.casefold() for part in Path(path).parts}
    return name.startswith("test_") or name.endswith("_test.py") or "tests" in parts


def _extractor_for(path: str) -> tuple[str, str]:
    language = language_for_path(path) or "python"
    return LANGUAGE_EXTRACTORS.get(language, LANGUAGE_EXTRACTORS["python"])


ORIGIN = "extracted"
VERIFICATION = "unverified"
CONFIDENCE = 1.0


@dataclass(frozen=True, slots=True)
class WriteResult:
    files: int
    entities: int
    imports: int
    nodes: int
    edges: int
    unresolved_imports: int
    warnings: tuple[str, ...]


def _json(metadata: dict[str, Any]) -> str:
    return json.dumps(metadata, sort_keys=True, separators=(",", ":"))


class GraphWriter:
    """Replace the stored graph with one scan snapshot."""

    def __init__(self, database: Database, root: Path | None = None) -> None:
        self.db = database
        self.connection = database.connection
        self.root = root

    def replace_snapshot(
        self,
        scan: ScanResult,
        *,
        run_id: int | None = None,
        budget_check: Callable[[], None] | None = None,
    ) -> WriteResult:
        warnings: list[str] = []
        created_at = utc_now_iso()
        entity_total = 0
        import_total = 0
        edge_total = 0
        unresolved_total = 0
        unresolved_names: list[str] = []

        module_map: dict[str, str] = {}
        project_paths = frozenset(s.relative_path for s in scan.files)
        for scanned in scan.files:
            parsed = scanned.parsed
            if parsed is None or not parsed.module_name:
                continue
            existing = module_map.get(parsed.module_name)
            if existing is not None and existing != scanned.relative_path:
                warnings.append(
                    f"module name collision: {parsed.module_name} is defined by "
                    f"{existing} and {scanned.relative_path}; the first path is used for resolution"
                )
                continue
            module_map[parsed.module_name] = scanned.relative_path
        # ``src/`` layouts: ``src/pkg/mod.py`` is named ``src.pkg.mod`` but is
        # imported as ``pkg.mod``. Add the import-style name as an alias; it never
        # overrides a real module name.
        for scanned in scan.files:
            parsed = scanned.parsed
            if parsed is None or not parsed.module_name:
                continue
            alias = _source_root_alias(scanned.relative_path, parsed.module_name, project_paths)
            if alias and alias not in module_map:
                module_map[alias] = scanned.relative_path

        # Cross-language bridge registries (string-matched, inferred edges):
        # TS invoke("cmd") -> Rust #[tauri::command] fn; Rust command spawning
        # a CLI argv literal -> Python _command_<sub> handler.
        parsed_by_path: dict[str, ParsedFile] = {
            s.relative_path: s.parsed for s in scan.files if s.parsed is not None
        }
        scanned_by_path: dict[str, ScannedFile] = {s.relative_path: s for s in scan.files}
        tauri_registry: dict[str, tuple[str, int]] = {}
        cli_registry: dict[str, tuple[str, int]] = {}
        for scanned in scan.files:
            parsed = scanned.parsed
            if parsed is None:
                continue
            for command_name, entity_index in parsed.commands:
                tauri_registry.setdefault(command_name, (scanned.relative_path, entity_index))
            if scanned.relative_path.endswith((".py", ".pyi")):
                for index, entity in enumerate(parsed.entities):
                    if entity.parent_index is None and entity.name.startswith("_command_"):
                        cli_registry.setdefault(
                            entity.name[len("_command_") :], (scanned.relative_path, index)
                        )

        with self.db.transaction():
            captured_edges: list[dict[str, Any]] = []
            # Incremental-write eligibility (D-052): patch per file whenever the
            # dependents closure is computable — pure edits, plus adds, deletes,
            # renames and surface changes, provided every file whose resolution
            # could change (importers of touched modules, owners of touched
            # module names, bridge callers when bridge surfaces change) is also
            # rewritten. With no previous index at all, fall back to the full
            # rewrite below. Runs inside the transaction: errors roll back.
            incremental = False
            changed_paths: set[str] = set()
            deleted_paths: set[str] = set()
            changed_module_names: set[str] = set()
            old_file_ids: dict[str, int] = {}
            nodes_total: int | None = None
            old_rows = self.connection.execute(
                "SELECT id, path, content_hash, size_bytes FROM files"
            ).fetchall()
            old_files = {
                str(row["path"]): (str(row["content_hash"]), int(row["size_bytes"]))
                for row in old_rows
            }
            if old_files:
                old_file_ids = {str(row["path"]): int(row["id"]) for row in old_rows}
                old_module_map: dict[str, str] = {}
                for row in self.connection.execute(
                    "SELECT label, metadata_json FROM graph_nodes WHERE kind = 'module'"
                ).fetchall():
                    meta = json.loads(str(row["metadata_json"] or "{}"))
                    if meta.get("internal") and meta.get("path"):
                        old_module_map[str(row["label"])] = str(meta["path"])
                old_top_level = {
                    (str(row["path"]), str(row["name"]))
                    for row in self.connection.execute(
                        "SELECT f.path AS path, e.name AS name FROM entities e "
                        "JOIN files f ON f.id = e.file_id WHERE e.parent_entity_id IS NULL"
                    ).fetchall()
                }
                new_top_level = {
                    (scanned.relative_path, entity.name)
                    for scanned in scan.files
                    if scanned.parsed is not None
                    for entity in scanned.parsed.entities
                    if entity.parent_index is None
                }
                # Only current-format snapshots count as usable; stale-format
                # or corrupt payloads make their file 'changed' so the fresh
                # reparse is persisted (and healed) instead of discarded.
                snapshot_file_ids: set[int] = set()
                for row in self.connection.execute(
                    "SELECT file_id, payload_json FROM file_snapshots"
                ).fetchall():
                    try:
                        payload = json.loads(snapshot_text(row["payload_json"]))
                    except (ValueError, TypeError):
                        continue
                    if (
                        isinstance(payload, dict)
                        and payload.get("snapshot_format") == SNAPSHOT_FORMAT
                    ):
                        snapshot_file_ids.add(int(row["file_id"]))
                scanned_by_path = {s.relative_path: s for s in scan.files}
                core_changed: set[str] = set()
                for scanned in scan.files:
                    path = scanned.relative_path
                    if (
                        path not in old_files
                        or old_files[path] != (scanned.content_hash, scanned.size_bytes)
                        or old_file_ids[path] not in snapshot_file_ids
                    ):
                        core_changed.add(path)
                deleted_paths = set(old_files) - set(project_paths)
                changed_module_names = {
                    name
                    for name in set(old_module_map) | set(module_map)
                    if old_module_map.get(name) != module_map.get(name)
                }
                old_modules_by_path: dict[str, set[str]] = {}
                for name, path in old_module_map.items():
                    old_modules_by_path.setdefault(path, set()).add(name)
                new_modules_by_path: dict[str, set[str]] = {}
                for name, path in module_map.items():
                    new_modules_by_path.setdefault(path, set()).add(name)
                top_changed_files = {p for p, _n in old_top_level ^ new_top_level}
                # A module is 'touched' for dependents only when its surface
                # changed (mapping or top-level names) or it was deleted; a
                # body-only edit leaves importers untouched (capture/restore
                # keeps their edges into the edited file valid by public id).
                for path in top_changed_files | deleted_paths:
                    changed_module_names |= old_modules_by_path.get(path, set())
                    changed_module_names |= new_modules_by_path.get(path, set())
                    parsed_at = scanned_by_path.get(path)
                    if (
                        parsed_at is not None
                        and parsed_at.parsed is not None
                        and parsed_at.parsed.module_name
                    ):
                        changed_module_names.add(parsed_at.parsed.module_name)
                rewrite = set(core_changed) | set(deleted_paths)
                old_paths = frozenset(old_files)
                for scanned in scan.files:
                    path = scanned.relative_path
                    if path in rewrite or scanned.parsed is None:
                        continue
                    parsed = scanned.parsed
                    dependent = parsed.module_name in changed_module_names
                    if not dependent:
                        for parsed_import in parsed.imports:
                            for cand_map, cand_paths in (
                                (old_module_map, old_paths),
                                (module_map, project_paths),
                            ):
                                cand_name, cand_status, cand_target = self._resolve_import_target(
                                    scanned, parsed, parsed_import, cand_map, cand_paths
                                )
                                if cand_status == "resolved" and (
                                    cand_target in deleted_paths
                                    or cand_name in changed_module_names
                                ):
                                    dependent = True
                                    break
                            if dependent:
                                break
                    if not dependent:
                        dependent = any(
                            rel.target_name in changed_module_names for rel in parsed.relations
                        )
                    if dependent:
                        rewrite.add(path)
                # Bridge surfaces: Rust command registrations or Python
                # _command_* handlers changed -> rewrite bridge callers too.
                old_cli_surface = {
                    (str(row["path"]), str(row["name"]))
                    for row in self.connection.execute(
                        "SELECT f.path AS path, e.name AS name FROM entities e "
                        "JOIN files f ON f.id = e.file_id "
                        "WHERE e.parent_entity_id IS NULL AND e.name LIKE '_command_%'"
                    ).fetchall()
                }
                new_cli_surface = {
                    (s.relative_path, e.name)
                    for s in scan.files
                    if s.parsed is not None and s.relative_path.endswith((".py", ".pyi"))
                    for e in s.parsed.entities
                    if e.parent_index is None and e.name.startswith("_command_")
                }
                bridge_rust_changed = any(p.endswith(".rs") for p in deleted_paths)
                if not bridge_rust_changed:
                    for path in core_changed:
                        scanned_at = scanned_by_path.get(path)
                        if (
                            scanned_at is not None
                            and scanned_at.parsed is not None
                            and scanned_at.parsed.commands
                        ):
                            bridge_rust_changed = True
                            break
                bridge_surface_changed = old_cli_surface != new_cli_surface or bridge_rust_changed
                if bridge_surface_changed:
                    for scanned in scan.files:
                        if scanned.relative_path in rewrite or scanned.parsed is None:
                            continue
                        if any(
                            rel.target_name.startswith(("tauri:", "cli:"))
                            for rel in scanned.parsed.relations
                        ):
                            rewrite.add(scanned.relative_path)
                changed_paths = rewrite
                # Patching pays off for a few files, not for half the project:
                # past ~50% rewritten, the per-file delete/insert path is slower
                # than one bulk rebuild (measured: 2,104 files 175 s vs 20 s),
                # so fall back to the full rewrite below.
                incremental = len(rewrite) * 2 <= len(scan.files)

            if incremental:
                changed_sorted = sorted(changed_paths)
                existing_changed = [p for p in changed_sorted if p in old_file_ids]
                memory_ph = ",".join("'" + kind + "'" for kind in KINDS)
                if existing_changed:
                    placeholders = ",".join("?" for _ in changed_sorted)
                    changed_ids = [old_file_ids[path] for path in existing_changed]
                    id_ph = ",".join("?" for _ in changed_ids)
                    # Internal module nodes survive (their file row is about
                    # to be replaced): detach them first so edges from
                    # unchanged files to them are not cascade-deleted.
                    self.connection.execute(
                        f"UPDATE graph_nodes SET file_id = NULL WHERE kind = 'module' "
                        f"AND file_id IN ({id_ph})",
                        tuple(changed_ids),
                    )
                    # Edges from unchanged files into changed files' nodes
                    # (cross-file calls, imports_symbol) die with the old
                    # node rows; capture them and restore by public id below.
                    for row in self.connection.execute(
                        "SELECT s.public_id AS source_pid, t.public_id AS target_pid, "
                        "e.kind AS kind, e.import_id AS import_id, e.file_id AS file_id, "
                        "e.start_line AS start_line, e.start_column AS start_column, "
                        "e.end_line AS end_line, e.end_column AS end_column, "
                        "e.metadata_json AS metadata_json, e.origin AS origin, "
                        "e.verification AS verification, e.confidence AS confidence, "
                        "e.extractor AS extractor, e.extractor_version AS extractor_version "
                        "FROM graph_edges e "
                        "JOIN graph_nodes s ON s.id = e.source_node_id "
                        "JOIN graph_nodes t ON t.id = e.target_node_id "
                        "JOIN files tf ON tf.id = t.file_id "
                        f"LEFT JOIN files sf ON sf.id = s.file_id "
                        f"WHERE tf.path IN ({placeholders}) "
                        f"AND (sf.path IS NULL OR sf.path NOT IN ({placeholders})) "
                        f"AND s.kind NOT IN ({memory_ph})",
                        (*changed_sorted, *changed_sorted),
                    ).fetchall():
                        captured_edges.append(dict(row))
                    self.connection.execute(
                        f"DELETE FROM search_docs WHERE public_id IN "
                        f"(SELECT public_id FROM graph_nodes WHERE file_id IN ({id_ph}))",
                        tuple(changed_ids),
                    )
                file_ids = {
                    path: file_id
                    for path, file_id in old_file_ids.items()
                    if path not in changed_paths
                }
                file_node_ids = {
                    str(row["path"]): int(row["id"])
                    for row in self.connection.execute(
                        "SELECT g.id AS id, f.path AS path FROM graph_nodes g "
                        "JOIN files f ON f.id = g.file_id WHERE g.kind = 'file'"
                    ).fetchall()
                    if str(row["path"]) in file_ids
                }
                module_node_ids = {
                    str(row["label"]): int(row["id"])
                    for row in self.connection.execute(
                        "SELECT id, label FROM graph_nodes WHERE kind = 'module'"
                    ).fetchall()
                }
                top_level_entities = {
                    (str(row["path"]), str(row["name"])): (
                        int(row["entity_id"]),
                        int(row["node_id"]),
                    )
                    for row in self.connection.execute(
                        "SELECT f.path AS path, e.name AS name, e.id AS entity_id, "
                        "g.id AS node_id FROM entities e "
                        "JOIN files f ON f.id = e.file_id "
                        "JOIN graph_nodes g ON g.entity_id = e.id "
                        "WHERE e.parent_entity_id IS NULL"
                    ).fetchall()
                    if str(row["path"]) in file_ids
                }
                entity_ids: dict[tuple[str, int], int] = {}
                entity_node_ids: dict[tuple[str, int], int] = {}
                if changed_module_names:
                    # Touched module nodes are recreated with fresh metadata
                    # by the phases below (their dependents are rewritten).
                    module_placeholders = ",".join("?" for _ in changed_module_names)
                    self.connection.execute(
                        f"DELETE FROM graph_nodes WHERE kind = 'module' "
                        f"AND label IN ({module_placeholders})",
                        tuple(sorted(changed_module_names)),
                    )
                    for name in changed_module_names:
                        module_node_ids.pop(name, None)
                if existing_changed:
                    self.connection.execute(
                        f"DELETE FROM files WHERE id IN ({id_ph})",
                        tuple(old_file_ids[path] for path in existing_changed),
                    )
                active_files = [s for s in scan.files if s.relative_path in changed_paths]
            else:
                self.connection.execute("DELETE FROM graph_edges")
                self.connection.execute("DELETE FROM imports")
                self.connection.execute("DELETE FROM graph_nodes")
                self.connection.execute("DELETE FROM entities")
                self.connection.execute("DELETE FROM files")
                self.connection.execute("DELETE FROM search_docs")
                file_ids = {}
                file_node_ids = {}
                entity_ids = {}
                entity_node_ids = {}
                top_level_entities = {}
                module_node_ids = {}
                active_files = list(scan.files)

            def insert_node(
                *,
                public_id: str,
                kind: str,
                label: str,
                file_id: int | None,
                entity_id: int | None,
                module_name: str | None,
                metadata: dict[str, Any],
                extractor: str,
                extractor_version: str,
            ) -> int:
                cursor = self.connection.execute(
                    "INSERT INTO graph_nodes (public_id, kind, label, file_id, entity_id, "
                    "module_name, metadata_json, origin, verification, confidence, extractor, "
                    "extractor_version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        public_id,
                        kind,
                        label,
                        file_id,
                        entity_id,
                        module_name,
                        _json(metadata),
                        ORIGIN,
                        VERIFICATION,
                        CONFIDENCE,
                        extractor,
                        extractor_version,
                        created_at,
                    ),
                )
                if cursor.lastrowid is None:
                    raise GraphError(f"could not insert graph node {public_id}")
                return int(cursor.lastrowid)

            def insert_edge(
                *,
                source_node_id: int,
                target_node_id: int,
                kind: str,
                file_id: int | None,
                span: SourceSpan,
                import_id: int | None = None,
                metadata: dict[str, Any] | None = None,
                extractor: str = EXTRACTOR_NAME,
                extractor_version: str = EXTRACTOR_VERSION,
                origin: str = ORIGIN,
                verification: str = VERIFICATION,
                confidence: float = CONFIDENCE,
            ) -> int:
                cursor = self.connection.execute(
                    "INSERT OR IGNORE INTO graph_edges (source_node_id, target_node_id, kind, "
                    "import_id, file_id, start_line, start_column, end_line, end_column, "
                    "metadata_json, origin, verification, confidence, extractor, "
                    "extractor_version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        source_node_id,
                        target_node_id,
                        kind,
                        import_id,
                        file_id,
                        span.start_line,
                        span.start_column,
                        span.end_line,
                        span.end_column,
                        _json(metadata or {}),
                        origin,
                        verification,
                        confidence,
                        extractor,
                        extractor_version,
                        created_at,
                    ),
                )
                return 1 if cursor.rowcount == 1 else 0

            def module_node(
                name: str,
                *,
                internal_path: str | None = None,
                unresolved: bool = False,
            ) -> int:
                existing = module_node_ids.get(name)
                if existing is not None:
                    return existing
                metadata: dict[str, Any] = {
                    "internal": internal_path is not None,
                    "path": internal_path,
                }
                if unresolved:
                    metadata["unresolved"] = True
                node_id = insert_node(
                    public_id=module_public_id(name),
                    kind="module",
                    label=name,
                    file_id=file_ids.get(internal_path) if internal_path else None,
                    entity_id=None,
                    module_name=name,
                    metadata=metadata,
                    extractor=RESOLVER_EXTRACTOR,
                    extractor_version=RESOLVER_VERSION,
                )
                module_node_ids[name] = node_id
                return node_id

            def find_exported(
                module_path: str, name: str, _seen: set[str] | None = None
            ) -> tuple[int, int] | None:
                """(entity_id, node_id) for ``name`` exported by ``module_path``.

                Follows ``from .core import Engine`` (and ``import *``) through
                package ``__init__`` re-exports, up to 3 hops, so projects that
                expose their API from ``__init__.py`` keep their links.
                """
                direct = top_level_entities.get((module_path, name))
                if direct is not None:
                    return direct
                seen = _seen if _seen is not None else set()
                if module_path in seen or len(seen) >= 3:
                    return None
                seen.add(module_path)
                parsed = parsed_by_path.get(module_path)
                source = scanned_by_path.get(module_path)
                if parsed is None or source is None:
                    return None
                for imp in parsed.imports:
                    if not imp.is_from:
                        continue
                    if imp.imported_name == "*":
                        wanted: str | None = name
                    elif imp.imported_name is not None and (imp.alias or imp.imported_name) == name:
                        wanted = imp.imported_name
                    else:
                        continue
                    _target_name, status, target_path = self._resolve_import_target(
                        source, parsed, imp, module_map, project_paths
                    )
                    if status != "resolved" or target_path is None or wanted is None:
                        continue
                    found = find_exported(target_path, wanted, seen)
                    if found is not None:
                        return found
                return None

            # ---------------------------------------------------------- files
            search_docs_skipped = 0
            for scanned in active_files:
                language = language_for_path(scanned.relative_path) or "python"
                cursor = self.connection.execute(
                    "INSERT INTO files (path, language, size_bytes, content_hash, mtime_ns, "
                    "parse_status, parse_error, indexed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        scanned.relative_path,
                        language,
                        scanned.size_bytes,
                        scanned.content_hash,
                        scanned.mtime_ns,
                        scanned.parse_status,
                        scanned.parse_error,
                        created_at,
                    ),
                )
                if cursor.lastrowid is None:
                    raise GraphError(f"could not insert file {scanned.relative_path}")
                file_id = int(cursor.lastrowid)
                file_ids[scanned.relative_path] = file_id
                if len(file_node_ids) < SEARCH_DOCS_LIMIT:
                    self.connection.execute(
                        "INSERT INTO search_docs (public_id, title, body) VALUES (?, ?, ?)",
                        (
                            file_public_id(scanned.relative_path),
                            scanned.relative_path,
                            f"{scanned.relative_path} {language}",
                        ),
                    )
                else:
                    search_docs_skipped += 1
                file_node_ids[scanned.relative_path] = insert_node(
                    public_id=file_public_id(scanned.relative_path),
                    kind="file",
                    label=scanned.relative_path,
                    file_id=file_id,
                    entity_id=None,
                    module_name=scanned.parsed.module_name if scanned.parsed else None,
                    metadata={
                        "parse_status": scanned.parse_status,
                        "module": scanned.parsed.module_name if scanned.parsed else None,
                        "is_test": _is_test_path(scanned.relative_path),
                    },
                    extractor=FILESYSTEM_EXTRACTOR,
                    extractor_version=FILESYSTEM_VERSION,
                )

            # ------------------------------------------------------- entities
            for scanned in active_files:
                parsed = scanned.parsed
                if parsed is None:
                    continue
                file_id = file_ids[scanned.relative_path]
                entity_extractor, entity_version = _extractor_for(scanned.relative_path)
                # The schema allows one entity per file + qualified name + kind.
                # A parser that emits the same key twice must not fail the whole
                # scan: the first wins, later ones reuse it (relations still map).
                entity_key_ids: dict[tuple[str, str], tuple[int, int]] = {}
                for index, entity in enumerate(parsed.entities):
                    duplicate = entity_key_ids.get((entity.qualified_name, entity.kind))
                    if duplicate is not None:
                        entity_ids[(scanned.relative_path, index)] = duplicate[0]
                        entity_node_ids[(scanned.relative_path, index)] = duplicate[1]
                        warnings.append(
                            f"duplicate entity skipped: {entity.kind} "
                            f"{entity.qualified_name} in {scanned.relative_path}"
                        )
                        continue
                    parent_id = (
                        entity_ids.get((scanned.relative_path, entity.parent_index))
                        if entity.parent_index is not None
                        else None
                    )
                    if entity.parent_index is not None and parent_id is None:
                        raise GraphError(
                            f"entity {entity.qualified_name} in {scanned.relative_path} "
                            "references a missing parent"
                        )
                    cursor = self.connection.execute(
                        "INSERT INTO entities (file_id, parent_entity_id, kind, name, "
                        "qualified_name, start_line, start_column, end_line, end_column, "
                        "is_async, origin, verification, confidence, extractor, "
                        "extractor_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            file_id,
                            parent_id,
                            entity.kind,
                            entity.name,
                            entity.qualified_name,
                            entity.span.start_line,
                            entity.span.start_column,
                            entity.span.end_line,
                            entity.span.end_column,
                            1 if entity.is_async else 0,
                            ORIGIN,
                            VERIFICATION,
                            CONFIDENCE,
                            entity_extractor,
                            entity_version,
                        ),
                    )
                    if cursor.lastrowid is None:
                        raise GraphError(
                            f"could not insert entity {entity.qualified_name} in "
                            f"{scanned.relative_path}"
                        )
                    entity_id = int(cursor.lastrowid)
                    entity_ids[(scanned.relative_path, index)] = entity_id
                    node_id = insert_node(
                        public_id=symbol_public_id(scanned.relative_path, entity.qualified_name),
                        kind=entity.kind,
                        label=entity.qualified_name,
                        file_id=file_id,
                        entity_id=entity_id,
                        module_name=parsed.module_name,
                        metadata={
                            "qualified_name": entity.qualified_name,
                            "name": entity.name,
                            "file": scanned.relative_path,
                            "is_async": entity.is_async,
                            **(
                                {"arity": entity.arity, "required_arity": entity.required_arity}
                                if entity.arity is not None
                                else {}
                            ),
                        },
                        extractor=entity_extractor,
                        extractor_version=entity_version,
                    )
                    if len(file_node_ids) + len(entity_node_ids) < SEARCH_DOCS_LIMIT:
                        self.connection.execute(
                            "INSERT INTO search_docs (public_id, title, body) VALUES (?, ?, ?)",
                            (
                                symbol_public_id(scanned.relative_path, entity.qualified_name),
                                entity.name,
                                f"{entity.qualified_name} {scanned.relative_path} {entity.kind}",
                            ),
                        )
                    else:
                        search_docs_skipped += 1
                    entity_node_ids[(scanned.relative_path, index)] = node_id
                    entity_key_ids[(entity.qualified_name, entity.kind)] = (entity_id, node_id)
                    if entity.parent_index is None:
                        # A later top-level redefinition wins at runtime; use it
                        # for import-symbol resolution.
                        top_level_entities[(scanned.relative_path, entity.name)] = (
                            entity_id,
                            node_id,
                        )
                    entity_total += 1

            # -------------------------------------------------------- modules
            for scanned in active_files:
                parsed = scanned.parsed
                if parsed is None or not parsed.module_name:
                    continue
                module_id = module_node(
                    parsed.module_name, internal_path=module_map.get(parsed.module_name)
                )
                edge_total += insert_edge(
                    source_node_id=file_node_ids[scanned.relative_path],
                    target_node_id=module_id,
                    kind="defines_module",
                    file_id=file_ids[scanned.relative_path],
                    span=SourceSpan(1, 1, 1, 1),
                    metadata={"module": parsed.module_name},
                    extractor=FILESYSTEM_EXTRACTOR,
                    extractor_version=FILESYSTEM_VERSION,
                )

            # ---------------------------------------------------- containment
            for scanned in active_files:
                parsed = scanned.parsed
                if parsed is None:
                    continue
                file_id = file_ids[scanned.relative_path]
                for index, entity in enumerate(parsed.entities):
                    target_id = entity_node_ids[(scanned.relative_path, index)]
                    if entity.parent_index is None:
                        source_id = file_node_ids[scanned.relative_path]
                    else:
                        source_id = entity_node_ids[(scanned.relative_path, entity.parent_index)]
                    edge_total += insert_edge(
                        source_node_id=source_id,
                        target_node_id=target_id,
                        kind="contains",
                        file_id=file_id,
                        span=entity.span,
                        metadata={"qualified_name": entity.qualified_name},
                    )

            # ------------------------------------------------------ relations
            relation_totals: dict[str, int] = {}
            for scanned in active_files:
                parsed = scanned.parsed
                if parsed is None or not parsed.relations:
                    continue
                relation_totals[scanned.relative_path] = len(parsed.relations)
                file_id = file_ids[scanned.relative_path]
                source_node = file_node_ids[scanned.relative_path]
                name_nodes: dict[str, tuple[int, int]] = {}
                for (path, name), pair in top_level_entities.items():
                    if path == scanned.relative_path:
                        name_nodes.setdefault(name, pair)
                for rel in parsed.relations[:RELATION_LIMIT]:
                    if rel.source_index is not None and 0 <= rel.source_index < len(
                        parsed.entities
                    ):
                        source = entity_node_ids.get(
                            (scanned.relative_path, rel.source_index), source_node
                        )
                    else:
                        source = source_node
                    target: int | None = None
                    resolution = "unresolved"
                    if rel.resolved_index is not None:
                        target = entity_node_ids.get((scanned.relative_path, rel.resolved_index))
                        if target is not None:
                            resolution = "resolved"
                    bridge: str | None = None
                    if target is None and rel.target_name.startswith(("tauri:", "cli:")):
                        if rel.target_name.startswith("tauri:"):
                            registry = tauri_registry
                            key = rel.target_name[len("tauri:") :]
                            bridge_kind = "tauri_invoke"
                        else:
                            registry = cli_registry
                            key = rel.target_name[len("cli:") :]
                            bridge_kind = "rust_cli"
                        location = registry.get(key)
                        if location is not None:
                            target = entity_node_ids.get(location)
                            if target is None:
                                # Unchanged file in incremental mode: resolve
                                # the already-stored node by its public id.
                                owner_path, owner_index = location
                                owner = parsed_by_path.get(owner_path)
                                if owner is not None and 0 <= owner_index < len(owner.entities):
                                    owner_pid = symbol_public_id(
                                        owner_path, owner.entities[owner_index].qualified_name
                                    )
                                    row = self.connection.execute(
                                        "SELECT id FROM graph_nodes WHERE public_id = ?",
                                        (owner_pid,),
                                    ).fetchone()
                                    target = int(row[0]) if row is not None else None
                        if target is None:
                            continue  # no matching bridge endpoint: invent nothing
                        resolution = "resolved"
                        bridge = bridge_kind
                    cross_file = False
                    if (
                        target is None
                        and rel.import_index is not None
                        and rel.call_name
                        and 0 <= rel.import_index < len(parsed.imports)
                    ):
                        # Cross-file call: follow the import to the exact symbol.
                        imp = parsed.imports[rel.import_index]
                        base_name, _status, base_path = self._resolve_import_target(
                            scanned, parsed, imp, module_map, project_paths
                        )
                        module_path = base_path
                        if rel.via_attribute and imp.is_from:
                            module_path = module_map.get(f"{base_name}.{imp.imported_name}")
                        if module_path is not None:
                            pair = find_exported(module_path, rel.call_name)
                            if pair is not None:
                                target = pair[1]
                                resolution = "resolved"
                                cross_file = True
                    if target is None and not rel.via_attribute and rel.target_name in name_nodes:
                        target = name_nodes[rel.target_name][1]
                        resolution = "resolved"
                    if target is None and rel.kind == "inherits":
                        # Base class imported (possibly re-exported) from
                        # another module: Sub(Engine) where Engine comes from
                        # ``from pkg import Engine``.
                        for imp in parsed.imports:
                            if not imp.is_from:
                                continue
                            if (imp.alias or imp.imported_name) != rel.target_name:
                                continue
                            _bn, status, tpath = self._resolve_import_target(
                                scanned, parsed, imp, module_map, project_paths
                            )
                            if status != "resolved" or tpath is None:
                                continue
                            pair = find_exported(tpath, imp.imported_name or rel.target_name)
                            if pair is not None:
                                target = pair[1]
                                resolution = "resolved"
                                cross_file = True
                                break
                    if target is None and rel.via_attribute:
                        continue
                    if target is None and rel.target_name in module_map:
                        target = module_node(
                            rel.target_name, internal_path=module_map[rel.target_name]
                        )
                        resolution = "resolved"
                    if target is None:
                        target = module_node(rel.target_name, unresolved=True)
                    if target == source:
                        continue
                    inferred = rel.kind == "calls"
                    link = (
                        "unresolved"
                        if resolution != "resolved"
                        else "import-matched"
                        if cross_file
                        else "same-file"
                        if rel.resolved_index is not None
                        else "name-matched"
                    )
                    edge_total += insert_edge(
                        source_node_id=source,
                        target_node_id=target,
                        kind=rel.kind,
                        file_id=file_id,
                        span=rel.span,
                        metadata={
                            "resolution": resolution,
                            "link": link,
                            "syntactic": True,
                            "confidence_label": "INFERRED" if inferred else "EXTRACTED",
                            **({"resolved_via": "import"} if cross_file else {}),
                            **({"bridge": bridge} if bridge else {}),
                        },
                        extractor=_extractor_for(scanned.relative_path)[0],
                        extractor_version=_extractor_for(scanned.relative_path)[1],
                        origin="inferred" if inferred else "extracted",
                        verification="unverified",
                        confidence=(0.95 if cross_file else 0.8) if inferred else CONFIDENCE,
                    )

            # --------------------------------------------------- partial data
            # Anything the writer had to cut or skip is said out loud in the
            # scan warnings instead of disappearing silently.
            partial_files = [
                f"{scanned.relative_path}: {scanned.parse_error or scanned.parse_status}"
                for scanned in active_files
                if scanned.parse_status != "ok"
            ]
            if partial_files:
                warnings.append(
                    f"{len(partial_files)} file(s) parsed partially or with warnings: "
                    + "; ".join(partial_files[:8])
                    + (f"; and {len(partial_files) - 8} more" if len(partial_files) > 8 else "")
                )
            cut_relations = [
                f"{path} ({total} relations, {RELATION_LIMIT} kept)"
                for path, total in sorted(relation_totals.items())
                if total > RELATION_LIMIT
            ]
            if cut_relations:
                warnings.append(
                    f"{len(cut_relations)} file(s) had relations truncated at "
                    f"RELATION_LIMIT={RELATION_LIMIT}: "
                    + ", ".join(cut_relations[:8])
                    + (f"; and {len(cut_relations) - 8} more" if len(cut_relations) > 8 else "")
                )
            if search_docs_skipped:
                warnings.append(
                    f"search index truncated at SEARCH_DOCS_LIMIT={SEARCH_DOCS_LIMIT}: "
                    f"{search_docs_skipped} entry(ies) not indexed (search misses them)"
                )

            # -------------------------------------------------------- imports
            for scanned in active_files:
                parsed = scanned.parsed
                if parsed is None:
                    continue
                file_id = file_ids[scanned.relative_path]
                source_node_id = file_node_ids[scanned.relative_path]
                for parsed_import in parsed.imports:
                    target_name, resolution, target_path = self._resolve_import_target(
                        scanned, parsed, parsed_import, module_map, project_paths
                    )
                    module_id = module_node(
                        target_name,
                        internal_path=target_path,
                        unresolved=resolution == "unresolved",
                    )
                    # The target module node is stored for external and
                    # unresolved imports too; ``resolution`` says whether it
                    # maps to a project file.
                    resolved_module_id = module_id

                    resolved_entity_id: int | None = None
                    resolved_entity_node_id: int | None = None
                    submodule_name: str | None = None
                    if (
                        parsed_import.is_from
                        and parsed_import.imported_name
                        and parsed_import.imported_name != "*"
                    ):
                        if target_path is not None:
                            resolved = find_exported(target_path, parsed_import.imported_name)
                            if resolved is not None:
                                resolved_entity_id, resolved_entity_node_id = resolved
                        candidate = (
                            f"{target_name}.{parsed_import.imported_name}"
                            if target_name
                            else parsed_import.imported_name
                        )
                        if candidate in module_map:
                            submodule_name = candidate

                    cursor = self.connection.execute(
                        "INSERT INTO imports (file_id, module, imported_name, alias, is_from, "
                        "level, start_line, start_column, end_line, end_column, resolution, "
                        "resolved_module_node_id, resolved_entity_id, origin, verification, "
                        "confidence, extractor, extractor_version) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            file_id,
                            parsed_import.module,
                            parsed_import.imported_name,
                            parsed_import.alias,
                            1 if parsed_import.is_from else 0,
                            parsed_import.level,
                            parsed_import.span.start_line,
                            parsed_import.span.start_column,
                            parsed_import.span.end_line,
                            parsed_import.span.end_column,
                            resolution,
                            resolved_module_id,
                            resolved_entity_id,
                            ORIGIN,
                            VERIFICATION,
                            CONFIDENCE,
                            EXTRACTOR_NAME,
                            EXTRACTOR_VERSION,
                        ),
                    )
                    if cursor.lastrowid is None:
                        raise GraphError(
                            f"could not insert import {parsed_import.module} in "
                            f"{scanned.relative_path}"
                        )
                    import_id = int(cursor.lastrowid)
                    import_total += 1
                    if resolution == "unresolved":
                        unresolved_total += 1
                        unresolved_names.append(
                            f"{scanned.relative_path}: {parsed_import.module} "
                            f"(line {parsed_import.span.start_line})"
                        )

                    edge_total += insert_edge(
                        source_node_id=source_node_id,
                        target_node_id=module_id,
                        kind="imports",
                        file_id=file_id,
                        span=parsed_import.span,
                        import_id=import_id,
                        metadata={"module": target_name},
                        extractor=RESOLVER_EXTRACTOR,
                        extractor_version=RESOLVER_VERSION,
                    )
                    if submodule_name is not None and submodule_name != target_name:
                        submodule_id = module_node(
                            submodule_name, internal_path=module_map.get(submodule_name)
                        )
                        edge_total += insert_edge(
                            source_node_id=source_node_id,
                            target_node_id=submodule_id,
                            kind="imports",
                            file_id=file_id,
                            span=parsed_import.name_span or parsed_import.span,
                            import_id=import_id,
                            metadata={"module": submodule_name, "via": "submodule"},
                            extractor=RESOLVER_EXTRACTOR,
                            extractor_version=RESOLVER_VERSION,
                        )
                    if resolved_entity_node_id is not None:
                        edge_total += insert_edge(
                            source_node_id=source_node_id,
                            target_node_id=resolved_entity_node_id,
                            kind="imports_symbol",
                            file_id=file_id,
                            span=parsed_import.name_span or parsed_import.span,
                            import_id=import_id,
                            metadata={
                                "module": target_name,
                                "imported_name": parsed_import.imported_name,
                            },
                            extractor=RESOLVER_EXTRACTOR,
                            extractor_version=RESOLVER_VERSION,
                        )

            if unresolved_total:
                shown = ", ".join(unresolved_names[:8])
                extra = (
                    f"; and {unresolved_total - 8} more (zenlo query unresolved-imports)"
                    if unresolved_total > 8
                    else ""
                )
                warnings.append(
                    f"{unresolved_total} unresolved import(s) could not be resolved "
                    f"inside the project: {shown}{extra}"
                )

            # ---------------------------------------------------------- tests
            for scanned in active_files:
                parsed = scanned.parsed
                if parsed is None or not _is_test_path(scanned.relative_path):
                    continue
                source_node_id = file_node_ids[scanned.relative_path]
                for parsed_import in parsed.imports:
                    target_name, resolution, target_path = self._resolve_import_target(
                        scanned, parsed, parsed_import, module_map, project_paths
                    )
                    if (
                        resolution == "resolved"
                        and target_path
                        and target_path != scanned.relative_path
                    ):
                        target = module_node(target_name, internal_path=target_path)
                        edge_total += insert_edge(
                            source_node_id=source_node_id,
                            target_node_id=target,
                            kind="tests",
                            file_id=file_ids[scanned.relative_path],
                            span=parsed_import.span,
                            metadata={"resolution": "resolved", "target_path": target_path},
                            extractor=FILESYSTEM_EXTRACTOR,
                            extractor_version=FILESYSTEM_VERSION,
                        )

            if incremental:
                # Restore edges from unchanged files into recreated nodes.
                public_ids = {
                    str(row["public_id"]): int(row["id"])
                    for row in self.connection.execute(
                        "SELECT public_id, id FROM graph_nodes"
                    ).fetchall()
                }
                for edge in captured_edges:
                    source_id = public_ids.get(str(edge["source_pid"]))
                    target_id = public_ids.get(str(edge["target_pid"]))
                    if source_id is None or target_id is None:
                        continue
                    edge_total += insert_edge(
                        source_node_id=source_id,
                        target_node_id=target_id,
                        kind=str(edge["kind"]),
                        file_id=int(edge["file_id"]) if edge["file_id"] is not None else None,
                        span=SourceSpan(
                            int(edge["start_line"]),
                            int(edge["start_column"]),
                            int(edge["end_line"])
                            if edge["end_line"] is not None
                            else int(edge["start_line"]),
                            int(edge["end_column"])
                            if edge["end_column"] is not None
                            else int(edge["start_column"]),
                        ),
                        import_id=int(edge["import_id"]) if edge["import_id"] is not None else None,
                        metadata=json.loads(str(edge["metadata_json"] or "{}")),
                        extractor=str(edge["extractor"]),
                        extractor_version=str(edge["extractor_version"]),
                        origin=str(edge["origin"]),
                        verification=str(edge["verification"]),
                        confidence=float(edge["confidence"]),
                    )
                # Imports in unchanged files may have lost resolved_entity_id
                # when the target entity row was replaced; repair from parsed.
                for scanned in scan.files:
                    if scanned.relative_path in changed_paths or scanned.parsed is None:
                        continue
                    for parsed_import in scanned.parsed.imports:
                        if not (parsed_import.is_from and parsed_import.imported_name):
                            continue
                        _name, resolution2, target_path = self._resolve_import_target(
                            scanned, scanned.parsed, parsed_import, module_map, project_paths
                        )
                        if resolution2 != "resolved" or target_path is None:
                            continue
                        pair = top_level_entities.get((target_path, parsed_import.imported_name))
                        if pair is None:
                            continue
                        self.connection.execute(
                            "UPDATE imports SET resolved_entity_id = ? WHERE file_id = ? "
                            "AND module = ? AND imported_name = ? AND start_line = ? "
                            "AND start_column = ?",
                            (
                                pair[0],
                                file_ids[scanned.relative_path],
                                parsed_import.module,
                                parsed_import.imported_name,
                                parsed_import.span.start_line,
                                parsed_import.span.start_column,
                            ),
                        )
                # Module nodes detached before the delete get their file back
                # (a full rewrite stores the internal file id on them).
                self.connection.execute(
                    "UPDATE graph_nodes SET file_id = "
                    "(SELECT id FROM files WHERE path = json_extract(metadata_json, '$.path')) "
                    "WHERE kind = 'module' AND file_id IS NULL "
                    "AND json_extract(metadata_json, '$.path') IS NOT NULL"
                )
                # Module nodes nobody references anymore (e.g. an external
                # import removed from the edited file) would not exist in a
                # full rewrite; drop them to keep the graphs identical.
                self.connection.execute(
                    "DELETE FROM graph_nodes WHERE kind = 'module' AND id NOT IN "
                    "(SELECT source_node_id FROM graph_edges "
                    "UNION SELECT target_node_id FROM graph_edges) "
                    "AND id NOT IN (SELECT resolved_module_node_id FROM imports "
                    "WHERE resolved_module_node_id IS NOT NULL)"
                )
                memory_ph = ",".join("'" + kind + "'" for kind in KINDS)
                entity_total = int(
                    self.connection.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
                )
                import_total = int(
                    self.connection.execute("SELECT COUNT(*) FROM imports").fetchone()[0]
                )
                edge_total = int(
                    self.connection.execute(
                        f"SELECT COUNT(*) FROM graph_edges e WHERE NOT EXISTS "
                        f"(SELECT 1 FROM graph_nodes n WHERE n.id IN "
                        f"(e.source_node_id, e.target_node_id) AND n.kind IN ({memory_ph}))"
                    ).fetchone()[0]
                )
                nodes_total = int(
                    self.connection.execute(
                        f"SELECT COUNT(*) FROM graph_nodes WHERE kind NOT IN ({memory_ph})"
                    ).fetchone()[0]
                )
                warnings = [
                    w for w in warnings if "unresolved import(s) could not be resolved" not in w
                ]
                unresolved_rows = self.connection.execute(
                    "SELECT f.path AS path, i.module AS module, i.start_line AS line "
                    "FROM imports i JOIN files f ON f.id = i.file_id "
                    "WHERE i.resolution = 'unresolved' ORDER BY f.path, i.start_line"
                ).fetchall()
                unresolved_total = len(unresolved_rows)
                unresolved_names = [
                    f"{row['path']}: {row['module']} (line {row['line']})"
                    for row in unresolved_rows
                ]
                if unresolved_total:
                    shown = ", ".join(unresolved_names[:8])
                    extra = (
                        f"; and {unresolved_total - 8} more (zenlo query unresolved-imports)"
                        if unresolved_total > 8
                        else ""
                    )
                    warnings.append(
                        f"{unresolved_total} unresolved import(s) could not be resolved "
                        f"inside the project: {shown}{extra}"
                    )

            # -------------------------------------------------- parse snapshots
            for scanned in active_files:
                if scanned.parsed is None or scanned.relative_path not in file_ids:
                    continue
                self.connection.execute(
                    "INSERT INTO file_snapshots (file_id, content_hash, payload_json, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        file_ids[scanned.relative_path],
                        scanned.content_hash,
                        snapshot_to_storage(scanned.parsed),
                        created_at,
                    ),
                )

            # Authoritative memory is re-projected inside the same transaction
            # so a scan can never drop or duplicate project-memory nodes/edges.
            rebuild_memory_graph(self.connection)

            if budget_check is not None:
                # This runs while the transaction is still open. A cap breach
                # rolls the whole snapshot back, preserving the previous graph.
                budget_check()

            self.connection.execute("UPDATE project SET updated_at = ? WHERE id = 1", (created_at,))
            if run_id is not None:
                finished_at = utc_now_iso()
                self.connection.execute(
                    "UPDATE indexing_runs SET finished_at = ?, status = 'completed', "
                    "files_seen = ?, files_parsed = ?, files_failed = ?, entities_found = ?, "
                    "imports_found = ?, nodes_written = ?, edges_written = ?, error = NULL "
                    "WHERE id = ?",
                    (
                        finished_at,
                        len(scan.files),
                        sum(1 for file in scan.files if file.parsed is not None),
                        scan.failed_count,
                        entity_total,
                        import_total,
                        (
                            nodes_total
                            if nodes_total is not None
                            else len(file_node_ids) + len(entity_node_ids) + len(module_node_ids)
                        ),
                        edge_total,
                        run_id,
                    ),
                )
                self.connection.execute(
                    "INSERT INTO index_metadata (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                    "updated_at = excluded.updated_at",
                    ("last_scan_id", str(run_id), finished_at),
                )
                self.connection.execute(
                    "INSERT INTO index_metadata (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                    "updated_at = excluded.updated_at",
                    (
                        "last_scan_warnings",
                        _json({"warnings": warnings + list(scan.warnings)}),
                        finished_at,
                    ),
                )

        return WriteResult(
            files=len(scan.files),
            entities=entity_total,
            imports=import_total,
            nodes=(
                nodes_total
                if nodes_total is not None
                else len(file_node_ids) + len(entity_node_ids) + len(module_node_ids)
            ),
            edges=edge_total,
            unresolved_imports=unresolved_total,
            warnings=tuple(warnings),
        )

    def _resolve_import_target(
        self,
        scanned: ScannedFile,
        parsed: ParsedFile,
        parsed_import: ParsedImport,
        module_map: dict[str, str],
        project_paths: frozenset[str] = frozenset(),
    ) -> tuple[str, str, str | None]:
        language = language_for_path(scanned.relative_path)
        if language in ("javascript", "typescript", "tsx") and parsed_import.module.startswith("."):
            base = parsed_import.module.lstrip(".")
            directory = str(Path(scanned.relative_path).parent).replace("\\", "/")
            if directory == ".":
                directory = ""
            candidate = (f"{directory}/{base}" if directory else base).lstrip("/")
            parts = [part for part in candidate.split("/") if part not in ("", ".")]
            resolved: list[str] = []
            for part in parts:
                if part == "..":
                    if resolved:
                        resolved.pop()
                    continue
                resolved.append(part)
            stem = "/".join(resolved)
            exts = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json")
            attempts = [stem] if Path(stem).suffix else []
            attempts.extend(stem + ext for ext in exts)
            attempts.extend(f"{stem}/index{ext}" for ext in exts)
            for attempt in attempts:
                if attempt in project_paths:
                    return attempt, "resolved", attempt
            return stem, "unresolved", None
        if self.root is not None and language in ("javascript", "typescript", "tsx"):
            matched, found = resolve_alias(
                self.root, scanned.relative_path, parsed_import.module, project_paths
            )
            if found:
                return found, "resolved", found
            if matched:
                return parsed_import.module, "unresolved", None
        if parsed_import.level == 0:
            target = parsed_import.module
            if target in module_map:
                return target, "resolved", module_map[target]
            return target, "external", None

        raw = "." * parsed_import.level + parsed_import.module
        module_name = parsed.module_name
        if not module_name:
            return raw, "unresolved", None

        is_package = scanned.relative_path == "__init__.py" or scanned.relative_path.endswith(
            "/__init__.py"
        )
        package_parts = module_name.split(".")
        if not is_package:
            package_parts = package_parts[:-1]
        levels_up = parsed_import.level - 1
        if levels_up > len(package_parts):
            return raw, "unresolved", None
        if levels_up:
            package_parts = package_parts[:-levels_up]
        suffix_parts = [part for part in parsed_import.module.split(".") if part]
        target_parts = package_parts + suffix_parts
        target = ".".join(target_parts)
        if not target:
            return raw, "unresolved", None
        if target in module_map:
            return target, "resolved", module_map[target]
        return target, "unresolved", None
