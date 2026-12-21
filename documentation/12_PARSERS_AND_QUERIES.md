# 12 — Parsers and Queries (Batch 3B)

**Status:** Implemented (pending review). Last reviewed 2026-11-27.

## Supported inputs

| Extension | Adapter | Extracted |
|---|---|---|
| `.py`, `.pyi` | `tree-sitter-python` | files, modules, classes, functions, methods, imports (Batch 2 behavior unchanged) |
| `.js`, `.jsx`, `.mjs`, `.cjs` | `tree-sitter-javascript` (MIT) | classes, functions, methods, arrow functions, imports/exports/aliases/re-exports, syntactic calls/inherits/implements |
| `.ts` | `tree-sitter-typescript` (MIT) | same as JS + interfaces, type aliases, enums |
| `.tsx` | `tree-sitter-typescript` TSX grammar | same as TS |
| `.json` | stdlib `json` | bounded key paths, containers/arrays |
| `.toml` | stdlib `tomllib` | bounded tables/key paths |
| `.yaml`, `.yml` | native deterministic indentation subset | mappings/lists/key paths (no anchors/tags/multidoc) |
| `.md`, `.markdown` | native heading parser | heading hierarchy (no prose semantics) |

Limits: `MAX_STRUCTURE_NODES=300`, `MAX_KEY_DEPTH=6`, 25 list children, 200 headings.

## Adapter contract

`zenlo.core.indexing.languages.base.Extractor.extract(relative_path, source) -> ParsedFile`
(`entities`, `imports`, `relations`, `parse_status`, `parse_error`). Registry:
`zenlo.core.indexing.languages.registry`. Adding a language = one adapter + one registry entry;
scanner/writer/storage/renderer unchanged. No project code is executed; no network.

## Relationships

Existing: `contains`, `defines_module`, `imports`, `imports_symbol`.
Added: `calls`, `inherits`, `implements` (syntactic; `metadata.resolution`,
`metadata.syntactic`). Schema also permits `exports`, `references_type`,
`references_symbol` (not emitted yet). Unresolved relative JS/TS imports are recorded as
`unresolved`; packages as `external`; no fabricated edges.

## JS/TS resolution

Relative paths normalized (`..`), extension fallback `.js/.jsx/.ts/.tsx/.mjs/.cjs/.json`,
`index.*`, case-sensitive to actual scanned paths. Package/aliased/tsconfig imports are not
resolved locally. Deterministic; no code execution.

## Query commands

```
zenlo query search TEXT [--limit N --offset N] [--json]
zenlo query symbols NAME [--kind KIND --language LANG] [--limit --offset]
zenlo query files-by-language [--language LANG | --extension EXT]
zenlo query importers PATH
zenlo query unresolved-imports
zenlo query relations-of {calls,inherits,implements,references_type,references_symbol,exports} [--name]
zenlo query connected NODE_ID
```
All preserve existing `files/classes/functions/imports/relationships/node/neighbors`.
Search uses bounded FTS5 (`search_docs`, max 50k docs) with LIKE fallback. Empty results include
explanatory count output. `--json` everywhere. `--limit/--offset` bounded.

## Limitations

No runtime/type semantics; no tsconfig aliases; YAML subset; no enum members/JSX element tree;
no vector DB; FTS coverage bounded by 50k docs; incremental indexing remains out of scope.


---

## Batch 3B additions
Python calls/inheritance (INFERRED), JS/TS cross-file calls, Go/Java/Rust Level 2, INI/XML/env-example
safe keys, dependency manifests, Markdown references, test-file discovery with `tests` edges.
New queries: `callers`, `callees`, `subclasses`, `superclasses`, `tests`, `relations-of KIND`.
Schema v3 relationship vocabulary includes declares_dependency/tests/references/documents/
configures/uses_component/re_exports. Calls are `origin=inferred`, `confidence=0.8`;
never promoted to verified.
