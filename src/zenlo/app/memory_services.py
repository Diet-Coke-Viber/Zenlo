"""Application services for structured project memory.

The CLI and any future desktop client call these functions. Every mutation is
explicit, audited, budgeted, and projected into the graph atomically.
"""

from __future__ import annotations

import io
import re
import tokenize
from contextlib import suppress
from pathlib import PurePosixPath
from typing import Any

from zenlo.app.context import ProjectContext
from zenlo.core.memory.store import MemoryStore, rebuild_memory_graph
from zenlo.foundation.errors import StorageBudgetExceeded
from zenlo.foundation.redaction import redact

# Imperative task form only ('TODO: ...', 'TODO(name): ...', 'TODO - ...'):
# prose mentions such as 'TODO/FIXME markers become ...' must not draft tasks.
_TODO_MARKER = re.compile(r"\b(TODO|FIXME|HACK|XXX)(?:\([^)]{0,40}\))?\s*(?::|-)\s*(.{0,140})")
_SKIP_DIRS = frozenset({"node_modules", "target", ".git", ".zenlo", "__pycache__", "dist"})


def _read(context: ProjectContext) -> MemoryStore:
    return MemoryStore(context.database.connection)


def _write(context: ProjectContext, operation: str, action) -> Any:
    """Run one memory mutation with reservation, transaction and graph refresh."""
    with context.storage.reserve(context.storage.wal_reserve_bytes, operation):
        ceiling = context.storage.database_ceiling()
        if context.storage.database_bytes() > ceiling:
            raise StorageBudgetExceeded(
                requested=0,
                available=0,
                message=(
                    f"{operation}: the database already exceeds the WAL-safe storage ceiling; "
                    "free space before writing memory"
                ),
            )
        context.database.set_database_ceiling(ceiling)
        with context.database.transaction():
            store = _read(context)
            result = action(store)
            rebuild_memory_graph(context.database.connection)
        context.database.try_checkpoint()
    context.storage.check_budget(operation)
    return result


def memory_add(
    context: ProjectContext,
    kind: str,
    title: str,
    description: str = "",
    **fields: Any,
) -> dict[str, Any]:
    return _write(
        context,
        "add project memory",
        lambda store: store.add(kind, title, description, **fields),
    )


def memory_update(context: ProjectContext, item_id: str, **fields: Any) -> dict[str, Any]:
    return _write(
        context,
        "update project memory",
        lambda store: store.update(item_id, **fields),
    )


def memory_approve(
    context: ProjectContext, item_id: str, *, actor: str = "user", reason: str | None = None
) -> dict[str, Any]:
    return _write(
        context,
        "approve project memory",
        lambda store: store.approve(item_id, actor=actor, reason=reason),
    )


def memory_reject(
    context: ProjectContext, item_id: str, *, reason: str | None = None
) -> dict[str, Any]:
    return _write(
        context,
        "reject project memory",
        lambda store: store.reject(item_id, reason=reason),
    )


def memory_review(
    context: ProjectContext, *, kind: str | None = None, limit: int = 50
) -> dict[str, Any]:
    """The draft tray: unapproved items with their evidence, ready to decide."""
    drafts = memory_list(context, kind=kind, approval="unapproved", limit=limit)
    by_kind: dict[str, int] = {}
    for item in drafts:
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
    return {
        "drafts": [
            {
                key: item[key]
                for key in (
                    "public_id",
                    "kind",
                    "title",
                    "origin",
                    "source",
                    "evidence",
                    "status",
                    "created_at",
                )
            }
            for item in drafts
        ],
        "count": len(drafts),
        "by_kind": by_kind,
        "hint": (
            "Approve: zenlo memory approve <id> | Reject: zenlo memory reject <id> | "
            "Archive: zenlo memory archive <id>"
        ),
    }


def memory_idea_links(
    context: ProjectContext, item_id: str, *, link: bool = False, limit: int = 20
) -> dict[str, Any]:
    """Which code an idea/requirement touches, with evidence, and optionally link one.

    Candidates come from the same deterministic brief ranking used for plain
    tasks. ``link`` stores only an INFERRED, unverified ``memory_references_code``
    relation for an unambiguous top candidate; nothing is ever approved here.
    """
    from zenlo.app.services import brief_context
    from zenlo.foundation.errors import QueryError

    item = memory_show(context, item_id)["item"]
    linked = memory_linked_code(context, item["public_id"])
    linked_ids = {str(row["target"]) for row in linked}
    task = f"{item['title']} {item['description']}".strip()
    brief = brief_context(context, task, max_symbols=max(1, min(30, limit)))
    candidates = [
        {
            "id": symbol["id"],
            "kind": symbol["kind"],
            "label": symbol["label"],
            "file": symbol["file"],
            "lines": symbol["lines"],
            "matched": symbol["matched"],
            "score": symbol["score"],
        }
        for symbol in brief["symbols"]
        if symbol["kind"] in ("function", "method", "class", "interface")
        and symbol["id"] not in linked_ids
    ]
    linked_now: dict[str, Any] | None = None
    if link and candidates:
        top = candidates[0]
        if len(candidates) > 1 and candidates[1]["score"] == top["score"]:
            raise QueryError(
                "the top idea candidates tie; use `zenlo memory link <idea> <code-id> "
                "memory_references_code` with an explicit id"
            )
        if memory_link(
            context,
            item["public_id"],
            top["id"],
            "memory_references_code",
            origin="INFERRED",
        ):
            linked_now = top
    return {
        "idea": {
            "public_id": item["public_id"],
            "kind": item["kind"],
            "title": item["title"],
            "status": item["status"],
            "approval": item["approval"],
        },
        "linked": sorted(linked_ids),
        "candidates": candidates,
        "linked_now": linked_now,
        "note": "Candidates are ranked matches (INFERRED); nothing is linked without --link.",
    }


def memory_ingest(
    context: ProjectContext,
    *,
    sources: tuple[str, ...] = ("adr", "why"),
    add: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    """Draft decisions from ADR files and WHY/NOTE comments (never approves)."""
    import hashlib

    limit = max(1, min(200, int(limit)))
    candidates: list[dict[str, Any]] = []
    skipped_files: list[str] = []
    for record in context.reader.files():
        if len(candidates) >= limit:
            break
        parts = [part.casefold() for part in record.path.replace("\\", "/").split("/")]
        if any(part in _SKIP_DIRS for part in parts[:-1]) or "fixtures" in parts:
            continue
        if record.size_bytes > 512 * 1024:
            continue
        path = context.root / record.path
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        suffix = PurePosixPath(record.path.replace("\\", "/")).suffix.casefold()
        if "adr" in sources and suffix == ".md":
            is_adr = any(part in ("adr", "adrs", "decisions") for part in parts[:-1]) or (
                parts[-1].startswith("adr")
            )
            if is_adr:
                title = next(
                    (line[2:].strip() for line in text.splitlines() if line.startswith("# ")),
                    "",
                )
                if not title:
                    skipped_files.append(record.path)
                    continue
                status_match = re.search(r"(?im)^\s*status\s*:\s*([a-z]+)", text)
                raw_status = status_match.group(1).lower() if status_match else "proposed"
                status = {
                    "accepted": "accepted",
                    "proposed": "proposed",
                    "rejected": "rejected",
                    "superseded": "superseded",
                }.get(raw_status, "proposed")
                summary = ""
                for line in text.splitlines():
                    stripped = line.strip()
                    if stripped and not stripped.startswith(("#", "Status", "-", "*")):
                        summary = stripped[:400]
                        break
                candidates.append(
                    {
                        "source": "adr-ingest",
                        "kind": "decision",
                        "title": redact(f"ADR: {title}"[:200]),
                        "description": redact(summary),
                        "status": status,
                        "file": record.path,
                        "line": 1,
                        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    }
                )
                continue
        if "why" in sources and suffix not in ("md", "markdown"):
            comments = _comment_text_by_line(record.path, text)
            for number, comment in sorted(comments.items()):
                match = re.search(r"\b(WHY|NOTE):\s*(.{10,})", comment)
                if not match:
                    continue
                detail = redact(match.group(2).strip().rstrip("*/#> "))
                candidates.append(
                    {
                        "source": "why-comment",
                        "kind": "decision",
                        "title": f"{match.group(1)}: {detail[:160]}",
                        "description": f"From {record.path}:{number}.",
                        "status": "proposed",
                        "file": record.path,
                        "line": number,
                        "sha256": hashlib.sha256(detail.encode("utf-8")).hexdigest(),
                    }
                )
                if len(candidates) >= limit:
                    break
    created: list[dict[str, Any]] = []
    skipped = 0
    if add:
        existing = {
            (
                str(item.get("source") or ""),
                str((item.get("evidence") or {}).get("file") or ""),
                int((item.get("evidence") or {}).get("line") or 0),
            )
            for item in memory_list(context, kind="decision", include_archived=True, limit=1000)
        }
        for candidate in candidates:
            key = (candidate["source"], candidate["file"], candidate["line"])
            if key in existing:
                skipped += 1
                continue
            existing.add(key)
            item = memory_add(
                context,
                candidate["kind"],
                candidate["title"],
                candidate["description"],
                status=candidate["status"],
                origin="EXTRACTED",
                source=candidate["source"],
                evidence={
                    "file": candidate["file"],
                    "line": candidate["line"],
                    "sha256": candidate["sha256"],
                },
            )
            created.append(item)
            if candidate["source"] == "why-comment":
                file_node = f"file:{candidate['file']}"
                # The file node may be missing (not scanned yet): not fatal.
                with suppress(Exception):
                    memory_link(context, item["public_id"], file_node, "decision_affects")
    return {
        "candidates": candidates,
        "created": created,
        "skipped_existing": skipped,
        "skipped_files": skipped_files,
        "added": add,
        "count": len(candidates),
        "note": "Drafts stay unapproved until a human approves them.",
    }


def memory_link(
    context: ProjectContext, source: str, target: str, kind: str, **fields: Any
) -> bool:
    return _write(
        context,
        "link project memory",
        lambda store: store.link(source, target, kind, **fields),
    )


def memory_unlink(context: ProjectContext, source: str, target: str, kind: str) -> bool:
    return _write(
        context,
        "unlink project memory",
        lambda store: store.unlink(source, target, kind),
    )


def memory_archive(
    context: ProjectContext, item_id: str, *, hard: bool = False, reason: str | None = None
) -> bool:
    return _write(
        context,
        "archive project memory",
        lambda store: store.archive(item_id, hard=hard, reason=reason),
    )


def memory_supersede(
    context: ProjectContext, old_id: str, new_id: str, *, reason: str | None = None
) -> dict[str, Any]:
    return _write(
        context,
        "supersede decision",
        lambda store: store.supersede(old_id, new_id, reason=reason),
    )


def memory_list(context: ProjectContext, **filters: Any) -> tuple[dict[str, Any], ...]:
    return _read(context).list(**filters)


def memory_show(context: ProjectContext, item_id: str) -> dict[str, Any]:
    store = _read(context)
    item = store.require(item_id)
    return {
        "item": item,
        "relations": store.relations(item_id=item["public_id"]),
        "history": store.history(item["public_id"]),
        "linked_code": store.linked_code(item["public_id"]),
    }


def memory_history(context: ProjectContext, item_id: str) -> tuple[dict[str, Any], ...]:
    return _read(context).history(item_id)


def memory_hierarchy(context: ProjectContext, item_id: str, *, depth: int = 5) -> dict[str, Any]:
    return _read(context).hierarchy(item_id, depth=depth)


def memory_stats(context: ProjectContext) -> dict[str, Any]:
    return _read(context).stats()


def memory_unresolved(context: ProjectContext) -> dict[str, Any]:
    return _read(context).unresolved()


def memory_linked_code(context: ProjectContext, item_id: str) -> tuple[dict[str, Any], ...]:
    return _read(context).linked_code(item_id)


def memory_linked_memory(context: ProjectContext, code_id: str) -> tuple[dict[str, Any], ...]:
    return _read(context).linked_memory(code_id)


def memory_requirements(context: ProjectContext, *, status: str | None = None):
    return memory_list(context, kind="requirement", status=status)


def memory_decisions(context: ProjectContext, *, superseded: bool = False):
    items = memory_list(context, kind="decision")
    return tuple(item for item in items if (item["status"] == "superseded") == superseded)


def memory_constraints(context: ProjectContext, *, active: bool = False):
    items = memory_list(context, kind="constraint")
    return tuple(item for item in items if (item["status"] == "active") == active)


def memory_tasks(
    context: ProjectContext, *, status: str | None = None, approval: str | None = None
):
    return memory_list(context, kind="task", status=status, approval=approval)


def memory_verifications(context: ProjectContext):
    return memory_list(context, kind="verification")


_CHECKBOX = re.compile(r"^\s*[-*+]\s+\[\s\]\s+(.*)$")
_SLASH_COMMENT_SUFFIXES = frozenset(
    {
        "js",
        "jsx",
        "ts",
        "tsx",
        "mjs",
        "cjs",
        "go",
        "java",
        "c",
        "h",
        "cc",
        "cpp",
        "cs",
        "swift",
        "kt",
        "kts",
        "scala",
        "rs",
        "php",
    }
)
_HASH_COMMENT_SUFFIXES = frozenset(
    {"rb", "sh", "bash", "zsh", "toml", "yaml", "yml", "pl", "pm", "r"}
)


def _strip_string_literals(text: str) -> str:
    """Blank out string contents (keeping newlines) so markers inside strings
    are never mistaken for comments."""
    out: list[str] = []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\" and index + 1 < len(text):
                out.append("  ")
                index += 2
                continue
            if char == quote:
                quote = ""
                out.append(" ")
            elif char == "\n":
                out.append("\n")
                if quote != "`":
                    quote = ""  # unterminated single-line string: reset defensively
            else:
                out.append(" ")
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            out.append(" ")
        else:
            out.append(char)
        index += 1
    return "".join(out)


def _comment_text_by_line(path: str, text: str) -> dict[int, str]:
    """Comment text per line number. Strings, code and prose never count."""
    suffix = PurePosixPath(path.replace("\\", "/")).suffix.lstrip(".").lower()
    if suffix in ("py", "pyi"):
        comments: dict[int, str] = {}
        try:
            tokens = tokenize.generate_tokens(io.StringIO(text).readline)
            for token in tokens:
                if token.type == tokenize.COMMENT:
                    comments[token.start[0]] = token.string
        except (tokenize.TokenError, SyntaxError, IndentationError, ValueError):
            return {}
        return comments
    if suffix in ("md", "markdown", "json"):
        return {}
    if suffix in ("html", "xml", "svg"):
        line_markers: tuple[str, ...] = ()
        block_pairs = (("<!--", "-->"),)
    elif suffix in _SLASH_COMMENT_SUFFIXES:
        line_markers = ("//",)
        block_pairs = (("/*", "*/"),)
    elif suffix in _HASH_COMMENT_SUFFIXES:
        line_markers = ("#",)
        block_pairs = ()
    else:
        line_markers = ("//", "#")
        block_pairs = (("/*", "*/"), ("<!--", "-->"))
    stripped = _strip_string_literals(text)
    found: dict[int, str] = {}
    open_block: str | None = None
    for number, line in enumerate(stripped.splitlines(), 1):
        parts: list[str] = []
        rest = line
        while rest:
            if open_block is not None:
                end = rest.find(open_block)
                if end == -1:
                    parts.append(rest)
                    rest = ""
                else:
                    parts.append(rest[:end])
                    rest = rest[end + len(open_block) :]
                    open_block = None
                continue
            starts = [(rest.find(mark), mark) for mark in line_markers if rest.find(mark) != -1]
            blocks = [
                (rest.find(start), start, end)
                for start, end in block_pairs
                if rest.find(start) != -1
            ]
            line_at = min((at for at, _mark in starts), default=-1)
            block_at, block_start, block_end = min(blocks, default=(-1, "", ""))
            if block_at != -1 and (line_at == -1 or block_at < line_at):
                open_block = block_end
                rest = rest[block_at + len(block_start) :]
                continue
            if line_at != -1:
                parts.append(rest[line_at:])
            rest = ""
        comment = "".join(parts).strip()
        if comment:
            found[number] = comment
    return found


def memory_suggest(
    context: ProjectContext, *, limit: int = 40, add: bool = False
) -> dict[str, Any]:
    """Find memory candidates in the project (TODO/FIXME/HACK/XXX markers in comments).

    Without ``add`` this only lists what it found. With ``add`` each candidate
    is stored as a task with ``origin=INFERRED`` (approval stays ``unapproved``
    until a human approves it), linked by evidence to file and line - so the
    provenance rule holds and nothing is silently treated as fact.
    """
    limit = max(1, min(200, int(limit)))
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for record in context.reader.files():
        parts = record.path.replace("\\", "/").split("/")
        if any(part in _SKIP_DIRS for part in parts[:-1]) or "fixtures" in parts:
            continue
        if record.size_bytes > 512 * 1024:
            continue
        path = context.root / record.path
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Only real comments count: Python via the tokenizer (docstrings and
        # strings excluded), other languages via string-stripped comment
        # scanning, Markdown via unchecked boxes. A marker mentioned inside a
        # string literal, regex or docstring is never drafted.
        suffix = PurePosixPath(record.path.replace("\\", "/")).suffix.lstrip(".").lower()
        if suffix in ("md", "markdown"):
            comment_lines = {
                number: match.group(1)
                for number, line in enumerate(text.splitlines(), 1)
                if (match := _CHECKBOX.match(line))
            }
        else:
            comment_lines = _comment_text_by_line(record.path, text)
        for number, comment in sorted(comment_lines.items()):
            match = _TODO_MARKER.search(comment)
            if not match:
                continue
            key = (record.path, number)
            if key in seen:
                continue
            seen.add(key)
            detail = redact(match.group(2).strip().rstrip("*/#> "))
            candidates.append(
                {
                    "file": record.path,
                    "line": number,
                    "marker": match.group(1),
                    "text": detail,
                    "title": f"{match.group(1)}: {detail or record.path}",
                }
            )
            if len(candidates) >= limit:
                break
        if len(candidates) >= limit:
            break
    created: list[dict[str, Any]] = []
    skipped = 0
    if add:
        # Idempotent: a marker that already has a draft (same source and
        # file/line evidence) is never stored twice, however often we rescan.
        existing = {
            (
                str(item.get("source") or ""),
                str((item.get("evidence") or {}).get("file") or ""),
                int((item.get("evidence") or {}).get("line") or 0),
            )
            for item in memory_list(context, kind="task")
        }
        for candidate in candidates:
            key = ("marker-scan", candidate["file"], candidate["line"])
            if key in existing:
                skipped += 1
                continue
            existing.add(key)
            created.append(
                memory_add(
                    context,
                    "task",
                    candidate["title"],
                    f"Found at {candidate['file']}:{candidate['line']}.",
                    origin="INFERRED",
                    source="marker-scan",
                    evidence={"file": candidate["file"], "line": candidate["line"]},
                )
            )
    return {
        "candidates": candidates,
        "created": created,
        "skipped_existing": skipped,
        "added": add,
        "count": len(candidates),
        "note": (
            "Drafts are INFERRED and unapproved until you approve them."
            if add and created
            else "Nothing was written. Run with --add to store them as draft tasks."
        ),
    }
