"""MCP referral server for ZENLO project memory.

The server exposes a small, fixed set of parameterized read queries over the
opened project. Its write tools are ``propose_memory`` (records an AI finding:
``origin=INFERRED``, labelled "AI finding", usable at once), ``update_memory``
(corrects an unconfirmed finding) and ``dispute_memory`` (records why an item
should not be trusted) - an AI client cannot approve, reject or delete memory,
run a scan, execute commands, edit files, or touch the ZENLO installation.
Queries run on a read-only SQLite connection (``mode=ro``); a write tool opens a
separate writable context only for that one call.

Transport: MCP stdio (newline-delimited JSON-RPC 2.0). Only JSON-RPC messages
are written to stdout; diagnostics go to stderr.
"""

from __future__ import annotations

import dataclasses
import json
import sys
import time
from collections.abc import Callable, Iterable
from typing import Any, TextIO

from zenlo import __version__
from zenlo.app.context import ProjectContext, open_project
from zenlo.app.memory_services import (
    memory_decisions,
    memory_linked_code,
    memory_linked_memory,
    memory_requirements,
    memory_show,
    memory_stats,
    memory_tasks,
)
from zenlo.app.services import (
    architecture_checks,
    architecture_markdown,
    architecture_overview,
    branch_guidance,
    brief_context,
    plan_edit,
    project_freshness,
    query_callees,
    query_callers,
    query_connected,
    query_files,
    query_hotspots,
    query_impact,
    query_importers,
    query_neighbors,
    query_node,
    query_path,
    query_search,
    query_symbols,
    query_unresolved_imports,
    read_symbol,
    resolve_node_id,
    session_handoff,
    trace_entry,
    verify_edit,
    what_changed,
)
from zenlo.core.graph.models import link_from_metadata
from zenlo.foundation.errors import ZenloError

SERVER_NAME = "zenlo"
SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18")
DEFAULT_PROTOCOL = "2025-06-18"
MAX_LIMIT = 200
MAX_NEIGHBOUR_DEPTH = 3
MAX_SUBGRAPH_NODES = 150
DEFAULT_MAX_TOKENS = 1500
MAX_MAX_TOKENS = 8000
CHARS_PER_TOKEN = 4  # conservative estimate for compact JSON
ARCHITECTURE_URI = "zenlo://project/architecture"
ARCHITECTURE_RESOURCE = {
    "uri": ARCHITECTURE_URI,
    "name": "architecture",
    "title": "Project architecture overview",
    "description": (
        "Subsystems, dependency direction, entry points, god nodes and cycles "
        "derived from the stored graph."
    ),
    "mimeType": "text/markdown",
}
RESOURCE_TEXT_CAP = 16000  # characters; truncation is stated in the text


# ---------------------------------------------------------------------------
# payload helpers (bounded, JSON-friendly)
# ---------------------------------------------------------------------------


def _plain(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    return value


def _limit(arguments: dict[str, Any], default: int = 50) -> int:
    try:
        value = int(arguments.get("limit", default))
    except (TypeError, ValueError):
        value = default
    return max(1, min(MAX_LIMIT, value))


def _budget(arguments: dict[str, Any]) -> int:
    try:
        value = int(arguments.get("max_tokens", DEFAULT_MAX_TOKENS))
    except (TypeError, ValueError):
        value = DEFAULT_MAX_TOKENS
    return max(200, min(MAX_MAX_TOKENS, value))


def _largest_prefix(rows: list[Any], fits) -> list[Any]:
    low, high = 0, len(rows)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(rows[:middle]):
            low = middle
        else:
            high = middle - 1
    return rows[:low]


def _bounded_result(value: Any, arguments: dict[str, Any]) -> Any:
    """Shrink a tool result to ``max_tokens`` (approx), marking every cut.

    Never silently drops data: truncated lists become an explicit
    ``{truncated, shown, total, items}`` object (or gain ``truncated`` and
    ``<field>_shown/_total`` flags on a dict).
    """
    budget = _budget(arguments) * CHARS_PER_TOKEN
    if len(_dumps(value)) <= budget:
        return value
    if isinstance(value, list):
        rows = value

        def fits(subset: list[Any]) -> bool:
            return (
                len(
                    _dumps(
                        {
                            "items": subset,
                            "truncated": True,
                            "shown": len(subset),
                            "total": len(rows),
                        }
                    )
                )
                <= budget
            )

        kept = _largest_prefix(rows, fits)
        return {"items": kept, "truncated": True, "shown": len(kept), "total": len(rows)}
    if isinstance(value, dict):
        out = dict(value)
        list_keys = [key for key, item in out.items() if isinstance(item, list) and item]
        # Proportional split: every list keeps a share of the budget in
        # proportion to its original size, so no field is starved to zero.
        base = {key: item for key, item in out.items() if key not in list_keys}
        marker_room = 70 * len(list_keys)
        remaining = max(0, budget - len(_dumps(base)) - marker_room)
        sizes = {key: max(1, len(_dumps(out[key]))) for key in list_keys}
        total = sum(sizes.values()) or 1
        for key in sorted(list_keys, key=lambda k: -sizes[k]):
            rows = out[key]
            share = remaining * sizes[key] / total

            def fits_share(subset: list[Any], share: float = share) -> bool:
                return len(_dumps(subset)) <= share

            kept = _largest_prefix(rows, fits_share)
            if len(kept) < len(rows):
                out[key] = kept
                out["truncated"] = True
                out[f"{key}_shown"] = len(kept)
                out[f"{key}_total"] = len(rows)
        # Safety trim: if marker overhead still overflows, halve the largest
        # remaining list until the whole result fits.
        guard = 0
        while len(_dumps(out)) > budget and guard < 40:
            guard += 1
            candidates = [key for key in list_keys if out.get(key)]
            if not candidates:
                break
            key = max(candidates, key=lambda k: len(_dumps(out[k])))
            rows = out[key]
            out[key] = rows[: len(rows) // 2]
            out["truncated"] = True
            out[f"{key}_shown"] = len(out[key])
            out[f"{key}_total"] = len(rows)
        if len(_dumps(out)) <= budget:
            return out
        # Last resort: a plain text preview, shortened until it really fits.
        text = _dumps(out)
        keep = max(0, budget - 80)
        while keep > 0 and len(_dumps({"truncated": True, "preview": text[:keep]})) > budget:
            keep = int(keep * 0.75)
        return {"truncated": True, "preview": text[:keep]}
    return value


def _text(arguments: dict[str, Any], name: str, *, required: bool = True) -> str:
    value = arguments.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValueError(f"missing required argument: {name}")
        return ""
    return str(value)


def _node_value(arguments: dict[str, Any]) -> str:
    """One naming scheme for node tools: ``id`` (exact or plain unique name),
    with ``name``/``node_id`` accepted as aliases. Services resolve names."""
    for key in ("id", "name", "node_id"):
        value = arguments.get(key)
        if value is not None and str(value).strip():
            return str(value)
    raise ValueError("missing required argument: id (exact id or plain name)")


def _node_brief(node: Any) -> dict[str, Any]:
    start = getattr(node, "start_line", None)
    end = getattr(node, "end_line", None)
    return {
        "id": getattr(node, "public_id", None),
        "kind": getattr(node, "kind", None),
        "label": getattr(node, "label", None),
        "file": getattr(node, "file_path", None),
        "lines": f"{start}-{end}" if start and end and end != start else (start or None),
    }


def _edge_brief(edge: Any) -> dict[str, Any]:
    brief = {
        "source": getattr(edge, "source_public_id", None),
        "target": getattr(edge, "target_public_id", None),
        "kind": getattr(edge, "kind", None),
        "line": getattr(edge, "start_line", None),
    }
    link = link_from_metadata(getattr(edge, "metadata", None))
    if link is not None:
        brief["link"] = link
    return brief


# ---------------------------------------------------------------------------
# tools (read-only)
# ---------------------------------------------------------------------------


class Tools:
    """Fixed read-only queries bound to one read-only project context."""

    def __init__(
        self,
        context: ProjectContext,
        *,
        refresh_on_call: bool = True,
        all_tools: bool = False,
    ) -> None:
        self.context = context
        # False keeps tools/list to DEFAULT_TOOL_NAMES; hidden tools still work.
        self.all_tools = all_tools
        # Per-session freshness cache (an object with a lifecycle, not a
        # module global): hashing every file on every call would be wasteful.
        self._freshness: tuple[float, dict[str, Any]] | None = None
        # Refresh-on-call is ON by default (owner decision, D-059): before a
        # read-only tool answers, a stale map is rescanned incrementally in a
        # short-lived writable context. It never runs for memory writes, never
        # fails the call, and can be disabled with --no-refresh.
        self.refresh_on_call = refresh_on_call
        self._last_refresh_attempt = 0.0
        self._last_refresh_error: str | None = None
        self.handlers: dict[str, Callable[[dict[str, Any]], Any]] = {
            "project_summary": self.project_summary,
            "search": self.search,
            "node": self.node,
            "neighbors": self.neighbors,
            "connected": self.connected,
            "subgraph": self.subgraph,
            "importers": self.importers,
            "symbols": self.symbols,
            "files": self.files,
            "unresolved_imports": self.unresolved_imports,
            "callers": self.callers,
            "callees": self.callees,
            "read_symbol": self.read_symbol,
            "impact": self.impact,
            "brief": self.brief,
            "hotspots": self.hotspots,
            "what_changed": self.what_changed,
            "requirements": self.requirements,
            "decisions": self.decisions,
            "tasks": self.tasks,
            "memory_record": self.memory_record,
            "code_for_memory": self.code_for_memory,
            "memory_for_code": self.memory_for_code,
            "propose_memory": self.propose_memory,
            "update_memory": self.update_memory,
            "dispute_memory": self.dispute_memory,
            "controls": self.controls,
            "architecture_overview": self.arch_overview,
            "architecture_checks": self.arch_checks,
            "path": self.path,
            "trace": self.trace,
            "handoff": self.handoff,
            "branch_plan": self.branch_plan,
            "plan_edit": self.plan_edit,
            "verify_edit": self.verify_edit,
        }

    def freshness_cached(self) -> dict[str, Any]:
        """Freshness of the map vs disk, cached 5 s per session."""
        now = time.monotonic()
        if self._freshness is None or now - self._freshness[0] > 5.0:
            self._freshness = (now, project_freshness(self.context))
        return self._freshness[1]

    def refresh_if_stale(self) -> str | None:
        """Rescan incrementally when the map is stale; returns an error or None.

        Runs at most once per 5 s. Any failure is reported to the caller as a
        ``refresh_error`` field instead of failing the tool call.
        """
        if not self.refresh_on_call:
            return None
        if not self.freshness_cached().get("stale"):
            return None
        now = time.monotonic()
        if now - self._last_refresh_attempt < 5.0:
            return self._last_refresh_error
        self._last_refresh_attempt = now
        from zenlo.app.services import scan_project

        try:
            with open_project(self.context.root) as writable:
                scan_project(writable)
        except (ZenloError, OSError) as exc:
            self._last_refresh_error = f"{type(exc).__name__}: {exc}"
        else:
            self._last_refresh_error = None
            self._freshness = None  # the map changed: re-check lazily
        return self._last_refresh_error

    # -- summary ------------------------------------------------------------
    def project_summary(self, _arguments: dict[str, Any]) -> Any:
        context = self.context
        stats = context.reader.stats()
        return {
            "project": context.config.name,
            "root": str(context.root),
            "graph": _plain(stats),
            "memory": memory_stats(context),
            "freshness": self.freshness_cached(),
        }

    # -- code graph ----------------------------------------------------------
    def search(self, arguments: dict[str, Any]) -> Any:
        # Convention: `query` is free text everywhere; `text` stays accepted
        # for older clients.
        text = arguments.get("query", arguments.get("text"))
        if text is None or not str(text).strip():
            raise ValueError("missing required argument: query")
        return _plain(query_search(self.context, str(text), limit=_limit(arguments)))

    def node(self, arguments: dict[str, Any]) -> Any:
        details = query_node(self.context, _node_value(arguments))
        return {
            "node": _node_brief(details.node),
            "outgoing": [_edge_brief(edge) for edge in details.outgoing[:MAX_LIMIT]],
            "incoming": [_edge_brief(edge) for edge in details.incoming[:MAX_LIMIT]],
        }

    def neighbors(self, arguments: dict[str, Any]) -> Any:
        depth = max(1, min(MAX_NEIGHBOUR_DEPTH, int(arguments.get("depth", 1) or 1)))
        kinds = arguments.get("kinds")
        edge_kinds = tuple(str(kind) for kind in kinds) if isinstance(kinds, list) else None
        result = query_neighbors(
            self.context, _node_value(arguments), depth=depth, edge_kinds=edge_kinds
        )
        return {
            "start": _node_brief(result.start),
            "nodes": [_node_brief(node) for node in result.nodes[:MAX_LIMIT]],
            "edges": [_edge_brief(edge) for edge in result.edges[: MAX_LIMIT * 2]],
        }

    def connected(self, arguments: dict[str, Any]) -> Any:
        rows = query_connected(self.context, _node_value(arguments), limit=_limit(arguments))
        return _plain(rows)

    def subgraph(self, arguments: dict[str, Any]) -> Any:
        """Compact memory-map slice around one node, sized for a prompt."""
        depth = max(1, min(MAX_NEIGHBOUR_DEPTH, int(arguments.get("depth", 2) or 2)))
        result = query_neighbors(self.context, _node_value(arguments), depth=depth)
        nodes = [_node_brief(result.start)] + [_node_brief(node) for node in result.nodes]
        truncated = len(nodes) > MAX_SUBGRAPH_NODES
        kept = {item["id"] for item in nodes[:MAX_SUBGRAPH_NODES]}
        edges = [
            _edge_brief(edge)
            for edge in result.edges
            if edge.source_public_id in kept and edge.target_public_id in kept
        ]
        return {
            "start": _node_brief(result.start),
            "depth": depth,
            "nodes": nodes[:MAX_SUBGRAPH_NODES],
            "edges": edges[: MAX_SUBGRAPH_NODES * 2],
            "truncated": truncated,
        }

    def importers(self, arguments: dict[str, Any]) -> Any:
        return _plain(
            query_importers(self.context, _text(arguments, "path"), limit=_limit(arguments))
        )

    def symbols(self, arguments: dict[str, Any]) -> Any:
        name = arguments.get("name")
        kind = arguments.get("kind")
        return _plain(
            query_symbols(
                self.context,
                str(name) if name else None,
                kind=str(kind) if kind else None,
                limit=_limit(arguments),
            )
        )

    def files(self, arguments: dict[str, Any]) -> Any:
        pattern = arguments.get("pattern")
        return _plain(query_files(self.context, pattern=str(pattern) if pattern else None))

    def unresolved_imports(self, arguments: dict[str, Any]) -> Any:
        return _plain(query_unresolved_imports(self.context, limit=_limit(arguments)))

    @staticmethod
    def _compact_relations(rows, side: str) -> list[dict[str, Any]]:
        """One-line call rows: the other end, its file, line and link."""
        compact: list[dict[str, Any]] = []
        for row in rows:
            source = str(row.get("source") or "")
            target = str(row.get("target") or "")
            other = source if side == "source" else target
            path = other.split(":", 1)[1].split("#", 1)[0] if ":" in other else None
            compact.append(
                {
                    "id": other,
                    "file": path,
                    "line": row.get("start_line"),
                    "link": row.get("link"),
                }
            )
        return compact

    def callers(self, arguments: dict[str, Any]) -> Any:
        rows = query_callers(self.context, _text(arguments, "name"), limit=_limit(arguments))
        return self._compact_relations(rows, "source")

    def callees(self, arguments: dict[str, Any]) -> Any:
        rows = query_callees(self.context, _text(arguments, "name"), limit=_limit(arguments))
        return self._compact_relations(rows, "target")

    def read_symbol(self, arguments: dict[str, Any]) -> Any:
        return read_symbol(
            self.context,
            _node_value(arguments),
            max_lines=max(1, min(1000, int(arguments.get("max_lines", 200) or 200))),
            around=max(0, min(20, int(arguments.get("around", 0) or 0))),
        )

    def impact(self, arguments: dict[str, Any]) -> Any:
        return query_impact(
            self.context,
            _node_value(arguments),
            depth=max(1, min(4, int(arguments.get("depth", 2) or 2))),
            limit=_limit(arguments),
        )

    def brief(self, arguments: dict[str, Any]) -> Any:
        return brief_context(
            self.context,
            _text(arguments, "task"),
            max_symbols=max(1, min(30, int(arguments.get("max_symbols", 8) or 8))),
        )

    def hotspots(self, arguments: dict[str, Any]) -> Any:
        return _plain(query_hotspots(self.context, limit=_limit(arguments, default=15)))

    def what_changed(self, arguments: dict[str, Any]) -> Any:
        return what_changed(self.context, limit=_limit(arguments, default=40))

    # -- project memory ------------------------------------------------------
    def requirements(self, arguments: dict[str, Any]) -> Any:
        status = arguments.get("status")
        return _plain(memory_requirements(self.context, status=str(status) if status else None))

    def decisions(self, _arguments: dict[str, Any]) -> Any:
        return _plain(memory_decisions(self.context))

    def tasks(self, arguments: dict[str, Any]) -> Any:
        status = arguments.get("status")
        approval = arguments.get("approval")
        return _plain(
            memory_tasks(
                self.context,
                status=str(status) if status else None,
                approval=str(approval) if approval else None,
            )
        )

    def memory_record(self, arguments: dict[str, Any]) -> Any:
        return _plain(memory_show(self.context, _text(arguments, "id")))

    def code_for_memory(self, arguments: dict[str, Any]) -> Any:
        return _plain(memory_linked_code(self.context, _text(arguments, "id")))

    def memory_for_code(self, arguments: dict[str, Any]) -> Any:
        code_ref = arguments.get("code_id") or _node_value(arguments)
        return _plain(
            memory_linked_memory(self.context, resolve_node_id(self.context, str(code_ref).strip()))
        )

    def arch_overview(self, _arguments: dict[str, Any]) -> Any:
        return architecture_overview(self.context)

    def arch_checks(self, arguments: dict[str, Any]) -> Any:
        layers = arguments.get("layers")
        return architecture_checks(
            self.context,
            layers=tuple(str(layer) for layer in layers) if isinstance(layers, list) else None,
        )

    def path(self, arguments: dict[str, Any]) -> Any:
        return query_path(
            self.context,
            _text(arguments, "from"),
            _text(arguments, "to"),
            max_depth=int(arguments.get("depth", 8) or 8),
            direction=str(arguments.get("direction") or "forward"),
        )

    def trace(self, arguments: dict[str, Any]) -> Any:
        return trace_entry(
            self.context,
            _text(arguments, "entry"),
            depth=int(arguments.get("depth", 3) or 3),
            limit=_limit(arguments),
        )

    def plan_edit(self, arguments: dict[str, Any]) -> Any:
        return plan_edit(
            self.context,
            _node_value(arguments),
            depth=max(1, min(4, int(arguments.get("depth", 2) or 2))),
            limit=_limit(arguments),
        )

    def verify_edit(self, arguments: dict[str, Any]) -> Any:
        value = None
        for key in ("id", "name", "node_id"):
            if arguments.get(key) and str(arguments[key]).strip():
                value = str(arguments[key])
                break
        return verify_edit(self.context, value, limit=_limit(arguments))

    def handoff(self, arguments: dict[str, Any]) -> Any:
        return session_handoff(self.context, max_tokens=_budget(arguments))

    def branch_plan(self, arguments: dict[str, Any]) -> Any:
        paths = arguments.get("paths")
        return branch_guidance(
            self.context,
            paths=[str(path) for path in paths] if isinstance(paths, list) else None,
        )

    def controls(self, arguments: dict[str, Any]) -> Any:
        """The control center: every manual action with the command to run."""
        from zenlo.app.integration import controls_payload, default_engine_command

        payload = controls_payload(self.context.root, default_engine_command())
        if not arguments.get("verbose"):
            payload["controls"] = [
                {key: value for key, value in item.items() if key != "why"}
                for item in payload["controls"]
            ]
        return payload

    def propose_memory(self, arguments: dict[str, Any]) -> Any:
        """Record an AI finding: an INFERRED memory item, usable at once.

        Opened on a separate writable context for this call only; the rest of
        the session keeps the read-only connection.
        """
        from zenlo.app.context import open_project
        from zenlo.app.memory_services import memory_add, memory_link

        kind = _text(arguments, "kind")
        title = _text(arguments, "title")
        description = str(arguments.get("description") or "")
        code_id = arguments.get("code_id")
        if code_id:
            code_id = resolve_node_id(self.context, str(code_id).strip())
        with open_project(self.context.root) as writable:
            item = memory_add(
                writable,
                kind,
                title,
                description,
                origin="INFERRED",
                source="ai-proposed",
                evidence={"proposed_by": "mcp"},
                actor="ai",
            )
            if code_id:
                memory_link(writable, item["public_id"], str(code_id), "memory_references_code")
        return {
            "public_id": item["public_id"],
            "kind": item["kind"],
            "status": item["status"],
            "approval": item["approval"],
            "label": item["label"],
            "origin": item["origin"],
            "linked_code": code_id,
        }

    def update_memory(self, arguments: dict[str, Any]) -> Any:
        """Correct an unconfirmed AI finding (a user-confirmed item is refused)."""
        from zenlo.app.context import open_project
        from zenlo.app.memory_services import _read, memory_update

        item_id = _text(arguments, "id")
        reason = _text(arguments, "reason")
        fields = {
            key: str(arguments[key])
            for key in ("title", "description", "status")
            if arguments.get(key) is not None
        }
        if not fields:
            raise ValueError("nothing to change")
        with open_project(self.context.root) as writable:
            if _read(writable).require(item_id)["approval"] == "approved":
                raise ValueError("confirmed by the user: use dispute_memory instead")
            return memory_update(writable, item_id, reason=reason, actor="ai", **fields)

    def dispute_memory(self, arguments: dict[str, Any]) -> Any:
        """Record why a finding (even a confirmed one) should not be trusted."""
        from zenlo.app.context import open_project
        from zenlo.app.memory_services import _read, memory_update

        item_id = _text(arguments, "id")
        reason = _text(arguments, "reason")
        with open_project(self.context.root) as writable:
            item = _read(writable).require(item_id)
            evidence = dict(item.get("evidence") or {})
            evidence["disputes"] = [*evidence.get("disputes", []), {"by": "ai", "reason": reason}]
            return memory_update(
                writable, item_id, evidence=evidence, reason=reason, actor="ai"
            )


_MAX_TOKENS_ARG = {
    "type": "integer",
    "minimum": 200,
    "maximum": MAX_MAX_TOKENS,
    "description": f"Approximate output budget in tokens (default {DEFAULT_MAX_TOKENS})",
}


def _object_schema(
    properties: dict[str, dict[str, Any]] | None = None,
    required: Iterable[str] = (),
) -> dict[str, Any]:
    props = dict(properties or {})
    props.setdefault("max_tokens", _MAX_TOKENS_ARG)
    schema: dict[str, Any] = {
        "type": "object",
        "properties": props,
        "additionalProperties": False,
    }
    required_list = [name for name in required if name]
    if required_list:
        schema["required"] = required_list
    return schema


_ID = {
    "type": "string",
    "description": (
        "Node id, e.g. file:src/app.py or sym:app.py#Class.method - or a plain "
        "unique symbol/file name, resolved automatically (ambiguous names error)"
    ),
}
_NAME = {
    "type": "string",
    "description": "Alias for id: a plain unique symbol or file name",
}
_LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": MAX_LIMIT,
    "description": "Max rows (default 50)",
}

TOOL_SPECS: tuple[dict[str, Any], ...] = (
    {
        "name": "project_summary",
        "description": (
            "Project name, graph counts and memory counts. Use it first to see what this "
            "project holds."
        ),
        "inputSchema": _object_schema(),
    },
    {
        "name": "search",
        "description": (
            "Full-text search over node labels, ids, files and modules. Use it when you "
            "know part of a name, path or text."
        ),
        "inputSchema": _object_schema(
            {
                "query": {"type": "string", "minLength": 1, "description": "Search text"},
                "limit": _LIMIT,
            },
            ("query",),
        ),
    },
    {
        "name": "node",
        "description": (
            "One node with its incoming and outgoing relationships. Use it when you have "
            "an id and need its edges."
        ),
        "inputSchema": _object_schema({"id": _ID, "name": _NAME}),
    },
    {
        "name": "neighbors",
        "description": (
            "Traverse around a node (depth 1-3), optionally filtered by edge kinds. Use it "
            "when you need what is near a node."
        ),
        "inputSchema": _object_schema(
            {
                "id": _ID,
                "name": _NAME,
                "depth": {"type": "integer", "minimum": 1, "maximum": MAX_NEIGHBOUR_DEPTH},
                "kinds": {"type": "array", "items": {"type": "string"}},
            }
        ),
    },
    {
        "name": "connected",
        "description": "All relationships connected to a node. Use it when you need every edge of one node.",
        "inputSchema": _object_schema({"id": _ID, "name": _NAME, "limit": _LIMIT}),
    },
    {
        "name": "subgraph",
        "description": (
            "Compact JSON slice of the memory map around a node, bounded for prompts. Use it "
            "when you need a small map slice for a prompt."
        ),
        "inputSchema": _object_schema(
            {
                "id": _ID,
                "name": _NAME,
                "depth": {"type": "integer", "minimum": 1, "maximum": MAX_NEIGHBOUR_DEPTH},
            },
        ),
    },
    {
        "name": "importers",
        "description": (
            "Files that import a project file. Use it before editing a file to see who "
            "depends on it."
        ),
        "inputSchema": _object_schema({"path": {"type": "string"}, "limit": _LIMIT}, ("path",)),
    },
    {
        "name": "symbols",
        "description": (
            "Find classes/functions/methods by name or kind. Use it when you know a name "
            "but not its id."
        ),
        "inputSchema": _object_schema(
            {
                "name": {"type": "string"},
                "kind": {"type": "string"},
                "limit": _LIMIT,
            }
        ),
    },
    {
        "name": "files",
        "description": (
            "List indexed files, optionally filtered by path pattern. Use it to find files "
            "by path."
        ),
        "inputSchema": _object_schema({"pattern": {"type": "string"}}),
    },
    {
        "name": "unresolved_imports",
        "description": (
            "Imports that could not be resolved to project files. Use it when an import "
            "looks wrong or a module seems missing."
        ),
        "inputSchema": _object_schema({"limit": _LIMIT}),
    },
    {
        "name": "callers",
        "description": (
            "Call sites that call a symbol name. Use it before editing a symbol to see who "
            "calls it."
        ),
        "inputSchema": _object_schema({"name": {"type": "string"}, "limit": _LIMIT}, ("name",)),
    },
    {
        "name": "callees",
        "description": "Symbols called by a symbol name. Use it to see what a symbol depends on.",
        "inputSchema": _object_schema({"name": {"type": "string"}, "limit": _LIMIT}, ("name",)),
    },
    {
        "name": "read_symbol",
        "description": (
            "Exact source lines for one node with line numbers, signature and docstring. Use "
            "it when you need the exact code of one node."
        ),
        "inputSchema": _object_schema(
            {
                "id": _ID,
                "name": _NAME,
                "max_lines": {"type": "integer", "minimum": 1, "maximum": 1000},
                "around": {"type": "integer", "minimum": 0, "maximum": 20},
            }
        ),
    },
    {
        "name": "impact",
        "description": (
            "What could break if a node changes: ranked transitive dependents, tests and "
            "linked memory. Use it before changing a node."
        ),
        "inputSchema": _object_schema(
            {
                "id": _ID,
                "name": _NAME,
                "depth": {"type": "integer", "minimum": 1, "maximum": 4},
                "limit": _LIMIT,
            }
        ),
    },
    {
        "name": "brief",
        "description": (
            "One-call context pack for a plain-English task: the most relevant symbols with "
            "location, signature and callers. Use it first when you start a task."
        ),
        "inputSchema": _object_schema(
            {
                "task": {"type": "string", "minLength": 1},
                "max_symbols": {"type": "integer", "minimum": 1, "maximum": 30},
            },
            ("task",),
        ),
    },
    {
        "name": "hotspots",
        "description": (
            "Most depended-on nodes, flagged when no test file imports them (risky spots). "
            "Use it when deciding where to look first."
        ),
        "inputSchema": _object_schema({"limit": _LIMIT}),
    },
    {
        "name": "what_changed",
        "description": (
            "Files changed since the last scan, the callers they may have broken, and tests "
            "to run. Use it after edits to see what may have broken."
        ),
        "inputSchema": _object_schema({"limit": _LIMIT}),
    },
    {
        "name": "requirements",
        "description": (
            "Project requirements, optionally by status. Use it when reviewing what the "
            "project must do."
        ),
        "inputSchema": _object_schema({"status": {"type": "string"}}),
    },
    {
        "name": "decisions",
        "description": "Recorded project decisions. Use it when you need why something was decided.",
        "inputSchema": _object_schema(),
    },
    {
        "name": "tasks",
        "description": (
            "Project tasks, optionally by status or approval (e.g. unconfirmed items). Use it "
            "when picking up work."
        ),
        "inputSchema": _object_schema(
            {"status": {"type": "string"}, "approval": {"type": "string"}}
        ),
    },
    {
        "name": "memory_record",
        "description": (
            "One memory record with relations, linked code and history. Use it when you have "
            "a memory id and need everything about it."
        ),
        "inputSchema": _object_schema({"id": {"type": "string"}}, ("id",)),
    },
    {
        "name": "code_for_memory",
        "description": (
            "Code nodes linked from a memory record. Use it to jump from a note to the code "
            "it describes."
        ),
        "inputSchema": _object_schema({"id": {"type": "string"}}, ("id",)),
    },
    {
        "name": "memory_for_code",
        "description": (
            "Memory records linked to a code node (exact id or plain name). Use it to see the "
            "notes attached to code."
        ),
        "inputSchema": _object_schema({"code_id": _ID, "id": _ID, "name": _NAME}),
    },
    {
        "name": "architecture_overview",
        "description": (
            "Architecture gist from the graph: subsystems, dependency direction, entry "
            "points, god nodes and cycles. Every row cites stored node ids. Use it to "
            "understand a new codebase."
        ),
        "inputSchema": _object_schema(),
    },
    {
        "name": "architecture_checks",
        "description": (
            "Wiring warnings: import cycles, bidirectional dependencies, god nodes, and "
            "layer violations when a layer order is supplied. Use it before committing "
            "structural changes."
        ),
        "inputSchema": _object_schema({"layers": {"type": "array", "items": {"type": "string"}}}),
    },
    {
        "name": "path",
        "description": (
            "Shortest dependency path between two nodes (plain names accepted). Use it to see "
            "how one place reaches another."
        ),
        "inputSchema": _object_schema(
            {
                "from": {"type": "string"},
                "to": {"type": "string"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 20},
                "direction": {"type": "string", "enum": ["forward", "reverse"]},
            },
            ("from", "to"),
        ),
    },
    {
        "name": "trace",
        "description": (
            "Bounded outgoing call/import tree from an entry point (cycle-safe). Use it to "
            "follow execution from an entry point."
        ),
        "inputSchema": _object_schema(
            {
                "entry": {"type": "string"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 6},
                "limit": _LIMIT,
            },
            ("entry",),
        ),
    },
    {
        "name": "plan_edit",
        "description": (
            "Read-only checklist before changing a symbol: signature, caller and dependent facts, "
            "function-level callers, owner files, detected test files, linked memory, edit order and "
            "map freshness. Use it before changing a symbol."
        ),
        "inputSchema": _object_schema(
            {
                "id": _ID,
                "name": _NAME,
                "depth": {"type": "integer", "minimum": 1, "maximum": 4},
                "limit": _LIMIT,
            }
        ),
    },
    {
        "name": "verify_edit",
        "description": (
            "Read-only check after an edit: changed files/symbols, symbols removed or renamed "
            "since the last scan, callers still pointing at them, tests to run. Signature changes "
            "are explicitly not claimed. Use it right after an edit."
        ),
        "inputSchema": _object_schema({"id": _ID, "name": _NAME, "limit": _LIMIT}),
    },
    {
        "name": "handoff",
        "description": (
            "What the next session needs: map freshness, open/blocked tasks, active "
            "requirements, recent decisions, unconfirmed items, changed files, tests and "
            "next steps, fitted to max_tokens. Use it at the start or end of a session."
        ),
        "inputSchema": _object_schema(),
    },
    {
        "name": "branch_plan",
        "description": (
            "Propose branch names, commit groupings, affected tests and linked memory from "
            "the change set. It never runs git; it only proposes. Use it before committing a "
            "change set."
        ),
        "inputSchema": _object_schema({"paths": {"type": "array", "items": {"type": "string"}}}),
    },
    {
        "name": "controls",
        "description": (
            "Control center: every manual ZENLO action (rescan, watch, git hooks, "
            "doctor, memory review, AI-tool setup) with the command to run. Use it to find "
            "the command for a manual action."
        ),
        "inputSchema": _object_schema({"verbose": {"type": "boolean"}}),
    },
    {
        "name": "propose_memory",
        "description": (
            "Record an AI finding: an INFERRED memory item labelled 'AI finding', usable at "
            "once (only the user can confirm, reject or delete memory). Use it when you learn "
            "something worth keeping."
        ),
        "inputSchema": _object_schema(
            {
                "kind": {
                    "type": "string",
                    "enum": ["requirement", "decision", "constraint", "task", "verification"],
                },
                "title": {"type": "string", "minLength": 1},
                "description": {"type": "string"},
                "code_id": {"type": "string", "description": "Optional code node to link"},
            },
            ("kind", "title"),
        ),
    },
    {
        "name": "update_memory",
        "description": (
            "Correct an unconfirmed AI finding (title, description or status) with a reason. "
            "A user-confirmed item is refused: use dispute_memory for those. Use it when a "
            "finding needs correcting."
        ),
        "inputSchema": _object_schema(
            {
                "id": _ID,
                "reason": {"type": "string", "minLength": 1},
                "title": {"type": "string", "minLength": 1},
                "description": {"type": "string"},
                "status": {"type": "string"},
            },
            ("id", "reason"),
        ),
    },
    {
        "name": "dispute_memory",
        "description": (
            "Record why a memory item (even one confirmed by the user) should not be "
            "trusted, with a reason; the dispute is kept in its evidence. Use it when you "
            "disagree with an item."
        ),
        "inputSchema": _object_schema(
            {"id": _ID, "reason": {"type": "string", "minLength": 1}},
            ("id", "reason"),
        ),
    },
)


# Tools that write into project memory: no auto-refresh before them, and their
# annotations are non-read-only. User-only decisions (approve/reject/delete)
# stay in the CLI.
WRITE_TOOLS = ("propose_memory", "update_memory", "dispute_memory")

# The simple entry point: the eight tools an agent needs for the normal flow.
# Everything else stays registered and callable; `zenlo mcp --all-tools` lists it.
DEFAULT_TOOL_NAMES = (
    "brief",
    "read_symbol",
    "impact",
    "verify_edit",
    "search",
    "propose_memory",
    "update_memory",
    "dispute_memory",
)


_READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
_DRAFT_WRITE_ANNOTATIONS = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}
# Hints for clients (they may ignore them); enforcement stays in the handlers.
TOOL_SPECS = tuple(
    {
        **spec,
        "annotations": (
            _DRAFT_WRITE_ANNOTATIONS if spec["name"] in WRITE_TOOLS else _READ_ONLY_ANNOTATIONS
        ),
    }
    for spec in TOOL_SPECS
)


# ---------------------------------------------------------------------------
# JSON-RPC / MCP protocol
# ---------------------------------------------------------------------------


def _error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


def _result(message_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class Server:
    """One MCP session over a read-only project."""

    def __init__(self, tools: Tools, out: TextIO) -> None:
        self.tools = tools
        self.out = out

    def _send(self, message: dict[str, Any]) -> None:
        self.out.write(_dumps(message) + "\n")
        self.out.flush()

    def _call_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
        params = arguments.get("params") or {}
        name = params.get("name")
        tool_args = params.get("arguments") or {}
        handler = self.tools.handlers.get(str(name))
        if handler is None:
            return _error(arguments.get("id"), -32602, f"unknown tool: {name}")
        if not isinstance(tool_args, dict):
            return _result(
                arguments.get("id"),
                {
                    "content": [{"type": "text", "text": "tool arguments must be an object"}],
                    "isError": True,
                },
            )
        try:
            refresh_error = None
            if str(name) not in WRITE_TOOLS:
                refresh_error = self.tools.refresh_if_stale()
            value = handler(tool_args)
            bounded = _bounded_result(value, tool_args)
            if refresh_error and isinstance(bounded, dict):
                bounded = {**bounded, "refresh_error": refresh_error}
            fresh = self.tools.freshness_cached()
            if fresh.get("stale") and isinstance(bounded, dict) and "stale" not in bounded:
                bounded = {**bounded, "stale": True}
            text = _dumps(bounded)
        except (ValueError, KeyError, ZenloError) as exc:
            return _result(
                arguments.get("id"),
                {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            )
        result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        if fresh.get("stale"):
            # Per-call stale flag on EVERY tool (list payloads keep their shape;
            # the flag rides in MCP _meta, dict payloads also gain "stale": true).
            result["_meta"] = {
                "zenlo/stale": True,
                "zenlo/freshness_hint": fresh.get("hint"),
            }
        return _result(arguments.get("id"), result)

    def handle(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return _error(None, -32600, "invalid request")
        method = message.get("method")
        message_id = message.get("id")
        is_notification = "id" not in message
        if method == "initialize":
            params = message.get("params") or {}
            requested = str(params.get("protocolVersion") or "")
            version = requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
            return _result(
                message_id,
                {
                    "protocolVersion": version,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": SERVER_NAME, "version": __version__},
                    "instructions": (
                        "Referral to a ZENLO project memory map. It can query the graph "
                        "and memory. propose_memory records AI findings (INFERRED, "
                        "labelled 'AI finding') that are usable at once; update_memory "
                        "corrects an unconfirmed finding and dispute_memory records why one "
                        "should not be trusted. Only the user can confirm, reject or delete "
                        "memory, and the server cannot otherwise modify the project. Naming: node tools take 'id' "
                        "(exact id or plain unique symbol/file name; 'name' is an "
                        "alias). When the map is older than the files, every result "
                        "carries _meta zenlo/stale=true."
                    ),
                },
            )
        if is_notification:
            # notifications/initialized, cancelled, ...: no response
            return None
        if method == "ping":
            return _result(message_id, {})
        if method == "tools/list":
            if self.tools.all_tools:
                specs = TOOL_SPECS
            else:
                order = {name: index for index, name in enumerate(DEFAULT_TOOL_NAMES)}
                specs = tuple(
                    sorted(
                        (spec for spec in TOOL_SPECS if spec["name"] in order),
                        key=lambda spec: order[spec["name"]],
                    )
                )
            return _result(message_id, {"tools": list(specs)})
        if method == "tools/call":
            return self._call_tool(message)
        if method == "resources/list":
            return _result(message_id, {"resources": [ARCHITECTURE_RESOURCE]})
        if method == "resources/read":
            uri = str((message.get("params") or {}).get("uri") or "")
            if uri != ARCHITECTURE_URI:
                return _error(message_id, -32002, f"resource not found: {uri}")
            markdown = architecture_markdown(architecture_overview(self.tools.context))
            if len(markdown) > RESOURCE_TEXT_CAP:
                markdown = (
                    markdown[:RESOURCE_TEXT_CAP]
                    + "\n\n... truncated (resource cap; use the architecture tool for details)\n"
                )
            return _result(
                message_id,
                {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": markdown}]},
            )
        return _error(message_id, -32601, f"method not supported: {method}")


def serve_stdio(
    project: str,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    refresh_on_call: bool = True,
    all_tools: bool = False,
) -> int:
    """Serve MCP over stdio for one project until stdin closes.

    ``refresh_on_call`` (default on, D-059) rescans incrementally before a
    read-only tool answers if the map is stale; ``--no-refresh`` disables it.
    ``all_tools`` lists every registered tool instead of the eight entry tools.
    """
    source = stdin if stdin is not None else sys.stdin
    sink = stdout if stdout is not None else sys.stdout
    context = open_project(project, read_only=True)
    try:
        server = Server(
            Tools(context, refresh_on_call=refresh_on_call, all_tools=all_tools), sink
        )
        for line in source:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                server._send(_error(None, -32700, "parse error"))
                continue
            for item in message if isinstance(message, list) else [message]:
                response = server.handle(item)
                if response is not None:
                    server._send(response)
    finally:
        context.close()
    return 0
