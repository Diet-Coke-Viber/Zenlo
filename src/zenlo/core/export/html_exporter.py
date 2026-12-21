"""Build the standalone offline HTML viewer from authoritative database rows."""

from __future__ import annotations

import base64
import html
import json
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

from zenlo.core.export.communities import file_communities
from zenlo.core.export.hierarchy import compute_hierarchy
from zenlo.core.export.layout import compute_layout
from zenlo.core.export.radial_layout import compute_radial_layout
from zenlo.core.export.viewer_template import HTML_TEMPLATE
from zenlo.core.graph.architecture import god_nodes
from zenlo.core.graph.reader import GraphReader
from zenlo.core.storage.budget import StorageManager
from zenlo.core.storage.database import Database
from zenlo.foundation.errors import ExportError, ExportLimitError
from zenlo.foundation.hashing import utc_now_iso

# A single HTML file carries every node and edge. These limits are deliberately
# generous for the measured 2,000-file target but stop a runaway graph before
# the browser, storage writer, or memory are asked to handle an unusable file.
# They are guards, not data loss: the authoritative database is never modified.
MAX_EXPORT_NODES = 25_000
MAX_EXPORT_BYTES = 48 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ExportResult:
    path: Path
    relative_path: str
    size_bytes: int
    nodes: int
    edges: int
    project_name: str


def _json_for_script(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    # A label must never be able to close the embedded script element. The
    # replacements are valid JSON escapes and preserve the original value.
    return (
        text.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


_LOGO_MIME = {
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}
_LOGO_SKIP_PARTS = frozenset({"node_modules", "target", ".zenlo", ".git", "dist", "__pycache__"})
_LOGO_MAX_BYTES = 512 * 1024


def _project_logo_data_uri(database: Database) -> str | None:
    """Embed the loaded project's own logo (if found) for the viewer brand slot.

    Confined search: shallow files under the project root whose name marks
    them as a logo/icon, size-capped. Returns a data URI or None (viewer then
    keeps the ZENLO logo).
    """
    try:
        root = database.path.resolve().parent.parent
    except Exception:
        return None
    candidates: list[tuple[tuple[int, int, str], Path]] = []
    try:
        paths = list(root.rglob("*"))
    except OSError:
        return None
    for path in paths:
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue
        if len(rel.parts) > 3 or any(part in _LOGO_SKIP_PARTS for part in rel.parts):
            continue
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in _LOGO_MIME:
            continue
        name = path.name.lower()
        if "logo" not in name and "icon" not in name and name != "favicon.ico":
            continue
        try:
            if path.stat().st_size > _LOGO_MAX_BYTES:
                continue
            resolved = path.resolve()
            resolved.relative_to(root)
        except (OSError, ValueError):
            continue
        score = (len(rel.parts), 0 if "logo" in name else 1, str(rel).lower())
        candidates.append((score, resolved))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    chosen = candidates[0][1]
    try:
        data = chosen.read_bytes()
    except OSError:
        return None
    mime = _LOGO_MIME[chosen.suffix.lower()]
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _focus_slice(nodes, edges, focus_id: str, depth: int):
    """Undirected neighbourhood of ``focus_id`` (hops <= depth), with edges inside it."""
    if focus_id not in {node.public_id for node in nodes}:
        raise ExportError(f"focus node not found in this project: {focus_id}")
    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        adjacency.setdefault(edge.source_public_id, set()).add(edge.target_public_id)
        adjacency.setdefault(edge.target_public_id, set()).add(edge.source_public_id)
    keep = {focus_id}
    frontier = {focus_id}
    for _ in range(max(0, int(depth))):
        frontier = {other for node in frontier for other in adjacency.get(node, ())} - keep
        if not frontier:
            break
        keep |= frontier
    return (
        [node for node in nodes if node.public_id in keep],
        [edge for edge in edges if edge.source_public_id in keep and edge.target_public_id in keep],
        sorted(keep),
    )


def build_payload(
    database: Database,
    reader: GraphReader,
    *,
    focus_id: str | None = None,
    depth: int = 2,
) -> dict[str, Any]:
    project = database.get_project()
    if project is None:
        raise ExportError("cannot export a project without a project record")
    nodes = reader.all_nodes()
    edges = reader.all_edges()
    focused: list[str] | None = None
    if focus_id:
        nodes, edges, focused = _focus_slice(nodes, edges, focus_id, depth)
    if len(nodes) > MAX_EXPORT_NODES:
        how = (
            f"even focused on {focus_id} at depth {depth}"
            if focus_id
            else "A filtered or focused export is required"
        )
        raise ExportLimitError(
            f"the graph has {len(nodes)} nodes, above the single-file export limit of "
            f"{MAX_EXPORT_NODES}; the database is unchanged. {how} for a graph this large.",
            nodes=len(nodes),
            edges=len(edges),
            limit=MAX_EXPORT_NODES,
        )
    stats = reader.stats()
    hierarchy = compute_hierarchy(nodes, edges)
    layout = compute_layout(nodes, edges)
    connectome = compute_radial_layout(nodes, edges, communities=file_communities(nodes, edges))
    hubs = {row["id"] for row in god_nodes(nodes, edges)}

    node_payload: list[dict[str, Any]] = []
    for node in nodes:
        x, y = layout.positions.get(node.public_id, (0.0, 0.0))
        node_payload.append(
            {
                "id": node.public_id,
                "kind": node.kind,
                "label": node.label,
                "file": node.file_path,
                "module": node.module_name,
                "metadata": node.metadata,
                "origin": node.origin,
                "verification": node.verification,
                "confidence": node.confidence,
                "extractor": node.extractor,
                "extractor_version": node.extractor_version,
                "start_line": node.start_line,
                "end_line": node.end_line,
                "x": round(x, 2),
                "y": round(y, 2),
                "r": round(layout.radii.get(node.public_id, 6.0), 2),
                "degree": layout.degrees.get(node.public_id, 0),
                "cx": round(connectome.positions.get(node.public_id, (0.0, 0.0))[0], 2),
                "cy": round(connectome.positions.get(node.public_id, (0.0, 0.0))[1], 2),
                "nr": round(connectome.radii.get(node.public_id, 6.0), 2),
                "cluster": (connectome.cluster_of or {}).get(node.public_id, "__root__"),
                "peripheral": node.public_id in connectome.peripheral,
                "depth": hierarchy.depth.get(node.public_id, 0),
                "level": hierarchy.level.get(node.public_id, 3),
                "role": hierarchy.role.get(node.public_id, "child"),
                "tier": (connectome.tiers or {}).get(node.public_id, 3),
                "subtree": hierarchy.subtree.get(node.public_id, 1),
                "size": hierarchy.radius_of(node.public_id),
                "hub": node.public_id in hubs,
            }
        )

    edge_payload = [
        {
            "source": edge.source_public_id,
            "target": edge.target_public_id,
            "kind": edge.kind,
            "line": edge.start_line,
            "column": edge.start_column,
            "metadata": edge.metadata,
            "origin": edge.origin,
            "verification": edge.verification,
            "confidence": edge.confidence,
        }
        for edge in edges
    ]

    bounds = layout.bounds
    return {
        "project": {
            "name": str(project["name"]),
            "zenlo_version": str(project["zenlo_version"]),
            "updated_at": str(project["updated_at"]),
        },
        "generated_at": utc_now_iso(),
        "stats": stats,
        "nodes": node_payload,
        "edges": edge_payload,
        # Visual-only project links between disconnected components (layout
        # connectors; NOT scanned relationships, excluded from edge counts).
        "links": [{"source": a, "target": b} for a, b in sorted(connectome.links)],
        "project_logo": _project_logo_data_uri(database),
        "bounds": {
            "min_x": round(bounds.min_x, 2),
            "min_y": round(bounds.min_y, 2),
            "max_x": round(bounds.max_x, 2),
            "max_y": round(bounds.max_y, 2),
        },
        "connectome_bounds": {
            "min_x": round(connectome.bounds.min_x, 2),
            "min_y": round(connectome.bounds.min_y, 2),
            "max_x": round(connectome.bounds.max_x, 2),
            "max_y": round(connectome.bounds.max_y, 2),
        },
        "clusters": list(connectome.clusters),
        "style": "connectome",
    }


def render_html(payload: dict[str, Any], project_name: str) -> str:
    title = html.escape(project_name or "ZENLO")
    return Template(HTML_TEMPLATE).substitute(
        title=title,
        data=_json_for_script(payload),
    )


def export_html(
    database: Database,
    storage: StorageManager,
    relative_path: str,
    *,
    project_name: str,
    focus_id: str | None = None,
    depth: int = 2,
) -> ExportResult:
    """Render and atomically store the HTML inside ``.zenlo``."""
    reader = GraphReader(database)
    payload = build_payload(database, reader, focus_id=focus_id, depth=depth)
    document = render_html(payload, project_name)
    data = document.encode("utf-8")
    if len(data) > MAX_EXPORT_BYTES:
        raise ExportLimitError(
            f"the rendered export would be {len(data)} bytes, above the single-file limit of "
            f"{MAX_EXPORT_BYTES}; the database is unchanged and no export was written. "
            "A filtered or focused export is required for a graph this large.",
            nodes=len(payload["nodes"]),
            edges=len(payload["edges"]),
            size_bytes=len(data),
            limit=MAX_EXPORT_BYTES,
        )
    path = storage.write_bytes(relative_path, data, purpose="export visualization")
    return ExportResult(
        path=path,
        relative_path=relative_path,
        size_bytes=len(data),
        nodes=len(payload["nodes"]),
        edges=len(payload["edges"]),
        project_name=project_name,
    )
