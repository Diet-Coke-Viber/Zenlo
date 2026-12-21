# 05 — Independence and Evolution Strategy

| Field | Value |
|---|---|
| Document | Graphify transition plan, independence milestones, Evolution Engine, independent updater |
| Status | Phase 0 strategy — binding direction, implementation deferred |
| Version | 1.0 (2026-11-25) |
| Related | `04_GRAPHIFY_RESEARCH.md`, `02_SYSTEM_ARCHITECTURE.md`, `07_DEVELOPMENT_ROADMAP.md` |

> **The rule.** ZENLO must be able to install, run, analyse projects, maintain memory, update its
> knowledge, and evolve **without Graphify being installed, available, or maintained**. Graphify is
> an initial research source. It is not an identity, a runtime, or a permanent architectural
> assumption.

---

## 1. What independence means

Independence is not a single property. ZENLO must be independent at four levels.

| Level | Definition | Failure example |
|---|---|---|
| **Runtime** | No Graphify package, CLI, binary, or service is needed at run time | `import graphify` in core; shelling out to `graphify update` |
| **Build** | ZENLO builds and installs from its own dependencies | A build step clones Graphify |
| **Development** | ZENLO's roadmap, schemas, and interfaces are ZENLO-owned | Copying Graphify's cache schema or graph format wholesale |
| **Conceptual** | ZENLO can diverge, replace, and outperform upstream without permission or compatibility | Treating Graphify's limitations as ZENLO's limits |

Passing a runtime test while designing around upstream internals is not independence. All four
levels are required.

---

## 2. Independence principles

1. **ZENLO-owned interfaces first.** Every engine boundary is defined by ZENLO before an
   implementation is chosen.
2. **Upstream is a supplier, not an owner.** Techniques may be studied; code is not imported by
   default.
3. **Adapted code is quarantined.** If code is ever adapted, it lives in `vendor/`, wrapped by an
   adapter, attributed, tested, and scheduled for replacement.
4. **No upstream assumptions leak.** Graphify-specific concepts (global AST cache schema, JSON graph
   as database, CDN visualization, skill-first identity) are not allowed into ZENLO's core.
5. **Replacements are proven, not asserted.** A native replacement must pass parity or improvement
   tests against the previous behaviour before adoption.
6. **Functionality beats ideology.** Do not remove a working capability merely to claim independence.
   Replace it with something tested and equal or better.
7. **The user decides.** Adoption of upstream improvements is a reviewed proposal, never an
   automatic merge.

---

## 3. Component independence matrix

| ZENLO component | What it must own | Possible upstream influence | Independence status | Replacement milestone |
|---|---|---|---|---|
| Code scanning | Discovery, ignore rules, classification, hashing | sensitivity patterns, manifest idea | Native by design | I1 |
| Parsing/extraction | `Extractor` protocol, typed facts, diagnostics | tree-sitter usage patterns | Native (tree-sitter is a general dependency, not Graphify) | I1 |
| Symbol resolution | Deterministic, fail-closed resolution | "unresolved over guessed" principle | Native | I1 |
| Neural graph | Schema, IDs, persistence, traversal | pipeline staging idea | Native (SQLite) | I1 |
| Persistent memory | Lifecycle, evidence, verification, brief | outcome-weighted lessons idea | Native; Graphify has no equivalent | I2 |
| Indexing/incremental | Per-file cache, diff, transactions | content hash + reconciliation | Native | I1–I2 |
| Change detection | Filesystem + Git + reconciliation | watchdog debounce, Git HEAD check | Native | I2 |
| Impact analysis | Reverse traversal + reports | relation set, evidence-site detail | Native | I2 |
| Semantic intelligence | Provider abstraction, consent, inference labels | confidence rubric idea | Native; no Graphify prompts | I3 |
| Visualization | Offline single-file renderer | interaction ideas only | Native; rejects CDN | I1 |
| Storage | SQLite, budget, backups, integrity | none | Native | I1 |
| Evolution engine | Inventory, proposals, sandbox, provenance | none (Graphify has no equivalent) | Native | I4 |
| Updater | Separate entry point, atomic switch, rollback | none | Native | I4 |
| Integrations | MCP, OpenCode, library API | MCP tool ideas, brief pattern | Native adapters | I3–I4 |

**Reading the table:** no row says "use Graphify". The "upstream influence" column records ideas,
not dependencies. tree-sitter is an independent open-source parser library used by many projects;
it is not Graphify.

---

## 4. Transition plan

### I0 — Foundation (current)

- Research Graphify at a recorded commit.
- Document techniques, limitations, and licensing.
- Define ZENLO's architecture, storage model, and interfaces.
- No Graphify code, no dependency, no runtime integration.
- **Exit criteria:** this document set is complete; a verification script confirms no runtime
  coupling; decisions are logged.

### I1 — Native structural core (Phase 1)

- Implement discovery, hashing, tree-sitter extraction for Python/JS/TS/JSON/Markdown.
- Implement SQLite schema, node/edge persistence, traversal, search.
- Implement deterministic offline HTML visualization.
- Implement storage budget and integrity checks.
- **Exit criteria:** ZENLO scans fixture projects and its own repository with Graphify absent; the
  standalone HTML works with the network disabled; the core suite passes offline.

### I2 — Native change, impact, and memory (Phases 2–3)

- Implement memory lifecycle, evidence, verification, briefs.
- Implement watcher, Git polling, reconciliation, transactional incremental refresh.
- Implement impact traversal and reports.
- **Exit criteria:** a save updates only affected graph regions; a kill during refresh leaves a valid
  database; impact reports cite evidence; memory survives reindexing.

### I3 — Native semantic layer (Phases 4–5)

- Implement provider-independent semantic adapters with consent and redaction.
- Implement MCP integration and OpenCode configuration generation.
- **Exit criteria:** core works with the `null` provider; inferred data is never auto-verified; MCP
  is read-only by default; disabling all integrations leaves the product functional.

### I4 — Native breadth and evolution (Phases 6–8)

- Expand language coverage with fixtures and parity tests.
- Implement clustering/aggregation as needed for visualization.
- Implement the Evolution Engine and independent updater.
- Retire or isolate any remaining adapted component.
- **Exit criteria:** no Graphify code in the runtime package; no Graphify dependency in the lock
  file; independence tests pass in a clean environment; evolution proposals are human-approved.

---

## 5. What "Graphify-derived" means in ZENLO

A component is Graphify-derived if any of the following is true:

- It contains copied or mechanically translated Graphify source.
- It was produced by modifying a Graphify file.
- It depends on a Graphify data format for correctness.
- It cannot be understood or changed without reading upstream code.

A component is **not** Graphify-derived if it merely implements an idea observed in upstream (for
example, "use content hashes to skip unchanged files"). Ideas are not copyrightable; implementations
are.

### 5.1 Provenance registry

Every derived component must be listed in `documentation/04_GRAPHIFY_RESEARCH.md` or a future
`VENDORED.md` with:

- upstream repository and commit;
- original file path(s);
- license (Apache-2.0 or MIT portion);
- what was changed;
- the ZENLO interface it implements;
- tests covering it;
- owner;
- removal/replacement plan and target milestone.

### 5.2 Quarantine rules

```text
src/zenlo/vendor/<origin>/<component>/
├── LICENSE            # upstream license text
├── NOTICE             # upstream NOTICE, if any
├── PROVENANCE.md      # commit, files, modifications, removal plan
├── __init__.py        # exposes only the adapter's narrow surface
└── ...                # adapted source
```

- No core module may import `zenlo.vendor.*` directly. Only the adapter may.
- The adapter exposes a ZENLO protocol, not upstream types.
- A test asserts the adapter is replaceable by a fake.
- A CI check fails if a vendored file loses its attribution header.

### 5.3 Default decision order

When considering an upstream technique:

1. **Reimplement natively** (default).
2. **Adapt a small, isolated component** (requires decision + attribution).
3. **Integrate as an optional external tool** (never for a core capability).
4. **Reject** (if it conflicts with independence, offline, storage, or licensing).

---

## 6. Parity and replacement testing

A replacement is accepted only when it is measured against the behaviour it replaces.

### 6.1 Dev-only parity harness

Location: `tools/parity/` (not packaged, not installed by users).

- Fixture repositories with known symbols, imports, calls, inheritance, and expected facts.
- A runner that executes ZENLO natively and records nodes, edges, evidence, timing, and size.
- An optional comparison mode that runs a reference tool in an **isolated, explicitly created
  virtual environment** on a developer machine. This mode is never part of ZENLO's install, CI
  default, or runtime.
- Reports: symbol coverage, edge precision/recall on labelled fixtures, false-positive list,
  unresolved list, duration, storage size.

### 6.2 Acceptance rule

A native replacement must:

- preserve or improve labelled-fixture coverage;
- not increase false-positive edges beyond the agreed threshold;
- preserve determinism;
- stay within the storage budget;
- pass offline and independence tests;
- document any intentional divergence.

If the reference tool performs better in a specific area, that is a finding, not a reason to
reintroduce a dependency. Record it as a known gap with a plan.

### 6.3 What parity does not mean

ZENLO does not aim to clone Graphify's output byte-for-byte. Different graph schemas, IDs, and
relations are expected. Parity is measured on **capability**, not format.

---

## 7. Evolution Engine

### 7.1 Purpose

Study external projects and propose improvements to ZENLO without surrendering control. Graphify is
the first registered source; the engine is generic.

### 7.2 Non-goals

- Automatically merging upstream code.
- Automatically rewriting ZENLO source.
- Tracking every upstream commit in real time.
- Making network access mandatory.
- Becoming a package manager.

### 7.3 Architecture

```text
evolution/
├── sources/          # source definitions (repo URL, ref, license expectations)
├── acquire/          # clone/tarball into app-level staging
├── inventory/        # files, licenses, dependencies, languages, tests, size
├── capability/       # ZENLO capability matrix + gap analysis
├── propose/          # proposal documents with evidence
├── sandbox/          # isolated trial (worktree + venv + tests)
└── provenance/       # adoption records and rollback references
```

Staging location: `%LOCALAPPDATA%\Zenlo\evolution\sources\<source>\<commit>\`. This is **outside**
project folders and outside the 100 MiB per-project budget. It is bounded separately by the
application-level storage policy.

### 7.4 Source definition

```toml
# evolution/sources/graphify.toml
id = "graphify"
kind = "git"
url = "https://github.com/Graphify-Labs/graphify"
ref = "v8"                     # or a pinned commit
license_expected = ["Apache-2.0", "MIT"]
enabled = false                # network actions require explicit enablement
notes = "Initial technical reference; research only."
```

### 7.5 Pipeline

1. **Acquire.** Shallow clone or verified tarball into staging. Record commit, date, and hashes.
2. **Inventory.** File tree, language mix, LOC, dependency manifests, license files, test count,
   build instructions, size.
3. **Capability comparison.** Map upstream features to ZENLO's capability matrix. Identify:
   missing, weaker, equivalent, stronger, irrelevant.
4. **Technique extraction.** For each relevant capability, describe the technique, its inputs and
   outputs, known limitations, and evidence links (file + line).
5. **License analysis.** Determine whether code reuse is possible; default to reimplementation.
6. **Proposal.** Write a proposal with options and a recommendation.
7. **Sandbox trial.** For a candidate, create an isolated worktree, apply the change, run the
   relevant tests and benchmarks.
8. **Human decision.** Approve, reject, or defer.
9. **Adoption.** Implement through the normal development workflow, with provenance and rollback.
10. **Verification.** Run parity/capability tests and record results.
11. **Record.** Update `DECISION_LOG.md`, `CHANGELOG.md`, and the provenance registry.

### 7.6 Proposal template

```markdown
# EVO-YYYY-MM-DD-NNN — <title>

## Opportunity
What capability could improve, and why it matters to ZENLO users.

## Evidence
Upstream source paths, commit, line references, documentation, observed behaviour.
Explicitly separate verified observations from assumptions.

## License
Upstream license, compatibility, obligations, and whether reuse is proposed.

## Options
1. Reimplement natively (default)
2. Adapt isolated component
3. Integrate optional external tool
4. Reject

## Impact
Components affected, schema changes, storage impact, offline impact, migration needs.

## Effort and risk
Estimate, uncertainty, dependencies, failure modes.

## Test plan
Fixtures, parity metrics, performance, storage, offline, independence.

## Rollback
Code revert, feature flag, database backup/restore.

## Recommendation
One option, with reasoning.

## Decision
Pending / Approved / Rejected / Deferred — by whom and when.
```

### 7.7 Capability matrix

The matrix is ZENLO-owned data, not a copy of upstream claims. Initial rows:

| Capability | ZENLO target | Phase | Measurement |
|---|---|---|---|
| Discovery and ignore rules | Native | 1 | Fixture coverage |
| Python/JS/TS structural extraction | Native | 1 | Labelled facts |
| SQLite graph + traversal | Native | 1 | Query correctness, latency |
| Offline HTML | Native | 1 | Network-disabled test |
| Memory lifecycle and evidence | Native | 2 | Invariant tests |
| Incremental refresh | Native | 3 | Change fixtures |
| Impact reports | Native | 3 | Labelled impact sets |
| Provider-independent semantic | Native | 4 | Contract tests |
| MCP read tools | Native adapter | 5 | Protocol tests |
| Desktop dashboard | Native | 6 | UX acceptance |
| Evolution proposals | Native | 7 | Proposal audit |
| Independent update/rollback | Native | 7–8 | Failure injection |
| Multi-language depth | Native | 8 | Per-language fixtures |

### 7.8 Sandbox rules

- Use a separate Git worktree or a copy; never modify the working tree under review.
- Use an isolated virtual environment.
- Network access only if the trial explicitly requires it and the user approves.
- Run the full relevant test suite, storage tests, and offline tests.
- Record machine, versions, commands, and results.
- Delete or archive the sandbox after the decision; do not let it become a shadow dependency.

### 7.9 Provenance and rollback

Every adopted change records:

- proposal ID and decision;
- source and commit (if any);
- files changed;
- tests and benchmarks run;
- rollback command or procedure;
- feature flag (if applicable);
- date and owner.

Rollback must be possible without re-analysing the entire project. Schema changes require a
pre-migration backup and a documented restore path.

---

## 8. Independent updater

### 8.1 Why separate

If the core engine is broken (bad import, corrupt config, failed migration), the updater must still
start, diagnose, and repair. Therefore it:

- is a separate entry point (`zenlo-updater`);
- uses only the standard library at startup;
- does not import the core package until a health check explicitly does so in a subprocess;
- has its own small configuration and logs;
- never depends on the project database schema.

### 8.2 Layout

```text
%LOCALAPPDATA%\Zenlo\
├── app\
│   ├── 1.0.0\
│   ├── 1.1.0\
│   └── current            # pointer file or junction
├── updates\
│   └── staging\
├── registry.db
├── logs\
└── backups\
```

Project data remains in `<project>/.zenlo/` and is never inside the application directory.

### 8.3 Update manifest (target)

```json
{
  "schema": "zenlo.update/1",
  "version": "1.2.0",
  "channel": "stable",
  "published_at": "2026-12-01T00:00:00Z",
  "minimum_from": "1.0.0",
  "files": [
    {"path": "zenlo-1.2.0-py3-none-any.whl", "sha256": "...", "size": 1234567}
  ],
  "signature": null,
  "notes_url": "https://example.invalid/notes/1.2.0"
}
```

`signature` is `null` until signed manifests are implemented. Do not claim signature verification
before it exists.

### 8.4 Update procedure

1. Check manifest (explicit command or opt-in schedule).
2. Refuse downgrade unless the user requests a restore.
3. Download to staging; verify size and SHA-256; verify signature if present.
4. Install into a new versioned directory; never mutate the running version.
5. Run health checks:
   - `python -c "import zenlo"` in the new environment;
   - `zenlo --version` with a timeout;
   - open a temporary database copy read-only and check schema compatibility;
   - verify the CLI entry point resolves.
6. Atomically switch `current`.
7. Keep the previous version.
8. Record the event in app logs.

### 8.5 Failure handling

| Failure | Action |
|---|---|
| Download interrupted | Discard staging; keep current version |
| Hash mismatch | Abort; quarantine file; report |
| Health check fails | Do not switch; keep current; report diagnostics |
| Switch fails | Restore previous pointer |
| New version crashes on start | Offer `zenlo-updater rollback` |
| Schema too new after rollback | Refuse to open; restore pre-migration backup with consent |

### 8.6 Database migrations and rollback

Migrations are forward-only. Therefore:

- Before a migration, create a backup inside `.zenlo/backups/` (counted against the cap) or request
  external backup space if the cap would be exceeded.
- Record the schema version and backup reference in the app registry.
- An application rollback does **not** automatically roll back the database.
- The updater must state this before switching to an older version.
- Restoring a backup is an explicit, confirmed action with a copy of the current database retained
  where possible.

### 8.7 Security

- HTTPS only.
- SHA-256 for every artifact.
- Signed manifests before public release (Ed25519 or equivalent); the public key is pinned in the
  installer.
- No update check without consent in the default configuration.
- No credentials in update URLs or logs.
- Update metadata is untrusted input: validate versions, paths, and sizes.

### 8.8 Repair mode

The updater must support:

- `zenlo-updater status`
- `zenlo-updater check`
- `zenlo-updater update`
- `zenlo-updater rollback`
- `zenlo-updater repair` (reinstall current version files, preserve app data)
- `zenlo-updater verify` (hashes of installed files)

Repair never touches project knowledge. If the registry database is corrupt, the updater can rebuild
it from project markers (`<project>/.zenlo/zenlo.db` + `meta.project_uuid`).

---

## 9. Self-awareness and self-modification

ZENLO analyses itself with the same engine:

- The repository is registered as the `zenlo-self` project.
- `.zenlo/` is git-ignored and capped.
- The graph includes ZENLO's own modules, functions, and relationships.
- Memory may record ZENLO's own decisions and known issues.

Boundaries:

1. **Read-only analysis.** No process may write source files as a side effect of analysis.
2. **No autonomous refactoring.** Any code change is a normal development task with review, tests,
   and rollback.
3. **No self-approval.** ZENLO cannot mark its own inferred claims as verified.
4. **No silent schema or architecture change.** Changes require a decision record.
5. **Bootstrap safety.** Self-analysis must not be required for ZENLO to start. A corrupted
   self-project must not prevent normal operation.
6. **Separate data.** Self-analysis data is project data, not application data; deleting it must not
   break the installation.

Why self-awareness matters: it is the strongest dogfooding test. If ZENLO cannot answer "what does
this module do, what depends on it, and why was it built this way" about itself, the product is not
ready.

---

## 10. Independence verification

These tests must exist and pass from Phase 1 onward.

| Test | Method | Failure means |
|---|---|---|
| No Graphify import | Static scan + import guard in a clean venv | Runtime coupling |
| No Graphify dependency | Inspect lock file and installed metadata | Build coupling |
| No Graphify package content | Inspect built wheel contents | Accidental vendoring |
| No Graphify process call | Scan for subprocess invocation strings | Hidden runtime use |
| Core works in a clean environment | Create venv with only ZENLO deps; run smoke suite | Hidden assumption |
| Offline core | Block network; run scan/query/render | Hidden network dependency |
| Optional integrations absent | Uninstall/mask MCP, OpenCode, Ollama; run core suite | Accidental hard dependency |
| Adapted code attributed | Check headers, LICENSE, NOTICE, registry | License risk |
| Adapter replaceability | Inject fake adapter; run contract tests | Leaky abstraction |

The string `graphify` may appear in:

- research documents and the research staging path;
- provenance/attribution records;
- explicitly disabled evolution source definitions;
- dev-only parity tooling.

It must not appear in core runtime code paths, default configuration, package metadata, or required
dependencies.

---

## 11. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Reimplementation gap vs upstream | Medium | Medium | Phase-gated parity tests; document gaps; prioritize ZENLO's use cases |
| Copying upstream by accident | Low | High | Import guards, review checklist, provenance registry |
| Upstream license change | Low | Medium | Pin studied commit; adaptations retain the license of that commit |
| Feature envy / scope creep | High | High | Phase gates; product spec; explicit non-goals |
| Storage cap forces fidelity loss | Medium | Medium | Coverage modes; aggregation; honest reporting |
| Parity harness becomes a dependency | Medium | Medium | Dev-only, excluded from package and default CI |
| Evolution engine becomes auto-merge | Low | High | Proposals only; human approval; no write access to source |
| Updater breaks project data | Low | Critical | Separation, backups, health checks, rollback, no direct DB writes |
| Upstream abandoned | Medium | Low | Independence makes it irrelevant to runtime |

---

## 12. Governance

- Any change to this strategy requires an entry in `development/DECISION_LOG.md`.
- Any vendored component requires an explicit decision, not an implicit commit.
- The independence tests are release blockers.
- The product owner approves:
  - the ZENLO license,
  - any vendored upstream code,
  - any new mandatory dependency,
  - any increase to the per-project storage cap (which conflicts with a core requirement and
    therefore requires a product decision, not an engineering one).

---

## 13. Independence acceptance statement

ZENLO will be considered independent when a clean machine with:

- a supported Python runtime,
- ZENLO and its declared dependencies,
- no Graphify,
- no OpenCode,
- no Ollama,
- no network connection,

can initialize a project, scan it, build the graph, query it, record memory, generate the offline
map, refresh after a change, export a brief, and update itself from a verified local package.

That is the standard. Nothing less counts.
