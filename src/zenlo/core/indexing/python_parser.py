"""Python extraction with tree-sitter.

The extractor is intentionally narrow: files, classes, functions/methods, and
import statements. It produces typed records and never touches the database or
the filesystem.
"""

from __future__ import annotations

from importlib import metadata

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from zenlo.core.indexing.languages.base import (
    ParsedEntity,
    ParsedFile,
    ParsedImport,
    ParsedRelation,
    SourceSpan,
)
from zenlo.foundation.ids import module_name_for_path


def _package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "unknown"


EXTRACTOR_NAME = "tree-sitter-python"
EXTRACTOR_VERSION = _package_version("tree-sitter-python")
RUNTIME_VERSION = _package_version("tree-sitter")


def _span(node: Node) -> SourceSpan:
    start = node.start_point
    end = node.end_point
    return SourceSpan(
        start_line=start.row + 1,
        start_column=start.column + 1,
        end_line=end.row + 1,
        end_column=end.column + 1,
    )


def _text(source: bytes, node: Node | None) -> str:
    if node is None:
        return ""
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


class PythonExtractor:
    """A reusable tree-sitter parser for one scan."""

    def __init__(self) -> None:
        language = Language(tree_sitter_python.language())
        self._parser = Parser(language)

    def extract(self, relative_path: str, source: bytes) -> ParsedFile:
        tree = self._parser.parse(source)
        root = tree.root_node
        entities: list[ParsedEntity] = []
        imports: list[ParsedImport] = []
        relations: list[ParsedRelation] = []
        function_bodies: list[tuple[int, Node]] = []
        class_bases: list[tuple[int, list[str], SourceSpan]] = []
        # Disambiguate redefinitions across kinds so public IDs stay unique.
        counts: dict[str, int] = {}

        def parameter_counts(
            parameters: Node | None, *, is_method: bool
        ) -> tuple[int | None, int | None]:
            """(max parameters, required parameters) excluding self/cls.

            Variadic signatures (*args/**kwargs) return (None, None): no claim.
            Keyword-only/default parameters are counted as parameters; this is
            a heuristic for "the signature changed", not a call checker.
            """
            if parameters is None:
                return None, None
            total = 0
            required = 0
            skipped_self = not is_method
            for child in parameters.named_children:
                if child.type in ("list_splat_pattern", "dictionary_splat_pattern"):
                    return None, None
                if child.type in ("keyword_separator", "positional_separator"):
                    continue
                if not skipped_self:
                    head = _text(source, child).split(":", 1)[0].split("=", 1)[0].strip()
                    skipped_self = True
                    if head in ("self", "cls"):
                        continue
                total += 1
                if child.type not in ("default_parameter", "typed_default_parameter"):
                    required += 1
            return total, required

        def add_entity(
            *,
            kind: str,
            name: str,
            base_qualified: str,
            parent_index: int | None,
            node: Node,
            is_async: bool,
            arity: int | None = None,
            required_arity: int | None = None,
        ) -> int:
            key = base_qualified
            occurrence = counts.get(key, 0) + 1
            counts[key] = occurrence
            qualified = base_qualified if occurrence == 1 else f"{base_qualified}#{occurrence}"
            entities.append(
                ParsedEntity(
                    kind=kind,
                    name=name,
                    qualified_name=qualified,
                    parent_index=parent_index,
                    span=_span(node),
                    is_async=is_async,
                    arity=arity,
                    required_arity=required_arity,
                )
            )
            return len(entities) - 1

        def extract_definition(node: Node, parent_index: int | None) -> int | None:
            definition = node
            if node.type == "decorated_definition":
                definition = next(
                    (
                        child
                        for child in node.named_children
                        if child.type in {"class_definition", "function_definition"}
                    ),
                    None,
                )
                if definition is None:
                    return None

            name_node = definition.child_by_field_name("name")
            if name_node is None:
                return None
            name = _text(source, name_node)
            parent_qualified = (
                entities[parent_index].qualified_name if parent_index is not None else ""
            )
            base_qualified = f"{parent_qualified}.{name}" if parent_qualified else name

            if definition.type == "class_definition":
                index = add_entity(
                    kind="class",
                    name=name,
                    base_qualified=base_qualified,
                    parent_index=parent_index,
                    node=definition,
                    is_async=False,
                )
                bases: list[str] = []
                superclasses = definition.child_by_field_name("superclasses")
                if superclasses is not None:
                    for arg in superclasses.named_children:
                        raw = _text(source, arg).strip()
                        if raw and raw not in bases:
                            bases.append(raw)
                if bases:
                    class_bases.append((index, bases, _span(definition)))
                body = definition.child_by_field_name("body")
                if body is not None:
                    visit_children(body, index)
                return index

            if definition.type == "function_definition":
                parent_kind = entities[parent_index].kind if parent_index is not None else None
                kind = "method" if parent_kind == "class" else "function"
                is_async = any(child.type == "async" for child in definition.children)
                arity, required_arity = parameter_counts(
                    definition.child_by_field_name("parameters"), is_method=kind == "method"
                )
                index = add_entity(
                    kind=kind,
                    name=name,
                    base_qualified=base_qualified,
                    parent_index=parent_index,
                    node=definition,
                    is_async=is_async,
                    arity=arity,
                    required_arity=required_arity,
                )
                body = definition.child_by_field_name("body")
                if body is not None:
                    function_bodies.append((index, body))
                    visit_children(body, index)
                return index
            return None

        def extract_import_statement(node: Node) -> None:
            statement_span = _span(node)
            for child in node.named_children:
                if child.type == "dotted_name":
                    module = _text(source, child)
                    imports.append(
                        ParsedImport(
                            module=module,
                            imported_name=None,
                            alias=None,
                            is_from=False,
                            level=0,
                            span=statement_span,
                            name_span=_span(child),
                        )
                    )
                elif child.type == "aliased_import":
                    name_node = child.child_by_field_name("name")
                    alias_node = child.child_by_field_name("alias")
                    module = _text(source, name_node)
                    if not module:
                        continue
                    imports.append(
                        ParsedImport(
                            module=module,
                            imported_name=None,
                            alias=_text(source, alias_node) or None,
                            is_from=False,
                            level=0,
                            span=statement_span,
                            name_span=_span(name_node) if name_node else statement_span,
                        )
                    )

        def extract_future_import(node: Node) -> None:
            statement_span = _span(node)
            imported: list[tuple[str | None, str | None, SourceSpan | None]] = []
            for child in node.named_children:
                if child.type == "dotted_name":
                    imported.append((_text(source, child), None, _span(child)))
                elif child.type == "aliased_import":
                    name_node = child.child_by_field_name("name")
                    alias_node = child.child_by_field_name("alias")
                    name = _text(source, name_node)
                    if name:
                        imported.append(
                            (
                                name,
                                _text(source, alias_node) or None,
                                _span(name_node) if name_node else None,
                            )
                        )
            for imported_name, alias, name_span in imported:
                imports.append(
                    ParsedImport(
                        module="__future__",
                        imported_name=imported_name,
                        alias=alias,
                        is_from=True,
                        level=0,
                        span=statement_span,
                        name_span=name_span,
                    )
                )

        def extract_from_import(node: Node) -> None:
            statement_span = _span(node)
            module_node = node.child_by_field_name("module_name")
            level = 0
            module = ""
            if module_node is not None and module_node.type == "relative_import":
                prefix = next(
                    (
                        child
                        for child in module_node.named_children
                        if child.type == "import_prefix"
                    ),
                    None,
                )
                level = _text(source, prefix).count(".")
                dotted = next(
                    (child for child in module_node.named_children if child.type == "dotted_name"),
                    None,
                )
                module = _text(source, dotted)
            elif module_node is not None:
                module = _text(source, module_node)

            # Imported names follow the literal "import" token. The module node,
            # when it is a dotted_name, appears before that token and must not be
            # mistaken for an imported name.
            import_token_index = next(
                (
                    index
                    for index, child in enumerate(node.children)
                    if not child.is_named and child.type == "import"
                ),
                -1,
            )
            token_index = int(import_token_index or -1)
            candidates = (
                [child for child in node.children[token_index + 1 :] if child.is_named]
                if token_index >= 0
                else []
            )
            imported: list[tuple[str | None, str | None, SourceSpan | None]] = []
            for child in candidates:
                if child.type == "wildcard_import":
                    imported.append(("*", None, _span(child)))
                elif child.type == "aliased_import":
                    name_node = child.child_by_field_name("name")
                    alias_node = child.child_by_field_name("alias")
                    name = _text(source, name_node)
                    if name:
                        imported.append(
                            (
                                name,
                                _text(source, alias_node) or None,
                                _span(name_node) if name_node else None,
                            )
                        )
                elif child.type == "dotted_name":
                    imported.append((_text(source, child), None, _span(child)))
            if not imported:
                imported.append((None, None, None))

            for imported_name, alias, name_span in imported:
                imports.append(
                    ParsedImport(
                        module=module,
                        imported_name=imported_name,
                        alias=alias,
                        is_from=True,
                        level=level,
                        span=statement_span,
                        name_span=name_span,
                    )
                )

        def visit_children(node: Node, parent_index: int | None) -> None:
            for child in node.named_children:
                if child.type in {
                    "class_definition",
                    "function_definition",
                    "decorated_definition",
                }:
                    extract_definition(child, parent_index)
                elif child.type == "import_statement":
                    extract_import_statement(child)
                elif child.type == "import_from_statement":
                    extract_from_import(child)
                elif child.type == "future_import_statement":
                    extract_future_import(child)
                else:
                    visit_children(child, parent_index)

        visit_children(root, None)

        # ---- deterministic second pass: calls + explicit inheritance
        by_name: dict[str, list[int]] = {}
        by_qualified: dict[str, int] = {}
        for index, entity in enumerate(entities):
            by_name.setdefault(entity.name, []).append(index)
            by_qualified[entity.qualified_name] = index
        alias_modules: dict[str, str] = {}
        for imported in imports:
            key = imported.alias or imported.imported_name
            if key and imported.module:
                alias_modules.setdefault(key, imported.module)

        import_by_key: dict[str, int] = {}
        for import_index, imported in enumerate(imports):
            if imported.is_from:
                import_key = imported.alias or imported.imported_name
            else:
                import_key = imported.alias or (
                    imported.module if "." not in imported.module else None
                )
            if import_key:
                import_by_key.setdefault(import_key, import_index)

        # Light type inference for method calls (same file only): method name ->
        # index, keyed by the owning class name/qualified name and the method.
        class_methods: dict[tuple[str, str], int] = {}
        entity_class: dict[int, int] = {}
        for index, entity in enumerate(entities):
            parent = entity.parent_index
            while parent is not None:
                if entities[parent].kind == "class":
                    entity_class[index] = parent
                    class_methods.setdefault((entities[parent].name, entity.name), index)
                    class_methods.setdefault((entities[parent].qualified_name, entity.name), index)
                    break
                parent = entities[parent].parent_index

        def _simple_type(node: Node | None) -> str | None:
            if node is None:
                return None
            text = _text(source, node)
            return text.split("[")[0].rsplit(".", 1)[-1].strip() or None

        def infer_locals(body: Node, caller_index: int) -> dict[str, str]:
            """Type hints for names used by one function body (never across files)."""
            types: dict[str, str] = {}
            enclosing = entity_class.get(caller_index)
            if enclosing is not None:
                types["self"] = entities[enclosing].name
            definition = body.parent
            params = (
                definition.child_by_field_name("parameters")
                if definition is not None and definition.type == "function_definition"
                else None
            )
            for param in params.named_children if params is not None else []:
                type_node = param.child_by_field_name("type")
                name_node = next((c for c in param.named_children if c.type == "identifier"), None)
                if type_node is not None and name_node is not None:
                    simple = _simple_type(type_node)
                    if simple:
                        types[_text(source, name_node)] = simple

            def take(node: Node) -> None:
                if node.type in ("function_definition", "class_definition"):
                    return
                if node.type == "assignment":
                    left = node.child_by_field_name("left")
                    right = node.child_by_field_name("right")
                    if left is not None and right is not None and right.type == "call":
                        function = right.child_by_field_name("function")
                        name = None
                        if function is not None and function.type == "identifier":
                            name = _text(source, function)
                        elif function is not None and function.type == "attribute":
                            name = _simple_type(function.child_by_field_name("attribute"))
                        key = _text(source, left)
                        if name and key and ("." not in key or key.startswith("self.")):
                            types[key] = name
                elif node.type == "annotated_assignment":
                    left = node.child_by_field_name("left")
                    type_node = node.child_by_field_name("type")
                    key = _text(source, left) if left is not None else ""
                    simple = _simple_type(type_node)
                    if key and simple and ("." not in key or key.startswith("self.")):
                        types[key] = simple
                for child in node.named_children:
                    take(child)

            take(body)
            return types

        def call_target(call: Node) -> tuple[str | None, str | None, bool]:
            """Return (simple callee name, local import key, written as ``obj.name()``)."""
            func = call.child_by_field_name("function")
            if func is None:
                return None, None, False
            if func.type == "identifier":
                text = _text(source, func)
                return text, text, False
            if func.type == "attribute":
                attribute = func.child_by_field_name("attribute")
                obj = func.child_by_field_name("object")
                attr = (
                    _text(source, attribute)
                    if attribute is not None
                    else (_text(source, func).split(".")[-1] or None)
                )
                key = (
                    _text(source, obj)
                    if obj is not None and obj.type in ("identifier", "attribute")
                    else None
                )
                return attr, key, True
            return None, None, False

        def walk_calls(
            node: Node, caller_index: int, local_types: dict[str, str] | None = None
        ) -> None:
            if node.type in {"function_definition", "class_definition"}:
                return
            if local_types is None:
                local_types = infer_locals(node, caller_index)
            if node.type == "call":
                name, key, via_attribute = call_target(node)
                if name:
                    import_index = import_by_key.get(key) if key else None
                    resolved = None
                    if import_index is None:
                        if via_attribute:
                            owner = None
                            if key in ("self", "cls"):
                                owner_index = entity_class.get(caller_index)
                                owner = (
                                    entities[owner_index].name if owner_index is not None else None
                                )
                            elif key:
                                # a variable with a known type, or ClassName.method()
                                owner = (local_types or {}).get(key, key)
                            if owner:
                                resolved = class_methods.get((owner, name))
                        else:
                            resolved = by_qualified.get(name)
                            if resolved is None:
                                # a bare call can never mean a method of a class
                                candidates = [
                                    i
                                    for i in by_name.get(name, [])
                                    if (parent := entities[i].parent_index) is None
                                    or entities[parent].kind != "class"
                                ]
                                if len(candidates) == 1:
                                    resolved = candidates[0]
                        if resolved == caller_index:
                            resolved = None
                    if (
                        resolved is None
                        and import_index is None
                        and (via_attribute or name not in alias_modules)
                    ):
                        # unknown receiver or unknown name: do not invent a target
                        for child in node.named_children:
                            walk_calls(child, caller_index, local_types)
                        return
                    if resolved is not None:
                        target_name = entities[resolved].name
                    elif import_index is not None:
                        target_name = imports[import_index].module
                    else:
                        # ``obj.name()`` where ``name`` is also an imported name:
                        # keep the module-level fallback (never raise on odd code).
                        target_name = alias_modules[name]
                    call_name: str | None = None
                    if resolved is None and import_index is not None:
                        imported = imports[import_index]
                        call_name = name if via_attribute else (imported.imported_name or name)
                    relations.append(
                        ParsedRelation(
                            kind="calls",
                            source_index=caller_index,
                            target_name=target_name,
                            span=_span(node),
                            resolved_index=resolved,
                            import_index=import_index if resolved is None else None,
                            call_name=call_name,
                            via_attribute=via_attribute and call_name is not None,
                        )
                    )
            for child in node.named_children:
                walk_calls(child, caller_index, local_types)

        for index, body in function_bodies:
            walk_calls(body, index)

        for index, bases, span in class_bases:
            for base in bases:
                simple = base.split(".")[-1]
                candidates = by_name.get(simple, [])
                resolved = candidates[0] if len(candidates) == 1 else None
                relations.append(
                    ParsedRelation(
                        kind="inherits",
                        source_index=index,
                        target_name=simple,
                        span=span,
                        resolved_index=resolved,
                    )
                )

        parse_status = "ok"
        parse_error: str | None = None
        if root.has_error:
            parse_status = "warning"
            parse_error = "tree-sitter reported syntax errors; extracted partial facts"
        module_name = module_name_for_path(relative_path)
        return ParsedFile(
            relative_path=relative_path,
            module_name=module_name,
            entities=tuple(entities),
            imports=tuple(imports),
            parse_status=parse_status,
            parse_error=parse_error,
            relations=tuple(relations),
        )
