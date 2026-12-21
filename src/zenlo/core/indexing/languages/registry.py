"""Extension -> extractor registry.

Adding a language only requires one adapter and one entry here. The scanner,
graph writer, database and renderer stay unchanged.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from zenlo.core.indexing.languages.base import Extractor

EXTENSION_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".java": "java",
    ".rs": "rust",
    ".ini": "ini",
    ".xml": "xml",
    ".example": "env-example",
    ".txt": "text",
    ".json": "json",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".md": "markdown",
    ".markdown": "markdown",
}

SUPPORTED_EXTENSIONS: tuple[str, ...] = tuple(sorted(EXTENSION_LANGUAGE))
PROGRAMMING_LANGUAGES = frozenset(
    {"python", "javascript", "typescript", "tsx", "go", "java", "rust"}
)
STRUCTURED_FORMATS = frozenset({"json", "toml", "yaml", "markdown", "text"})


@cache
def get_extractor(language: str) -> Extractor:
    if language == "python":
        from zenlo.core.indexing.python_parser import PythonExtractor

        return PythonExtractor()
    if language in ("javascript", "typescript", "tsx"):
        from zenlo.core.indexing.languages.javascript_parser import JSExtractor

        return JSExtractor(language=language)
    if language in ("go", "java", "rust"):
        from zenlo.core.indexing.languages.tree_languages import TreeLanguageExtractor

        return TreeLanguageExtractor(language)
    if language in {
        "ini",
        "xml",
        "env-example",
        "dependencies-pyproject",
        "dependencies-requirements",
        "dependencies-package",
    }:
        from zenlo.core.indexing.languages.project_info import ProjectInfoExtractor

        return ProjectInfoExtractor(language)
    if language in STRUCTURED_FORMATS:
        from zenlo.core.indexing.languages.structured import StructuredExtractor

        return StructuredExtractor(language)
    raise ValueError(f"unsupported language: {language}")


PROJECT_FILE_LANGUAGES: dict[str, str] = {
    "pyproject.toml": "dependencies-pyproject",
    "requirements.txt": "dependencies-requirements",
    "package.json": "dependencies-package",
    ".env.example": "env-example",
}


def language_for_path(path: str | Path) -> str | None:
    candidate = Path(path)
    special = PROJECT_FILE_LANGUAGES.get(candidate.name.casefold())
    if special:
        return special
    suffix = candidate.suffix.casefold()
    return EXTENSION_LANGUAGE.get(suffix)


def extractor_for_path(path: str | Path) -> Extractor | None:
    language = language_for_path(path)
    return get_extractor(language) if language else None
