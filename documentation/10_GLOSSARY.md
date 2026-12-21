# 10 — Glossary

| Field | Value |
|---|---|
| Document | Canonical terminology |
| Status | Binding vocabulary for all ZENLO documents and code |
| Version | 1.0 (2026-11-25) |

> If a document and this glossary disagree, fix the document. Consistent language prevents
> architectural drift.

---

## 1. Product and project terms

| Term | Definition |
|---|---|
| **ZENLO** | The independent, local-first project-intelligence application described by this repository. Always uppercase. |
| **Managed project** | A software project that has a `.zenlo/` directory and is known to ZENLO. |
| **Project root** | The top-level directory of a managed project; all paths are resolved and confined relative to it. |
| **Project data** | Everything ZENLO generates for one project under `<project>/.zenlo/`. Capped at 100 MiB. |
| **Application data** | ZENLO's own data under `%LOCALAPPDATA%\Zenlo\`: registry, logs, updates, evolution staging. Not counted against project data. |
| **Project profile** | Metadata about a managed project: root, name, languages, coverage, timestamps, schema version. |
| **Self-analysis** | Using ZENLO to analyse ZENLO's own repository. Read-only with respect to source code. |
| **Host integration** | An optional adapter to another application (OpenCode, MCP client). Never mandatory. |

---

## 2. Graph terms

| Term | Definition |
|---|---|
| **Neural graph** | ZENLO's persistent graph of project structure and relationships. A directed, typed property graph stored in SQLite. |
| **Node** | A graph entity: project, directory, file, module, namespace, class, interface, function, method, constant, table, endpoint, config key, document, section, decision, requirement, task, issue, or concept. |
| **Edge** | A directed relationship between two nodes. |
| **Relation** | The typed meaning of an edge, e.g. `calls`, `imports`, `inherits`, `documents`, `rationale_for`. |
| **Containment edge** | An edge expressing hierarchy, primarily `contains` (directory → file, file → symbol, class → method). |
| **Reference edge** | An edge expressing use, e.g. `calls`, `references`, `imports`. |
| **Semantic edge** | An edge expressing meaning, e.g. `documents`, `explains`, `rationale_for`, `satisfies`. |
| **Stub node** | A node representing an external or unresolved target (for example, a third-party import). It preserves the relationship without inventing a definition. |
| **Tombstone** | A soft-deleted record retaining identity and history. |
| **Traversal** | Walking edges from seed nodes with a direction, relation filter, depth limit, and result cap. |
| **Impact analysis** | Reverse traversal from a changed node to find potentially affected components, with evidence. |
| **God node** | Informal term for a highly connected node (architectural hub). Used only in analysis output, not as a schema kind. |

---

## 3. Provenance and trust

| Term | Definition |
|---|---|
| **Provenance** | The record of where knowledge came from and how it was produced. |
| **Origin** | One of `extracted`, `declared`, `inferred`, `imported`. |
| **Extracted** | Determined deterministically from source code or verified project data (AST facts, imports, hashes, Git metadata). |
| **Declared** | Explicitly authored by a human (a requirement, decision, rule, or note). Confidence defaults to 1.0. |
| **Inferred** | Produced by AI or heuristic analysis. Never treated as fact until verified. |
| **Imported** | Brought in from an external source or file, with its original provenance preserved. |
| **Verification** | A separate state: `unverified`, `verified`, or `rejected`. Origin never changes when verification changes. |
| **Verified** | A human has reviewed and accepted the claim. Recorded with actor and timestamp. |
| **Confidence** | A 0.0–1.0 value. `extracted` and `declared` default to 1.0; `inferred` must be below 1.0 and is calibrated, not decorative. |
| **Evidence** | A concrete reference supporting a claim: file + line span + hash, node public ID, commit SHA, URL, or a quoted human statement with author and time. |
| **Ambiguous** | A state where resolution cannot choose safely. ZENLO fails closed and records the ambiguity; it does not guess. |

**Rule:** origin and verification are independent. Never write "verified" as an origin. Never
silently promote `inferred` to `extracted` or `declared`.

---

## 4. Memory terms

| Term | Definition |
|---|---|
| **Project memory** | Durable, project-specific knowledge stored by the Memory Engine. |
| **Memory item** | One record of project knowledge: requirement, decision, business rule, constraint, known issue, task, explanation, glossary term, milestone, or note. |
| **Memory state** | `proposed`, `active`, `deprecated`, `superseded`, or `rejected`. |
| **Proposed** | Suggested but not accepted. The only state AI-created items may enter. |
| **Active** | Accepted as current project knowledge. |
| **Deprecated** | No longer current but retained for history. |
| **Superseded** | Replaced by a newer item; the chain remains visible. |
| **Rejected** | Considered and declined; retained to prevent repeat proposals. |
| **Supersession** | The explicit replacement of one memory item by another, recorded on both sides. |
| **Contradiction flag** | A review marker when active items conflict. Never auto-resolved. |
| **Project brief** | A deterministic Markdown summary of purpose, architecture, decisions, constraints, issues, tasks, and recent changes, with citations. |
| **Audit trail** | The recorded history of memory changes: actor, action, before/after hash, timestamp, reason. |

---

## 5. Indexing and change terms

| Term | Definition |
|---|---|
| **Scan** | A full structural pass over the project: discovery, classification, hashing, parsing, resolution, persistence. |
| **Refresh** | An incremental pass triggered by changes. Updates only affected files and dependents. |
| **Reconciliation** | Comparing stored state with the filesystem (and Git) to detect changes made while ZENLO was not running. |
| **Watch mode** | A continuous process that observes changes and schedules refreshes. |
| **Debounce** | Waiting for a quiet period after events before processing a batch. |
| **Coalescing** | Merging multiple events for the same path or batch into one unit of work. |
| **Change batch** | A deduplicated set of changes processed in one refresh. |
| **Change journal** | A bounded record of what changed, what was reprocessed, duration, and errors. |
| **Content hash** | SHA-256 of file bytes, used for identity comparison and cache keys. |
| **Fast path** | Using size + mtime to skip hashing when a file is confidently unchanged. |
| **Mtime granularity guard** | A conservative rule that hashes files when the filesystem clock is too coarse to trust. |
| **Parse cache** | Stored extraction results keyed by content hash and extractor versions. |
| **Coverage mode** | The depth of indexing: `full`, `directory`, or `summary`. |
| **Full coverage** | Files plus symbols and relationships. |
| **Directory coverage** | Files and directories, without per-symbol nodes. |
| **Summary coverage** | Top-level packages/components only, for very large repositories. |
| **Fact diff** | The difference between the previous and current extracted facts for a file. |
| **Dependency invalidation** | Marking resolution results stale when an imported file's exported symbols change. |
| **Rename preservation** | Keeping a node's identity when a file or symbol is renamed. |

---

## 6. Storage terms

| Term | Definition |
|---|---|
| **Storage budget** | The hard cap and its allocation across categories. |
| **Hard cap** | 100 MiB (104,857,600 bytes) of project data. Never exceeded. |
| **Safety reserve** | 2 MiB held back to absorb accounting and filesystem overhead. |
| **Reservation** | A temporary claim on bytes before a write. |
| **Settle** | Replacing a reservation's estimate with the measured size. |
| **Ledger** | The table tracking reservations and usage by category. |
| **Eviction** | Removing disposable or regenerable data to make room. |
| **Authoritative data** | Data that cannot be regenerated: graph facts, memory, decisions, schema metadata. |
| **Derived data** | Data produced from authoritative data and rebuildable: FTS indexes, statistics. |
| **Regenerable data** | Data that can be recreated cheaply: parse cache, HTML exports, briefs. |
| **Disposable data** | Data safe to delete at any time: temp files, old logs. |
| **Integrity check** | SQLite `quick_check` or `integrity_check`, plus foreign-key and orphan checks. |
| **Backup** | A verified copy of authoritative data, bounded and restorable. |
| **Migration** | A forward-only, checksummed schema change with a pre-migration backup. |

---

## 7. Intelligence terms

| Term | Definition |
|---|---|
| **Structural analysis** | Deterministic analysis of code structure without AI. |
| **Semantic enrichment** | Optional AI-assisted analysis of meaning, intent, docs, and ambiguous relationships. |
| **Provider** | An adapter to an AI service or local model runtime through a ZENLO-owned interface. |
| **Null provider** | A provider that performs no enrichment and keeps every core feature working. |
| **Consent gate** | The explicit confirmation that shows what will be sent, to which provider, and at what estimated cost. |
| **Redaction** | Removing or masking secrets before storage, logging, export, or egress. |
| **Token accounting** | Recording input/output tokens and estimated cost per request and per project. |
| **Inference proposal** | A proposed graph or memory addition produced by semantic analysis, stored as inferred/unverified. |
| **Parity** | Capability comparison between a native replacement and the behaviour it replaces. |

---

## 8. Evolution and update terms

| Term | Definition |
|---|---|
| **Upstream source** | An external project studied for improvement, initially Graphify. |
| **Evolution inventory** | A structured record of an upstream source: files, licenses, dependencies, size, tests. |
| **Capability matrix** | ZENLO's own list of capabilities, target phases, and measurements. |
| **Evolution proposal** | A reviewed document describing an opportunity, options, license, risk, tests, and rollback. |
| **Sandbox trial** | An isolated worktree and environment used to test a proposal. |
| **Adoption** | An approved change, implemented through the normal workflow with provenance and rollback. |
| **Vendored component** | Adapted upstream code kept in `src/zenlo/vendor/` with license, attribution, adapter, tests, and a removal plan. |
| **Independence** | The ability to operate with no Graphify, OpenCode, or Ollama runtime, build, or conceptual dependency. |
| **Updater** | A separate component that verifies, stages, switches, health-checks, and rolls back application versions. |
| **Health check** | A post-install verification that the new version imports, starts, and can read compatible data. |
| **Repair mode** | Reinstalling application files without touching project knowledge. |

---

## 9. Interface and protocol terms

| Term | Definition |
|---|---|
| **CLI** | The `zenlo` command-line interface. |
| **MCP** | Model Context Protocol, used to expose ZENLO tools and resources to agents. |
| **Tool** | An MCP action with a typed input schema. Read-only by default. |
| **Resource** | An MCP-readable document, such as the project brief or decisions. |
| **Protocol version** | The version of the MCP/tool contract, independent of the app version. |
| **Schema version** | The database schema version, independent of the app version. |
| **Snapshot** | A read-only projection of graph/memory used for export or rendering. |
| **Artifact** | A generated file registered with size, hash, class, and generator version. |

---

## 10. Terminology rules

1. Write **ZENLO**, never "Zenlo" or "Project JARVIS".
2. Say **scan** for a full pass and **refresh** for incremental work. Do not use "update" for both.
3. Say **inferred**, not "AI-generated", when describing provenance.
4. Say **verified** only for the verification state, never as an origin.
5. Say **project data** for `.zenlo/`, and **application data** for `%LOCALAPPDATA%\Zenlo\`.
6. Say **offline** only when no network is required. "Cached" is not the same as offline.
7. Say **independent** only when the independence tests pass. Otherwise say "native implementation
   in progress".
8. Say **implemented** only when code exists and tests pass.
9. Say **measured** only when a command, machine, and date are recorded.
10. Say **parity** only when a comparison was actually run.
