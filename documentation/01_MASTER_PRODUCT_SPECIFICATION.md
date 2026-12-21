# 01 — Master Product Specification

| Field | Value |
|---|---|
| Document | Master Product Specification |
| Product | ZENLO |
| Status | Phase 0 baseline - draft for product-owner review |
| Version | 1.0 (2026-11-25) |
| Audience | Product owner, architects, implementers, AI coding agents |
| Supersedes | None |

> This document describes the product ZENLO intends to become. It does **not** claim that any
> capability is implemented. Implementation status lives in `development/PHASE_STATUS.md`.

---

## 1. Vision

ZENLO gives a software project a persistent, explainable memory of itself.

A project should not have to be re-understood from scratch every time a human returns to it or a
new AI agent opens it. ZENLO continuously maintains a model of what the project is, how it is
built, why it is built that way, what changed, what is unfinished, and what depends on what. That
model is local, inspectable, portable, and useful to both people and machines.

The defining experience:

1. Point ZENLO at a project.
2. It scans the project locally, without AI and without network access.
3. It produces an interactive architecture map and a structured knowledge base.
4. It keeps both up to date as files and Git history change.
5. A human or an agent asks a question and receives a short, cited answer instead of a full
   repository read.
6. Knowledge that came from AI is clearly marked as inferred until a human verifies it.

The long-term measure of success: a coding agent can start work on a mature project with the
project brief and two or three targeted queries, instead of scanning hundreds of files.

---

## 2. Problem statement

### 2.1 For humans

- Architecture lives in people's heads and in stale diagrams.
- Decisions are buried in chat logs, pull requests, and commit messages.
- Returning to a project after weeks requires hours of re-reading.
- Dependency impact is guessed rather than traced.
- Documentation describes intentions, not the current structure.

### 2.2 For AI coding agents

- Every session begins with amnesia.
- Repository scanning consumes context and tokens repeatedly.
- Agents miss architectural constraints and repeat known mistakes.
- Agents cannot distinguish verified project knowledge from plausible guesses.
- Generated summaries drift from the code and are rarely invalidated.

### 2.3 For existing tools

- Graph tools model imports, not intent, decisions, or history.
- Memory tools model conversation, not code structure.
- Search tools retrieve text without relationships.
- Agent skills produce a snapshot, not a maintained system.
- Most visualization outputs depend on a CDN or a running server.

ZENLO addresses the gap by combining a deterministic structural graph, a provenance-aware memory
store, continuous change awareness, and an offline visualization in one local application.

---

## 3. Product principles

| # | Principle | Consequence |
|---|---|---|
| P1 | Local-first | All core data stays on the user's machine. No account, no cloud requirement. |
| P2 | Offline core | Scan, graph, memory, storage, and visualization work with the network disabled. |
| P3 | Independent | No mandatory Graphify, OpenCode, Ollama, or vendor runtime. |
| P4 | Deterministic | Same inputs and versions produce the same outputs. |
| P5 | Explainable | Every important assertion carries evidence and provenance. |
| P6 | Bounded | Hard 100 MiB per-project data cap, enforced before writes. |
| P7 | Isolated | Each project has independent data and knowledge. |
| P8 | Agent-ready | A compact, cited interface for coding agents, not a raw data dump. |
| P9 | Human authority | Automation proposes; humans approve architectural truth and source changes. |
| P10 | Replaceable | Every engine sits behind a stable interface and can be upgraded. |

---

## 4. Users and jobs to be done

### 4.1 Primary personas

**Solo developer (owner).**
Works across several personal projects. Wants to return to a project quickly, understand impact
before editing, and keep a durable record of decisions. Uses Windows. Values low install weight
and no subscription.

**AI-assisted developer.**
Uses OpenCode or another coding agent daily. Wants the agent to begin with accurate project context,
ask fewer redundant questions, and avoid re-scanning the repository.

**Technical lead / maintainer.**
Needs architecture visibility, dependency risk, decision history, and onboarding material for new
contributors.

**Future contributor.**
Needs a codebase that is understandable, documented, tested, and free of hidden vendor coupling.

### 4.2 Jobs to be done

| Job | Desired outcome |
|---|---|
| Orient in an unfamiliar project | Understand modules, entry points, and boundaries in minutes |
| Return to a dormant project | Recover context from memory and change history without re-reading everything |
| Assess a change | Know which components, tests, and decisions are affected |
| Preserve rationale | Record why a decision was made and link it to code and evidence |
| Give an agent context | Provide a compact brief with citations instead of a repository dump |
| Track unfinished work | See open tasks, known issues, and their relationships to code |
| Trust the model | Distinguish extracted facts from inferred suggestions |
| Keep it running | Refresh automatically without full rescans or runaway disk usage |

---

## 5. Scope

### 5.1 In scope (product lifetime)

- Structural analysis of source code and project files.
- A persistent graph of files, modules, symbols, and relationships.
- A persistent memory of requirements, decisions, rules, issues, tasks, and explanations.
- Continuous change detection from filesystem and Git.
- Impact analysis with evidence.
- Optional AI enrichment through provider-independent adapters.
- Offline interactive visualization.
- Multi-project management with strict isolation.
- Storage accounting and enforcement.
- Upstream research and controlled evolution.
- An independent updater with rollback.

### 5.2 Out of scope (v1)

- Code editing, refactoring, or autonomous source modification.
- Hosted collaboration, accounts, or cloud sync.
- Real-time multi-user editing.
- Runtime profiling, tracing, or production observability.
- Full semantic type resolution equivalent to a compiler for every language.
- General document management or note-taking unrelated to the project.
- Model training or fine-tuning.
- Marketplace or plugin ecosystem.
- Mobile clients.

### 5.3 Explicit anti-goals

- Becoming an IDE.
- Becoming a chat product.
- Replacing Git, GitHub, or an issue tracker.
- Storing the user's source code or secrets in ZENLO data.
- Depending on a single AI vendor.
- Growing without a storage ceiling.

---

## 6. Capability model

ZENLO is organized as ten systems. Their internal design is in
`documentation/02_SYSTEM_ARCHITECTURE.md`; their requirements are below.

| System | One-line responsibility |
|---|---|
| A. Neural Graph Engine | Model project structure and relationships as a queryable graph |
| B. Persistent Memory Engine | Store durable project knowledge with provenance |
| C. Indexing Engine | Discover, parse, and structurally extract project files |
| D. Change Intelligence | Detect and classify changes; drive incremental refresh |
| E. Impact Intelligence | Trace what a change can affect |
| F. Semantic Intelligence | Optional, provider-independent AI understanding |
| G. Visualization Engine | Produce an offline interactive project map |
| H. Storage Manager | Enforce the budget; guarantee integrity and recovery |
| I. Evolution Engine | Study upstream projects and propose controlled improvements |
| J. Independent Updater | Update and repair ZENLO without touching project knowledge |

---

## 7. Functional requirements

Requirement IDs are stable. A phase mapping appears in
`documentation/07_DEVELOPMENT_ROADMAP.md`. "Must" means required for the phase that owns it.

### 7.1 Project lifecycle (PRJ)

- **PRJ-001** `zenlo init` must create `.zenlo/` with a versioned database, a project config, and a
  project UUID. It must refuse to overwrite an existing initialized project.
- **PRJ-002** Opening a project must validate the database, run forward migrations inside a
  transaction, and create a pre-migration backup.
- **PRJ-003** An application-level registry must list known projects and allow "forget" without
  deleting project data.
- **PRJ-004** Two projects with identical file paths, symbol names, and content must never share
  nodes, edges, memory, or IDs.
- **PRJ-005** A project profile must record at least: root path, display name, detected languages,
  created time, last scan time, last successful refresh, schema version, and coverage mode.

### 7.2 Indexing (IDX)

- **IDX-001** Discovery must respect `.gitignore`, `.zenloignore`, built-in excludes
  (`.git`, `.zenlo`, dependency and build directories), and user excludes.
- **IDX-002** Language detection must combine extension, filename conventions, and shebang, and
  must record the detection basis.
- **IDX-003** Phase 1 must structurally extract Python, JavaScript, TypeScript/TSX, JSON, and
  Markdown. Additional languages are added only with fixtures and tests.
- **IDX-004** Node identifiers must be deterministic across runs, machines, and path separators,
  and must remain stable under file rename when a rename is detected.
- **IDX-005** Unresolved imports must become external stub nodes with evidence, not errors or
  silent drops.
- **IDX-006** Unchanged files must be skipped using a content hash, with a size+mtime fast path.
- **IDX-007** Parse results must be cached by content hash, extractor ID, extractor version, and
  grammar fingerprint. A version change must invalidate only affected entries.
- **IDX-008** Binary files, files above the configured size cap, and sensitive files must be
  skipped with a recorded reason. Sensitive files include `.env`, private keys, credential stores,
  and user-defined patterns.
- **IDX-009** Coverage modes must be supported: `full` (symbols), `directory` (files and modules
  only), and `summary` (top-level packages only) for large repositories.
- **IDX-010** A parse failure in one file must not abort the scan. It must be recorded as a
  diagnostic with path, language, error kind, and line if known.

### 7.3 Neural graph (GRF)

- **GRF-001** The graph must represent at least: project, directory, file, module, namespace,
  class, interface, function, method, constant, table, endpoint, config key, document, section,
  decision, requirement, task, issue, and concept.
- **GRF-002** The graph must represent at least these relations: `contains`, `defines`, `imports`,
  `imports_from`, `calls`, `references`, `inherits`, `implements`, `mixes_in`, `reads_from`,
  `writes_to`, `depends_on`, `documents`, `mentions`, `rationale_for`, `tested_by`, `changed_in`,
  `affects`, `satisfies`, `violates`, `supersedes`, `related_to`.
- **GRF-003** Every edge must carry origin, confidence, and evidence. An edge without evidence may
  exist only if it is `inferred` and explicitly marked as heuristic.
- **GRF-004** Traversal must support direction, relation filters, depth 1–6, cycle safety, and a
  hard result cap with truncation disclosure.
- **GRF-005** Search must support exact name, prefix, substring, qualified name, path, kind, and
  language filters.
- **GRF-006** The graph must expose dependency direction and detect import cycles.
- **GRF-007** Deletion must be soft by default, with a recorded tombstone, so history and impact
  remain explainable. Hard purge is an explicit maintenance action.
- **GRF-008** Graph export must include a schema version, extractor versions, project UUID, and
  creation timestamp.

### 7.4 Persistent memory (MEM)

- **MEM-001** Memory must support item kinds: `requirement`, `decision`, `business_rule`,
  `constraint`, `known_issue`, `task`, `explanation`, `glossary_term`, `milestone`, `note`.
- **MEM-002** Memory items must support states: `proposed`, `active`, `deprecated`, `superseded`,
  `rejected`. AI-created items may only be created as `proposed`.
- **MEM-003** Every memory item must record origin, verification, confidence, author/source,
  created time, updated time, and zero or more evidence links (file, symbol, commit, URL, or
  explicit user statement).
- **MEM-004** Supersession must form a visible chain; superseded content remains retrievable and is
  never silently overwritten.
- **MEM-005** Full-text search over memory must work without embeddings.
- **MEM-006** ZENLO must generate a deterministic project brief in Markdown for humans and agents,
  with sections for purpose, architecture, key decisions, constraints, known issues, open tasks,
  and recent changes, each with citations.
- **MEM-007** Memory must be importable and exportable as Markdown with YAML front matter, with
  round-trip tests.
- **MEM-008** Inferred memory must never become verified without an explicit human action recorded
  in the audit trail.
- **MEM-009** Contradictions between active memory items must be flagged for review, not resolved
  automatically.
- **MEM-010** Re-indexing or deleting derived data must not delete memory items or their evidence.

### 7.5 Change intelligence (CHG)

- **CHG-001** The filesystem watcher must debounce and batch events, and must ignore ZENLO's own
  data directory.
- **CHG-002** Git monitoring must detect HEAD changes and working-tree changes without requiring Git
  hooks.
- **CHG-003** Changes must be classified as added, modified, deleted, or renamed. Rename detection
  must use Git rename status when available, otherwise content-hash matching.
- **CHG-004** A save must trigger an incremental refresh of the changed files and their dependents,
  never a full-project rescan.
- **CHG-005** Startup must reconcile the stored manifest against the filesystem, including changes
  made while ZENLO was not running.
- **CHG-006** Watch mode must be pausable and resumable without losing the ability to reconcile.
- **CHG-007** Every refresh must write a change journal entry with what changed, what was
  reprocessed, duration, and errors.

### 7.6 Impact intelligence (IMP)

- **IMP-001** Impact analysis must perform reverse traversal over a documented set of relations and
  report depth and path for every hit.
- **IMP-002** Every impact result must include the evidence site (file and line), not only the
  declaring location.
- **IMP-003** Test suggestions may be produced heuristically from naming, imports, and explicit
  `tested_by` edges. They must be labelled `INFERRED` unless the relation is explicit.
- **IMP-004** Impact must be exportable as a Markdown report with scope, method, truncation, and
  generation timestamp.
- **IMP-005** Impact must disclose limits: maximum depth, maximum results, and omitted relations.

### 7.7 Semantic intelligence (SEM)

- **SEM-001** Semantic analysis must sit behind a provider-independent interface defined by ZENLO.
- **SEM-002** At least these adapter families must be supported: OpenAI-compatible HTTP (covers
  local Ollama/LM Studio and hosted compatible endpoints), Anthropic, Google Gemini, and a `null`
  provider. Additional providers are adapters, not core changes.
- **SEM-003** No content may leave the machine without an explicit user action that shows scope
  (files, estimated tokens, provider).
- **SEM-004** Semantic results must be cached by prompt hash, content hash, model, and provider.
- **SEM-005** Token and cost accounting must be recorded per request and per project.
- **SEM-006** All semantic output must be stored as `inferred` and `unverified`.
- **SEM-007** Secrets must be redacted before any provider request.
- **SEM-008** With no provider configured, every core feature must still work and the UI must
  explain what enrichment is unavailable.

### 7.8 Visualization (VIS)

- **VIS-001** ZENLO must produce a standalone HTML visualization that opens from the filesystem by
  double-click.
- **VIS-002** The HTML must contain no external scripts, styles, fonts, images, or network calls.
  It must render with networking disabled.
- **VIS-003** The visualization must support pan, zoom, search, filtering by node kind and
  relation, node details, and neighbor exploration.
- **VIS-004** Layout must be deterministic for the same graph and options.
- **VIS-005** The visualization must apply a node budget with aggregation and must state when the
  view is aggregated or truncated.
- **VIS-006** The visualization must be keyboard navigable, must not rely on color alone, and must
  respect reduced-motion preferences.
- **VIS-007** Tree and graph views must both be available; tree view reflects containment, graph
  view reflects relationships.
- **VIS-008** Visualization files are derived artifacts and may be regenerated or evicted without
  data loss.

### 7.9 Storage (STO)

- **STO-001** The total size of `<project>/.zenlo/` must never exceed 100 MiB (104,857,600 bytes),
  including WAL, temp files, logs, backups, caches, and exports.
- **STO-002** Storage accounting must measure actual filesystem usage and reconcile with the
  ledger on open and after large operations.
- **STO-003** A write that could exceed the cap must reserve budget first and fail closed if
  reservation is impossible.
- **STO-004** Eviction order must be: temporary files, regenerable caches, stale exports, old logs,
  old backups. Authoritative graph facts and memory must never be evicted automatically.
- **STO-005** ZENLO must not store full copies of source files, dependency trees, or binary assets.
- **STO-006** Database integrity must be checked on open after an unclean shutdown and on demand.
- **STO-007** A bounded backup must exist before migrations and before destructive maintenance, with
  a documented restore procedure.
- **STO-008** When the cap blocks indexing, ZENLO must explain the condition, show the largest
  consumers, and offer safe remedies (coverage mode, exclusions, cache purge).
- **STO-009** There must be one authoritative representation of graph and memory. Derived indexes
  must be rebuildable.
- **STO-010** SQLite WAL size must be bounded by checkpoint policy and counted in the budget.

### 7.10 Evolution (EVO)

- **EVO-001** The Evolution Engine must inventory an upstream source: files, licenses, dependency
  manifests, languages, tests, and size.
- **EVO-002** It must compare upstream capabilities against a ZENLO-owned capability matrix.
- **EVO-003** It must produce proposals only. It must never write to ZENLO source or accepted
  decisions.
- **EVO-004** Every proposal must record license findings, compatibility risk, effort, test plan,
  and rollback.
- **EVO-005** Any proposed adoption must run in an isolated staging area and pass the relevant test
  suite before human review.
- **EVO-006** Adoption requires explicit approval and must preserve provenance and a rollback path.

### 7.11 Updater (UPD)

- **UPD-001** The updater must be a separate entry point that can run when the main application fails
  to import.
- **UPD-002** Updates must be verified (hash, and signature when available) before installation.
- **UPD-003** Installation must be atomic: stage, verify, switch, health-check, and keep the
  previous version.
- **UPD-004** Rollback must restore the previous application version. Database migrations are
  forward-only; rolling back an application that migrated data requires restoring the
  pre-migration backup, and the updater must say so before proceeding.
- **UPD-005** The updater must never modify project knowledge directly.
- **UPD-006** A failed health check must automatically revert the version switch.

### 7.12 Integrations (INT)

- **INT-001** A command-line interface must expose init, scan, refresh, watch, query, impact,
  memory, export, status, and maintenance operations.
- **INT-002** An MCP server must expose read-only tools by default. Write tools require explicit
  enablement; the only default write tool may create unapproved drafts (`INFERRED`), never
  trusted memory (D-049).
- **INT-003** OpenCode integration must be opt-in and must generate configuration without
  overwriting unrelated settings.
- **INT-004** A Python library API must expose the same services as the CLI through stable
  interfaces.
- **INT-005** No integration may be required for core functionality.
- **INT-006** MCP and CLI responses must carry a protocol/schema version.

### 7.13 Security and privacy (SEC)

- **SEC-001** No telemetry may be sent by default. Any future telemetry must be opt-in, documented,
  and disableable.
- **SEC-002** Sensitive files must be skipped by default and never sent to a provider.
- **SEC-003** Generated HTML must escape all content and embed a restrictive Content Security
  Policy.
- **SEC-004** All paths must be confined to the project root after resolving symlinks and
  junctions.
- **SEC-005** Git and other external commands must be invoked without a shell and with validated
  arguments.
- **SEC-006** Provider credentials must be read from environment or OS credential storage, never
  written to the project database, logs, or exports.

---

## 8. Non-functional requirements

- **NFR-001 Offline.** A full scan, graph build, query, memory read/write, and visualization
  generation must succeed with all network interfaces disabled.
- **NFR-002 Determinism.** Identical project content, configuration, and component versions must
  produce byte-identical exported graph snapshots (excluding timestamps) and identical query
  ordering.
- **NFR-003 Performance.** Targets are provisional until Phase 1 benchmarks exist:
  - incremental refresh of one changed 500-line file: p95 ≤ 300 ms excluding visualization;
  - graph query at depth ≤ 3 on a 100,000-edge graph: p95 ≤ 100 ms;
  - standalone HTML first render at 3,000 nodes: ≤ 2 s on a mid-range laptop;
  - cold scan throughput: at least 100 files/second for small source files on the reference
    machine, measured and recorded, not assumed.
- **NFR-004 Recovery.** A process kill during a write must not corrupt the database. On restart,
  ZENLO must detect the condition and recover or restore from backup.
- **NFR-005 Portability.** Windows is the primary platform. Core code must not use
  Windows-only APIs without an abstraction. Linux and macOS support is a design goal, tested when
  CI exists.
- **NFR-006 Accessibility.** Visualization and desktop UI must meet WCAG 2.1 AA for contrast,
  keyboard access, and non-color-only encoding.
- **NFR-007 Maintainability.** No core module above 1,500 lines without a documented justification.
  Public interfaces typed and documented. Cyclic imports prohibited.
- **NFR-008 Security.** Threat model in `documentation/11_SECURITY_AND_PRIVACY.md` must be reviewed
  each phase.
- **NFR-009 Observability.** Structured logs, a diagnostics command, and a storage report must exist.
  Logs must be bounded and redacted.
- **NFR-010 Install weight.** The core installation must remain lightweight: no bundled model, no
  bundled browser engine, no mandatory database server. Optional components are opt-in.

---

## 9. Data ownership and privacy

- The user owns all project data. ZENLO stores it locally under the project's `.zenlo/`.
- ZENLO does not upload project content. AI enrichment, when enabled, sends only the explicitly
  scoped request to the configured provider.
- Deleting `.zenlo/` removes all ZENLO project knowledge. A confirmation and backup option must be
  offered.
- Uninstalling ZENLO must not delete project data.
- Application-level data (registry, logs, update staging, evolution staging) lives under
  `%LOCALAPPDATA%\Zenlo\` and is documented separately.
- Secrets are never stored in the graph, memory, exports, or logs.

---

## 10. User-facing surfaces

| Surface | Purpose | Phase |
|---|---|---|
| CLI | Initialization, scan, refresh, query, impact, memory, export, maintenance | 1 |
| Standalone HTML | Offline architecture map and exploration | 1 |
| Markdown brief | Agent/human context with citations | 2 |
| MCP server | Agent access to graph and memory | 5 |
| OpenCode integration | Configuration and workflow glue | 5 |
| Desktop dashboard | Multi-project management, live status, visual exploration | 6 |
| Diagnostics report | Support, storage, integrity, versions | 3 |

Every surface must state when data is stale, truncated, inferred, or unavailable.

---

## 11. Success metrics

Metrics are measured, never invented. Baseline and target values are recorded in Phase 1 and
updated in `development/PHASE_STATUS.md`.

| Dimension | Metric | How measured |
|---|---|---|
| Orientation | Time to answer 10 standard architecture questions on a fixture project | Timed scripted evaluation |
| Agent efficiency | Tokens consumed to answer fixture questions vs raw-file baseline | Harness with the same model and budget |
| Freshness | Median delay from file save to graph update | Instrumented watch run |
| Storage | Total `.zenlo/` size on fixture projects of 1k / 10k / 50k files | Filesystem measurement |
| Reliability | Successful refreshes / attempted refreshes; corruption incidents | Journal and tests |
| Trust | Percentage of memory items with evidence; inferred items promoted without review (must be 0) | Database audit |
| Independence | Core test suite passes with Graphify absent | CI test |
| Offline | Core test suite passes with network blocked | CI test |

A metric is only reported with its fixture, machine, versions, command, and date.

---

## 12. Constraints and assumptions

### 12.1 Constraints (accepted)

- Hard 100 MiB per-project data cap.
- Core must work without AI.
- No runtime dependency on Graphify, OpenCode, or Ollama.
- Windows-first.
- Local-first and offline-first.
- One authoritative store; no redundant representations.

### 12.2 Assumptions (to validate)

- A structural graph built from AST facts is sufficient for most architecture questions without
  full semantic type resolution.
- SQLite with recursive queries can serve graph traversal at the target scale.
- A 100 MiB budget can hold a useful graph for a 50,000-file repository in `summary` coverage.
- Users will accept a coverage trade-off on very large repositories if it is explained.
- Coding agents can consume a compact brief and targeted queries more efficiently than raw scans.

### 12.3 Open questions (see DECISION_LOG)

- ZENLO's own license.
- Desktop shell choice.
- Visualization renderer strategy.
- Default coverage thresholds.
- Whether non-code documents are indexed in Phase 1 or Phase 4.
- Encryption at rest for project memory.

---

## 13. Product-level acceptance

ZENLO 1.0 is not declared until:

1. Phases 0–6 acceptance criteria are met and recorded.
2. A 50,000-file fixture project stays under 100 MiB and remains queryable.
3. The core suite passes offline and with Graphify absent.
4. The standalone HTML opens and works with networking disabled.
5. Memory provenance and verification rules are enforced by tests.
6. Update and rollback are demonstrated.
7. Documentation matches behaviour.

Phase 8 independence is a continuing obligation, not a one-time milestone.

---

## Appendix A — Requirement to phase traceability

| Phase | Requirement groups |
|---|---|
| 0 | Foundation documents, research, decisions (no runtime requirements) |
| 1 | PRJ, IDX, GRF, VIS (core), STO (core), NFR-001/002/003/007 |
| 2 | MEM, SEC-001/002/006, NFR-009 |
| 3 | CHG, IMP, STO-006/007/008, diagnostics |
| 4 | SEM |
| 5 | INT-002/003/006 |
| 6 | Desktop surface, multi-project UX, NFR-006 |
| 7 | EVO |
| 8 | Native replacements, full independence verification, NFR-005 expansion |
