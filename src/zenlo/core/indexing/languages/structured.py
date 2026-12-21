"""Adapters for structured project files (JSON, TOML, YAML, Markdown).

These are NOT programming languages. Only meaningful structure is extracted:
key paths and container nodes, or Markdown heading hierarchy. Limits keep the
graph compact and the 100 MiB cap realistic.
"""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

from zenlo.core.indexing.languages.base import ParsedEntity, ParsedFile, ParsedRelation, SourceSpan

MAX_STRUCTURE_NODES = 300
MAX_KEY_DEPTH = 6
MAX_HEADINGS = 200


def _span(line: int = 1) -> SourceSpan:
    return SourceSpan(line, 1, line, 1)


def _walk_structure(value: Any, prefix: str, out: list[ParsedEntity], depth: int = 0) -> None:
    if len(out) >= MAX_STRUCTURE_NODES or depth > MAX_KEY_DEPTH:
        return
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            out.append(ParsedEntity("key", str(key), path, None, _span(), False))
            _walk_structure(child, path, out, depth + 1)
    elif isinstance(value, list):
        out.append(ParsedEntity("array", prefix or "(array)", f"{prefix}[]", None, _span(), False))
        for index, child in enumerate(value[:25]):
            _walk_structure(child, f"{prefix}[{index}]", out, depth + 1)


class StructuredExtractor:
    """Format chosen by file extension."""

    def __init__(self, fmt: str) -> None:
        self.fmt = fmt

    def extract(self, relative_path: str, source: bytes) -> ParsedFile:
        try:
            text = source.decode("utf-8")
        except UnicodeDecodeError as exc:
            return ParsedFile(relative_path, None, (), (), "error", str(exc))
        entities: list[ParsedEntity] = []
        relations: list[ParsedRelation] = []
        try:
            if self.fmt == "json":
                _walk_structure(json.loads(text), "", entities)
            elif self.fmt == "toml":
                _walk_structure(tomllib.loads(text), "", entities)
            elif self.fmt == "yaml":
                _walk_structure(_simple_yaml(text), "", entities)
            elif self.fmt == "text":
                pass
            elif self.fmt == "markdown":
                entities = _markdown_headings(text)
                for number, line in enumerate(text.splitlines(), 1):
                    for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", line):
                        if target and not target.startswith(("http://", "https://", "#")):
                            relations.append(
                                ParsedRelation("references", -1, target.strip(), _span(number))
                            )
            else:
                return ParsedFile(
                    relative_path, None, (), (), "error", f"unknown format: {self.fmt}"
                )
        except (ValueError, TypeError, KeyError) as exc:
            return ParsedFile(
                relative_path, None, (), (), "warning", f"{self.fmt} parse warning: {exc}"
            )
        return ParsedFile(
            relative_path,
            None,
            tuple(entities[:MAX_STRUCTURE_NODES]),
            (),
            "ok",
            None,
            tuple(relations),
        )


def _simple_yaml(text: str) -> dict[str, Any]:
    """Small deterministic indentation-based YAML subset (mappings/lists)."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().strip("\"'")
        value = value.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else root
        if value == "":
            child: dict[str, Any] = {}
            if isinstance(parent, dict):
                parent[key] = child
            stack.append((indent, child))
        elif value.startswith("- "):
            items = [v.strip().strip("\"'") for v in value[2:].split(",")]
            if isinstance(parent, dict):
                parent[key] = items
        else:
            if isinstance(parent, dict):
                parent[key] = value.strip("\"'")
    return root


def _markdown_headings(text: str) -> list[ParsedEntity]:
    out: list[ParsedEntity] = []
    stack: dict[int, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.startswith("#"):
            continue
        hashes = len(line) - len(line.lstrip("#"))
        if hashes < 1 or hashes > 6 or len(line) <= hashes or line[hashes] != " ":
            continue
        title = line[hashes:].strip()
        for level in list(stack):
            if level >= hashes:
                stack.pop(level)
        parent = stack.get(max(stack)) if stack else None
        qualified = f"{stack.get(max(stack))}::{title}" if parent else title
        stack[hashes] = title
        out.append(ParsedEntity("heading", title[:120], qualified, None, _span(number), False))
        if len(out) >= MAX_HEADINGS:
            break
    return out
