# 03 — Technical Decisions

| Field | Value |
|---|---|
| Document | Technical Decisions and Recommended Stack |
| Status | Batch 2: TD-01, TD-02, TD-03, TD-06, TD-12, TD-15, TD-16 approved and implemented in the vertical slice; remaining items proposed |
| Version | 1.1 (2026-11-25) |
| Related | `02_SYSTEM_ARCHITECTURE.md`, `06_STORAGE_AND_PERFORMANCE.md`, `development/DECISION_LOG.md` |

> This document compares practical options and recommends a stack. A recommendation is not an
> approval. Items marked **Needs approval** must be confirmed before the phase that depends on them.
> On 2026-11-25 the product owner approved TD-01, TD-02, TD-03, TD-06, TD-12, TD-15, and TD-16; the
> Batch 2 vertical slice implements them for Python. Measurements quoted from Graphify are
> attributed as upstream claims; local measurements are labelled with their source. No performance
> number in this document is invented.

---

## 1. Forces shaping the stack

| Force | Implication |
|---|---|
| Windows-first, offline-first | No server dependency; must work without admin rights; handle long paths, locks, CRLF |
| Hard 100 MiB per project | Compact storage; no duplicate representations; no mandatory embeddings |
| Core without AI | Deterministic pipeline; AI strictly optional |
| Coding-agent friendly | Clear CLI, typed Python, small modules, excellent tests, machine-readable output |
| Long-term independence | ZENLO-owned interfaces; replaceable adapters; minimal lock-in |
| Lightweight install | Avoid Electron-scale runtimes and database servers |
| Multi-language parsing | Error-tolerant parsers with broad grammar coverage |
| Maintainability by AI agents | Familiar language, strong tooling, explicit conventions |

Environment inspected on 2026-11-25:

- Windows, PowerShell.
- Python 3.13.14 (`python`, `py`).
- Git 2.51.0.windows.1.
- Node.js 24.19.0 and npm 11.17.0 (available, not required for the core).
- Network access available during Phase 0 research.

---

## 2. Decision summary

| ID | Decision | Recommendation | Status |
|---|---|---|---|
| TD-01 | Core language | Python 3.12+ | Approved; implemented in Batch 2 |
| TD-02 | Parsing | tree-sitter, per-language wheels | Approved; Python implemented in Batch 2 |
| TD-03 | Primary store | SQLite (single file) | Approved; implemented in Batch 2 |
| TD-04 | Memory store | SQLite tables + FTS5 | Needs approval |
| TD-05 | Desktop shell | Browser-first, pywebview later | Needs approval |
| TD-06 | Visualization | Custom offline Canvas/SVG renderer | Approved; implemented in Batch 2 |
| TD-07 | File monitoring | watchdog + polling fallback + reconciliation | Needs approval |
| TD-08 | Git integration | `git` subprocess adapter | Needs approval |
| TD-09 | AI providers | ZENLO-owned HTTP provider abstraction | Needs approval |
| TD-10 | MCP | Optional official SDK adapter | Needs approval |
| TD-11 | Packaging | Wheel + venv; native installer later | Needs approval |
| TD-12 | Config format | TOML | Approved; implemented in Batch 2 |
| TD-13 | Test/tooling | pytest, Hypothesis, Ruff, Pyright | Recommended, low risk; pytest/Ruff/Pyright adopted |
| TD-14 | ZENLO license | Apache-2.0 | Needs approval |
| TD-15 | Python floor | 3.12 | Approved; implemented in Batch 2 |
| TD-16 | IDs | Readable hierarchical IDs + integer PKs | Approved; implemented in Batch 2 |
| TD-17 | Coverage defaults | Tiered by file count | Needs approval |
| TD-18 | Embeddings | None in v1 | Needs approval |
| TD-19 | App data location | `%LOCALAPPDATA%\Zenlo` | Recommended |
| TD-20 | Update trust | HTTPS + SHA-256 first; signatures later | Needs approval |

---

## 3. TD-01 — Core language

### Options

| Criterion | Python 3.12+ | Rust | Go | C# / .NET | TypeScript / Node |
|---|---|---|---|---|---|
| Tree-sitter bindings | Mature (`py-tree-sitter`) | Mature | Mature | Adequate | Mature |
| Development speed | High | Low–medium | Medium | Medium | High |
| AI-agent maintainability | High (familiar, readable) | Medium | Medium | Medium | High |
| Runtime performance | Moderate | High | High | High | Moderate |
| Windows install weight | Moderate (interpreter + wheels) | Low (single binary) | Low | Moderate–high (runtime) | High (Node + modules) |
| SQLite integration | Excellent (stdlib) | Excellent | Good | Good | Good |
| Ecosystem for AST/ML/UI | Strong | Growing | Good | Good | Strong |
| Packaging maturity | Good; native installers need work | Excellent | Excellent | Excellent | Moderate |
| Long-term risk | Low | Low | Low | Low | Medium (ecosystem churn) |

### Recommendation

**Python 3.12+ for the core application.** Reasons:

1. `py-tree-sitter` is mature and used in production by Graphify (25 grammars as core
   dependencies), proving the combination on Windows.
2. SQLite, TOML, hashing, JSON, and subprocess support are in the standard library.
3. Iteration speed matters more than raw throughput in Phases 1–5; correctness and breadth of
   language support dominate.
4. AI coding agents produce higher-quality Python for this kind of data pipeline, with better
   reviewability.
5. Performance can be improved incrementally: batching, indexing, process pools, and optional
   native accelerators behind interfaces.

### Trade-offs and mitigations

- **Startup time.** Mitigate with lazy imports and a small CLI entry point; measure in Phase 1.
- **Throughput.** Parse in processes if benchmarks justify it; write in one thread.
- **Distribution.** Use a per-user virtual environment and a native installer later (TD-11).
- **Type safety.** Pyright in basic mode from Phase 1, stricter for core modules over time.

### When to revisit

If cold-scan throughput on a 50,000-file fixture misses the provisional target by more than 2x
after batching and process-pool work, evaluate a Rust extraction core behind the same
`Extractor` interface. Do not rewrite the product for a local optimization.

**Status: Approved 2026-11-25. Implemented in the Batch 2 vertical slice.** `pyproject.toml`
requires Python 3.12+; the suite ran on CPython 3.13.14. Python 3.12 CI is not yet configured.

---

## 4. TD-02 — Parsing and extraction

### Options

| Approach | Accuracy | Language breadth | Speed | Failure behaviour | Complexity |
|---|---|---|---|---|---|
| tree-sitter | High for structure | Very broad | High | Error-tolerant, partial trees | Medium |
| Regular expressions | Low–medium | Per-language hacks | High | Silent misses | Low initially, high maintenance |
| Compiler APIs (per language) | Very high | Narrow, environment-heavy | Varies | Fails hard | Very high |
| Language Server Protocol | High | Depends on installed servers | Low–medium | Server lifecycle problems | High |
| SCIP indexes | High | Depends on indexers | High (read) | Requires external build step | Medium–high |
| Hybrid (tree-sitter + optional SCIP) | High | Broad + deep where available | High | Degrades gracefully | Medium |

### Recommendation

**tree-sitter as the primary structural parser**, with a small, pinned set of per-language wheels.
Start with Python, JavaScript, TypeScript/TSX, JSON, and Markdown. Add languages only with fixtures
and golden tests.

Design rules learned from upstream pain:

- Pin runtime and grammar versions; record a grammar fingerprint.
- Namespace parse caches by extractor version and grammar fingerprint.
- Treat parse errors as per-file diagnostics, never as scan failures.
- Do not rely on ambient module state; pass an explicit extraction context.
- Keep extractors small; Graphify's `extract.py` is 13,161 lines and its AST cache schema is at
  version 55 — evidence that monolithic extraction and cache coupling create long-term cost.

Optional later: SCIP ingestion for repositories that already produce precise indexes. It must be an
optional adapter, not a requirement.

**Status: Approved 2026-11-25. Python extraction implemented in Batch 2.** The package pins
`tree-sitter>=0.25,<0.26` and `tree-sitter-python>=0.25,<0.26`. JavaScript, TypeScript/TSX, JSON,
and Markdown remain planned.

---

## 5. TD-03 — Primary data store

### Options

| Option | ACID | Query power | Single file | Server needed | Graph traversal | 100 MiB fit | Operational risk |
|---|---|---|---|---|---|---|---|
| SQLite | Yes | SQL + recursive CTE + FTS5 | Yes | No | Good with indexes | Strong | Low |
| JSON + NetworkX | No | In-memory Python | Yes | No | Excellent in memory | Weak at scale | Medium |
| Neo4j | Yes | Cypher | No | Yes | Excellent | Poor | High |
| Kùzu | Yes | Cypher | Yes | No | Excellent | Good | Medium (young) |
| DuckDB | Yes | Analytical SQL | Yes | No | Limited (no native graph) | Good | Low–medium |
| LMDB / RocksDB | Yes | Key-value only | Yes | No | Manual | Strong | Medium–high |
| PostgreSQL | Yes | SQL | No | Yes | Extensions | Poor | High |

### Recommendation

**SQLite as the single authoritative store**, accessed through the standard library.

Reasons:

1. ACID transactions give crash safety for graph and memory updates.
2. Recursive CTEs cover bounded traversal; indexes on `(src_id, relation)` and `(dst_id, relation)`
   make reverse impact queries practical.
3. FTS5 provides search without a vector database.
4. One file simplifies backup, integrity checks, and the 100 MiB budget.
5. No server, no admin rights, no port, no background daemon.
6. Mature on Windows, including long-path handling via Python's path layer.

Evidence for the size concern: Graphify's worked example `rsl-siege-manager/graph.json` is
2,000.6 KiB for 1,886 nodes and 3,876 edges, about 1,086 bytes per node in pretty-printed JSON
(measured locally on the Phase 0 checkout). A normalised SQLite schema with integer keys and
indexes is substantially more compact per node and avoids duplicating evidence strings.

Mitigations for SQLite's weaknesses:

- Traversal is bounded (depth 1–6) and capped; no unbounded graph algorithms in SQL.
- Community detection and layout run in Python over a projected subgraph, not in SQL.
- FTS5 availability is verified at startup; fallback is indexed `LIKE` search with a recorded
  capability flag.
- WAL is checkpointed and counted against the budget.

Rejected: JSON + NetworkX as the authoritative store (memory-heavy, rewrite-on-save, weak crash
safety). Neo4j/PostgreSQL (server dependency, install weight, violates local-first simplicity).
Kùzu is promising but young; revisit only if SQLite traversal becomes a measured bottleneck.

**Status: Approved 2026-11-25. Implemented in Batch 2.** Schema version 1 uses nine tables,
forward-only migrations with SHA-256 checksums, foreign keys, WAL mode, integrity checks, and
transactions around full graph replacement. FTS5 is not used yet.

---

## 6. TD-04 — Memory store

### Options

| Option | Determinism | Provenance | Search | Storage | Dependency |
|---|---|---|---|---|---|
| SQLite tables + FTS5 | High | Native columns and joins | Good lexical | Compact | None (stdlib) |
| Markdown files + index | High | Front matter | Needs index | Compact | None |
| Vector database | Low–medium | External metadata | Semantic | Large | Heavy |
| Document DB (e.g. MongoDB) | Medium | Flexible | Good | Large | Server |
| Graph nodes only | Medium | Limited | Weak | Compact | Existing graph |

### Recommendation

**SQLite tables for memory + FTS5 for lexical search.** Markdown is an import/export format, not
the source of truth. No embeddings in v1.

Reasons:

- Memory needs lifecycle, supersession, evidence links, audit, and transactional updates. A
  document store or Markdown vault makes those invariants hard to enforce.
- Lexical search plus graph context is sufficient for project knowledge; semantic recall is an
  enhancement, not a requirement.
- A vector database would risk the 100 MiB cap and add a large dependency for uncertain benefit.

**Status: Needs approval.**

---

## 7. TD-05 — Desktop application shell

### Options

| Option | Install size | UI stack | Windows fit | Complexity | Offline |
|---|---|---|---|---|---|
| Browser-only local UI | Smallest | HTML/CSS/JS | Excellent | Low | Yes (file or loopback) |
| pywebview + WebView2 | Small | HTML/CSS/JS | Excellent (WebView2 present on Win 10/11) | Low–medium | Yes |
| PySide6 / Qt | Large (tens to >100 MB) | Qt widgets/QML | Good | Medium | Yes |
| Tauri | Small–medium | HTML/CSS/JS + Rust | Good | Medium–high (Rust sidecar packaging) | Yes |
| Electron | Very large | HTML/CSS/JS | Good | Low–medium | Yes |
| .NET MAUI / WPF | Medium | XAML | Excellent | Medium | Yes |

### Recommendation

Two stages:

1. **Phase 1–5:** no desktop shell. Ship a CLI and a standalone HTML export. Add an optional
   local dashboard served on loopback with an ephemeral port and a session token.
2. **Phase 6:** wrap the dashboard with **pywebview** using the system WebView2 runtime. Keep the
   browser path as a supported fallback.

Reasons: minimum install weight, reuse of the HTML/JS UI, Python-native integration, no Electron
runtime, no Rust toolchain requirement. Qt is heavier and duplicates the UI effort.

Revisit Tauri only if the dashboard needs capabilities WebView2 cannot provide or if distribution
requirements favor a single Rust binary.

**Status: Needs approval.**

---

## 8. TD-06 — Visualization renderer

### Options

| Option | Offline | Size | Determinism | Accessibility | Build effort |
|---|---|---|---|---|---|
| Custom Canvas 2D + SVG overlay | Yes | Small | Full control | Good with DOM overlay | Medium–high |
| vis-network (vendored) | Yes if vendored | ~700 KB minified | Layout physics can vary | Moderate | Low |
| Cytoscape.js (vendored) | Yes | ~400 KB+ | Good with fixed layout | Moderate | Low–medium |
| Sigma.js + graphology | Yes | Moderate | Good | Moderate | Medium |
| D3 (vendored) | Yes | Moderate | Good | Moderate | Medium |
| CDN-hosted library | **No** | Zero local | Varies | Varies | Low |

### Recommendation

**A ZENLO-owned renderer: Canvas 2D for edges and large node sets, with an SVG/DOM overlay for
focus, labels, and accessibility.** Python computes a deterministic layout and embeds positions,
so the browser does not run an unstable physics simulation on load.

Reasons:

- Offline guarantee is a product requirement, not a preference.
- Full control over size, styling, accessibility, and aggregation.
- Deterministic output is testable.
- Avoids vendoring a large third-party renderer before the product's needs are known.

Evidence of the gap: Graphify's `graphify/exporters/html.py` loads
`https://unpkg.com/vis-network@9.1.6/...`, `tree_html.py` loads `https://d3js.org/d3.v7.min.js`, and
`callflow_html.py` loads `https://cdn.jsdelivr.net/npm/mermaid@11/...`. Those outputs need the
internet on first open. ZENLO must not repeat that.

If a third-party renderer is later vendored, it must be license-compatible, embedded in the file,
and covered by an offline test. Custom code is preferred for the core view.

**Status: Approved 2026-11-25. Implemented in Batch 2.** The exporter writes one HTML file with an
embedded JSON payload, CSS, and Canvas 2D JavaScript. It has pan, zoom, fit, selection, a details
panel, adjacency links, and search. No CDN, font, image, or network asset is referenced; a
restrictive CSP is embedded.

---

## 9. TD-07 — Filesystem monitoring

### Options

| Option | Latency | CPU | Reliability | Dependency |
|---|---|---|---|---|
| watchdog (native events + polling fallback) | Low | Low | Good | `watchdog` (Apache-2.0) |
| Pure polling | Configurable | Moderate | Very high | None |
| Win32 `ReadDirectoryChangesW` | Low | Low | Good but platform-specific | None (ctypes) |
| Git hooks only | Depends on commits | Minimal | Misses uncommitted work | Git |

### Recommendation

**watchdog as the primary source, polling as fallback, startup reconciliation as the safety net,
and Git polling as an independent cross-check.** Debounce 500–2,000 ms (default 1,000 ms), coalesce
batches, and ignore `.zenlo/`.

A watcher alone is never trusted. Filesystem notifications can be lost (buffer overflow, network
drives, sleep/resume). Reconciliation by size + mtime + hash is mandatory.

**Status: Needs approval.**

---

## 10. TD-08 — Git integration

### Options

| Option | Dependency | Feature coverage | Windows | Complexity |
|---|---|---|---|---|
| `git` subprocess | Git installed | Full | Good | Low |
| pygit2 / libgit2 | Native library | High | Moderate | Medium |
| Dulwich (pure Python) | Python package | Good | Good | Medium |
| Manual `.git` parsing | None | Fragile | Good | High |

### Recommendation

**Subprocess adapter around the `git` executable**, optional and degradable. Use
`--porcelain=v2 -z` for status and `diff --name-status -z` for ranges. Never use a shell. Validate
all paths. If Git is absent, record `git_unavailable` and continue with filesystem-only changes.

This keeps ZENLO free of a native Git dependency and matches how developers already work.

**Status: Needs approval.**

---

## 11. TD-09 — AI provider integration

### Options

| Option | Lock-in | Provider coverage | Dependency weight | Testability |
|---|---|---|---|---|
| Provider-specific SDKs everywhere | High | Per SDK | Heavy | Hard |
| One SDK (e.g. OpenAI) for all | Medium | Compatible endpoints only | Moderate | Medium |
| ZENLO-owned HTTP abstraction | Low | Any HTTP provider | Minimal | High |
| Local-only (Ollama) | Low | Narrow | Minimal | High |

### Recommendation

**ZENLO-owned provider interface with thin HTTP adapters.**

- OpenAI-compatible first (covers Ollama, LM Studio, vLLM, OpenRouter, DeepSeek, and others).
- Anthropic and Gemini adapters next.
- A `null` provider that cleanly disables enrichment.
- Standard-library HTTP initially; add a client library only if streaming or retries justify it.
- Credentials from environment or OS credential storage; `keyring` optional.
- No SDK types in core; normalize requests/responses into ZENLO dataclasses.

Optional convenience: read provider configuration from an existing OpenCode config **only when the
user explicitly asks**, and never require OpenCode to be installed.

**Status: Needs approval.**

---

## 12. TD-10 — MCP server

### Options

| Option | Protocol fidelity | Dependency | Control | Risk |
|---|---|---|---|---|
| Official `mcp` Python SDK | High | Optional extra | Medium | API churn |
| Hand-rolled JSON-RPC over stdio | Exact subset | None | High | Maintenance |
| HTTP-only custom API | Low | None | High | Not agent-standard |

### Recommendation

**Official MCP SDK behind an optional extra (`zenlo[mcp]`), with a narrow adapter and pinned
protocol version.** Read-only tools by default. If the SDK's API becomes unstable, the adapter can
be replaced by a stdio JSON-RPC implementation without touching core.

Tools planned: `project_brief`, `search`, `node`, `neighbors`, `path`, `impact`, `memory_search`,
`memory_propose`, `status`, `refresh`. Resources: project brief, graph summary, decisions.

**Status: Needs approval.**

---

## 13. TD-11 — Packaging and installation

### Options

| Option | User experience | Size | Complexity | Update story |
|---|---|---|---|---|
| Wheel + venv (`uv`/pipx) | Developer-friendly | Small | Low | Updater manages venvs |
| PyInstaller one-folder | Good | Large | Medium | Replace folder |
| Nuitka standalone | Good | Large | Medium–high | Replace folder |
| Zipapp | Simple | Small | Low | Manual |
| MSI/MSIX installer | Best for non-developers | Medium | High | MSIX update or custom |

### Recommendation

- **Phases 1–5:** installable wheel, developed with `uv`, runnable via `zenlo` console script.
- **Phase 6:** per-user installer (no admin) using PyInstaller or Nuitka, with versioned app
  directories under `%LOCALAPPDATA%\Zenlo\app\<version>` and a `current` pointer.
- **Updater:** separate entry point, atomic switch, previous version retained (see
  `05_INDEPENDENCE_AND_EVOLUTION_STRATEGY.md`).
- **Project data:** never inside the installation directory.

Do not choose a packaging tool before Phase 6 benchmarks; both PyInstaller and Nuitka have
trade-offs with tree-sitter wheels and antivirus false positives on Windows.

**Status: Needs approval (direction), implementation deferred.**

---

## 14. TD-12 — Configuration format

| Option | Human readability | Comments | Stdlib read | Stdlib write | Risk |
|---|---|---|---|---|---|
| TOML | High | Yes | `tomllib` (3.11+) | No | Low |
| JSON | Medium | No | Yes | Yes | Medium (comments, trailing commas) |
| YAML | High | Yes | No | No | High (parser ambiguity, security history) |
| INI | Medium | Yes | Yes | Yes | Low but limited types |

### Recommendation

**TOML for human-authored configuration**, with a tiny writer or the `tomli-w` dependency (MIT).
JSON is used for machine exports and protocol payloads, never for user configuration. YAML is
avoided in core; it may appear only in optional import adapters with safe loading.

**Status: Approved 2026-11-25. Implemented in Batch 2 without a dependency.** ZENLO reads TOML with
`tomllib` and writes a small deterministic document to `.zenlo/zenlo.toml`. A project file may
lower the cap but never raise it above 100 MiB.

---

## 15. TD-13 — Test and quality tooling

Recommended, low controversy:

- `pytest` for unit, integration, and golden tests.
- `pytest-cov` for coverage reporting.
- `hypothesis` for invariants (budget never exceeded, ID idempotence, traversal termination).
- `ruff` for lint and format.
- `pyright` for type checking.
- `pytest-benchmark` or a small in-house timer harness for performance baselines.
- Playwright (optional, Phase 1 visualization tests) only if a headless browser is acceptable as a
  dev dependency; otherwise use static assertions plus a manual offline checklist.

CI matrix must include Windows and Linux, Python 3.12 and 3.13. Graphify's CI runs only on
`ubuntu-latest` (observed in all workflows at the studied commit), which is a gap ZENLO must not
repeat given its Windows-first requirement.

**Status: Recommended.**

---

## 16. TD-14 — ZENLO license

| Option | Patent grant | Copyleft | Business use | Compatibility with Apache-2.0 code | Complexity |
|---|---|---|---|---|---|
| Apache-2.0 | Yes | No | Yes | Yes | Low |
| MIT | No explicit | No | Yes | Yes (one-way) | Lowest |
| BSD-3-Clause | No explicit | No | Yes | Yes | Low |
| AGPL-3.0 | Yes | Strong | Restrictive | Limited | High |
| Proprietary | N/A | N/A | Yes | Case-by-case | Legal work |

### Recommendation

**Apache-2.0** for ZENLO. It provides an explicit patent grant, permits commercial use, is
compatible with any future Apache-2.0-derived component, and matches the upstream license, which
simplifies attribution if a small adapted component is ever vendored. MIT is a reasonable
alternative if simplicity is preferred, but it lacks the patent grant.

This choice does not grant permission to copy Graphify code; it only removes a licensing conflict
if a documented, isolated adaptation is approved.

**Status: Needs approval. No LICENSE file exists until approved.**

---

## 17. TD-15 — Python minimum version

| Version | Availability | Performance | Libraries | Notes |
|---|---|---|---|---|
| 3.11 | Broad | Good | Broad | `tomllib`, but older typing |
| 3.12 | Broad on Windows | Better | Broad | Recommended floor |
| 3.13 | Current local | Better | Mostly broad | Free-threaded build not used |
| 3.14 | Newer | Newer | Narrower | Too new for a foundation |

### Recommendation

**Python 3.12 minimum; support 3.12 and 3.13 in CI.** The local machine has 3.13.14. Avoid
3.13-only syntax so users on 3.12 are not excluded. Do not use the free-threaded build.

**Status: Approved 2026-11-25. Implemented in Batch 2.** `pyproject.toml` declares
`requires-python = ">=3.12"`. The recorded Batch 2 run used 3.13.14; a 3.12 run remains to be
executed.

---

## 18. TD-16 — Identifier strategy

| Option | Readability | Stability | Collision handling | Agent usefulness |
|---|---|---|---|---|
| Integer only | Low | High | N/A | Poor |
| UUID only | Low | High | N/A | Poor |
| Readable path/qualified name | High | Medium (renames) | Needs salting | High |
| Readable + content hash suffix | High | High | Good | Good |
| Hash only | Low | High | Good | Poor |

### Recommendation

Readable public IDs for files and symbols, with deterministic collision salting, plus integer
primary keys internally.

Batch 2 implements these exact forms:

- File: `file:<normalized-relative-path>`
- Symbol: `sym:<relative-path>#<qualified-name>`, with `#2`, `#3`, ... on duplicate qualified names
- Module: `module:<dotted-name>`
- Memory and commit IDs remain planned.

Renames preserve identity through the change journal (old path → new path) rather than through
content hashing alone, because imports refer to paths. The rename journal is Phase 3 work.

**Status: Approved 2026-11-25. Implemented in Batch 2.** The refinement is recorded as D-036.

---

## 19. TD-17 — Coverage defaults for large repositories

| Coverage | Nodes stored | Storage fit | Query fidelity | When |
|---|---|---|---|---|
| `full` | Files, modules, symbols, relations | Best under ~20k files | Highest | Default for normal projects |
| `directory` | Files and modules only | Strong to ~100k files | Architecture-level | Large monorepos |
| `summary` | Packages/top-level components | Strong at any size | High-level | Very large or storage-constrained |

### Recommendation

Tiered defaults, measured and adjustable:

- `full` up to 20,000 indexed files.
- `directory` from 20,000 to 100,000.
- `summary` above 100,000, or whenever the projected size would exceed 80% of the cap.

Thresholds are provisional and must be validated with the Phase 1 storage benchmark. The user can
override with an explicit warning about the cap.

**Status: Needs approval (thresholds).**

---

## 20. TD-18 — Embeddings and vector search

| Option | Semantic recall | Storage | Determinism | Dependency | Fit with cap |
|---|---|---|---|---|---|
| No embeddings (FTS + graph) | Moderate | Small | High | None | Excellent |
| Local embedding model | High | Large | Medium | Model runtime | Poor |
| Hosted embeddings | High | Large | Low | Network + key | Poor |
| Optional embeddings, opt-in | High when enabled | Large | Medium | Optional | Conditional |

### Recommendation

**No embeddings in v1.** Use FTS5, symbol resolution, graph traversal, and curated memory. Revisit
only with an approved design that proves it fits the 100 MiB cap and does not make AI mandatory.

**Status: Needs approval.**

---

## 21. TD-19 — Application data location

- Project data: `<project>/.zenlo/` (authoritative, capped).
- Application data: `%LOCALAPPDATA%\Zenlo\`
  - `registry.db` — known projects, preferences, schema version
  - `logs/` — application logs (bounded)
  - `updates/` — downloaded and staged versions
  - `app/<version>/` — installed versions
  - `evolution/` — upstream staging, inventories, proposals
  - `backups/` — pre-migration app-level backups
- No roaming profile storage: data is machine-specific and can be large.
- No project knowledge in `%APPDATA%` or the registry.

**Status: Recommended.**

---

## 22. TD-20 — Update trust model

| Stage | Minimum | Later |
|---|---|---|
| Transport | HTTPS | HTTPS |
| Integrity | SHA-256 of every artifact | SHA-256 + signed manifest |
| Authenticity | Publisher-controlled HTTPS | Ed25519 signature, public key pinned in the installer |
| Rollback | Keep previous version | Keep N versions + health checks |
| Migration | Pre-migration backup, forward-only | Same, with automated restore test |

### Recommendation

Start with HTTPS + SHA-256 + atomic version switch; add signed manifests before any public release.
Do not claim signature verification until it is implemented and tested.

**Status: Needs approval.**

---

## 23. Recommended stack (summary)

| Concern | Choice |
|---|---|
| Language | Python 3.12+ |
| Parsing | tree-sitter (pinned per-language wheels) |
| Storage | SQLite (stdlib `sqlite3`) + FTS5 |
| Graph traversal | SQL recursive CTEs + bounded Python algorithms |
| Config | TOML |
| CLI | `argparse` or `typer` (decide in Phase 1; prefer stdlib initially) |
| Filesystem watch | watchdog + polling fallback |
| Git | `git` subprocess |
| AI | ZENLO-owned provider interface over HTTP |
| MCP | Optional official SDK adapter |
| Visualization | Custom Canvas 2D + SVG/DOM overlay, embedded JSON, no network |
| Desktop | Browser-first; pywebview in Phase 6 |
| Tests | pytest, Hypothesis, pytest-cov |
| Quality | Ruff, Pyright |
| Dev environment | `uv` (or venv + pip) with a lock file |
| Packaging | Wheel now; per-user native installer later |
| License | Apache-2.0 (pending approval) |

Minimal runtime dependency target for Phase 1:

- `tree-sitter` + selected grammars
- `watchdog` (only when watch mode is used; can be an extra)
- Everything else from the standard library

Optional extras: `zenlo[mcp]`, `zenlo[watch]`, `zenlo[desktop]`, `zenlo[dev]`.

---

## 24. Dependency policy

1. Every dependency needs a recorded reason, license, version range, and owner.
2. Allowed licenses: MIT, BSD-2/3, Apache-2.0, PSF, ISC. Copyleft (GPL/AGPL/LGPL) is prohibited in
   core unless a specific legal review approves it.
3. Pin a lower bound and a tested upper bound; commit a lock file.
4. Prefer the standard library when the difference is small.
5. No dependency may perform network access on a default path.
6. No dependency may bundle a model or a browser engine in the core install.
7. Transitive licenses are scanned in CI before release.

---

## 25. Decisions requiring approval (consolidated)

| ID | Question | Recommendation | Impact if deferred |
|---|---|---|---|
| TD-01 | Python core? | Yes, 3.12+ | Approved; implemented in Batch 2 |
| TD-02 | tree-sitter? | Yes, pinned | Approved; Python implemented in Batch 2 |
| TD-03 | SQLite authoritative? | Yes | Approved; implemented in Batch 2 |
| TD-04 | Memory in SQLite + FTS5? | Yes | Blocks Phase 2 |
| TD-05 | pywebview later? | Yes | Blocks only Phase 6 |
| TD-06 | Custom offline renderer? | Yes | Approved; implemented in Batch 2 |
| TD-07 | watchdog + reconciliation? | Yes | Blocks Phase 3 |
| TD-08 | Git via subprocess? | Yes | Blocks Phase 3 Git awareness |
| TD-09 | Own provider abstraction? | Yes | Blocks Phase 4 |
| TD-10 | Official MCP SDK adapter? | Yes | Blocks Phase 5 |
| TD-11 | Wheel first, installer later? | Yes | Blocks release planning |
| TD-12 | TOML config? | Yes | Approved; implemented in Batch 2 |
| TD-13 | pytest/Hypothesis/Ruff/Pyright? | Yes | Low risk; pytest/Ruff/Pyright adopted, Hypothesis pending |
| TD-14 | Apache-2.0 license? | Yes | Blocks public release |
| TD-15 | Python 3.12 floor? | Yes | Approved; 3.13 run recorded, 3.12 pending |
| TD-16 | Readable IDs + integer PKs? | Yes | Approved; implemented in Batch 2 |
| TD-17 | Tiered coverage thresholds? | Yes | Blocks large-repo behaviour |
| TD-18 | No embeddings in v1? | Yes | Simplifies Phases 1–4 |
| TD-19 | `%LOCALAPPDATA%\Zenlo`? | Yes | Low risk |
| TD-20 | Hash-first update trust? | Yes | Blocks Phase 7 |

The Phase 1 blocking set (TD-01, TD-02, TD-03, TD-12, TD-15, TD-16) plus TD-06 was approved on
2026-11-25 and implemented for Python in the Batch 2 vertical slice. TD-04 (memory store) is
required before Phase 2, not before Phase 1. Remaining unapproved items must not be assumed.
