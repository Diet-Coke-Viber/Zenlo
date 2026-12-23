"""Additional Tree-sitter language adapters (Go, Java, Rust).

Independent ZENLO implementation. Level 2 capability: files, classes/types,
functions/methods, imports and same-file calls; Java inheritance where explicit.
No runtime execution, no network, no cross-language inference.
"""

from __future__ import annotations

import re
from importlib import metadata

from tree_sitter import Language, Node, Parser

from zenlo.core.indexing.languages.base import (
    ParsedEntity,
    ParsedFile,
    ParsedImport,
    ParsedRelation,
    SourceSpan,
)
from zenlo.foundation.ids import module_name_for_path

LANGS: dict[str, tuple[str, str]] = {
    "go": ("tree-sitter-go", "language"),
    "java": ("tree-sitter-java", "language"),
    "rust": ("tree-sitter-rust", "language"),
}


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "unknown"


def _span(node: Node) -> SourceSpan:
    s, e = node.start_point, node.end_point
    return SourceSpan(s.row + 1, s.column + 1, e.row + 1, e.column + 1)


def _text(source: bytes, node: Node | None) -> str:
    if node is None:
        return ""
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


class TreeLanguageExtractor:
    def __init__(self, language: str) -> None:
        self.language = language
        package, factory = LANGS[language]
        module = __import__(package.replace("-", "_"))
        self._parser = Parser(Language(getattr(module, factory)()))
        self._extractor_name = f"zenlo-{language}"
        self._extractor_version = _version(package)

    def extract(self, relative_path: str, source: bytes) -> ParsedFile:
        tree = self._parser.parse(source)
        root = tree.root_node
        entities: list[ParsedEntity] = []
        imports: list[ParsedImport] = []
        relations: list[ParsedRelation] = []
        commands: list[tuple[str, int]] = []
        bodies: list[tuple[int, Node]] = []
        class_bases: list[tuple[int, str, SourceSpan]] = []

        def add(kind: str, name: str, parent: int | None, node: Node) -> int:
            prefix = entities[parent].qualified_name if parent is not None else ""
            qname = f"{prefix}.{name}" if prefix else name
            for index, entity in enumerate(entities):
                if entity.qualified_name == qname and entity.kind == kind:
                    return index
            entities.append(ParsedEntity(kind, name, qname, parent, _span(node), False))
            return len(entities) - 1

        kt = self.language

        def walk(node: Node, parent: int | None = None) -> None:
            t = node.type
            name_node = node.child_by_field_name("name")
            name = _text(source, name_node)
            if kt == "go" and t in ("function_declaration", "method_declaration"):
                if name:
                    kind = "method" if t == "method_declaration" else "function"
                    idx = add(kind, name, None if kind == "function" else parent, node)
                    body = node.child_by_field_name("body")
                    if body is not None:
                        bodies.append((idx, body))
                return
            if kt == "go" and t == "type_declaration":
                for spec in node.named_children:
                    spec_name = spec.child_by_field_name("name")
                    if spec_name is not None:
                        add("class", _text(source, spec_name), None, spec)
                return
            if kt == "go" and t == "import_declaration":
                for spec in [c for c in node.named_children if c.type == "import_spec"]:
                    path_node = spec.child_by_field_name("path")
                    if path_node is not None:
                        imports.append(
                            ParsedImport(
                                _text(source, path_node).strip('"'),
                                None,
                                None,
                                False,
                                0,
                                _span(spec),
                            )
                        )
                return
            if kt == "java" and t in (
                "class_declaration",
                "interface_declaration",
                "enum_declaration",
            ):
                if name:
                    idx = add(
                        "interface" if t == "interface_declaration" else "class", name, parent, node
                    )
                    sup = node.child_by_field_name("superclass")
                    if sup is not None:
                        base = _text(source, sup).split(".")[-1]
                        if base:
                            class_bases.append((idx, base, _span(node)))
                    for child in node.named_children:
                        walk(child, idx)
                return
            if kt == "java" and t in ("method_declaration", "constructor_declaration"):
                if name:
                    idx = add("method", name, parent, node)
                    body = node.child_by_field_name("body")
                    if body is not None:
                        bodies.append((idx, body))
                return
            if kt == "java" and t == "import_declaration":
                for child in node.named_children:
                    raw = _text(source, child)
                    if raw:
                        imports.append(
                            ParsedImport(raw.rstrip(";"), None, None, False, 0, _span(node))
                        )
                return
            if kt == "rust" and t == "function_item":
                if name:
                    idx = add("method" if parent is not None else "function", name, parent, node)
                    body = node.child_by_field_name("body")
                    if body is not None:
                        bodies.append((idx, body))
                    # Bridge registration: #[tauri::command] (optionally renamed).
                    sibling = node.prev_named_sibling
                    while sibling is not None and sibling.type == "attribute_item":
                        attr_text = _text(source, sibling)
                        if "tauri::command" in attr_text:
                            renamed = re.search(r'rename\s*=\s*"([^"]+)"', attr_text)
                            commands.append(((renamed.group(1) if renamed else name), idx))
                        sibling = sibling.prev_named_sibling
                return
            if kt == "rust" and t in ("struct_item", "enum_item", "trait_item"):
                if name:
                    add("interface" if t == "trait_item" else "class", name, None, node)
                return
            if kt == "rust" and t == "impl_item":
                type_node = node.child_by_field_name("type")
                owner: int | None = None
                if type_node is not None:
                    tname = _text(source, type_node)
                    owner = add("class", tname, None, node)
                for child in node.named_children:
                    walk(child, owner)
                return
            if kt == "rust" and t in ("use_declaration", "use_as_clause"):
                raw = _text(source, node).lstrip("use ").rstrip(";")
                if raw:
                    imports.append(ParsedImport(raw, None, None, False, 0, _span(node)))
                return
            for child in node.named_children:
                walk(child, parent)

        walk(root)

        by_name: dict[str, list[int]] = {}
        for i, entity in enumerate(entities):
            by_name.setdefault(entity.name, []).append(i)

        def calls_in(node: Node, caller: int) -> None:
            if node.type in {
                "function_declaration",
                "method_declaration",
                "method_invocation",
                "call_expression",
                "function_item",
            }:
                if node.type == "call_expression":
                    func = node.child_by_field_name("function")
                    text = _text(source, func)
                    target = text.split(".")[-1] if func is not None else ""
                    if "." in text and text not in (f"this.{target}", f"self.{target}"):
                        target = ""
                elif node.type == "method_invocation":
                    target = _text(source, node.child_by_field_name("name"))
                    obj = node.child_by_field_name("object")
                    if obj is not None and _text(source, obj) != "this":
                        target = ""
                else:
                    target = ""
                if target:
                    candidates = by_name.get(target, [])
                    if len(candidates) == 1 and candidates[0] != caller:
                        relations.append(
                            ParsedRelation("calls", caller, target, _span(node), candidates[0])
                        )
            for child in node.named_children:
                calls_in(child, caller)

        for idx, body in bodies:
            calls_in(body, idx)
        # Bridge: Rust code that spawns a CLI by passing an argv array whose
        # first literal is the subcommand, e.g. run(&["scan", ...]) or
        # Command::new(..).args(&["export", ..]). Any function qualifies (real
        # code routes through helpers). One level of indirection is resolved:
        # `let mut args = vec!["scan"]; run_engine(&args)`. Variables built
        # dynamically or passed across functions are not guessed.
        if kt == "rust":
            for idx, body in bodies:
                body_bytes = source[body.start_byte : body.end_byte]
                candidates: list[tuple[int, str]] = []
                for match in re.finditer(rb'\(\s*&?\[\s*"([A-Za-z][A-Za-z0-9_-]*)"', body_bytes):
                    candidates.append(
                        (match.start(1), match.group(1).decode("utf-8", errors="replace"))
                    )
                for binding in re.finditer(
                    rb"let\s+(?:mut\s+)?([A-Za-z_][A-Za-z0-9_]*)\b[^=;]*=\s*"
                    rb'(?:vec!\s*\[|&?\[)\s*"([A-Za-z][A-Za-z0-9_-]*)"',
                    body_bytes,
                ):
                    var_name = binding.group(1)
                    used = re.search(
                        rb"\(\s*&?" + re.escape(var_name) + rb"\b", body_bytes
                    ) or re.search(rb"\.args?\(\s*&?" + re.escape(var_name) + rb"\b", body_bytes)
                    if used is not None:
                        candidates.append(
                            (
                                binding.start(2),
                                binding.group(2).decode("utf-8", errors="replace"),
                            )
                        )
                if not candidates:
                    continue
                position, sub = min(candidates)
                offset = body.start_byte + position
                line = source[:offset].count(b"\n") + 1
                column = offset - source.rfind(b"\n", 0, offset)
                relations.append(
                    ParsedRelation(
                        "calls",
                        idx,
                        f"cli:{sub}",
                        SourceSpan(line, column, line, column + len(sub)),
                    )
                )
        for idx, base, span in class_bases:
            relations.append(ParsedRelation("inherits", idx, base, span))

        status = "warning" if root.has_error else "ok"
        return ParsedFile(
            relative_path=relative_path,
            module_name=module_name_for_path(relative_path),
            entities=tuple(entities),
            imports=tuple(imports),
            parse_status=status,
            parse_error="tree-sitter syntax errors" if status != "ok" else None,
            relations=tuple(relations),
            commands=tuple(commands),
        )
