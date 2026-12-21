"""Read-only graph queries used by the CLI, status, and HTML exporter."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from typing import Any

from zenlo.core.graph.models import (
    EdgeRecord,
    EntityRecord,
    FileRecord,
    ImportRecord,
    Neighborhood,
    NodeDetails,
    NodeRecord,
)
from zenlo.core.storage.database import Database
from zenlo.foundation.errors import QueryError

NODE_KINDS = frozenset(
    {
        "file",
        "class",
        "function",
        "method",
        "module",
        "interface",
        "enum",
        "type",
        "namespace",
        "key",
        "value",
        "array",
        "heading",
    }
)
EDGE_KINDS = frozenset(
    {
        "contains",
        "defines_module",
        "imports",
        "imports_symbol",
        "exports",
        "calls",
        "inherits",
        "implements",
        "references_type",
        "references_symbol",
        "re_exports",
        "declares_dependency",
        "documents",
        "tests",
        "configures",
        "uses_component",
        "references_config",
        "references",
    }
)


def _metadata(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _like(pattern: str) -> str:
    escaped = pattern.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class GraphReader:
    """Typed queries over the authoritative graph."""

    def __init__(self, database: Database) -> None:
        self.db = database
        self.connection = database.connection

    # ------------------------------------------------------------------ nodes
    def _node_select(self) -> str:
        return (
            "SELECT n.id, n.public_id, n.kind, n.label, n.file_id, n.entity_id, "
            "n.module_name, n.metadata_json, n.origin, n.verification, n.confidence, "
            "n.extractor, n.extractor_version, f.path AS file_path, "
            "e.start_line AS entity_start_line, e.start_column AS entity_start_column, "
            "e.end_line AS entity_end_line, e.end_column AS entity_end_column "
            "FROM graph_nodes n LEFT JOIN files f ON f.id = n.file_id "
            "LEFT JOIN entities e ON e.id = n.entity_id"
        )

    def _node_from_row(self, row: sqlite3.Row) -> NodeRecord:
        return NodeRecord(
            id=int(row["id"]),
            public_id=str(row["public_id"]),
            kind=str(row["kind"]),
            label=str(row["label"]),
            file_path=str(row["file_path"]) if row["file_path"] is not None else None,
            entity_id=int(row["entity_id"]) if row["entity_id"] is not None else None,
            module_name=str(row["module_name"]) if row["module_name"] is not None else None,
            metadata=_metadata(row["metadata_json"]),
            origin=str(row["origin"]),
            verification=str(row["verification"]),
            confidence=float(row["confidence"]),
            extractor=str(row["extractor"]),
            extractor_version=str(row["extractor_version"]),
            start_line=(
                int(row["entity_start_line"]) if row["entity_start_line"] is not None else None
            ),
            start_column=(
                int(row["entity_start_column"]) if row["entity_start_column"] is not None else None
            ),
            end_line=(int(row["entity_end_line"]) if row["entity_end_line"] is not None else None),
            end_column=(
                int(row["entity_end_column"]) if row["entity_end_column"] is not None else None
            ),
        )

    def get_node(self, public_id: str) -> NodeRecord:
        row = self.connection.execute(
            self._node_select() + " WHERE n.public_id = ?", (public_id,)
        ).fetchone()
        if row is None:
            raise QueryError(f"graph node not found: {public_id}")
        return self._node_from_row(row)

    def all_nodes(self) -> tuple[NodeRecord, ...]:
        rows = self.connection.execute(self._node_select() + " ORDER BY n.public_id").fetchall()
        return tuple(self._node_from_row(row) for row in rows)

    def search(self, text: str, *, limit: int = 50) -> tuple[NodeRecord, ...]:
        query = text.strip()
        if not query:
            return ()
        limit = max(1, min(int(limit), 500))
        rows = self.connection.execute(
            self._node_select()
            + " WHERE n.label LIKE ? ESCAPE '\\' OR n.public_id LIKE ? ESCAPE '\\'"
            + " ORDER BY n.public_id LIMIT ?",
            (_like(query), _like(query), limit),
        ).fetchall()
        return tuple(self._node_from_row(row) for row in rows)

    # ------------------------------------------------------------------ edges
    def _edge_select(self) -> str:
        return (
            "SELECT e.id, e.source_node_id, e.target_node_id, e.kind, e.start_line, "
            "e.start_column, e.end_line, e.end_column, e.metadata_json, e.origin, "
            "e.verification, e.confidence, e.extractor, e.extractor_version, "
            "s.public_id AS source_public_id, t.public_id AS target_public_id "
            "FROM graph_edges e "
            "JOIN graph_nodes s ON s.id = e.source_node_id "
            "JOIN graph_nodes t ON t.id = e.target_node_id"
        )

    def _edge_from_row(self, row: sqlite3.Row, direction: str | None = None) -> EdgeRecord:
        return EdgeRecord(
            id=int(row["id"]),
            source_public_id=str(row["source_public_id"]),
            target_public_id=str(row["target_public_id"]),
            kind=str(row["kind"]),
            start_line=int(row["start_line"]),
            start_column=int(row["start_column"]),
            end_line=int(row["end_line"]) if row["end_line"] is not None else None,
            end_column=int(row["end_column"]) if row["end_column"] is not None else None,
            metadata=_metadata(row["metadata_json"]),
            direction=direction,
            origin=str(row["origin"]),
            verification=str(row["verification"]),
            confidence=float(row["confidence"]),
            extractor=str(row["extractor"]),
            extractor_version=str(row["extractor_version"]),
        )

    def all_edges(self) -> tuple[EdgeRecord, ...]:
        rows = self.connection.execute(
            self._edge_select()
            + " ORDER BY e.kind, source_public_id, target_public_id, e.start_line, e.start_column"
        ).fetchall()
        return tuple(self._edge_from_row(row) for row in rows)

    def relationships(
        self,
        *,
        kind: str | None = None,
        node_public_id: str | None = None,
        limit: int | None = None,
    ) -> tuple[EdgeRecord, ...]:
        if kind is not None and kind not in EDGE_KINDS:
            raise QueryError(
                f"unknown relationship kind: {kind}; expected one of "
                + ", ".join(sorted(EDGE_KINDS))
            )
        sql = self._edge_select()
        conditions: list[str] = []
        parameters: list[Any] = []
        if kind is not None:
            conditions.append("e.kind = ?")
            parameters.append(kind)
        if node_public_id is not None:
            self.get_node(node_public_id)  # Fail clearly instead of returning empty.
            conditions.append("(s.public_id = ? OR t.public_id = ?)")
            parameters.extend([node_public_id, node_public_id])
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY e.kind, source_public_id, target_public_id, e.start_line, e.start_column"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(1, min(int(limit), 100_000)))
        rows = self.connection.execute(sql, tuple(parameters)).fetchall()
        return tuple(self._edge_from_row(row) for row in rows)

    def node_details(self, public_id: str) -> NodeDetails:
        node = self.get_node(public_id)
        outgoing_rows = self.connection.execute(
            self._edge_select() + " WHERE e.source_node_id = ? "
            "ORDER BY e.kind, target_public_id, e.start_line, e.start_column",
            (node.id,),
        ).fetchall()
        incoming_rows = self.connection.execute(
            self._edge_select() + " WHERE e.target_node_id = ? "
            "ORDER BY e.kind, source_public_id, e.start_line, e.start_column",
            (node.id,),
        ).fetchall()
        return NodeDetails(
            node=node,
            outgoing=tuple(self._edge_from_row(row, "out") for row in outgoing_rows),
            incoming=tuple(self._edge_from_row(row, "in") for row in incoming_rows),
        )

    def neighbors(
        self,
        public_id: str,
        *,
        depth: int = 1,
        edge_kinds: Iterable[str] | None = None,
    ) -> Neighborhood:
        start = self.get_node(public_id)
        if not isinstance(depth, int) or isinstance(depth, bool) or depth < 0:
            raise QueryError("depth must be a non-negative integer")
        if depth > 10:
            raise QueryError("depth is limited to 10")
        kinds = tuple(sorted(set(edge_kinds))) if edge_kinds is not None else ()
        unknown = [kind for kind in kinds if kind not in EDGE_KINDS]
        if unknown:
            raise QueryError("unknown relationship kind(s): " + ", ".join(unknown))

        visited = {start.id}
        frontier = {start.id}
        edge_rows: dict[int, tuple[sqlite3.Row, str]] = {}
        for _ in range(depth):
            if not frontier:
                break
            placeholders = ",".join("?" for _ in frontier)
            sql = self._edge_select() + (
                f" WHERE (e.source_node_id IN ({placeholders}) "
                f"OR e.target_node_id IN ({placeholders}))"
            )
            parameters: list[Any] = [*sorted(frontier), *sorted(frontier)]
            if kinds:
                sql += " AND e.kind IN (" + ",".join("?" for _ in kinds) + ")"
                parameters.extend(kinds)
            rows = self.connection.execute(sql, tuple(parameters)).fetchall()
            next_frontier: set[int] = set()
            for row in rows:
                edge_id = int(row["id"])
                source_id = int(row["source_node_id"])
                target_id = int(row["target_node_id"])
                source_in = source_id in frontier
                target_in = target_id in frontier
                if not source_in and not target_in:
                    continue
                direction = "both" if source_in and target_in else ("out" if source_in else "in")
                edge_rows[edge_id] = (row, direction)
                if source_in and target_id not in visited:
                    next_frontier.add(target_id)
                if target_in and source_id not in visited:
                    next_frontier.add(source_id)
            visited.update(next_frontier)
            frontier = next_frontier

        node_rows = self._nodes_by_ids(visited - {start.id})
        edges = [self._edge_from_row(row, direction) for row, direction in edge_rows.values()]
        edges.sort(
            key=lambda edge: (
                edge.kind,
                edge.source_public_id,
                edge.target_public_id,
                edge.start_line,
                edge.start_column,
            )
        )
        return Neighborhood(start=start, nodes=node_rows, edges=tuple(edges))

    def _nodes_by_ids(self, ids: set[int]) -> tuple[NodeRecord, ...]:
        if not ids:
            return ()
        placeholders = ",".join("?" for _ in ids)
        rows = self.connection.execute(
            self._node_select() + f" WHERE n.id IN ({placeholders}) ORDER BY n.public_id",
            tuple(sorted(ids)),
        ).fetchall()
        return tuple(self._node_from_row(row) for row in rows)

    # ------------------------------------------------------------------ files
    def files(self, *, pattern: str | None = None) -> tuple[FileRecord, ...]:
        sql = (
            "SELECT f.path, f.language, f.size_bytes, f.content_hash, f.parse_status, "
            "f.parse_error, f.indexed_at, "
            "(SELECT COUNT(*) FROM entities e WHERE e.file_id = f.id) AS entity_count "
            "FROM files f"
        )
        parameters: list[Any] = []
        if pattern:
            sql += " WHERE f.path LIKE ? ESCAPE '\\'"
            parameters.append(_like(pattern))
        sql += " ORDER BY f.path"
        rows = self.connection.execute(sql, tuple(parameters)).fetchall()
        return tuple(
            FileRecord(
                path=str(row["path"]),
                language=str(row["language"]),
                size_bytes=int(row["size_bytes"]),
                content_hash=str(row["content_hash"]),
                parse_status=str(row["parse_status"]),
                parse_error=str(row["parse_error"]) if row["parse_error"] else None,
                indexed_at=str(row["indexed_at"]),
                entity_count=int(row["entity_count"]),
            )
            for row in rows
        )

    # --------------------------------------------------------------- entities
    def entities(
        self,
        *,
        kinds: Sequence[str] | None = None,
        pattern: str | None = None,
        file_path: str | None = None,
    ) -> tuple[EntityRecord, ...]:
        sql = (
            "SELECT e.id, e.kind, e.name, e.qualified_name, e.start_line, e.start_column, "
            "e.end_line, e.end_column, e.is_async, f.path AS file_path, "
            "n.public_id AS public_id, pn.public_id AS parent_public_id "
            "FROM entities e "
            "JOIN files f ON f.id = e.file_id "
            "JOIN graph_nodes n ON n.entity_id = e.id "
            "LEFT JOIN entities p ON p.id = e.parent_entity_id "
            "LEFT JOIN graph_nodes pn ON pn.entity_id = p.id"
        )
        conditions: list[str] = []
        parameters: list[Any] = []
        if kinds:
            cleaned = [kind for kind in kinds if kind]
            unknown = [kind for kind in cleaned if kind not in {"class", "function", "method"}]
            if unknown:
                raise QueryError("unknown entity kind(s): " + ", ".join(unknown))
            conditions.append("e.kind IN (" + ",".join("?" for _ in cleaned) + ")")
            parameters.extend(cleaned)
        if pattern:
            conditions.append("(e.name LIKE ? ESCAPE '\\' OR e.qualified_name LIKE ? ESCAPE '\\')")
            parameters.extend([_like(pattern), _like(pattern)])
        if file_path:
            conditions.append("f.path = ?")
            parameters.append(file_path)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY f.path, e.start_line, e.qualified_name"
        rows = self.connection.execute(sql, tuple(parameters)).fetchall()
        return tuple(
            EntityRecord(
                public_id=str(row["public_id"]),
                file_path=str(row["file_path"]),
                kind=str(row["kind"]),
                name=str(row["name"]),
                qualified_name=str(row["qualified_name"]),
                parent_public_id=(
                    str(row["parent_public_id"]) if row["parent_public_id"] else None
                ),
                start_line=int(row["start_line"]),
                start_column=int(row["start_column"]),
                end_line=int(row["end_line"]),
                end_column=int(row["end_column"]),
                is_async=bool(row["is_async"]),
            )
            for row in rows
        )

    def classes(
        self, *, pattern: str | None = None, file_path: str | None = None
    ) -> tuple[EntityRecord, ...]:
        return self.entities(kinds=("class",), pattern=pattern, file_path=file_path)

    def functions(
        self, *, pattern: str | None = None, file_path: str | None = None
    ) -> tuple[EntityRecord, ...]:
        return self.entities(kinds=("function", "method"), pattern=pattern, file_path=file_path)

    # ---------------------------------------------------------------- imports
    def imports(
        self, *, file_path: str | None = None, module: str | None = None
    ) -> tuple[ImportRecord, ...]:
        sql = (
            "SELECT f.path AS file_path, i.module, i.imported_name, i.alias, i.is_from, "
            "i.level, i.resolution, i.start_line, i.start_column, "
            "mn.public_id AS target_public_id, en.public_id AS resolved_entity_public_id "
            "FROM imports i "
            "JOIN files f ON f.id = i.file_id "
            "LEFT JOIN graph_nodes mn ON mn.id = i.resolved_module_node_id "
            "LEFT JOIN graph_nodes en ON en.entity_id = i.resolved_entity_id"
        )
        conditions: list[str] = []
        parameters: list[Any] = []
        if file_path:
            conditions.append("f.path = ?")
            parameters.append(file_path)
        if module:
            conditions.append("i.module LIKE ? ESCAPE '\\'")
            parameters.append(_like(module))
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY f.path, i.start_line, i.start_column, i.module"
        rows = self.connection.execute(sql, tuple(parameters)).fetchall()
        return tuple(
            ImportRecord(
                file_path=str(row["file_path"]),
                module=str(row["module"]),
                imported_name=str(row["imported_name"]) if row["imported_name"] else None,
                alias=str(row["alias"]) if row["alias"] else None,
                is_from=bool(row["is_from"]),
                level=int(row["level"]),
                resolution=str(row["resolution"]),
                target_public_id=(
                    str(row["target_public_id"]) if row["target_public_id"] else None
                ),
                resolved_entity_public_id=(
                    str(row["resolved_entity_public_id"])
                    if row["resolved_entity_public_id"]
                    else None
                ),
                start_line=int(row["start_line"]),
                start_column=int(row["start_column"]),
            )
            for row in rows
        )

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict[str, Any]:
        node_kinds = {
            str(row["kind"]): int(row["count"])
            for row in self.connection.execute(
                "SELECT kind, COUNT(*) AS count FROM graph_nodes GROUP BY kind ORDER BY kind"
            ).fetchall()
        }
        edge_kinds = {
            str(row["kind"]): int(row["count"])
            for row in self.connection.execute(
                "SELECT kind, COUNT(*) AS count FROM graph_edges GROUP BY kind ORDER BY kind"
            ).fetchall()
        }
        return {
            "files": int(self.db.scalar("SELECT COUNT(*) FROM files") or 0),
            "entities": int(self.db.scalar("SELECT COUNT(*) FROM entities") or 0),
            "imports": int(self.db.scalar("SELECT COUNT(*) FROM imports") or 0),
            "nodes": int(self.db.scalar("SELECT COUNT(*) FROM graph_nodes") or 0),
            "edges": int(self.db.scalar("SELECT COUNT(*) FROM graph_edges") or 0),
            "node_kinds": node_kinds,
            "edge_kinds": edge_kinds,
            "unresolved_imports": int(
                self.db.scalar("SELECT COUNT(*) FROM imports WHERE resolution = 'unresolved'") or 0
            ),
        }

    # ------------------------------------------------------------- batch 3b
    def fulltext_search(self, query: str, *, limit: int = 50, offset: int = 0) -> tuple[dict, ...]:
        """Bounded full-text search over the compact FTS index (LIKE fallback).

        Each hit carries the node kind and its line span so a caller can go
        straight to the exact spot (e.g. ``read_symbol``) instead of opening
        the whole file.
        """
        query = query.strip()
        if not query:
            return ()
        limit = max(1, min(200, int(limit)))
        offset = max(0, int(offset))
        terms = [part for part in query.replace("*", " ").split() if part][:8]
        hits: list[dict] = []
        if terms:
            fts = " ".join('"' + word.replace('"', "") + '"*' for word in terms)
            try:
                rows = self.connection.execute(
                    "SELECT s.public_id, s.title, s.body, bm25(search_docs) AS rank "
                    "FROM search_docs s WHERE search_docs MATCH ? "
                    "ORDER BY rank, s.public_id LIMIT ? OFFSET ?",
                    (fts, limit, offset),
                ).fetchall()
                hits = [
                    {
                        "public_id": str(row["public_id"]),
                        "title": str(row["title"]),
                        "body": str(row["body"])[:240],
                        "score": float(row["rank"]),
                    }
                    for row in rows
                ]
            except sqlite3.Error:
                hits = []
        if not hits:
            pattern = _like(query)
            rows = self.connection.execute(
                "SELECT public_id, label AS title, metadata_json AS body FROM graph_nodes "
                "WHERE label LIKE ? ESCAPE '\\' OR public_id LIKE ? ESCAPE '\\' "
                "ORDER BY public_id LIMIT ? OFFSET ?",
                (pattern, pattern, limit, offset),
            ).fetchall()
            hits = [
                {
                    "public_id": str(r["public_id"]),
                    "title": str(r["title"]),
                    "body": "",
                    "score": 0.0,
                }
                for r in rows
            ]
        if not hits:
            return ()
        # Enrich with kind, file and line span in one query (no N+1). Line
        # spans live on entities for symbol nodes, so join them here.
        placeholders = ",".join("?" for _ in hits)
        meta_rows = self.connection.execute(
            "SELECT n.public_id, n.kind, f.path AS file_path, e.start_line, e.end_line "
            "FROM graph_nodes n LEFT JOIN entities e ON e.id = n.entity_id "
            "LEFT JOIN files f ON f.id = n.file_id "
            f"WHERE n.public_id IN ({placeholders})",
            tuple(hit["public_id"] for hit in hits),
        ).fetchall()
        meta = {str(row["public_id"]): row for row in meta_rows}
        for hit in hits:
            row = meta.get(hit["public_id"])
            hit["kind"] = str(row["kind"]) if row is not None else ""
            hit["file"] = (
                str(row["file_path"]) if row is not None and row["file_path"] is not None else None
            )
            hit["start_line"] = (
                int(row["start_line"]) if row is not None and row["start_line"] else None
            )
            hit["end_line"] = int(row["end_line"]) if row is not None and row["end_line"] else None
        return tuple(hits)

    def symbols(
        self,
        name: str | None = None,
        *,
        kind: str | None = None,
        language: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[dict, ...]:
        clauses: list[str] = []
        params: list[object] = []
        if name:
            clauses.append("e.name LIKE ? ESCAPE '\\'")
            params.append(_like(name))
        if kind:
            clauses.append("e.kind = ?")
            params.append(kind)
        if language:
            clauses.append("f.language = ?")
            params.append(language)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT g.public_id, e.name, e.kind, e.qualified_name, e.start_line, f.path, "
            "f.language FROM entities e JOIN graph_nodes g ON g.entity_id = e.id "
            "LEFT JOIN files f ON f.id = e.file_id"
            + where
            + " ORDER BY f.path, e.start_line, e.name LIMIT ? OFFSET ?"
        )
        params.extend([max(1, min(200, int(limit))), max(0, int(offset))])
        return tuple(dict(row) for row in self.connection.execute(sql, params).fetchall())

    def files_by(
        self,
        *,
        language: str | None = None,
        extension: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[dict, ...]:
        clauses: list[str] = []
        params: list[object] = []
        if language:
            clauses.append("f.language = ?")
            params.append(language)
        if extension:
            clauses.append("f.path LIKE ?")
            params.append("%" + extension.lstrip(".").casefold())
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT f.path, f.language, f.size_bytes, f.parse_status, "
            "(SELECT COUNT(*) FROM entities e WHERE e.file_id = f.id) AS entity_count "
            "FROM files f" + where + " ORDER BY path LIMIT ? OFFSET ?"
        )
        params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
        return tuple(dict(row) for row in self.connection.execute(sql, params).fetchall())

    def importers(self, path: str, *, limit: int = 100) -> tuple[dict, ...]:
        rows = self.connection.execute(
            "SELECT DISTINCT f.path, f.language, i.module FROM imports i "
            "JOIN files f ON f.id = i.file_id "
            "WHERE i.resolved_module_node_id IN "
            "(SELECT id FROM graph_nodes WHERE file_id = (SELECT id FROM files WHERE path = ?)) "
            "ORDER BY f.path LIMIT ?",
            (path, max(1, min(500, int(limit)))),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def unresolved_imports(self, *, limit: int = 100, offset: int = 0) -> tuple[dict, ...]:
        rows = self.connection.execute(
            "SELECT f.path, i.module, i.imported_name, i.start_line FROM imports i "
            "JOIN files f ON f.id = i.file_id WHERE i.resolution = 'unresolved' "
            "ORDER BY f.path, i.module, i.start_line LIMIT ? OFFSET ?",
            (max(1, min(500, int(limit))), max(0, int(offset))),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def relations(
        self,
        kind: str,
        *,
        name: str | None = None,
        limit: int = 100,
        offset: int = 0,
        side: str | None = None,
    ) -> tuple[dict, ...]:
        """List edges of one kind.

        ``name`` filters by label. With ``side`` set to ``"source"`` or ``"target"`` the
        filter applies to that end only (label or public id), in SQL, so results are
        complete rather than a filtered slice of the first rows.
        """
        if kind not in EDGE_KINDS:
            raise QueryError(f"unsupported relation kind: {kind}")
        params: list[object] = [kind]
        clause = "WHERE e.kind = ?"
        if name and side in ("source", "target"):
            alias = "s" if side == "source" else "t"
            clause += (
                f" AND ({alias}.label LIKE ? ESCAPE '\\' OR {alias}.public_id LIKE ? ESCAPE '\\')"
            )
            params.extend([_like(name), _like(name)])
        elif name:
            clause += " AND (s.label LIKE ? ESCAPE '\\' OR t.label LIKE ? ESCAPE '\\')"
            params.extend([_like(name), _like(name)])
        sql = (
            "SELECT s.public_id AS source, s.kind AS source_kind, t.public_id AS target, e.kind AS kind, "
            "t.kind AS target_kind, e.start_line, e.confidence, e.metadata_json FROM graph_edges e "
            "JOIN graph_nodes s ON s.id = e.source_node_id "
            "JOIN graph_nodes t ON t.id = e.target_node_id "
            + clause
            + " ORDER BY s.public_id, t.public_id LIMIT ? OFFSET ?"
        )
        params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
        return tuple(dict(row) for row in self.connection.execute(sql, params).fetchall())

    def connected(self, public_id: str, *, limit: int = 100) -> tuple[dict, ...]:
        node = self.get_node(public_id)
        if node is None:
            raise QueryError(f"unknown node: {public_id}")
        return tuple(
            {
                "source": str(r["source"]),
                "target": str(r["target"]),
                "kind": str(r["kind"]),
            }
            for r in self.connection.execute(
                "SELECT s.public_id AS source, t.public_id AS target, e.kind FROM graph_edges e "
                "JOIN graph_nodes s ON s.id = e.source_node_id "
                "JOIN graph_nodes t ON t.id = e.target_node_id "
                "WHERE e.source_node_id = ? OR e.target_node_id = ? "
                "ORDER BY e.kind, s.public_id, t.public_id LIMIT ?",
                (node.id, node.id, max(1, min(500, int(limit)))),
            ).fetchall()
        )

    def test_files(self, *, limit: int = 200) -> tuple[dict, ...]:
        rows = self.connection.execute(
            "SELECT path, language FROM files WHERE lower(path) LIKE 'test\\_%' ESCAPE '\\' "
            "OR lower(path) LIKE '%/test\\_%' ESCAPE '\\' "
            "OR lower(path) LIKE '%\\_test.py' ESCAPE '\\' "
            "OR lower(path) LIKE 'tests/%' OR lower(path) LIKE '%/tests/%' "
            "ORDER BY path LIMIT ?",
            (max(1, min(500, int(limit))),),
        ).fetchall()
        return tuple(dict(row) for row in rows)
