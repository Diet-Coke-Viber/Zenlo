"""Shared, language-neutral extraction records.

Every language adapter returns a ``ParsedFile`` with the same contract. This
keeps the graph engine, storage layer and renderer independent of any grammar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class SourceSpan:
    start_line: int
    start_column: int
    end_line: int
    end_column: int


@dataclass(frozen=True, slots=True)
class ParsedEntity:
    kind: str
    name: str
    qualified_name: str
    parent_index: int | None
    span: SourceSpan
    is_async: bool = False
    # Parameter counts for functions/methods (excluding self/cls, None when
    # variadic or unknown). Facts, not source text: used to detect a changed
    # signature after an edit without storing the signature itself.
    arity: int | None = None
    required_arity: int | None = None


@dataclass(frozen=True, slots=True)
class ParsedImport:
    module: str
    imported_name: str | None
    alias: str | None
    is_from: bool
    level: int
    span: SourceSpan
    name_span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class ParsedRelation:
    """Syntactically identified relation; only reliable ones are emitted."""

    kind: str  # calls | inherits | implements | references_type
    source_index: int
    target_name: str
    span: SourceSpan
    resolved_index: int | None = None
    # Cross-file call hints (Python): which import the call went through, the
    # symbol looked up in that module, and whether it was written ``mod.symbol()``.
    import_index: int | None = None
    call_name: str | None = None
    via_attribute: bool = False


@dataclass(frozen=True, slots=True)
class ParsedFile:
    relative_path: str
    module_name: str | None
    entities: tuple[ParsedEntity, ...]
    imports: tuple[ParsedImport, ...]
    parse_status: str
    parse_error: str | None
    relations: tuple[ParsedRelation, ...] = field(default=())
    # Cross-language bridge registrations: (command name, entity index).
    # Rust #[tauri::command] functions register here so TS invoke() calls and
    # Rust CLI invocations can be linked by the writer (inferred edges only).
    commands: tuple[tuple[str, int], ...] = field(default=())


class Extractor(Protocol):
    """Contract implemented by every language/format adapter."""

    def extract(self, relative_path: str, source: bytes) -> ParsedFile: ...
