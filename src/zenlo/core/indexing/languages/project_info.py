"""Project-information adapters: build metadata, dependencies and safe env keys.

No secrets are emitted. No build scripts or package commands are executed.
"""

from __future__ import annotations

import configparser
import json
import re
import tomllib
import xml.etree.ElementTree as ET

from zenlo.core.indexing.languages.base import (
    ParsedEntity,
    ParsedFile,
    ParsedImport,
    ParsedRelation,
    SourceSpan,
)

MAX_PROJECT_INFO_NODES = 500


def _span(line: int) -> SourceSpan:
    return SourceSpan(line, 1, line, 1)


class ProjectInfoExtractor:
    def __init__(self, language: str) -> None:
        self.language = language

    def extract(self, relative_path: str, source: bytes) -> ParsedFile:
        text = source.decode("utf-8", errors="replace")
        entities: list[ParsedEntity] = []
        relations: list[ParsedRelation] = []
        imports: list[ParsedImport] = []
        hits: set[str] = set()
        try:
            if self.language == "ini":
                parser = configparser.ConfigParser()
                parser.read_string(text)
                for section in parser.sections():
                    entities.append(ParsedEntity("key", section, section, None, _span(1)))
                    for key in parser[section]:
                        entities.append(
                            ParsedEntity("key", key, f"{section}.{key}", None, _span(1))
                        )
            elif self.language == "xml":
                root = ET.fromstring(text)
                # Qualified names must be unique per file (schema rule), so
                # repeated sibling tags get a deterministic ``#n`` suffix and
                # children extend their parent's unique path.
                seen_paths: dict[str, int] = {}
                stack: list[tuple[ET.Element, str]] = [(root, "")]
                while stack and len(entities) < MAX_PROJECT_INFO_NODES:
                    element, parent_path = stack.pop()
                    tag = element.tag.split("}")[-1]
                    if not tag:
                        continue
                    base = f"{parent_path}.{tag}" if parent_path else tag
                    count = seen_paths.get(base, 0) + 1
                    seen_paths[base] = count
                    unique = base if count == 1 else f"{base}#{count}"
                    entities.append(ParsedEntity("key", tag, unique, None, _span(1)))
                    for child in reversed(list(element)):
                        stack.append((child, unique))
                if stack:
                    hits.add(f"more than {MAX_PROJECT_INFO_NODES} entries")
            elif self.language == "env-example":
                for number, line in enumerate(text.splitlines(), 1):
                    match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
                    if match:
                        if len(entities) >= MAX_PROJECT_INFO_NODES:
                            hits.add(f"more than {MAX_PROJECT_INFO_NODES} entries")
                            break
                        entities.append(
                            ParsedEntity("key", match.group(1), match.group(1), None, _span(number))
                        )
            elif self.language.startswith("dependencies-"):
                deps = _dependencies(self.language, text)
                if len(deps) > MAX_PROJECT_INFO_NODES:
                    hits.add(f"more than {MAX_PROJECT_INFO_NODES} entries")
                for name, line in deps[:MAX_PROJECT_INFO_NODES]:
                    entities.append(ParsedEntity("dependency", name, name, None, _span(line)))
                    relations.append(ParsedRelation("declares_dependency", -1, name, _span(line)))
        except (
            ValueError,
            TypeError,
            ET.ParseError,
            tomllib.TOMLDecodeError,
            configparser.Error,
        ) as exc:
            return ParsedFile(relative_path, None, (), (), "warning", f"{self.language}: {exc}")
        return ParsedFile(
            relative_path=relative_path,
            module_name=None,
            entities=tuple(entities[:MAX_PROJECT_INFO_NODES]),
            imports=tuple(imports),
            parse_status="warning" if hits else "ok",
            parse_error="partial: " + "; ".join(sorted(hits)) if hits else None,
            relations=tuple(relations[:MAX_PROJECT_INFO_NODES]),
        )


def _dependencies(language: str, text: str) -> list[tuple[str, int]]:
    deps: list[tuple[str, int]] = []
    if language == "dependencies-pyproject":
        data = tomllib.loads(text)
        for group in ("dependencies", "dev-dependencies"):
            section = data.get("project", {}).get(group, []) or data.get("project", {}).get(
                "optional-dependencies", {}
            ).get("dev", [])
            for value in section:
                name = re.split(r"[<>=!~\[]", str(value), maxsplit=1)[0].strip()
                if name:
                    deps.append((name, 1))
    elif language == "dependencies-package":
        data = json.loads(text)
        for group in ("dependencies", "devDependencies"):
            for name in data.get(group, {}):
                deps.append((name, 1))
    elif language == "dependencies-requirements":
        for number, line in enumerate(text.splitlines(), 1):
            value = line.strip()
            if not value or value.startswith(("#", "-")):
                continue
            name = re.split(r"[<>=!~\[;]", value, maxsplit=1)[0].strip()
            if name:
                deps.append((name, number))
    return deps
