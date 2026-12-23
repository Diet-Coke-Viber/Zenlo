"""Tree-sitter adapters for JavaScript, TypeScript and TSX.

Extracts syntax-level structure only. Relations are labelled as syntactically
identified; local resolution is performed by the graph writer when a target can
be matched deterministically. No project code is executed.
"""

from __future__ import annotations

from importlib import metadata

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from zenlo.core.indexing.languages.base import (
    ParsedEntity,
    ParsedFile,
    ParsedImport,
    ParsedRelation,
    SourceSpan,
)
from zenlo.foundation.ids import module_name_for_path

EXTRACTOR_NAME = "zenlo-js-ts"
try:
    EXTRACTOR_VERSION = (
        metadata.version("tree-sitter-javascript")
        + "/"
        + metadata.version("tree-sitter-typescript")
    )
except metadata.PackageNotFoundError:
    EXTRACTOR_VERSION = "unknown"


def _span(node: Node) -> SourceSpan:
    s, e = node.start_point, node.end_point
    return SourceSpan(s.row + 1, s.column + 1, e.row + 1, e.column + 1)


def _text(source: bytes, node: Node | None) -> str:
    if node is None:
        return ""
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _child(node: Node, kind: str) -> Node | None:
    for c in node.children:
        if c.type == kind:
            return c
    return None


def _find(node: Node, kind: str) -> Node | None:
    for c in node.children:
        if c.type == kind:
            return c
        found = _find(c, kind)
        if found is not None:
            return found
    return None


def _string_value(source: bytes, node: Node | None) -> str | None:
    if node is None:
        return None
    frag = _find(node, "string_fragment")
    if frag is not None:
        return _text(source, frag)
    raw = _text(source, node).strip().strip("\"'`")
    return raw or None


class JSExtractor:
    """Shared extractor; language chosen per file extension."""

    def __init__(self, *, language: str = "javascript") -> None:
        self.language = language
        if language == "typescript":
            lang = Language(tree_sitter_typescript.language_typescript())
        elif language == "tsx":
            lang = Language(tree_sitter_typescript.language_tsx())
        else:
            lang = Language(tree_sitter_javascript.language())
        self._parser = Parser(lang)

    def extract(self, relative_path: str, source: bytes) -> ParsedFile:
        tree = self._parser.parse(source)
        root = tree.root_node
        entities: list[ParsedEntity] = []
        imports: list[ParsedImport] = []
        relations: list[ParsedRelation] = []
        counts: dict[str, int] = {}
        max_nodes = 20000

        def add(kind: str, name: str, qualified: str, parent: int | None, node: Node) -> int:
            if len(entities) >= max_nodes or not name:
                return -1
            occurrence = counts.get(qualified, 0) + 1
            counts[qualified] = occurrence
            qname = qualified if occurrence == 1 else f"{qualified}#{occurrence}"
            entities.append(ParsedEntity(kind, name, qname, parent, _span(node), False))
            return len(entities) - 1

        # entity + relation walk
        def walk(node: Node, parent_index: int | None, parent_kind: str | None) -> None:
            if len(entities) >= max_nodes or len(relations) >= max_nodes:
                return
            t = node.type
            name_node = (
                _child(node, "name")
                or _child(node, "type_identifier")
                or (
                    _child(node, "identifier")
                    if t
                    in (
                        "enum_declaration",
                        "class_declaration",
                        "interface_declaration",
                        "type_alias_declaration",
                        "namespace_declaration",
                        "function_declaration",
                        "generator_function_declaration",
                    )
                    else None
                )
                or _child(node, "property_identifier")
            )
            name = _text(source, name_node) if name_node is not None else ""
            idx = -1
            if t in ("class_declaration", "abstract_class_declaration"):
                idx = add("class", name or "(anonymous)", name or "class", parent_index, node)
                heritage = _child(node, "class_heritage") or node
                for c in heritage.children:
                    if c.type == "extends_clause":
                        target = _text(
                            source, _child(c, "identifier") or _child(c, "member_expression")
                        )
                        if target:
                            relations.append(ParsedRelation("inherits", idx, target, _span(c)))
                    elif c.type == "implements_clause":
                        for part in c.named_children:
                            target = _text(source, part)
                            if target and target != "implements":
                                relations.append(
                                    ParsedRelation("implements", idx, target, _span(part))
                                )
            elif t in ("interface_declaration",):
                idx = add(
                    "interface", name or "(anonymous)", name or "interface", parent_index, node
                )
                for c in node.children:
                    if c.type == "extends_clause" or c.type == "extends_type_clause":
                        for part in c.named_children:
                            target = _text(source, part)
                            if target:
                                relations.append(
                                    ParsedRelation("inherits", idx, target, _span(part))
                                )
            elif t in ("type_alias_declaration",):
                idx = add("type", name, name or "type", parent_index, node)
            elif t in ("enum_declaration",):
                idx = add("enum", name, name or "enum", parent_index, node)
            elif t in ("function_declaration", "generator_function_declaration"):
                idx = add("function", name, name, parent_index, node)
            elif t == "method_definition":
                owner = ""
                if parent_index is not None and 0 <= parent_index < len(entities):
                    owner = entities[parent_index].name
                idx = add("method", name, f"{owner}.{name}" if owner else name, parent_index, node)
            elif t == "arrow_function":
                par = node.parent
                target = par
                if par is not None and par.type in (
                    "variable_declarator",
                    "assignment_expression",
                    "pair",
                ):
                    target = _child(par, "identifier") or _child(par, "property_identifier") or par
                aname = _text(source, target) if target is not None else ""
                if aname and len(aname) < 120:
                    idx = add("function", aname, aname, parent_index, node)
            elif t in ("namespace_declaration", "internal_module"):
                idx = add("namespace", name, name or "namespace", parent_index, node)

            if t == "call_expression":
                callee = _child(node, "identifier")
                member = None
                if callee is None:
                    member = _child(node, "member_expression")
                    if member is not None:
                        callee = _child(member, "property_identifier")
                target = _text(source, callee)
                handled = False
                if target == "invoke":
                    # Tauri bridge: invoke("command", ...) -> Rust command fn.
                    args_node = _child(node, "arguments")
                    first = (
                        args_node.named_children[0]
                        if args_node is not None and args_node.named_children
                        else None
                    )
                    cmd = (
                        _string_value(source, first)
                        if first is not None and first.type == "string"
                        else None
                    )
                    if cmd:
                        relations.append(
                            ParsedRelation(
                                "calls",
                                parent_index if parent_index is not None else -1,
                                f"tauri:{cmd}",
                                _span(node),
                            )
                        )
                        handled = True
                if target and not handled and len(target) < 120:
                    receiver = member.child_by_field_name("object") if member is not None else None
                    member_call = receiver is not None and _text(source, receiver) != "this"
                    relations.append(
                        ParsedRelation(
                            "calls",
                            parent_index if parent_index is not None else -1,
                            target,
                            _span(node),
                            via_attribute=member_call,
                        )
                    )

            next_parent = idx if idx >= 0 else parent_index
            next_kind = t if idx >= 0 else parent_kind
            for c in node.children:
                walk(c, next_parent, next_kind)

        walk(root, None, None)

        # imports / exports
        def module_string(node: Node) -> str | None:
            s = _find(node, "string")
            return _string_value(source, s)

        def collect_imports(node: Node) -> None:
            for c in node.children:
                if c.type == "import_statement":
                    module = module_string(c)
                    if not module:
                        continue
                    clause = _child(c, "import_clause")
                    imported: list[tuple[str | None, str | None]] = []
                    if clause is not None:
                        first = clause.named_children[0] if clause.named_children else None
                        if first is not None and first.type == "identifier":
                            imported.append((None, _text(source, first)))
                        specs: list[Node] = [
                            x
                            for x in clause.named_children
                            if x.type in ("import_specifier", "namespace_import")
                        ]
                        for group in clause.named_children:
                            # ``import { a, b as c }`` nests the specifiers.
                            if group.type == "named_imports":
                                specs.extend(
                                    x for x in group.named_children if x.type == "import_specifier"
                                )
                        for spec in specs:
                            if spec.type == "namespace_import":
                                local = _child(spec, "identifier")
                                imported.append(("*", _text(source, local) if local else None))
                                continue
                            orig = _child(spec, "identifier")
                            alias = None
                            if orig is not None and len(spec.named_children) > 1:
                                alias = _text(source, spec.named_children[1])
                            imported.append((_text(source, orig) if orig else "*", alias))
                    if not imported:
                        imported.append((None, None))
                    for original, alias in imported[:128]:
                        imports.append(ParsedImport(module, original, alias, False, 0, _span(c)))
                elif c.type == "export_statement":
                    module = module_string(c)
                    if module:
                        # re-export: source is the exported module
                        imports.append(ParsedImport(module, "*", None, True, 0, _span(c)))
                    collect_imports(c)
                else:
                    collect_imports(c)

        collect_imports(root)

        # Cross-file calls: link a plain call to the import that brings the
        # callee in, so the writer can resolve ``import { f } from "./a"; f()``
        # to the exact function (Python already does this via import hints).
        # A same-file definition with that name wins (shadowing). Namespace or
        # default-object member calls (``util.f()``) are not linked yet.
        local_names = {entity.name for entity in entities}
        import_by_local: dict[str, int] = {}
        for index, imported in enumerate(imports):
            local = imported.alias or imported.imported_name
            if local and local != "*":
                import_by_local.setdefault(local, index)
        if import_by_local:
            linked: list[ParsedRelation] = []
            for rel in relations:
                if (
                    rel.kind == "calls"
                    and rel.import_index is None
                    and rel.resolved_index is None
                    and not rel.via_attribute
                    and rel.target_name in import_by_local
                    and rel.target_name not in local_names
                ):
                    index = import_by_local[rel.target_name]
                    imported = imports[index]
                    linked.append(
                        ParsedRelation(
                            rel.kind,
                            rel.source_index,
                            rel.target_name,
                            rel.span,
                            None,
                            index,
                            imported.imported_name or rel.target_name,
                            False,
                        )
                    )
                else:
                    linked.append(rel)
            relations = linked

        module_name = module_name_for_path(relative_path)
        status = "ok" if root.type != "ERROR" and not root.has_error else "warning"
        return ParsedFile(
            relative_path=relative_path,
            module_name=module_name,
            entities=tuple(entities),
            imports=tuple(imports),
            parse_status=status,
            parse_error="parser reported syntax errors" if status != "ok" else None,
            relations=tuple(relations),
        )
