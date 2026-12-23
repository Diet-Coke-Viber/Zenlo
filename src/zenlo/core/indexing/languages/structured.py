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

import yaml

from zenlo.core.indexing.languages.base import ParsedEntity, ParsedFile, ParsedRelation, SourceSpan

MAX_STRUCTURE_NODES = 300
MAX_KEY_DEPTH = 6
MAX_HEADINGS = 200
MAX_LIST_ITEMS = 25
MAX_YAML_BYTES = 1_000_000


def _span(line: int = 1) -> SourceSpan:
    return SourceSpan(line, 1, line, 1)


def _walk_structure(
    value: Any, prefix: str, out: list[ParsedEntity], hits: set[str], depth: int = 0
) -> None:
    if not isinstance(value, (dict, list)) or not value:
        return
    if len(out) >= MAX_STRUCTURE_NODES:
        hits.add(f"more than {MAX_STRUCTURE_NODES} entries")
        return
    if depth > MAX_KEY_DEPTH:
        hits.add(f"deeper than {MAX_KEY_DEPTH} levels")
        return
    if isinstance(value, dict):
        for key, child in value.items():
            if len(out) >= MAX_STRUCTURE_NODES:
                hits.add(f"more than {MAX_STRUCTURE_NODES} entries")
                return
            path = f"{prefix}.{key}" if prefix else str(key)
            out.append(ParsedEntity("key", str(key), path, None, _span(), False))
            _walk_structure(child, path, out, hits, depth + 1)
    else:
        out.append(ParsedEntity("array", prefix or "(array)", f"{prefix}[]", None, _span(), False))
        if len(value) > MAX_LIST_ITEMS:
            hits.add(f"list longer than {MAX_LIST_ITEMS} items")
        for index, child in enumerate(value[:MAX_LIST_ITEMS]):
            _walk_structure(child, f"{prefix}[{index}]", out, hits, depth + 1)


def _walk_yaml(
    node: Any, prefix: str, out: list[ParsedEntity], hits: set[str], depth: int = 0
) -> None:
    """Walk composed YAML nodes: real line numbers, no object construction."""
    if not isinstance(node, (yaml.MappingNode, yaml.SequenceNode)) or not node.value:
        return
    if len(out) >= MAX_STRUCTURE_NODES:
        hits.add(f"more than {MAX_STRUCTURE_NODES} entries")
        return
    if depth > MAX_KEY_DEPTH:
        hits.add(f"deeper than {MAX_KEY_DEPTH} levels")
        return
    if isinstance(node, yaml.MappingNode):
        for key_node, child in node.value:
            if len(out) >= MAX_STRUCTURE_NODES:
                hits.add(f"more than {MAX_STRUCTURE_NODES} entries")
                return
            if not isinstance(key_node, yaml.ScalarNode):
                hits.add("non-text mapping key")
                continue
            key = key_node.value
            path = f"{prefix}.{key}" if prefix else key
            span = _span(key_node.start_mark.line + 1)
            out.append(ParsedEntity("key", key, path, None, span, False))
            _walk_yaml(child, path, out, hits, depth + 1)
    else:
        span = _span(node.start_mark.line + 1)
        out.append(ParsedEntity("array", prefix or "(array)", f"{prefix}[]", None, span, False))
        if len(node.value) > MAX_LIST_ITEMS:
            hits.add(f"list longer than {MAX_LIST_ITEMS} items")
        for index, child in enumerate(node.value[:MAX_LIST_ITEMS]):
            _walk_yaml(child, f"{prefix}[{index}]", out, hits, depth + 1)


def _walk_yaml_text(text: str, out: list[ParsedEntity], hits: set[str]) -> None:
    if len(text.encode("utf-8")) > MAX_YAML_BYTES:
        hits.add(f"YAML larger than {MAX_YAML_BYTES} bytes was not parsed")
        return
    documents = [d for d in yaml.compose_all(text, Loader=yaml.SafeLoader) if d is not None]
    for number, document in enumerate(documents):
        _walk_yaml(document, f"doc{number}" if len(documents) > 1 else "", out, hits)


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
        hits: set[str] = set()
        try:
            if self.fmt == "json":
                _walk_structure(json.loads(text), "", entities, hits)
            elif self.fmt == "toml":
                _walk_structure(tomllib.loads(text), "", entities, hits)
            elif self.fmt == "yaml":
                _walk_yaml_text(text, entities, hits)
            elif self.fmt == "text":
                pass
            elif self.fmt == "markdown":
                entities = _markdown_headings(text)
                if len(entities) >= MAX_HEADINGS:
                    hits.add(f"heading limit of {MAX_HEADINGS} reached")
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
        except (ValueError, TypeError, KeyError, RecursionError, yaml.YAMLError) as exc:
            return ParsedFile(
                relative_path, None, (), (), "warning", f"{self.fmt} parse warning: {exc}"
            )
        return ParsedFile(
            relative_path,
            None,
            tuple(entities[:MAX_STRUCTURE_NODES]),
            (),
            "warning" if hits else "ok",
            "partial: " + "; ".join(sorted(hits)) if hits else None,
            tuple(relations),
        )


def _markdown_headings(text: str) -> list[ParsedEntity]:
    out: list[ParsedEntity] = []
    stack: dict[int, str] = {}
    seen: dict[str, int] = {}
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
        # Repeated sibling headings must stay distinct entities (the schema
        # allows one node per file + qualified name + kind).
        count = seen.get(qualified, 0) + 1
        seen[qualified] = count
        if count > 1:
            qualified = f"{qualified}#{count}"
        stack[hashes] = title
        out.append(ParsedEntity("heading", title[:120], qualified, None, _span(number), False))
        if len(out) >= MAX_HEADINGS:
            break
    return out
