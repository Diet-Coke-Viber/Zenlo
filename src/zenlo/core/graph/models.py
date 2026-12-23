"""Typed read models for graph queries and exports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class NodeRecord:
    id: int
    public_id: str
    kind: str
    label: str
    file_path: str | None
    entity_id: int | None
    module_name: str | None
    metadata: dict[str, Any] = field(default_factory=dict)
    origin: str = "extracted"
    verification: str = "unverified"
    confidence: float = 1.0
    extractor: str = ""
    extractor_version: str = ""
    start_line: int | None = None
    start_column: int | None = None
    end_line: int | None = None
    end_column: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "public_id": self.public_id,
            "kind": self.kind,
            "label": self.label,
            "file_path": self.file_path,
            "entity_id": self.entity_id,
            "module_name": self.module_name,
            "metadata": self.metadata,
            "origin": self.origin,
            "verification": self.verification,
            "confidence": self.confidence,
            "extractor": self.extractor,
            "extractor_version": self.extractor_version,
            "start_line": self.start_line,
            "start_column": self.start_column,
            "end_line": self.end_line,
            "end_column": self.end_column,
        }


def link_from_metadata(metadata: Any) -> str | None:
    """How a link was found, from edge metadata written by the graph writer.

    New edges carry an explicit ``link``. Legacy metadata without one is
    derived conservatively: unresolved unless ``resolution`` says resolved,
    import-matched only when ``resolved_via`` says import, otherwise
    name-matched (the weakest resolved claim, never same-file retrospectively).
    Returns None when the metadata says nothing about resolution at all
    (e.g. containment edges).
    """
    if not isinstance(metadata, dict):
        return None
    link = metadata.get("link")
    if isinstance(link, str) and link:
        return link
    if "resolution" not in metadata:
        return None
    if metadata.get("resolution") != "resolved":
        return "unresolved"
    if metadata.get("resolved_via") == "import":
        return "import-matched"
    return "name-matched"


@dataclass(frozen=True, slots=True)
class EdgeRecord:
    id: int
    source_public_id: str
    target_public_id: str
    kind: str
    start_line: int
    start_column: int
    end_line: int | None
    end_column: int | None
    metadata: dict[str, Any] = field(default_factory=dict)
    direction: str | None = None
    origin: str = "extracted"
    verification: str = "unverified"
    confidence: float = 1.0
    extractor: str = ""
    extractor_version: str = ""

    @property
    def link(self) -> str | None:
        return link_from_metadata(self.metadata)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source_public_id,
            "target": self.target_public_id,
            "kind": self.kind,
            "start_line": self.start_line,
            "start_column": self.start_column,
            "end_line": self.end_line,
            "end_column": self.end_column,
            "metadata": self.metadata,
            "direction": self.direction,
            "origin": self.origin,
            "verification": self.verification,
            "confidence": self.confidence,
            "extractor": self.extractor,
            "extractor_version": self.extractor_version,
        }


@dataclass(frozen=True, slots=True)
class FileRecord:
    path: str
    language: str
    size_bytes: int
    content_hash: str
    parse_status: str
    parse_error: str | None
    indexed_at: str
    entity_count: int


@dataclass(frozen=True, slots=True)
class EntityRecord:
    public_id: str
    file_path: str
    kind: str
    name: str
    qualified_name: str
    parent_public_id: str | None
    start_line: int
    start_column: int
    end_line: int
    end_column: int
    is_async: bool


@dataclass(frozen=True, slots=True)
class ImportRecord:
    file_path: str
    module: str
    imported_name: str | None
    alias: str | None
    is_from: bool
    level: int
    resolution: str
    target_public_id: str | None
    resolved_entity_public_id: str | None
    start_line: int
    start_column: int


@dataclass(frozen=True, slots=True)
class NodeDetails:
    node: NodeRecord
    outgoing: tuple[EdgeRecord, ...]
    incoming: tuple[EdgeRecord, ...]


@dataclass(frozen=True, slots=True)
class Neighborhood:
    start: NodeRecord
    nodes: tuple[NodeRecord, ...]
    edges: tuple[EdgeRecord, ...]
