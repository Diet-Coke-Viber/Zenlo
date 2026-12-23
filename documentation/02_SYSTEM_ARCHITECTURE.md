# 02 — System Architecture

| Field | Value |
|---|---|
| Document | System Architecture |
| Status | Target design; Batch 2 implements the storage, indexing, graph, export, application, and CLI layers for Python |
| Version | 1.1 (2026-11-25) |
| Related | `01_MASTER_PRODUCT_SPECIFICATION.md`, `03_TECHNICAL_DECISIONS.md`, `06_STORAGE_AND_PERFORMANCE.md` |

> This is the architecture ZENLO will implement. Code must follow it or explicitly amend it through
> a decision record. Descriptions here are **design**, not evidence of implementation, except where
> the Batch 2 status below names a concrete module and test.

### Implementation status (Batch 2, 2026-11-25)

| Target area | Implemented module(s) | State |
|---|---|---|
| Foundation | `foundation/config.py`, `errors.py`, `hashing.py`, `ids.py`, `paths.py` | Implemented |
| Storage engine | `core/storage/budget.py`, `database.py`, `schema.py` | Implemented |
| Indexing engine | `core/indexing/python_parser.py`, `scanner.py` | Implemented for Python |
| Graph engine | `core/graph/writer.py`, `reader.py`, `models.py` | Implemented |
| Visualization adapter | `core/export/html_exporter.py`, `layout.py`, `viewer_template.py` | Implemented (first version) |
| Application services | `app/context.py`, `app/services.py` | Implemented |
| CLI interface | `cli/main.py` | Implemented |
| Memory, change, impact, semantic, MCP, dashboard, updater, installer | — | Planned |
| MCP server, desktop shell, AI providers | — | Planned |

The implemented dependency direction is `cli -> app -> core -> foundation`. Core modules do not
import `zenlo.app` or `zenlo.cli`; a test enforces this. The graph writer still depends on the
SQLite connection object passed through `Database`, which is the current adapter seam; a formal
protocol layer is planned when a second store is evaluated.

---

## 1. Architectural style

ZENLO uses a **modular monolith with ports and adapters**.

- One installable application, one process for normal operation, one database per project.
- Clear internal boundaries; no microservices, no server dependency, no message broker.
- Core engines define protocols (ports). External technology (SQLite, tree-sitter, watchdog, Git,
  HTTP providers, renderer) sits behind adapters.
- The CLI, MCP server, and future desktop dashboard are thin interfaces over application services.
- The updater and evolution engine are separable so they can run when the main application is
  unhealthy.

Why a modular monolith: local-first, offline, low install weight, simple recovery, easy debugging,
and a single transaction boundary for graph + memory. Microservices would add operational cost
without a product benefit.

---

## 2. Layered view

```text
┌─────────────────────────────────────────────────────────────────────┐
│ Interfaces                                                          │
│  CLI   MCP server   Desktop dashboard   Python library API          │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────┐
│ Application services                                                │
│  ProjectService  ScanService  RefreshService  QueryService          │
│  MemoryService   ImpactService  BriefService  ExportService         │
│  DiagnosticsService                                                 │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────┐
│ Core engines                                                        │
│  GraphEngine      MemoryEngine     IndexingEngine                   │
│  ChangeEngine     ImpactEngine     StorageManager                   │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────┐
│ Foundation                                                          │
│  Config  Errors  IDs  Hashing  Clock  Paths  Atomic I/O  Logging    │
│  Schema migrations  Result types  Budget math                       │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────┐
│ Adapters                                                            │
│  SQLite store     tree-sitter parsers    watchdog watcher           │
│  Git subprocess   HTTP providers         Canvas/HTML renderer       │
│  Filesystem       OS credential store    MCP transport              │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.1 Dependency rule

Dependencies point downward only. An arrow upward is an architecture defect.

| Layer | May import | Must not import |
|---|---|---|
| Interfaces | Application services, foundation | Core adapters directly, provider SDKs |
| Application services | Core engines, foundation | CLI, MCP, dashboard, adapter implementations |
| Core engines | Foundation, ports | Interfaces, integrations, concrete adapters |
| Foundation | Standard library, small approved utilities | Core, interfaces, adapters |
| Adapters | Ports, foundation | Application services, interfaces |

Enforced by an import-linter test in Phase 1, not by convention alone.

### 2.2 Composition root

Only the composition root (CLI entry point, MCP entry point, dashboard entry point) constructs
concrete adapters and injects them:

```python
ctx = build_context(project_root=..., options=...)
```

`AppContext` contains: config, clock, ID allocator, logger, storage manager, graph store, memory
store, extractor registry, change sources, semantic provider (possibly `NullProvider`), and
visualizer. Tests construct the same context with fakes.

No engine may construct its own database connection, read environment variables directly, or open
a global log file.

---

## 3. Context and lifecycle

### 3.1 Contexts

```text
AppContext        # application-wide: paths, config, registry, logger, clock
  └── ProjectContext  # one project: project id, root, .zenlo paths, db connection,
                      # storage budget, extractor registry, provider
```

Rules:

- `AppContext` is created once per process.
- `ProjectContext` is created when a project is opened and closed deterministically.
- A process may hold at most one writable `ProjectContext` at a time (single-writer rule).
- Read-only query contexts may coexist; they open the database in read-only mode.

### 3.2 Project lifecycle

```text
uninitialized → initialized → open(read/write) → scanning/refreshing → ready
                     │                                  │
                     └────────────── error ─────────────┴──→ degraded → recover/repair
```

`ready` means the database is valid, schema is current, and the last refresh completed or was
explicitly skipped. `degraded` means some capability is unavailable (parse failures, storage
pressure, provider errors) but data is intact.

### 3.3 Process model

- Normal operation: one process, multiple threads.
- Filesystem watcher: one background thread delivering events to a bounded queue.
- Git poller: one lightweight timer thread (or an asyncio task).
- Parsing: sequential in Phase 1; optional process pool in a later phase, only after benchmarks.
- Database: one writer thread; reads may use separate connections with WAL.
- Visualization: generated on demand or after a debounced batch; never blocks a write transaction.

---

## 4. Module responsibilities

Folder names below match the target tree in the README. Each module has a charter: what it owns,
what it must not own, and its public interface.

### 4.1 `foundation/`

**Owns:** configuration loading and validation, domain errors, ID normalization, hashing, clock
abstraction, safe path resolution, atomic file replacement, logging setup, schema migration
framework, shared immutable result types, byte-size math.

**Must not:** know about graph semantics, call adapters, perform I/O beyond its explicit helpers.

Key pieces:

- `config.py` — layered config: defaults → app config → project config → CLI overrides.
- `errors.py` — `ZenloError`, `ConfigError`, `PathSecurityError`, `ParseFailure`,
  `StorageBudgetExceeded`, `IntegrityFailure`, `MigrationFailure`, `ProviderFailure`.
- `ids.py` — `normalize_id`, `file_public_id`, `symbol_public_id`, collision salting.
- `paths.py` — resolve, confine, normalize case, handle long paths on Windows.
- `atomic.py` — write-temp, flush, fsync, replace, with Windows retry policy.
- `migrations.py` — ordered, checksummed, forward-only migration runner.
- `results.py` — `Result`/diagnostic types used across boundaries.

### 4.2 `core/storage_manager/`

**Owns:** the project data directory, budget ledger, reservations, eviction, backups, integrity
checks, maintenance, database connection policy, WAL checkpoints.

**Must not:** decide what a node means, parse code, render HTML.

Public interface (target):

```python
class StorageManager(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...
    def reserve(self, category: StorageCategory, estimated_bytes: int) -> Reservation: ...
    def settle(self, reservation: Reservation, actual_bytes: int) -> None: ...
    def release(self, reservation: Reservation) -> None: ...
    def usage(self) -> StorageUsage: ...
    def evict(self, target_bytes: int, policy: EvictionPolicy) -> EvictionReport: ...
    def backup(self, reason: str) -> BackupRef: ...
    def restore(self, backup: BackupRef) -> None: ...
    def integrity_check(self) -> IntegrityReport: ...
    def checkpoint(self, mode: Literal["PASSIVE", "FULL", "TRUNCATE"]) -> None: ...
```

The storage manager is the **only** component allowed to write inside `.zenlo/`. Engines request
storage through it. See `06_STORAGE_AND_PERFORMANCE.md` for the budget algorithm.

### 4.3 `core/indexing_engine/`

**Owns:** discovery, ignore rules, language detection, file hashing, parse orchestration,
extraction adapter dispatch, per-file fact normalization, parse diagnostics, parse cache.

**Must not:** resolve cross-file symbols (that is graph/symbol resolution), write HTML, call AI.

Pipeline:

```text
discover → filter → classify → hash → parse → FileFacts → normalize → hand to resolver
```

Public interface:

```python
class Extractor(Protocol):
    extractor_id: str
    extractor_version: str
    languages: frozenset[str]

    def extract(self, source: SourceFile, ctx: ExtractionContext) -> ExtractionResult: ...


class IndexingEngine(Protocol):
    def scan(self, request: ScanRequest) -> ScanReport: ...
    def index_files(self, paths: Sequence[Path]) -> Sequence[FileFacts]: ...
```

`ExtractionResult` contains declarations, imports, calls, references, and diagnostics. It never
contains database IDs; IDs are minted by the graph layer from qualified names.

### 4.4 `core/graph_engine/`

**Owns:** node and edge identity, symbol resolution across files, graph persistence, upserts,
tombstones, traversal, search, dependency cycles, graph exports, graph statistics.

**Must not:** parse source text, read files directly, call AI, render HTML.

Sub-parts:

- `identity` — public ID construction, collision handling, rename preservation.
- `resolver` — same-file → module → project import resolution; external stubs.
- `writer` — batched upserts inside a transaction.
- `reader` — traversal, neighbors, paths, search, stats.
- `exporter` — versioned JSON snapshot.

Resolution order (deterministic, fail-closed):

1. Declaration in the same lexical scope.
2. Declaration in the same file.
3. Explicit import binding in the file.
4. Unique project-wide match by qualified name.
5. External stub node (confidence 1.0 for the import edge, unknown target).
6. Unresolved diagnostic. Never guess between multiple candidates.

### 4.5 `core/memory_engine/`

**Owns:** memory items, evidence links, lifecycle transitions, supersession, contradiction flags,
full-text indexing, Markdown import/export, project brief generation.

**Must not:** invent knowledge, promote inferred items, call AI directly, edit source code.

Interface:

```python
class MemoryStore(Protocol):
    def add(self, item: MemoryDraft, actor: Actor) -> MemoryItem: ...
    def update(self, item_id: str, patch: MemoryPatch, actor: Actor) -> MemoryItem: ...
    def transition(
        self, item_id: str, state: MemoryState, actor: Actor, note: str
    ) -> MemoryItem: ...
    def link_evidence(self, item_id: str, evidence: EvidenceRef, actor: Actor) -> None: ...
    def search(self, query: MemoryQuery) -> list[MemoryHit]: ...
    def brief(self, options: BriefOptions) -> ProjectBrief: ...
```

State machine:

```text
proposed ──accept──▶ active ──deprecate──▶ deprecated
    │                   │
    │                   └──supersede──▶ superseded  (new item references old)
    └──reject──▶ rejected
```

Only a human actor may `accept` an `inferred` item. Agents may `propose` and may update items they
created while still `proposed`.

### 4.6 `core/change_intelligence/`

**Owns:** filesystem events, Git observations, debounce/batch policy, change classification,
rename detection, manifest reconciliation, change journal, refresh scheduling.

**Must not:** parse files, write graph nodes, render.

Interface:

```python
class ChangeSource(Protocol):
    name: str

    def start(self, callback: Callable[[ChangeBatch], None]) -> None: ...
    def stop(self) -> None: ...
    def poll_once(self) -> ChangeBatch | None: ...


class ChangeEngine(Protocol):
    def reconcile(self) -> ChangeBatch: ...
    def process(self, batch: ChangeBatch) -> RefreshReport: ...
```

Classification rules:

| Observation | Classification |
|---|---|
| Path absent before, present now | added |
| Hash changed, same path | modified |
| Path present before, absent now | deleted |
| Git reports `R` | renamed (old path → new path) |
| Deleted + added with identical hash | renamed (heuristic) |
| Only mtime changed, hash same | touched (no reparse) |

### 4.7 `core/impact_intelligence/`

**Owns:** reverse traversal, relation weighting, path evidence, test suggestion heuristics, impact
report assembly.

**Must not:** modify the graph, claim certainty for inferred suggestions.

Default traversed relations (documented and configurable): `calls`, `references`, `imports`,
`imports_from`, `inherits`, `implements`, `mixes_in`, `depends_on`, `defines`, `tested_by`,
`documents`, `rationale_for`.

### 4.8 `intelligence/provider_manager/`

**Owns:** provider registry, configuration validation, credential lookup, capability discovery,
request/response normalization, rate limiting, retry policy, token/cost accounting, redaction
pipeline.

**Must not:** be required by core; store credentials in the project database; log prompts or
responses by default.

### 4.9 `intelligence/semantic_analysis/`

**Owns:** prompt construction, context selection from graph/memory, response schema validation,
inferred proposal creation, caching.

**Must not:** write directly to authoritative tables; it submits proposals through the memory and
graph services with `origin=inferred`.

### 4.10 `visualization/`

**Owns:** graph projection for display, layout, node aggregation, HTML assembly, embedded assets,
CSP, accessibility metadata, deterministic rendering.

**Must not:** read the live database directly; it receives a read-only snapshot DTO.

Interface:

```python
class Visualizer(Protocol):
    def render(
        self, snapshot: GraphSnapshot, options: VizOptions, target: ArtifactRef
    ) -> RenderReport: ...
```

### 4.11 `integrations/`

- `git/` — subprocess adapter; no libgit2 requirement.
- `mcp/` — MCP server over stdio; tool/resource schemas; permission checks.
- `opencode/` — configuration generation and skill/brief hooks; opt-in and reversible.

### 4.12 `evolution/`

**Owns:** upstream acquisition into app-level staging, inventory, license scan, capability matrix,
proposal generation, sandbox trial orchestration, provenance records.

**Must not:** write to ZENLO source, modify accepted decisions, or run without approval.

### 4.13 `updater/`

**Owns:** version manifests, download, verification, staging, atomic switch, health check, rollback,
repair.

**Must not:** share mutable state with the core engine; depend on the project database schema.

### 4.14 `dashboard/` and `installer/`

Reserved. The dashboard is the desktop UI shell (Phase 6). The installer handles first-run setup,
shortcuts, and optional PATH registration (Phase 6). Neither exists in Phase 0.

---

## 5. Data model

The logical model below is authoritative. Physical DDL is finalized in Phase 1 and recorded in
`06_STORAGE_AND_PERFORMANCE.md`. All tables live in one SQLite database: `.zenlo/zenlo.db`.

### 5.1 Core tables

| Table | Purpose | Class |
|---|---|---|
| `meta` | schema version, app version, project UUID, created/updated | authoritative |
| `project` | profile: name, root, languages, coverage, timestamps | authoritative |
| `files` | path, language, size, content hash, mtime, status, last indexed | authoritative |
| `nodes` | graph nodes with kind, names, span, provenance | authoritative |
| `edges` | graph relations with provenance and evidence | authoritative |
| `memory_items` | durable knowledge with state and provenance | authoritative |
| `memory_evidence` | links from memory to files/symbols/commits/URLs | authoritative |
| `tags` / `item_tags` | user and system tags | authoritative |
| `changes` | change journal entries | authoritative (bounded) |
| `analyses` | impact/report metadata | derived |
| `artifacts` | generated files, hashes, sizes, class | derived |
| `storage_ledger` | category reservations and usage | authoritative (operational) |
| `parse_cache` | per-file extraction cache | regenerable |
| `schema_migrations` | applied migrations and checksums | authoritative |
| `node_fts` | FTS5 index over nodes | derived |
| `memory_fts` | FTS5 index over memory | derived |
| `provider_usage` | token/cost accounting per request | authoritative (operational) |

### 5.2 `nodes`

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | internal, stable within a project |
| `public_id` | TEXT UNIQUE | readable, exported, stable across runs |
| `kind` | TEXT | enum from GRF-001 |
| `name` | TEXT | simple name |
| `qualified_name` | TEXT | module/class path |
| `file_id` | INTEGER FK | null for project/external/concept nodes |
| `start_line` / `end_line` | INTEGER | null when not applicable |
| `language` | TEXT | null for non-code |
| `signature` | TEXT | optional normalized signature |
| `metadata_json` | TEXT | compact JSON, validated |
| `origin` | TEXT | `extracted` / `declared` / `inferred` / `imported` |
| `confidence` | REAL | 0.0–1.0 |
| `verification` | TEXT | `unverified` / `verified` / `rejected` |
| `first_seen_at` / `last_seen_at` | TEXT | ISO-8601 UTC |
| `deleted_at` | TEXT | soft delete tombstone |

Indexes: `(kind)`, `(file_id)`, `(qualified_name)`, `(name)`, unique `(public_id)`.

### 5.3 `edges`

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `src_id` / `dst_id` | INTEGER FK | nodes |
| `relation` | TEXT | enum from GRF-002 |
| `origin` | TEXT | provenance |
| `confidence` | REAL | |
| `verification` | TEXT | |
| `evidence_file_id` | INTEGER FK | where the relationship was observed |
| `evidence_start_line` / `evidence_end_line` | INTEGER | |
| `evidence_hash` | TEXT | hash of the evidence span |
| `first_seen_at` / `last_seen_at` | TEXT | |
| `deleted_at` | TEXT | |

Uniqueness: `(src_id, dst_id, relation, evidence_file_id, evidence_start_line)` to allow multiple
call sites while preventing duplicates from repeated scans.

Indexes: `(src_id, relation)`, `(dst_id, relation)`, `(evidence_file_id)`.

### 5.4 `memory_items`

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | `mem_<ulid>` |
| `kind` | TEXT | MEM-001 |
| `title` | TEXT | short |
| `body` | TEXT | Markdown |
| `state` | TEXT | `proposed` / `active` / `deprecated` / `superseded` / `rejected` |
| `origin` | TEXT | provenance |
| `confidence` | REAL | |
| `verification` | TEXT | |
| `author` | TEXT | user/agent identifier |
| `supersedes_id` | TEXT FK | previous item |
| `superseded_by_id` | TEXT FK | next item |
| `tags_json` | TEXT | |
| `created_at` / `updated_at` | TEXT | |
| `verified_at` | TEXT | |
| `content_hash` | TEXT | dedup |

### 5.5 Evidence references

`memory_evidence` links a memory item to one of:

- `file` (path + hash)
- `node` (public ID)
- `commit` (SHA)
- `url` (explicit external reference)
- `statement` (user-provided statement, with author and timestamp)

A memory item with no evidence is allowed only when `origin=declared` and the author is a human.

### 5.6 Artifacts

Generated files are registered with path, class (`export`, `cache`, `log`, `backup`), size, hash,
created time, and generator version. Artifacts are always disposable except backups, which are
bounded and replaceable.

---

## 6. Key flows

### 6.1 Initialize a project

1. Resolve and validate the project root.
2. Refuse if `.zenlo/` exists with a database, unless `--upgrade`.
3. Create directory skeleton with restrictive permissions where supported.
4. Create database, apply schema migrations, insert `meta` and `project`.
5. Register the project in the app-level registry (path + UUID + display name).
6. Write `config.toml` with defaults and detected ignore sources.
7. Return a summary. No scan happens implicitly.

### 6.2 Full scan

1. Acquire an exclusive project write lock (`.zenlo/lock` with PID and timestamp).
2. Reconcile storage and run a quick integrity check.
3. Discover candidate files with ignore rules.
4. Classify language and sensitivity; skip with reasons.
5. Hash files (content SHA-256); consult parse cache.
6. Parse changed/uncached files; produce `FileFacts`.
7. Mint node IDs; resolve imports and references; create external stubs.
8. Open one transaction per batch; upsert files, nodes, edges; record tombstones.
9. Update dependencies, cycles, and statistics.
10. Update FTS indexes.
11. Checkpoint WAL; reconcile storage ledger.
12. Optionally render artifacts (HTML, brief) outside the write transaction.
13. Write a `changes` journal entry and return `ScanReport`.

Failure policy: per-file parse failures are diagnostics; a storage or integrity failure aborts the
run with a clear error and leaves the previous graph intact (transaction rollback).

### 6.3 Incremental refresh

1. Receive a `ChangeBatch` (filesystem, Git, or startup reconciliation).
2. Debounce and deduplicate; drop paths under `.zenlo/`.
3. Classify add/modify/delete/rename/touched.
4. For each changed file: hash, compare, reparse if needed.
5. Compute a fact-level diff against the previous file facts.
6. Apply deletions and upserts in one transaction.
7. Re-resolve only edges whose names or imports could be affected; mark unresolved if needed.
8. Update FTS entries for changed nodes.
9. Record the journal entry with counts and duration.
10. Mark derived artifacts stale; regenerate on demand or after the batch if configured.
11. Never rescan the project.

### 6.4 Query

1. Parse the query intent: symbol, path, kind, relation, free text.
2. Resolve seeds via exact ID, qualified name, name, path, or FTS.
3. Traverse with direction, relation filter, depth limit, and result cap.
4. Rank results by proximity, relation weight, and recency.
5. Attach evidence and provenance to each result.
6. Return a structured response plus a compact text rendering.
7. If ambiguous, return candidates and a non-zero status; never guess.

### 6.5 Memory write

1. Validate kind, title, body, and state transition.
2. Require evidence unless the item is human-declared.
3. Compute content hash; detect exact duplicates.
4. If `origin=inferred`, force `state=proposed` and `verification=unverified`.
5. Insert item and evidence links in one transaction.
6. Update FTS.
7. Write an audit event with actor, before/after hash, and reason.
8. Return the stored item.

### 6.6 Impact analysis

1. Resolve the seed node(s).
2. Reverse traverse the approved relation set.
3. Record path, depth, relation, and evidence site for each hit.
4. Deduplicate by node; keep the shortest, highest-confidence path.
5. Classify hits: direct, transitive, test, documentation, decision.
6. Apply caps and record truncation.
7. Render a report with method and limits.
8. Store the report as a derived artifact if requested.

### 6.7 Visualization

1. Take a read-only snapshot DTO (no live connection).
2. Project nodes/edges according to view and filters.
3. Aggregate above the node budget; record aggregation.
4. Compute deterministic layout (seeded, fixed iteration count).
5. Assemble a single HTML file with embedded JSON, CSS, JS, and CSP.
6. Register the artifact, measure size, settle the budget.
7. Optionally open it with the OS default browser.

### 6.8 Update

1. Updater runs independently of the core.
2. Fetch manifest over HTTPS (explicitly triggered or scheduled opt-in).
3. Verify version, hashes, and signature if available.
4. Stage the new version under `%LOCALAPPDATA%\Zenlo\updates\`.
5. Install into a versioned directory; do not mutate the running version.
6. Run health checks: import, version, schema compatibility, a read-only database probe.
7. Switch the `current` pointer atomically.
8. Keep the previous version for rollback.
9. Record the update event outside project data.

---

## 7. Concurrency and transactions

- **Single writer.** One process may hold the write lock. Other processes may open read-only.
- **WAL mode.** Readers do not block the writer. WAL is checkpointed after batches and on close.
- **Batching.** Node/edge upserts are batched (target 200–1,000 files or 10,000 edges per
  transaction) to bound WAL growth and memory.
- **Watcher queue.** Bounded queue with coalescing. If the queue is full, mark a "rescan needed"
  flag rather than dropping silently.
- **Rendering.** Rendering reads a snapshot and never holds a write transaction.
- **Cancellation.** Long scans check a cancellation token between files and roll back the current
  batch, leaving prior batches committed and the manifest consistent.
- **Crash safety.** A crash mid-batch rolls back that batch; committed batches are valid. On open,
  detect unclean shutdown and run `PRAGMA quick_check` before serving queries.

---

## 8. Error handling

| Error | Scope | Behaviour |
|---|---|---|
| `ParseFailure` | one file | Diagnostic; file marked `partial`; scan continues |
| `UnsupportedLanguage` | one file | Recorded as skipped; no node beyond file node |
| `PathSecurityError` | one path | Skip + security event; never follow outside root |
| `StorageBudgetExceeded` | operation | Abort write, preserve prior state, explain remedies |
| `IntegrityFailure` | project | Open read-only, offer backup restore, block writes |
| `MigrationFailure` | project | Roll back migration, restore backup, block open |
| `ProviderFailure` | one request | Record, retry per policy, keep inferred data absent |
| `GitUnavailable` | integration | Degrade to filesystem-only; record capability status |

No engine may catch a broad exception and continue as if successful. Errors are typed, logged with
context, and surfaced to the caller.

---

## 9. Schema and versioning

- The database has a monotonically increasing `schema_version`.
- Migrations are ordered, checksummed, and forward-only. Each runs in a transaction where SQLite
  permits; otherwise a backup is mandatory first.
- The application refuses to open a database newer than it understands.
- Graph exports carry `schema` (e.g. `zenlo.graph/1`), project UUID, component versions, and
  generation time.
- MCP tool responses carry `schema` and `protocol_version`.
- Changes to node kinds or edge relations are schema changes and require a decision record.

---

## 10. Extensibility

| Extension | Mechanism | Guardrail |
|---|---|---|
| New language | Implement `Extractor`, register ID/version/languages | Fixtures + golden tests + coverage report |
| New AI provider | Implement `SemanticProvider` | Contract tests, no core changes, opt-in |
| New visualization | Implement `Visualizer` | Offline + accessibility + determinism tests |
| New change source | Implement `ChangeSource` | Debounce, dedup, classification tests |
| New storage backend | Implement `GraphStore`/`MemoryStore` | Only with a decision; SQLite remains default |
| New agent integration | Adapter under `integrations/` | Must not become mandatory |

Extension points are versioned. A plugin system is not in scope for v1.

---

## 11. Self-analysis

ZENLO treats its own repository as a normal project:

- Root: the repository folder.
- Data: `<repo>\.zenlo\` (git-ignored, capped).
- The watcher may observe changes made by any tool.
- The graph may include ZENLO's own modules, functions, and decisions.
- **No automatic source modification.** Analysis is read-only with respect to source code.
- Any future self-improvement is a separate, user-approved workflow with a backup, tests, and
  rollback, and it must not bypass `AGENTS.md`.

Self-analysis is a test of the product: if ZENLO cannot explain its own architecture with the same
engine, the engine is not good enough.

---

## 12. Deliberate non-goals in the architecture

- No distributed graph database.
- No always-on background service in v1 (watch mode is user-started).
- No plugin marketplace.
- No mandatory web server for exported visualizations.
- No mandatory embedding pipeline.
- No writing to user source files.
- No cross-project shared graph. Cross-project queries are a future, explicit feature.

---

## 13. Architecture acceptance checklist

- [ ] Import direction is enforced by a test.
- [ ] No mutable module-level state in core engines.
- [ ] All `.zenlo/` writes pass through the storage manager.
- [ ] One authoritative store; derived indexes are rebuildable.
- [ ] Every edge and memory item has provenance and evidence rules.
- [ ] Core works with no provider configured.
- [ ] Standalone HTML has no network references.
- [ ] Project isolation is proven by test.
- [ ] Crash recovery is demonstrated.
- [ ] Schema migrations are reversible only via backup, and that is documented.

These are Phase 1+ acceptance items; none are claimed complete in Phase 0.

---

## Batch 3A reliability status (2026-11-26)

Batch 3A (`development/BATCH_3A_COMPLETION_REPORT.md`) proves reliability on the existing slice
without expanding scope or breaking independence/cap/offline rules:

- **All `.zenlo/` writes** go through `StorageManager`; **WAL-safe half-budget DB ceiling**;
  best-effort + strict WAL checkpoint; **100 MiB cap incl. backups/WAL/temp verified**; no silent
  deletion of authoritative knowledge.
- **Crash safety**: full-snapshot rebuild in one transaction with rollback; interrupted scan keeps
  last good snapshot + marks run failed; atomic export `os.replace`, last good file preserved;
  `os.replace` backups; **interrupted migration rolls back**; controlled-failure tests.
- **Schema migrations**: forward-only, SHA-256 checksum, `user_version`, ordered per-instance,
  transactional; **automatic verified pre-migration backup**; **restore-from-backup**; rehearsal
  tests. No schema change (v1). **Schema migrations are reversible only via backup** — restore is
  manual.
- **Crash safety**: the recovery procedure is documented; the reliability suite is not included in
  this repository, so its result cannot be re-verified here.
- **CI**: no CI workflow is present in this repository; **remote CI and Linux were not executed**.
  Local Windows verification: the test suite that exists here passes on Python 3.12.10.
- **Scale**: the reproducible fixtures and benchmark scripts are not included in this repository,
  so no scale number is claimed here. Offline HTML export is bounded (`MAX_EXPORT_NODES`,
  `MAX_EXPORT_BYTES`, tested).
- **Graphify independence** unchanged: no runtime dep; `research/upstream_staging/` excluded;
  no `graphify` imports/shell-outs; preserved research copy untouched.
- **Git**: repository initialized and committed (baseline history exists on `main`).

Acceptance items above are progressed but the phase is **not** marked complete; product-owner
review is required.


---

## Batch 3B architecture note

Parsers are now adapters behind `Extractor` + registry (`core/indexing/languages/`); core/storage
depend on the protocol, not on grammar packages. Two MIT Tree-sitter grammars (JS/TS) are optional
runtime dependencies of the adapters. SQLite remains authoritative; schema v2 widens kind vocabulary
and adds a bounded FTS5 index; no second store. Query CLI is a thin adapter over `GraphReader`.
No Graphify/OpenCode/Ollama/AI/network dependency; offline and 100 MiB cap preserved.


---

## Integration note (2026-11-27)

The offline viewer has exactly two user-facing layout modes: **Connectome** (default) and
**Classic Graph** (fallback). Both consume the same authoritative graph rows emitted by
`html_exporter.build_payload`; layout choice changes only coordinates via
`compute_connectome_layout` / `compute_layout`. The viewer derives its initial renderer state
from the selected `<option>`, so dropdown, renderer and status cannot diverge. V4/V5 implementations
remain internal fallbacks only. No second renderer, no new visualization mode, no animation.


---

## Batch 3A architecture note (2026-11-27)

The exporter computes only the two selectable layouts (Classic Graph and Connectome). Legacy V4/V5
layout functions remain internal fallbacks but are not computed during export. Layout is derived at
export time and not stored redundantly; SQLite remains authoritative. Benchmark export timing is
wall-clock; peak Python heap is measured for scan only. No visualization redesign or new mode.


---

## Batch 3B architecture update
Adapters are now grouped by concern: programming languages (`python_parser`, `javascript_parser`,
`tree_languages`) and project information (`structured`, `project_info`), all behind one Extractor
protocol and registry. All entities/edges enter the same SQLite graph; schema v3 widened kind
vocabularies with copy-before-drop migration. SQLite remains authoritative; no second store.


---

## Batch 3C architecture note
Manual incremental indexing sits between discovery and the existing GraphWriter: a schema v4
`file_snapshots` cache stores derived parse results; content-hash classification selects changed
files for reparsing; unchanged results are restored from cache. The same atomic writer rebuilds the
authoritative SQLite graph, preserving public identities and provenance. No watcher, no second store.


---

## Batch 4 architecture note

Project memory is a first-class core engine (`zenlo.core.memory`) below application services
and above SQLite. Authoritative records live in `memory_items`, `memory_relations` and
`memory_history` in the same database as the code graph. `rebuild_memory_graph()` projects
those records into `graph_nodes`/`graph_edges` inside the scan or mutation transaction, so a
full rebuild or incremental scan can never drop memory. Memory kinds use distinct viewer
colors and diamond markers; memory edges are opt-in to preserve readability. No AI, second
store, watcher or network dependency was introduced.


---

## Batch 5 architecture note

`zenlo.core.export.hierarchy` derives structural depth, subtree size, role and radius from
`contains` and `requirement_parent`. `compute_connectome_layout` uses those values for
positioning and collision spacing, and `html_exporter` emits them with each node. The viewer
computes a bounded focus map on selection and derives per-node/per-edge emphasis at draw
time; it never mutates stored styles or recalculates layout when selection changes. Classic
keeps its original circular layout but shares data, sizing metadata and focus behaviour.
