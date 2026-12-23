"""Authoritative project-memory store and its projection into the code graph.

All mutations happen in explicit transactions supplied by the caller. The
projection into ``graph_nodes`` / ``graph_edges`` is derived: a scan rebuild can
wipe it and ``rebuild_memory_graph`` restores it from the authoritative memory
tables. History is append-only and compact; no graph snapshots are duplicated.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from zenlo.core.memory.vocabulary import (
    DEFAULT_STATUS,
    GRAPH_CONFIDENCE,
    GRAPH_ORIGIN,
    GRAPH_VERIFICATION,
    HIERARCHY_KINDS,
    ID_PREFIX,
    KINDS,
    MEMORY_EXTRACTOR,
    MEMORY_EXTRACTOR_VERSION,
    ORIGINS,
    RELATION_KINDS,
    STATUSES,
    TRANSITIONS,
    normalize_id,
)
from zenlo.foundation.errors import QueryError
from zenlo.foundation.hashing import utc_now_iso
from zenlo.foundation.redaction import redact


def _json(value: dict[str, Any] | None) -> str:
    return json.dumps(value or {}, sort_keys=True, separators=(",", ":"))


def _redact_strings(value: Any) -> Any:
    """Best-effort redaction of every string inside a memory evidence value."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {
            redact(key) if isinstance(key, str) else key: _redact_strings(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_strings(item) for item in value]
    return value


def _metadata(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _row_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "public_id": str(row["public_id"]),
        "kind": str(row["kind"]),
        "title": str(row["title"]),
        "description": str(row["description"]),
        "status": str(row["status"]),
        "priority": str(row["priority"]) if row["priority"] else None,
        "parent_public_id": str(row["parent_public_id"]) if row["parent_public_id"] else None,
        "origin": str(row["origin"]),
        "approval": str(row["approval"]),
        "label": (
            "confirmed by user"
            if row["approval"] == "approved"
            else "rejected"
            if row["approval"] == "rejected"
            else "AI finding"
            if row["origin"] == "INFERRED"
            else "unconfirmed"
        ),
        "result": str(row["result"]) if row["result"] else None,
        "source": str(row["source"]) if row["source"] else None,
        "evidence": _metadata(row["evidence_json"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "created_by": str(row["created_by"]),
        "updated_by": str(row["updated_by"]),
        "archived": bool(row["archived"]),
    }


class MemoryStore:
    """CRUD, lifecycle, history and navigation for project memory."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    # ------------------------------------------------------------------ reads
    def get(self, item_id: str, *, include_archived: bool = True) -> dict[str, Any] | None:
        public_id = normalize_id(item_id)
        row = self.connection.execute(
            "SELECT * FROM memory_items WHERE public_id = ?", (public_id,)
        ).fetchone()
        if row is None or (not include_archived and bool(row["archived"])):
            return None
        return self._mark_outdated(_row_item(row))

    # ------------------------------------------------- stale-note bookkeeping
    def _code_hashes(self, item_id: str) -> dict[str, str]:
        """Content hashes of every project file this item is linked to."""
        rows = self.connection.execute(
            "SELECT f.path AS path, f.content_hash AS hash FROM memory_relations r "
            "JOIN graph_nodes n ON n.public_id = CASE "
            "WHEN r.source_public_id = ? THEN r.target_public_id ELSE r.source_public_id END "
            "JOIN files f ON f.id = n.file_id "
            "WHERE r.source_public_id = ? OR r.target_public_id = ?",
            (item_id, item_id, item_id),
        ).fetchall()
        return {str(row["path"]): str(row["hash"]) for row in rows}

    def _store_code_hashes(self, item_id: str) -> None:
        """Remember the code hashes at link/update time (derived, no audit)."""
        row = self.connection.execute(
            "SELECT evidence_json FROM memory_items WHERE public_id = ?", (item_id,)
        ).fetchone()
        if row is None:
            return
        evidence = _metadata(row["evidence_json"])
        hashes = self._code_hashes(item_id)
        if hashes:
            evidence["code_hashes"] = hashes
        else:
            evidence.pop("code_hashes", None)
        if evidence != _metadata(row["evidence_json"]):
            self.connection.execute(
                "UPDATE memory_items SET evidence_json = ? WHERE public_id = ?",
                (_json(evidence), item_id),
            )

    def _mark_outdated(self, item: dict[str, Any]) -> dict[str, Any]:
        """Flag (never rewrite) a note whose linked code changed or disappeared."""
        hashes = (item.get("evidence") or {}).get("code_hashes")
        if not isinstance(hashes, dict) or not hashes:
            return item
        for path, stored in hashes.items():
            row = self.connection.execute(
                "SELECT content_hash FROM files WHERE path = ?", (str(path),)
            ).fetchone()
            if row is None or str(row["content_hash"]) != str(stored):
                return {**item, "outdated": True}
        return item

    def require(self, item_id: str) -> dict[str, Any]:
        item = self.get(item_id)
        if item is None:
            raise QueryError(f"memory item not found: {normalize_id(item_id)}")
        return item

    def list(
        self,
        *,
        kind: str | None = None,
        status: str | None = None,
        approval: str | None = None,
        include_archived: bool = False,
        limit: int = 200,
    ) -> tuple[dict[str, Any], ...]:
        clauses: list[str] = []
        params: list[Any] = []
        if kind is not None:
            if kind not in KINDS:
                raise QueryError(f"unknown memory kind: {kind}")
            clauses.append("kind = ?")
            params.append(kind)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if approval is not None:
            clauses.append("approval = ?")
            params.append(approval)
        if not include_archived:
            clauses.append("archived = 0")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.connection.execute(
            "SELECT * FROM memory_items" + where + " ORDER BY public_id LIMIT ?",
            (*params, max(1, min(int(limit), 1000))),
        ).fetchall()
        return tuple(self._mark_outdated(_row_item(row)) for row in rows)

    def history(self, item_id: str, *, limit: int = 200) -> tuple[dict[str, Any], ...]:
        public_id = normalize_id(item_id)
        rows = self.connection.execute(
            "SELECT * FROM memory_history WHERE item_public_id = ? ORDER BY id DESC LIMIT ?",
            (public_id, max(1, min(int(limit), 1000))),
        ).fetchall()
        return tuple(
            {
                "id": int(row["id"]),
                "item": str(row["item_public_id"]),
                "action": str(row["action"]),
                "field": str(row["field"]) if row["field"] else None,
                "old_value": str(row["old_value"]) if row["old_value"] is not None else None,
                "new_value": str(row["new_value"]) if row["new_value"] is not None else None,
                "reason": str(row["reason"]) if row["reason"] else None,
                "actor": str(row["actor"]),
                "origin": str(row["origin"]) if row["origin"] else None,
                "at": str(row["at"]),
            }
            for row in rows
        )

    def relations(
        self,
        *,
        item_id: str | None = None,
        kind: str | None = None,
        limit: int = 200,
    ) -> tuple[dict[str, Any], ...]:
        clauses: list[str] = []
        params: list[Any] = []
        if item_id is not None:
            pid = normalize_id(item_id)
            clauses.append("(source_public_id = ? OR target_public_id = ?)")
            params.extend([pid, pid])
        if kind is not None:
            if kind not in RELATION_KINDS:
                raise QueryError(f"unknown memory relation kind: {kind}")
            clauses.append("kind = ?")
            params.append(kind)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.connection.execute(
            "SELECT * FROM memory_relations" + where + " ORDER BY kind, source_public_id, "
            "target_public_id LIMIT ?",
            (*params, max(1, min(int(limit), 1000))),
        ).fetchall()
        return tuple(
            {
                "source": str(row["source_public_id"]),
                "target": str(row["target_public_id"]),
                "kind": str(row["kind"]),
                "origin": str(row["origin"]),
                "verification": str(row["verification"]),
                "confidence": float(row["confidence"]),
                "metadata": _metadata(row["metadata_json"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        )

    def hierarchy(self, root_id: str, *, depth: int = 5) -> dict[str, Any]:
        root = self.require(root_id)
        if not isinstance(depth, int) or isinstance(depth, bool) or depth < 0 or depth > 8:
            raise QueryError("depth must be an integer between 0 and 8")
        children: dict[str, list[str]] = {}
        for row in self.connection.execute(
            "SELECT source_public_id, target_public_id FROM memory_relations "
            "WHERE kind = 'requirement_parent' ORDER BY source_public_id, target_public_id"
        ).fetchall():
            child = str(row["source_public_id"])
            parent = str(row["target_public_id"])
            children.setdefault(parent, []).append(child)

        def build(item: dict[str, Any], level: int) -> dict[str, Any]:
            result = {
                "public_id": item["public_id"],
                "title": item["title"],
                "status": item["status"],
                "kind": item["kind"],
                "children": [],
            }
            if level < depth:
                for child_id in children.get(item["public_id"], []):
                    child = self.get(child_id)
                    if child is not None:
                        result["children"].append(build(child, level + 1))
            return result

        return build(root, 0)

    def linked_code(self, item_id: str, *, limit: int = 200) -> tuple[dict[str, Any], ...]:
        pid = normalize_id(item_id)
        self.require(pid)
        rows = self.connection.execute(
            "SELECT r.target_public_id AS target, r.kind, r.origin, r.verification, "
            "r.confidence, n.kind AS node_kind, n.label AS label "
            "FROM memory_relations r JOIN graph_nodes n ON n.public_id = r.target_public_id "
            "WHERE r.source_public_id = ? ORDER BY r.kind, r.target_public_id LIMIT ?",
            (pid, max(1, min(int(limit), 1000))),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def linked_memory(self, code_public_id: str, *, limit: int = 200) -> tuple[dict[str, Any], ...]:
        rows = self.connection.execute(
            "SELECT r.source_public_id AS source, r.kind, r.origin, r.verification, "
            "r.confidence, m.kind AS memory_kind, m.title AS title, m.status AS status "
            "FROM memory_relations r JOIN memory_items m ON m.public_id = r.source_public_id "
            "WHERE r.target_public_id = ? ORDER BY r.kind, r.source_public_id LIMIT ?",
            (str(code_public_id), max(1, min(int(limit), 1000))),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def unresolved(self) -> dict[str, Any]:
        """Report memory endpoints that do not resolve to a graph node."""
        missing: list[dict[str, str]] = []
        for row in self.connection.execute(
            "SELECT DISTINCT source_public_id, target_public_id FROM memory_relations"
        ).fetchall():
            for column in ("source_public_id", "target_public_id"):
                pid = str(row[column])
                if (
                    self.get(pid) is None
                    and self.connection.execute(
                        "SELECT 1 FROM graph_nodes WHERE public_id = ?", (pid,)
                    ).fetchone()
                    is None
                ):
                    missing.append({"public_id": pid, "side": column})
        return {
            "relations": int(
                self.connection.execute("SELECT COUNT(*) FROM memory_relations").fetchone()[0]
            ),
            "unresolved_endpoints": sorted(missing, key=lambda item: item["public_id"]),
        }

    # ----------------------------------------------------------------- writes
    def _allocate_id(self, kind: str) -> str:
        row = self.connection.execute(
            "SELECT next_value FROM memory_counters WHERE kind = ?", (kind,)
        ).fetchone()
        if row is None:
            raise QueryError(f"no identifier sequence for memory kind {kind}")
        value = int(row["next_value"])
        self.connection.execute(
            "UPDATE memory_counters SET next_value = ? WHERE kind = ?", (value + 1, kind)
        )
        return f"{ID_PREFIX[kind]}-{value:04d}"

    def _audit(
        self,
        item_id: str,
        action: str,
        *,
        field: str | None = None,
        old: Any = None,
        new: Any = None,
        reason: str | None = None,
        actor: str = "user",
        origin: str | None = None,
    ) -> None:
        self.connection.execute(
            "INSERT INTO memory_history (item_public_id, action, field, old_value, new_value, "
            "reason, actor, origin, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                action,
                field,
                None if old is None else str(old),
                None if new is None else str(new),
                reason,
                actor,
                origin,
                utc_now_iso(),
            ),
        )

    def _validate_parent(
        self, kind: str, parent_id: str | None, *, child_id: str | None = None
    ) -> None:
        if parent_id is None:
            return
        parent = self.get(parent_id)
        if parent is None:
            raise QueryError(f"invalid parent reference: {normalize_id(parent_id)} not found")
        if parent["kind"] != kind:
            raise QueryError(
                f"invalid parent: {parent['public_id']} is a {parent['kind']}, expected {kind}"
            )
        if parent["archived"]:
            raise QueryError(f"invalid parent: {parent['public_id']} is archived")
        if child_id is not None and self._is_descendant(parent_id, child_id):
            raise QueryError("circular hierarchy: parent is already a descendant of this item")

    def _is_descendant(self, candidate: str, ancestor: str) -> bool:
        seen: set[str] = set()
        current: str | None = normalize_id(candidate)
        target = normalize_id(ancestor)
        while current and current not in seen:
            if current == target:
                return True
            seen.add(current)
            row = self.connection.execute(
                "SELECT target_public_id FROM memory_relations "
                "WHERE source_public_id = ? AND kind = 'requirement_parent' LIMIT 1",
                (current,),
            ).fetchone()
            current = str(row["target_public_id"]) if row else None
        return False

    def add(
        self,
        kind: str,
        title: str,
        description: str = "",
        *,
        status: str | None = None,
        priority: str | None = None,
        parent: str | None = None,
        origin: str = "USER_SUPPLIED",
        source: str | None = None,
        evidence: dict[str, Any] | None = None,
        actor: str = "user",
        result: str | None = None,
    ) -> dict[str, Any]:
        if kind not in KINDS:
            raise QueryError(f"unknown memory kind: {kind}; expected one of {', '.join(KINDS)}")
        if origin not in ORIGINS:
            raise QueryError(f"unknown provenance: {origin}; expected one of {', '.join(ORIGINS)}")
        title = str(title).strip()
        if not title:
            raise QueryError("title must not be empty")
        title = redact(title)
        description = redact(description)
        evidence = _redact_strings(evidence) if evidence is not None else None
        chosen_status = status or DEFAULT_STATUS[kind]
        if kind == "verification" and result is not None and status is None:
            chosen_status = result
        if chosen_status not in STATUSES[kind]:
            raise QueryError(f"invalid status for {kind}: {chosen_status}")
        if result is not None and result not in STATUSES["verification"]:
            raise QueryError(f"invalid verification result: {result}")
        parent_id = normalize_id(parent) if parent else None
        self._validate_parent(kind, parent_id)
        public_id = self._allocate_id(kind)
        now = utc_now_iso()
        approval = "approved" if origin == "USER_APPROVED" else "unapproved"
        self.connection.execute(
            "INSERT INTO memory_items (public_id, kind, title, description, status, priority, "
            "parent_public_id, origin, approval, result, source, evidence_json, created_at, "
            "updated_at, created_by, updated_by, archived) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (
                public_id,
                kind,
                title,
                description,
                chosen_status,
                priority,
                parent_id,
                origin,
                approval,
                result,
                source,
                _json(evidence),
                now,
                now,
                actor,
                actor,
            ),
        )
        self._audit(
            public_id,
            "created",
            new=f"{kind}: {title}",
            reason=f"origin {origin}" + (f"; source {source}" if source else ""),
            actor=actor,
            origin=origin,
        )
        if parent_id is not None:
            self._add_relation(
                public_id,
                parent_id,
                "requirement_parent",
                origin=origin,
                verification="unverified" if approval != "approved" else "verified",
                actor=actor,
                audit=False,
            )
        return self.require(public_id)

    def _add_relation(
        self,
        source: str,
        target: str,
        kind: str,
        *,
        origin: str = "USER_SUPPLIED",
        verification: str = "unverified",
        confidence: float | None = None,
        metadata: dict[str, Any] | None = None,
        actor: str = "user",
        audit: bool = True,
    ) -> bool:
        source_id = normalize_id(source)
        target_id = normalize_id(target)
        if kind not in RELATION_KINDS:
            raise QueryError(f"unknown memory relation kind: {kind}")
        if origin not in ORIGINS:
            raise QueryError(f"unknown provenance: {origin}")
        if self.get(source_id) is None:
            raise QueryError(f"unknown memory item: {source_id}")
        target_exists = (
            self.get(target_id) is not None
            or self.connection.execute(
                "SELECT 1 FROM graph_nodes WHERE public_id = ?", (target_id,)
            ).fetchone()
            is not None
        )
        if not target_exists:
            raise QueryError(
                f"unknown link target: {target_id}; use a memory ID or an indexed graph node ID"
            )
        if source_id == target_id:
            raise QueryError("a memory item cannot be linked to itself")
        if verification == "verified" and origin not in ("USER_APPROVED", "EXTRACTED"):
            raise QueryError(
                "a relationship cannot be marked verified without explicit approval, "
                "an extracted source, or evidence; supply origin USER_APPROVED/EXTRACTED"
            )
        if kind in HIERARCHY_KINDS and self._is_descendant(target_id, source_id):
            raise QueryError("circular hierarchy: this link would create a cycle")
        score = confidence
        if score is None:
            score = 1.0 if verification == "verified" else 0.8
        cursor = self.connection.execute(
            "INSERT OR IGNORE INTO memory_relations (source_public_id, target_public_id, kind, "
            "origin, verification, confidence, metadata_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                source_id,
                target_id,
                kind,
                origin,
                verification,
                score,
                _json(metadata),
                utc_now_iso(),
            ),
        )
        inserted = cursor.rowcount == 1
        if inserted:
            self._store_code_hashes(source_id)
        if inserted and audit:
            self._audit(
                source_id,
                "linked",
                new=f"{kind} -> {target_id}",
                actor=actor,
                origin=origin,
            )
        return inserted

    def link(
        self,
        source: str,
        target: str,
        kind: str,
        *,
        origin: str = "USER_SUPPLIED",
        verification: str = "unverified",
        confidence: float | None = None,
        metadata: dict[str, Any] | None = None,
        actor: str = "user",
    ) -> bool:
        return self._add_relation(
            source,
            target,
            kind,
            origin=origin,
            verification=verification,
            confidence=confidence,
            metadata=metadata,
            actor=actor,
        )

    def unlink(self, source: str, target: str, kind: str, *, actor: str = "user") -> bool:
        source_id = normalize_id(source)
        target_id = normalize_id(target)
        cursor = self.connection.execute(
            "DELETE FROM memory_relations WHERE source_public_id = ? AND target_public_id = ? "
            "AND kind = ?",
            (source_id, target_id, kind),
        )
        removed = cursor.rowcount > 0
        if removed:
            self._store_code_hashes(source_id)
            self._audit(
                source_id,
                "unlinked",
                old=f"{kind} -> {target_id}",
                actor=actor,
            )
        return removed

    def update(
        self,
        item_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        status: str | None = None,
        priority: str | None = None,
        result: str | None = None,
        source: str | None = None,
        evidence: dict[str, Any] | None = None,
        origin: str | None = None,
        parent: str | None = None,
        reason: str | None = None,
        actor: str = "user",
    ) -> dict[str, Any]:
        item = self.require(item_id)
        public_id = item["public_id"]
        if title is not None:
            title = redact(title)
        if description is not None:
            description = redact(description)
        if evidence is not None:
            evidence = _redact_strings(evidence)
        changes: list[tuple[str, Any, Any]] = []
        if title is not None and str(title).strip() != item["title"]:
            if not str(title).strip():
                raise QueryError("title must not be empty")
            changes.append(("title", item["title"], str(title).strip()))
        if description is not None and description != item["description"]:
            changes.append(("description", item["description"], description))
        if priority is not None and priority != item["priority"]:
            changes.append(("priority", item["priority"], priority))
        if result is not None and result != item["result"]:
            if item["kind"] != "verification" or result not in STATUSES["verification"]:
                raise QueryError(f"invalid verification result for {item['kind']}: {result}")
            changes.append(("result", item["result"], result))
        if source is not None and source != item["source"]:
            changes.append(("source", item["source"], source))
        if evidence is not None:
            changes.append(("evidence", item["evidence"], evidence))
        if origin is not None and origin != item["origin"]:
            if origin not in ORIGINS:
                raise QueryError(f"unknown provenance: {origin}")
            changes.append(("origin", item["origin"], origin))
        if parent is not None:
            parent_id = normalize_id(parent)
            self._validate_parent(item["kind"], parent_id, child_id=public_id)
            if parent_id != item["parent_public_id"]:
                changes.append(("parent_public_id", item["parent_public_id"], parent_id))
                if item["parent_public_id"] is not None:
                    self.connection.execute(
                        "DELETE FROM memory_relations WHERE source_public_id = ? "
                        "AND target_public_id = ? AND kind = 'requirement_parent'",
                        (public_id, item["parent_public_id"]),
                    )
                if parent_id is not None:
                    self._add_relation(
                        public_id,
                        parent_id,
                        "requirement_parent",
                        origin=origin or item["origin"],
                        actor=actor,
                        audit=False,
                    )

        if (
            status is None
            and item["kind"] == "verification"
            and result is not None
            and result != item["status"]
            and result in STATUSES["verification"]
        ):
            status = result
        if status is not None and status != item["status"]:
            if status not in STATUSES[item["kind"]]:
                raise QueryError(f"invalid status for {item['kind']}: {status}")
            allowed = TRANSITIONS[item["kind"]].get(item["status"], frozenset())
            if status not in allowed and not reason:
                raise QueryError(
                    f"status transition {item['status']} -> {status} is not a safe forward "
                    "transition; supply a reason for an authorized correction"
                )
            if status == "verified" and item["kind"] == "requirement":
                passed = self.connection.execute(
                    "SELECT 1 FROM memory_relations r JOIN memory_items v "
                    "ON v.public_id = r.source_public_id "
                    "WHERE r.target_public_id = ? AND r.kind = 'verification_checks' "
                    "AND (v.result = 'passed' OR v.status = 'passed') LIMIT 1",
                    (public_id,),
                ).fetchone()
                if passed is None:
                    raise QueryError(
                        "a requirement can become verified only after a passing verification "
                        "record is explicitly linked with verification_checks"
                    )
            changes.append(("status", item["status"], status))
            self._audit(
                public_id,
                "status_changed",
                field="status",
                old=item["status"],
                new=status,
                reason=reason,
                actor=actor,
                origin=origin,
            )

        if not changes:
            return self.require(public_id)

        assignments: list[str] = []
        values: list[Any] = []
        for field, _old, new in changes:
            if field == "status":
                continue  # already recorded; value still applied below
            column = "evidence_json" if field == "evidence" else field
            assignments.append(f"{column} = ?")
            values.append(_json(new) if field == "evidence" else new)
        if status is not None and status != item["status"]:
            assignments.append("status = ?")
            values.append(status)
        assignments.append("updated_at = ?")
        values.append(utc_now_iso())
        assignments.append("updated_by = ?")
        values.append(actor)
        if origin is not None and origin != item["origin"]:
            approval = "approved" if origin == "USER_APPROVED" else item["approval"]
            assignments.append("approval = ?")
            values.append(approval)
        self.connection.execute(
            "UPDATE memory_items SET " + ", ".join(assignments) + " WHERE public_id = ?",
            (*values, public_id),
        )
        for field, old, new in changes:
            if field == "status":
                continue
            self._audit(
                public_id,
                "updated",
                field=field,
                old=old,
                new=new,
                reason=reason,
                actor=actor,
                origin=origin,
            )
        self._store_code_hashes(public_id)
        return self.require(public_id)

    def approve(
        self,
        item_id: str,
        *,
        actor: str = "user",
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Explicit human/external-owner approval. Never called automatically."""
        item = self.require(item_id)
        public_id = item["public_id"]
        if item["approval"] != "approved":
            self.connection.execute(
                "UPDATE memory_items SET approval = 'approved', origin = 'USER_APPROVED', "
                "updated_at = ?, updated_by = ? WHERE public_id = ?",
                (utc_now_iso(), actor, public_id),
            )
            self._audit(
                public_id,
                "approved",
                old=item["origin"],
                new="USER_APPROVED",
                reason=reason,
                actor=actor,
                origin="USER_APPROVED",
            )
        approved_status = {
            "requirement": "approved",
            "decision": "accepted",
            "constraint": "active",
            "task": "ready",
        }
        target_status = approved_status.get(item["kind"])
        current = self.require(public_id)
        if target_status and current["status"] in ("proposed",):
            self.update(
                public_id, status=target_status, reason=reason or "explicit approval", actor=actor
            )
        return self.require(public_id)

    def reject(
        self,
        item_id: str,
        *,
        actor: str = "user",
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Explicit human rejection of a draft. Never called automatically."""
        item = self.require(item_id)
        public_id = item["public_id"]
        if item["approval"] != "rejected":
            self.connection.execute(
                "UPDATE memory_items SET approval = 'rejected', updated_at = ?, "
                "updated_by = ? WHERE public_id = ?",
                (utc_now_iso(), actor, public_id),
            )
            self._audit(
                public_id,
                "rejected",
                old=item["approval"],
                new="rejected",
                reason=reason,
                actor=actor,
                origin=item["origin"],
            )
        return self.require(public_id)

    def supersede(
        self, old_id: str, new_id: str, *, actor: str = "user", reason: str | None = None
    ) -> dict[str, Any]:
        old = self.require(old_id)
        new = self.require(new_id)
        if old["kind"] != "decision" or new["kind"] != "decision":
            raise QueryError("supersede requires two decision records")
        self.link(
            new["public_id"],
            old["public_id"],
            "decision_supersedes",
            origin="USER_SUPPLIED",
            actor=actor,
        )
        return self.update(
            old["public_id"],
            status="superseded",
            reason=reason or f"superseded by {new['public_id']}",
            actor=actor,
        )

    def archive(
        self,
        item_id: str,
        *,
        actor: str = "user",
        reason: str | None = None,
        hard: bool = False,
    ) -> bool:
        item = self.require(item_id)
        public_id = item["public_id"]
        if hard:
            children = [
                row[0]
                for row in self.connection.execute(
                    "SELECT source_public_id FROM memory_relations WHERE target_public_id = ? "
                    "AND kind = 'requirement_parent'",
                    (public_id,),
                ).fetchall()
            ]
            if children:
                raise QueryError(
                    "cannot hard-delete a memory item with children; archive it instead"
                )
            self.connection.execute("DELETE FROM memory_items WHERE public_id = ?", (public_id,))
        else:
            self.connection.execute(
                "UPDATE memory_items SET archived = 1, updated_at = ?, updated_by = ? "
                "WHERE public_id = ?",
                (utc_now_iso(), actor, public_id),
            )
        self._audit(
            public_id,
            "deleted" if hard else "archived",
            old=item["title"],
            reason=reason,
            actor=actor,
        )
        return True

    def stats(self) -> dict[str, Any]:
        kinds = {
            str(row["kind"]): int(row["count"])
            for row in self.connection.execute(
                "SELECT kind, COUNT(*) AS count FROM memory_items WHERE archived = 0 "
                "GROUP BY kind ORDER BY kind"
            ).fetchall()
        }
        approvals = {
            str(row["approval"]): int(row["count"])
            for row in self.connection.execute(
                "SELECT approval, COUNT(*) AS count FROM memory_items WHERE archived = 0 "
                "GROUP BY approval ORDER BY approval"
            ).fetchall()
        }
        return {
            "items": int(
                self.connection.execute(
                    "SELECT COUNT(*) FROM memory_items WHERE archived = 0"
                ).fetchone()[0]
            ),
            "by_kind": kinds,
            "by_approval": approvals,
            "relations": int(
                self.connection.execute("SELECT COUNT(*) FROM memory_relations").fetchone()[0]
            ),
            "memory_code_links": int(
                self.connection.execute(
                    "SELECT COUNT(*) FROM memory_relations WHERE target_public_id IN "
                    "(SELECT public_id FROM graph_nodes WHERE kind NOT IN "
                    "('requirement','decision','constraint','task','verification'))"
                ).fetchone()[0]
            ),
            "history_entries": int(
                self.connection.execute("SELECT COUNT(*) FROM memory_history").fetchone()[0]
            ),
            "archived": int(
                self.connection.execute(
                    "SELECT COUNT(*) FROM memory_items WHERE archived = 1"
                ).fetchone()[0]
            ),
        }


def rebuild_memory_graph(connection: sqlite3.Connection) -> int:
    """Re-project authoritative memory records into the traversable graph.

    Derived and idempotent: callers may wipe the graph (a scan) or mutate memory
    records; this restores all memory nodes and relations in one transaction.
    Unresolved relation endpoints are skipped here and reported by
    ``MemoryStore.unresolved`` instead of becoming fake graph nodes.
    """
    memory_kinds = ",".join("'" + kind + "'" for kind in KINDS)
    old_nodes = [
        int(row[0])
        for row in connection.execute(
            f"SELECT id FROM graph_nodes WHERE kind IN ({memory_kinds})"
        ).fetchall()
    ]
    if old_nodes:
        placeholders = ",".join("?" for _ in old_nodes)
        connection.execute(
            f"DELETE FROM graph_edges WHERE source_node_id IN ({placeholders}) "
            f"OR target_node_id IN ({placeholders})",
            (*old_nodes, *old_nodes),
        )
        connection.execute(
            f"DELETE FROM graph_nodes WHERE id IN ({placeholders})", tuple(old_nodes)
        )
    now = utc_now_iso()
    node_ids: dict[str, int] = {}
    # Relations may target existing code nodes, so resolve endpoints against
    # the complete graph rather than only against memory nodes.
    all_node_ids = {
        str(row["public_id"]): int(row["id"])
        for row in connection.execute("SELECT public_id, id FROM graph_nodes").fetchall()
    }
    rows = connection.execute("SELECT * FROM memory_items ORDER BY public_id").fetchall()
    file_hashes = {
        str(file_row["path"]): str(file_row["content_hash"])
        for file_row in connection.execute("SELECT path, content_hash FROM files").fetchall()
    }
    for row in rows:
        item = _row_item(row)
        origin = GRAPH_ORIGIN[item["origin"]]
        verification = GRAPH_VERIFICATION[item["approval"]]
        stored_hashes = (item["evidence"] or {}).get("code_hashes") or {}
        outdated = bool(stored_hashes) and any(
            file_hashes.get(str(path)) != str(hashed) for path, hashed in stored_hashes.items()
        )
        metadata: dict[str, Any] = {
            "memory": True,
            "memory_kind": item["kind"],
            "status": item["status"],
            "approval": item["approval"],
            "label": item["label"],
            "outdated": outdated,
            "origin": item["origin"],
            "priority": item["priority"],
            "result": item["result"],
            "source": item["source"],
            "description": item["description"],
            "evidence": item["evidence"],
            "parent": item["parent_public_id"],
            "created_at": item["created_at"],
            "updated_at": item["updated_at"],
            "archived": item["archived"],
        }
        cursor = connection.execute(
            "INSERT INTO graph_nodes (public_id, kind, label, file_id, entity_id, module_name, "
            "metadata_json, origin, verification, confidence, extractor, extractor_version, "
            "created_at) VALUES (?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?, ?, ?, ?)",
            (
                item["public_id"],
                item["kind"],
                item["title"],
                _json(metadata),
                origin,
                verification,
                GRAPH_CONFIDENCE[item["approval"]],
                MEMORY_EXTRACTOR,
                MEMORY_EXTRACTOR_VERSION,
                now,
            ),
        )
        if cursor.lastrowid is not None:
            node_ids[item["public_id"]] = int(cursor.lastrowid)
    all_node_ids.update(node_ids)
    edge_count = 0
    for row in connection.execute(
        "SELECT * FROM memory_relations ORDER BY kind, source_public_id, target_public_id"
    ).fetchall():
        source = str(row["source_public_id"])
        target = str(row["target_public_id"])
        if source not in node_ids or target not in all_node_ids:
            continue
        if source == target:
            continue
        cursor = connection.execute(
            "INSERT OR IGNORE INTO graph_edges (source_node_id, target_node_id, kind, import_id, "
            "file_id, start_line, start_column, end_line, end_column, metadata_json, origin, "
            "verification, confidence, extractor, extractor_version, created_at) "
            "VALUES (?, ?, ?, NULL, NULL, 1, 1, NULL, NULL, ?, ?, ?, ?, ?, ?, ?)",
            (
                node_ids[source],
                all_node_ids[target],
                str(row["kind"]),
                _json(_metadata(row["metadata_json"])),
                GRAPH_ORIGIN[str(row["origin"])],
                str(row["verification"]),
                float(row["confidence"]),
                MEMORY_EXTRACTOR,
                MEMORY_EXTRACTOR_VERSION,
                now,
            ),
        )
        if cursor.rowcount == 1:
            edge_count += 1
    return edge_count
