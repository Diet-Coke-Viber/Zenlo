# 07 — Development Roadmap

| Field | Value |
|---|---|
| Document | Phased development roadmap |
| Status | Phase 0 delivered; Phase 1 partially implemented by the Batch 2 vertical slice; remaining Phase 1 work and Phases 2–8 planned |
| Version | 1.1 (2026-11-25) |
| Related | `01_MASTER_PRODUCT_SPECIFICATION.md`, `05_INDEPENDENCE_AND_EVOLUTION_STRATEGY.md`, `09_TESTING_STRATEGY.md` |

> A phase is complete only when its acceptance criteria have been executed and recorded in
> `development/PHASE_STATUS.md`. Code existing is not completion. Documentation describing a feature
> is not completion.

---

## 1. Phase model

| Phase | Name | Primary outcome | Independence milestone |
|---|---|---|---|
| 0 | Research and technical foundation | Decisions, architecture, research, rules | I0 |
| 1 | Neural Engine and first project mindmap | Native scan, graph, offline map | I1 |
| 2 | Persistent Memory | Durable project knowledge with provenance | I2 (start) |
| 3 | Continuous Awareness and Change Intelligence | Live incremental refresh and impact | I2 (complete) |
| 4 | Independent Semantic Intelligence | Optional AI enrichment, provider-independent | I3 (start) |
| 5 | OpenCode, MCP, and agent integration | Agent access without lock-in | I3 (complete) |
| 6 | Desktop Dashboard and project management | Usable application for multiple projects | I4 (start) |
| 7 | Evolution Engine and independent updater | Controlled improvement and safe updates | I4 (in progress) |
| 8 | Native breadth and full independence | Coverage, parity, independence audit | I4 (complete) |

Phase gates are strict: do not start a phase whose dependencies are unmet. Small preparatory spikes
are allowed only if they do not ship and are recorded.

---

## 2. Phase 0 — Research and technical foundation

**Status:** Delivered 2026-11-25; awaiting product-owner review of the decisions listed in
`03_TECHNICAL_DECISIONS.md`.

### Purpose

Establish an evidence-based foundation so later batches do not improvise architecture, licensing, or
storage policy.

### Scope

- Inspect the environment.
- Clone and study Graphify at a recorded commit.
- Document findings, limitations, and licensing.
- Define the product, architecture, storage model, engineering rules, testing strategy, and roadmap.
- Record decisions and open questions.
- Create no application implementation.

### Dependencies

None.

### Deliverables

- `README.md`, `AGENTS.md`, `.gitignore`.
- Twelve documentation files (`documentation/01`–`11`, plus index).
- `development/CHANGELOG.md`, `DECISION_LOG.md`, `PHASE_STATUS.md`.
- Research snapshot and notes under `research/graphify/`.
- Read-only verification script.
- Test-folder charter.

### Acceptance criteria

- [x] Every required file exists and is substantive, not a stub.
- [x] Graphify findings cite the studied commit and actual file paths.
- [x] No fabricated measurements; upstream claims are attributed.
- [x] Architecture, storage, and independence documents are internally consistent.
- [x] Decisions are classified as accepted (user constraints), proposed, or rejected.
- [x] No runtime dependency on Graphify, OpenCode, or Ollama is introduced.
- [x] No application implementation is present.
- [x] Verification script passes.
- [ ] The product owner reviews the open decisions.

### Testing

- Document consistency check (script).
- Required-file check.
- Forbidden-name check ("Project JARVIS").
- Staging-boundary check.
- Manual review of cross-references.

### Risks

- Research depth vs time.
- Over-specifying before implementation feedback.
- Ambiguity in licensing.
- Decisions left unapproved, blocking Phase 1.

### Must not be implemented in Phase 0

- CLI commands, database schema, parser code, watcher, AI calls, MCP server, desktop UI.
- Any Graphify installation or packaging.

---

## 3. Phase 1 — Neural Engine and first project mindmap

### Purpose

Prove the core value with a deterministic, offline pipeline: scan a real project, build a graph,
query it, and explore it visually.

### Batch 2 status (2026-11-25)

**Implemented:** project initialization, storage manager, schema v1, budget enforcement, Python
discovery/ignore rules/hashing, Python tree-sitter extraction, import and containment resolution,
full-snapshot graph persistence, typed queries, bounded traversal, CLI (`init`, `scan`, `status`,
`export`, `query`), standalone offline HTML, deterministic output, and a 139-test suite.

**Not implemented in Batch 2:** JavaScript/TypeScript/TSX/JSON/Markdown extractors, call and
inheritance edges, `query path`, `open`, graph filters, incremental refresh, multi-language golden
fixtures, a 3.12/Linux CI run, and a formal performance report. These remain Phase 1 work.

### Scope

- Project initialization and storage manager foundation.
- SQLite schema, migrations, budget enforcement.
- Discovery, ignore rules, language detection, hashing.
- tree-sitter extractors for Python, JavaScript, TypeScript/TSX, JSON, Markdown.
- Symbol resolution (same-file, imports, project-unique; fail-closed).
- Graph persistence, traversal, search, statistics.
- CLI: `init`, `scan`, `query`, `node`, `neighbors`, `path`, `open`, `status`, `storage`.
- Standalone offline HTML visualization.
- Deterministic graph export.
- Baseline performance and storage measurements.

### Dependencies

- Phase 0 complete.
- Approval of TD-01, TD-02, TD-03, TD-12, TD-15, TD-16 (at minimum). **Approved 2026-11-25.**
- TD-06 approved for the visualization deliverable. **Approved 2026-11-25.**

### Required components

- `foundation/` (config, errors, IDs, hashing, paths, atomic I/O, migrations).
- `core/storage_manager/`.
- `core/indexing_engine/` + extractor adapters.
- `core/graph_engine/`.
- `visualization/`.
- `cli/`.

### Deliverables

- Runnable CLI and package skeleton.
- Database schema v1 with migration runner.
- Extractor registry with five languages and fixtures.
- Graph query API and CLI.
- Single-file HTML map with pan, zoom, search, filter, details, neighbors.
- Determinism test and offline test.
- Initial benchmark report with machine details.
- Updated docs, changelog, decision log, phase status.

Batch 2 delivered the package skeleton, schema v1, Python extractor, query API, offline map,
determinism/offline tests, and the documentation updates. The five-language registry, `path`
query, filters, and a formal benchmark report remain outstanding.

### Acceptance criteria

- `zenlo init` creates a valid `.zenlo/` and refuses to overwrite.
- `zenlo scan` indexes a fixture project and ZENLO's own repository without AI or network.
- Graph contains files, classes/functions (where applicable), imports, and calls with evidence.
- Two consecutive scans produce identical graph exports excluding timestamps.
- `zenlo query`, `node`, `neighbors`, and `path` return correct results on labelled fixtures.
- `zenlo open` produces one HTML file with zero external URLs; it renders with networking disabled.
- `.zenlo/` stays under 100 MiB on every fixture; the cap invariant test passes.
- A parse failure in one file does not abort the scan.
- Online/offline: the entire suite passes with the network blocked.
- Windows tests pass, including a long path and a Unicode path.
- Measured scan, query, and render results are recorded.

Batch 2 satisfies these criteria for the Python fixture slice; see
`development/BATCH_2_COMPLETION_REPORT.md`. Phase 1 as a whole is not accepted until the missing
languages, `path`/`open`, and cross-platform runs are executed. The HTML test verifies zero external
URLs statically; it does not open the file in a browser with networking disabled. That manual check
remains outstanding.

### Testing

Unit, property-based, golden fixtures, integration, offline, storage, determinism, Windows-specific,
and baseline performance (see `09_TESTING_STRATEGY.md`).

### Risks

- tree-sitter grammar wheel availability on Windows/Python 3.12–3.13.
- SQLite traversal performance at depth 3.
- HTML renderer scope creep.
- Resolution accuracy causing noisy graphs.
- Storage estimates being wrong.

### Must not be implemented in Phase 1

- Filesystem watcher or Git integration.
- Persistent memory UI or lifecycle.
- AI providers or semantic analysis.
- MCP server or OpenCode integration.
- Desktop shell.
- Additional languages beyond the five, unless required for ZENLO self-analysis.

---

## 4. Phase 2 — Persistent Memory

### Purpose

Make project knowledge durable, explainable, and useful to humans and agents, independent of code
re-indexing.

### Scope

- Memory schema: items, evidence, tags, lifecycle, supersession.
- Memory service and CLI: add, update, transition, link, search, list.
- Verification workflow and audit trail.
- FTS5 search.
- Deterministic project brief generation.
- Markdown import/export with front matter.
- Contradiction flags.
- Storage integration and caps.

### Dependencies

- Phase 1 complete.
- Approval of TD-04.

### Deliverables

- Memory tables and migration.
- CLI commands: `memory add`, `memory list`, `memory show`, `memory link`, `memory verify`,
  `memory deprecate`, `memory supersede`, `memory search`, `memory export`, `memory import`.
- `zenlo brief` generating `exports/BRIEF.md`.
- Round-trip Markdown tests.
- Provenance invariant tests.
- Documentation updates.

### Acceptance criteria

- A decision can be created, linked to a file and a symbol, verified, and retrieved with evidence.
- An inferred item is forced to `proposed`/`unverified`; it cannot become active without a human
  action recorded in the audit.
- Supersession preserves the old item and shows the chain.
- The brief is deterministic, cites evidence, and includes freshness and coverage.
- Memory survives a full reindex and a graph rebuild.
- Markdown export/import round-trips without data loss.
- Memory search works offline without embeddings.
- Storage remains under the cap with 1,000 memory items on a small fixture.
- Contradictory active items are flagged, not auto-resolved.

### Testing

Lifecycle state-machine tests, provenance invariants, round-trip, FTS, storage, determinism,
contradiction detection, and isolation between projects.

### Risks

- Memory schema churn.
- Users expecting AI to write knowledge automatically.
- Brief quality and length.
- Provenance being bypassed by convenience APIs.

### Must not be implemented in Phase 2

- AI-generated memory proposals.
- Impact analysis.
- Agent integrations.
- Memory sync or sharing.

---

## 5. Phase 3 — Continuous Awareness and Change Intelligence

### Purpose

Keep the graph current without full rescans, and answer "what does this change affect?"

### Scope

- Filesystem watcher with debounce and batching.
- Git adapter: HEAD, status, diff, rename detection.
- Startup reconciliation and manifest.
- Transactional incremental refresh.
- Tombstones, rename preservation, dependency invalidation.
- Impact intelligence and reports.
- Change journal, diagnostics, storage dashboard CLI.
- Recovery tests.

### Dependencies

- Phase 1 complete; Phase 2 recommended for decision-aware impact.
- Approval of TD-07, TD-08.

### Deliverables

- `zenlo watch`, `zenlo refresh`, `zenlo impact`, `zenlo changes`, `zenlo diagnostics`.
- Git adapter with graceful degradation.
- Incremental refresh engine.
- Impact report generator.
- Crash and recovery test suite.
- Measured refresh latency report.

### Acceptance criteria

- Saving one file triggers an incremental refresh; the journal shows only that file and dependents.
- No full rescan occurs on save (verified by file-read instrumentation).
- A rename preserves node identity and updates edges.
- Changes made while ZENLO was stopped are detected on next open.
- A kill during refresh leaves a valid database and no partial batch.
- Git absent: filesystem changes still work and the capability is reported.
- Impact output includes depth, relation, and evidence site; truncation is disclosed.
- Watch mode ignores `.zenlo/` and does not loop on its own writes.
- Refresh latency meets the provisional target or the deviation is recorded with a plan.

### Testing

Change fixtures, rename/case-only rename, Git repo fixtures, crash injection, watcher storm/coalescing,
impact labelled sets, storage accounting, long-running watch stability.

### Risks

- Cross-platform watcher behavior.
- Git edge cases (detached HEAD, worktrees, submodules).
- Re-resolution fan-out.
- False deletions.
- WAL growth during bursts.

### Must not be implemented in Phase 3

- Semantic enrichment.
- MCP/agent integration.
- Desktop UI.
- Automatic code fixes based on impact.

---

## 6. Phase 4 — Independent Semantic Intelligence

### Purpose

Add optional understanding of intent, docs, and ambiguous relationships without making AI mandatory
or creating vendor lock-in.

### Scope

- Provider protocol and registry.
- OpenAI-compatible, Anthropic, Gemini, and null adapters.
- Consent and scope UI/CLI.
- Redaction and egress logging.
- Response schema validation.
- Inference proposal pipeline into graph and memory.
- Caching and token/cost accounting.
- Prompt-injection defenses.

### Dependencies

- Phases 1–2 complete; Phase 3 recommended.
- Approval of TD-09.

### Deliverables

- `zenlo providers list|test`, `zenlo enrich`, `zenlo enrich --dry-run`.
- Provider contract test suite with recorded fixtures (no live network in CI).
- Redaction tests.
- Inference proposal records with `origin=inferred`.
- Cost report.
- Documentation and threat-model updates.

### Acceptance criteria

- With no provider, every core command works and explains what is unavailable.
- No content leaves the machine without an explicit, scoped confirmation.
- Secrets are redacted in tests covering common credential formats.
- Inferred output is stored as proposed/unverified and never auto-promoted.
- A repeated request hits the cache and does not call the provider.
- Provider failure degrades gracefully and does not corrupt the graph.
- Token/cost accounting is recorded per request.
- Prompt injection in repository content cannot cause tool execution or data exfiltration.
- Storage impact of enrichment stays within the cap.

### Testing

Provider contract tests with fakes, redaction, consent gating, cache, failure injection, prompt
injection, storage, offline-by-default.

### Risks

- Provider API drift.
- Cost surprises.
- Privacy mistakes.
- Inference quality and label noise.
- Scope creep into a chat product.

### Must not be implemented in Phase 4

- Autonomous code changes.
- Automatic verification of inferred knowledge.
- Hosted model hosting or fine-tuning.
- Mandatory embeddings.

---

## 7. Phase 5 — OpenCode, MCP, and coding-agent integration

### Purpose

Let agents use ZENLO's memory and graph efficiently, without making any host mandatory.

### Scope

- MCP server over stdio with read-only tools and opt-in write tools.
- Resources: brief, graph summary, decisions.
- Protocol and schema versioning.
- OpenCode configuration generation, idempotent and reversible.
- Library API stabilization.
- Permission model and audit log.

### Dependencies

- Phases 1–3 complete; Phase 4 optional.
- Approval of TD-10.

### Deliverables

- `zenlo mcp serve`.
- Tool/resource schemas and contract tests.
- `zenlo integrate opencode` (dry-run by default).
- Agent evaluation harness with fixture questions.
- Documentation for agent workflows.

### Acceptance criteria

- An agent can answer labelled architecture questions using only MCP tools.
- Read-only is the default; write tools require explicit enablement and are audited.
- MCP responses include provenance and staleness.
- No tool can read outside the project root.
- Core works with MCP and OpenCode absent.
- OpenCode configuration generation does not overwrite unrelated settings; removal restores them.
- Protocol version mismatch produces a clear error.
- Token/size budgets are enforced on responses.

### Testing

Protocol contract tests, permission tests, path traversal attempts, schema versioning, idempotent
config generation, agent evaluation.

### Risks

- MCP SDK churn.
- Host configuration differences.
- Over-permissive tools.
- Prompt injection via tool output.

### Must not be implemented in Phase 5

- Remote MCP endpoints.
- Marketplace/plugin distribution.
- Automatic agent memory writes without approval.

---

## 8. Phase 6 — Desktop Dashboard and project management

### Purpose

Provide a usable application for non-CLI users and multi-project work.

### Scope

- Desktop shell (recommended pywebview + WebView2).
- Project registry UI: add, open, forget, status.
- Storage dashboard with cap visibility and remedies.
- Graph explorer (reuse the offline renderer).
- Memory browser/editor with provenance.
- Staleness, diagnostics, and update status.
- Accessibility and keyboard navigation.

### Dependencies

- Phases 1–5 complete.
- Approval of TD-05.

### Deliverables

- Desktop application package.
- Multi-project management.
- UI for storage, memory, graph, and diagnostics.
- Accessibility audit.
- Installer prototype.

### Acceptance criteria

- Manage three projects with identical symbol names without cross-contamination.
- Open, scan, refresh, query, and edit memory from the UI.
- Storage usage and cap status are visible and accurate.
- UI works offline.
- Keyboard-only operation covers primary workflows.
- Contrast and non-color-only encoding meet WCAG 2.1 AA for primary views.
- Crash or forced close does not corrupt project data.
- Uninstall preserves project data.

### Testing

UI integration, accessibility, multi-project isolation, offline, storage, recovery, installer smoke
tests.

### Risks

- WebView2 availability.
- UI scope expansion.
- Packaging and antivirus friction.
- Accessibility regressions.

### Must not be implemented in Phase 6

- Cloud sync or accounts.
- Mobile clients.
- Real-time collaboration.

---

## 9. Phase 7 — Evolution Engine and independent updater

### Purpose

Make ZENLO self-improving under human control and safely updatable.

### Scope

- Upstream source registry and staging.
- Inventory and license analysis.
- Capability matrix and gap analysis.
- Proposal generation and review.
- Sandbox trials.
- Independent updater with manifests, verification, atomic switch, health checks, rollback, repair.

### Dependencies

- Phases 1–6 complete.
- Approval of TD-11, TD-20.

### Deliverables

- `zenlo evolution sources|inventory|propose`.
- Proposal template and storage.
- Sandbox runner.
- `zenlo-updater` with `status|check|update|rollback|repair|verify`.
- Signed-manifest design (implementation may follow).
- Update failure-injection tests.

### Acceptance criteria

- An inventory of a fixture upstream repository records license, files, dependencies, and size.
- A proposal is generated without modifying ZENLO source.
- A sandbox trial runs the relevant tests in isolation.
- Adoption requires explicit approval and records provenance and rollback.
- Update installs a new version atomically and keeps the previous one.
- A failed health check reverts the switch.
- Rollback restores the previous application version and warns about schema state.
- Project data is untouched by update and rollback.
- Repair reinstalls application files without touching project knowledge.

### Testing

Manifest validation, hash mismatch, interrupted download, failed health check, rollback, repair,
sandbox isolation, proposal audit, license detection.

### Risks

- Updater complexity and privilege issues.
- Migration rollback expectations.
- Sandbox resource use.
- Proposal noise.
- Supply-chain security.

### Must not be implemented in Phase 7

- Automatic upstream merges.
- Automatic source modification.
- Silent updates without consent.

---

## 10. Phase 8 — Native breadth and full independence

### Purpose

Close coverage gaps, prove independence, and harden the product.

### Scope

- Additional language extractors with fixtures.
- Clustering and aggregation for visualization.
- Deduplication where measured to help.
- Performance hardening.
- Parity/capability reports.
- Independence audit in a clean environment.
- Removal or isolation of any remaining adapted component.
- Documentation and release readiness.

### Dependencies

- Phases 1–7 complete.

### Deliverables

- Language coverage matrix with tests.
- Measured parity report against labelled fixtures (Graphify comparison optional and dev-only).
- Clean-environment independence report.
- Release checklist and signed artifacts (if applicable).
- Final architecture and operations documentation.

### Acceptance criteria

- The core suite passes in a clean environment with Graphify, OpenCode, and Ollama absent and the
  network blocked.
- No Graphify dependency in the lock file, package metadata, or wheel contents.
- A 50,000-file fixture stays under 100 MiB and answers depth-3 queries within target.
- Each supported language has fixtures and documented limitations.
- No known critical data-loss or corruption defect.
- Independence and storage tests are release blockers and pass.
- Documentation matches behaviour.

### Testing

Full regression, independence, offline, storage, performance, security, accessibility, update and
rollback, disaster recovery.

### Risks

- Language breadth without depth.
- Performance regressions.
- Documentation drift.
- Release engineering gaps.

### Must not be implemented in Phase 8

- Unbounded language promises without tests.
- Removal of working functionality merely to claim independence.
- Any silent reintroduction of upstream code.

---

## 11. Cross-phase gates

Every phase must satisfy these before being marked complete:

1. Acceptance criteria executed and recorded with evidence.
2. Tests pass on Windows and Linux (once CI exists), Python 3.12 and 3.13.
3. Offline test passes.
4. Storage cap test passes.
5. Independence tests pass.
6. No unresolved critical security issue.
7. Documentation, changelog, decision log, and phase status updated.
8. No phase-N+1 feature shipped early without a recorded exception.

---

## 12. Estimation policy

No calendar estimates are promised in this document. They would be guesses. Instead:

- Each phase is sized by deliverables and acceptance criteria.
- Actual effort is recorded in `development/PHASE_STATUS.md` after completion.
- Surprises and blockers are recorded, not hidden.
- If a phase grows beyond its scope, split it and record the new phase rather than silently
  expanding.

---

## 13. Immediate next step

The decision gate is complete: TD-01, TD-02, TD-03, TD-06, TD-12, TD-15, and TD-16 were approved
on 2026-11-25. Batch 2 implemented the smallest end-to-end slice:

```text
zenlo init → scan Python → persist graph in SQLite → query through the CLI → export offline HTML
```

The recommended next step is **Batch 3A - reliability and measured scale**, not new languages:
generate a medium fixture, record scan/storage/query measurements, add Python 3.12 and Linux CI,
rehearse migration and backups, and test crash safety. Batch 3B adds language and query breadth;
Batch 3C addresses incremental indexing only when Phase 3 prerequisites are approved. See
`development/PHASE_STATUS.md` section 11 and `development/BATCH_2_COMPLETION_REPORT.md`.

That slice proves storage, extraction, graph, query, and visualization contracts together before
adding language breadth.
