# 04 — Graphify Research Report

| Field | Value |
|---|---|
| Document | Graphify upstream research and adoption analysis |
| Status | Phase 0 research complete; findings tied to a specific commit |
| Version | 1.0 (2026-11-25) |
| Upstream | `https://github.com/Graphify-Labs/graphify` |
| Studied revision | `14f35e381cab8d0ae10824a336114a907c288146` (branch `v8`, package version 0.9.119) |
| Local checkout | `research/upstream_staging/graphify/` (git-ignored, research only) |
| Related | `05_INDEPENDENCE_AND_EVOLUTION_STRATEGY.md`, `research/graphify/RESEARCH_NOTES.md` |

> **Method.** The repository was cloned with `git clone --depth 1` on 2026-11-25. Findings below come
> from reading the repository itself: metadata, source modules, tests, workflows, docs, and worked
> examples. Where I quote a number that I did not measure, I say so. Where I did not verify a claim
> end-to-end, I say so. No Graphify package was installed and no Graphify command was executed, by
> design: Phase 0 must not create a dependency or a false impression of integration.

---

## 1. Repository facts (measured)

| Fact | Value | How obtained |
|---|---|---|
| Files in working tree (excluding `.git`) | 1,298 | Recursive file count |
| Working-tree size (excluding `.git`) | 31.25 MiB | Size sum |
| Package name (PyPI) | `graphifyy` | `pyproject.toml` |
| CLI entry points | `graphify`, `graphify-mcp` | `pyproject.toml` |
| Version | 0.9.119 | `pyproject.toml` |
| Commit | `14f35e381cab8d0ae10824a336114a907c288146` | `git log -1` |
| Commit date | 2026-11-24 | `git log -1` |
| Python files in package | 104 | Count under `graphify/` |
| Non-blank Python lines in package | 97,432 | Non-blank line count |
| Extractor modules | 38 | Count under `graphify/extractors/` |
| Test files | 630 | Count under `tests/` |
| Test functions | 8,656 | `def test_` count |
| License | Apache-2.0, with MIT-licensed portions | `LICENSE`, `LICENSE-MIT`, `NOTICE` |
| Core tree-sitter grammars in dependencies | 20 | `pyproject.toml` |
| Optional extras | ~25 groups (MCP, Neo4j, PDF, watch, Leiden, Office, video, providers, languages) | `pyproject.toml` |

Largest source modules (lines, approximately):

| Module | Lines | Implication |
|---|---:|---|
| `extract.py` | 13,161 | Monolithic extraction orchestration |
| `cli.py` | 6,045 | Large command surface and host glue |
| `watch.py` | 3,680 | Incremental rebuild and reconciliation complexity |
| `llm.py` | 3,706 | Provider breadth inside one module |
| `serve.py` | 3,527 | MCP server and transport handling |
| `detect.py` | 2,989 | Discovery, classification, sensitivity, manifests |
| `build.py` | 3,290 | Graph assembly, folding, schema repair |
| `cache.py` | 2,065 | AST and semantic caches, schema churn |
| `extractors/engine.py` | ~713 KB file size | Shared extractor machinery |
| `exporters/html.py` | UI template + graph data | CDN-based visualization |

These sizes are observations, not criticisms of quality. They are evidence of the maintenance cost
of a broad, organically grown pipeline, and a warning for ZENLO's module-size rule.

---

## 2. What Graphify is

Graphify describes itself as an AI coding-assistant skill that turns a folder of code, docs, papers,
images, and video into a queryable knowledge graph. Architecturally it is:

- a Python library that performs detection, extraction, graph assembly, clustering, analysis,
  reporting, and export;
- a set of host-specific skill prompts and installation glue for Claude Code, Codex, Cursor,
  Gemini CLI, OpenCode, Kilo, Aider, and others;
- an MCP server exposing graph queries to an agent;
- an HTML/report generator;
- an optional semantic layer that uses host subagents or a configured model backend.

It is not a standalone desktop application. Its primary distribution is a skill installed into an
agent host, with the CLI available for headless use.

---

## 3. Pipeline and module boundaries

From `ARCHITECTURE.md`:

```text
detect()  →  extract()  →  build()  →  cluster()  →  analyze helpers
          →  report.generate()  →  export.to_*()
```

| Stage | Module | Input → Output |
|---|---|---|
| Detection | `detect.py` | Directory → scan summary, files by category, manifest |
| Extraction | `extract.py` | File list → `{nodes, edges}` dicts |
| Graph build | `build.py` | Extraction dicts → NetworkX graph |
| Clustering | `cluster.py` | Graph → community → node list |
| Analysis | `analyze.py` | Graph → god nodes, surprising connections, cycles, diff |
| Report | `report.py` | Graph + analysis → Markdown report |
| Export | `export.py`, `exporters/` | Graph → JSON, HTML, Obsidian, SVG, GraphML, Cypher, wiki |

Observations:

1. **The stage separation is a genuine strength.** Each stage has a recognizable responsibility and
   a testable seam. ZENLO adopts the concept, not the exact function signatures.
2. **Stages communicate with plain dicts and NetworkX graphs.** This makes early development fast
   but weakens contracts: schema errors surface late, and validation must repair data
   (`build.py` repairs `file_type` and `confidence` values rather than rejecting them).
3. **Ambient state exists.** `ARCHITECTURE.md` itself notes that some stages "rely on ambient
   module-level state around the active scan root", and `cache.py` has module-level caches such as
   `_GRAMMAR_FINGERPRINT_CACHE` and `_stat_index_root`. ZENLO explicitly rejects this pattern.
4. **The pipeline is a snapshot pipeline.** It is optimized to produce a graph, not to maintain one
   incrementally at fine granularity.

---

## 4. Detection and corpus classification

`detect.py` (~2,989 lines) is more sophisticated than a file walker. Findings:

- Extension sets for code, documents, papers, images, office files, video/audio.
- Word-count thresholds that warn when a corpus is too small (`50,000` words) or very large
  (`500,000` words), and a file-count warning at `500` files. The threshold is about token cost,
  which is a different product concern from ZENLO's structural scan.
- Sensitive-file handling: `.env` variants, private keys (`.pem`, `.key`, `.p12`, `.pfx`), SSH/GPG
  key names, `.netrc`, `.pgpass`, `.npmrc`, `.pypirc`, `.git-credentials`, and credential-store
  directories. It distinguishes environment templates (`.example`, `.sample`) from real secrets.
- Binary/media handling avoids decoding large media just to count words; Office files have
  zip-bomb caps (50 MiB on disk, 512 MiB decompressed, 200:1 ratio).
- Classification heuristics for papers (arXiv/DOI/abstract/proceedings signals).
- A manifest supports incremental detection.

**Adoption:** the sensitive-file patterns, the "skip with reason" discipline, and the explicit
size/ratio caps are directly useful. ZENLO will reimplement them with its own tests and its own
sensitivity policy (documented in `11_SECURITY_AND_PRIVACY.md`).

**Not adopted:** word-count-driven warnings and token-cost heuristics as core behavior. ZENLO's
core is structural and free; token economics belong to the optional semantic layer.

---

## 5. Extraction and language support

### 5.1 Language breadth

`docs/how-it-works.md` claims "about 40 languages": 33 parsed with tree-sitter and 7 with built-in
parsers (Dart, Apex, COBOL, Razor, Blade, Pascal, Robot Framework). I verified the shape of this
claim, not every language:

- `pyproject.toml` lists 25 tree-sitter grammars as core dependencies.
- Many more grammars sit behind extras: SQL, Terraform/HCL, OCaml, Common Lisp, Pascal, DM,
  VB.NET, R, Erlang, Solidity, and a language pack.
- `graphify/extractors/` contains 38 modules, including language-specific resolvers for C++,
  C#, Go, Kotlin, Objective-C, Pascal, Ruby, and others.

**Assessment:** breadth is real and impressive, but depth varies by language. The code contains many
language-specific resolution passes and cache-schema notes about false edges fixed over time. This
is the normal cost of broad static analysis.

### 5.2 Extraction contract

Every extractor returns:

```json
{
  "nodes": [{"id": "...", "label": "...", "source_file": "...", "source_location": "L42"}],
  "edges": [{"source": "...", "target": "...", "relation": "calls", "confidence": "EXTRACTED"}]
}
```

`validate.py` enforces the schema before `build()`. This is a good contract shape. ZENLO adopts the
idea of a normalized extraction result with explicit node/edge records, but uses typed dataclasses
instead of untyped dicts and separates "facts" (what the parser saw) from "resolved graph records".

### 5.3 Stable node IDs

`ids.py` is a compact, valuable module. It documents that three producers must agree on IDs: the AST
extractor, LLM subagents, and the graph builder. It normalizes with a fixpoint of casefold + NFKC,
then replaces non-word runs with underscores, with explicit handling for Unicode edge cases
(Turkish dotless i, Greek ypogegrammeni, CJK, Cyrillic, combining marks). It memoizes with an LRU
cache and has an ASCII fast path.

**Adoption:** the *problem statement* is directly relevant: multiple producers drift and create
ghost nodes. ZENLO adopts a single ID authority and a deterministic normalization routine, but uses
readable hierarchical IDs (TD-16) with explicit collision salting, and does not depend on Unicode
fixpoint subtleties for correctness in the first release. A shared `ids` module remains mandatory.

### 5.4 Resolution

The pipeline resolves calls, imports, inheritance, and references with language-specific rules.
`ARCHITECTURE.md` documents a strong principle: ambiguous cases stay unlinked rather than guessed.
Examples: C function-pointer fields are not bound to same-named free functions; Go selectors respect
lexical bindings; C++ receiver chains require declared types; Python lambdas shadow module-level
names.

**Adoption:** fail-closed resolution and explicit unresolved diagnostics are core ZENLO principles.
ZENLO will start narrower (fewer languages) but hold the same line: a missing edge is better than a
false edge, and every inferred edge is labelled.

---

## 6. Graph model

`graph.json` uses NetworkX node-link format. From `worked/` examples (measured locally):

| Example | Size | Nodes | Edges | Bytes/node | Notable |
|---|---:|---:|---:|---:|---|
| `httpx` | 141.1 KiB | 144 | 330 | 1,003 | Pure code |
| `karpathy-repos` | 121.5 KiB | 177 | 246 | 703 | Code |
| `mixed-corpus` | 18.0 KiB | 22 | 38 | 837 | Code |
| `rsl-siege-manager` | 2,000.6 KiB | 1,886 | 3,876 | 1,086 | 618 `rationale` nodes |

Top-level keys observed: `directed`, `graph`, `links`, `multigraph`, `nodes`; one example adds
`built_at_commit` and `hyperedges`. **No top-level schema version is present.**

Node fields include `id`, `label`, `file_type`, `source_file`, `source_location`. Edge fields include
`source`, `target`, `relation`, `confidence`, `confidence_score`, `source_file`, and optional
`also_seen`.

### 6.1 Confidence labels

Graphify uses three labels:

| Label | Meaning |
|---|---|
| `EXTRACTED` | Explicit in the source (import, direct call) |
| `INFERRED` | Reasonable deduction, with a `confidence_score` |
| `AMBIGUOUS` | Uncertain, flagged for review |

This is a proven, understandable model. ZENLO adopts the spirit and extends it:

- `origin`: `extracted` / `declared` / `inferred` / `imported`
- `verification`: `unverified` / `verified` / `rejected`
- `confidence`: 0.0–1.0
- `AMBIGUOUS` becomes a verification/queue state, not an origin.

Why extend: Graphify conflates *where knowledge came from* with *how sure it is*. ZENLO needs both,
because a human-declared decision has confidence 1.0 but is not "extracted", and an inferred claim
can later be verified without rewriting its origin.

### 6.2 A known footgun

`ARCHITECTURE.md` states that `graph.json` is written `"directed": false`, but every link is
directed and **arc order is the direction**. Loading through a plain NetworkX node-link loader can
reorder endpoints. Graphify provides `paths.load_node_link_graph()` and `_src`/`_tgt` markers to
preserve direction.

**Lesson:** ZENLO must model direction explicitly in the schema and never rely on serialization
order. This is a design defect to avoid, not a technique to copy.

### 6.3 Storage implications

At roughly 700–1,100 bytes per node in pretty-printed JSON, a 100,000-node graph would be roughly
70–110 MB before caches, exports, logs, and backups. That alone exceeds ZENLO's cap. JSON + NetworkX
is therefore unsuitable as ZENLO's authoritative store (see TD-03). A normalized SQLite row with
integer keys and compact enums is the correct direction.

---

## 7. Incremental extraction and caching

This is Graphify's most instructive area, and also its most costly.

### 7.1 Per-file cache

- Cache location: `graphify-out/cache/`.
- Cache key: content-based SHA-256, with a size + mtime fast path (`_stat_index`).
- The code documents mtime granularity hazards: Windows NTFS ~15.6 ms ticks, FAT/exFAT 2 s, and a
  default assumed granularity of 2,000,000,000 ns. If a file changes twice within one tick, a
  stat-only check can return the previous digest.
- AST cache entries are namespaced by package version, cache-key schema, and a grammar fingerprint:
  `cache/ast/v{version}-s{schema}-g{grammars}/`. Stale namespaces are cleaned up on first use.
- The semantic cache is namespaced by a prompt fingerprint, not package version, because LLM output
  should not be re-billed when only the package version changes.
- `_AST_CACHE_SCHEMA` is at **version 55** at the studied commit. The comment is a multi-thousand-word
  changelog of grammar and resolution fixes, each requiring cache invalidation.

**Assessment:** the core idea (content hash + versioned namespace) is correct and must be adopted.
The execution shows the cost of coupling extraction semantics to a single global schema counter.
ZENLO will version each extractor independently (`extractor_id`, `extractor_version`,
`grammar_version`) and invalidate only the affected cache namespace. This is simpler to reason about
and avoids project-wide cache churn when one language changes.

### 7.2 Incremental update

`watch.py` and the `update` command:

- Watch mode uses `watchdog` with a debounce default of 3.0 seconds.
- Events are batched; code changes trigger a rebuild, doc/image changes only set a notification flag.
- Git HEAD is checked, and generated Git hooks can feed changed paths.
- Rebuilds reconcile persisted sources against the current corpus, including ignore-file changes.
- The graph is rebuilt and merged; there is substantial logic to preserve the last good AST records
  for failed sources, detect shrinkage, and avoid false deletions.
- A rebuild lock (`_rebuild_lock`) coordinates concurrent rebuilds; Windows uses `msvcrt` locking.

**Assessment:** this is a *coarse* incremental system: it avoids re-parsing unchanged files, but it
still rebuilds and rewrites the whole graph artifact. ZENLO's requirement is stronger: update only
affected graph regions in a transaction. Adopt the cache and reconciliation ideas; do not adopt the
whole-artifact rewrite model.

### 7.3 Determinism

The CLI re-executes `update`, `extract`, `cluster-only`, and `label` with `PYTHONHASHSEED=0` because
output depends on hash ordering. Community partition caching uses an order-independent XOR hash of
node and edge contributions.

**Lesson:** pinning a hash seed is a workaround. ZENLO must sort unordered inputs explicitly and make
determinism a tested property, not an environment assumption.

---

## 8. Change detection, impact, and memory

### 8.1 Impact

`affected.py` performs reverse traversal over a documented relation set: calls, indirect calls,
references, imports, dynamic imports, re-exports, inheritance, implementation, uses, mixins, embeds,
defines, requires. It records the edge's evidence site ("via_file", "via_location") rather than only
the node's definition line, and includes depth and relation in each hit.

**Adoption:** this is well-designed. ZENLO adopts the reverse traversal, the evidence-site detail,
and the explicit relation set. It extends with test suggestions, report artifacts, truncation
disclosure, and a distinction between direct and transitive impact.

### 8.2 Memory

Graphify's memory is lighter than ZENLO's requirement:

- `graphify save-result` stores a Q&A result (question, answer, cited nodes, outcome
  `useful|dead_end|corrected`) under `graphify-out/memory/`.
- `graphify reflect` aggregates outcomes into `reflections/LESSONS.md` with time decay, corroboration
  thresholds, and sections for preferred sources, tentative items, contested items, dead ends, and
  corrections.
- It is deterministic and explicitly does not write learning fields into the graph.
- There is no structured store for requirements, decisions, business rules, tasks, or issues.
- There is no lifecycle (`proposed`/`active`/`superseded`) and no evidence graph for memory items.
- `rationale` is a node `file_type` with `rationale_for` edges, not a decision record.

**Assessment:** the outcome-weighted lessons idea is useful and can inform ZENLO's "memory
usefulness" signals. It is not a project memory system. ZENLO's Memory Engine is a genuine
extension, not a copy.

### 8.3 Git

Git integration is via subprocess and hooks. The code checks `git HEAD`, parses changed paths, and
supports a merge driver for `graph.json` union merges. There is no library dependency.

**Adoption:** subprocess Git, no hooks required, and explicit HEAD detection. Reject the merge-driver
approach: ZENLO's SQLite store does not need union-merge of a JSON artifact.

---

## 9. Visualization

Findings:

- `exporters/html.py` produces a dark/light themed interactive graph with search, info panel,
  neighbor links, filters, and physics settings (forceAtlas2-based, Barnes-Hut).
- The graph library is loaded from a CDN:
  `https://unpkg.com/vis-network@9.1.6/standalone/umd/vis-network.min.js`.
- A tree view (`tree_html.py`) loads D3 from `https://d3js.org/d3.v7.min.js`.
- A call-flow view (`callflow_html.py`) loads Mermaid from
  `https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js`.
- `MAX_NODES_FOR_VIZ = 5_000`, overridable by `GRAPHIFY_VIZ_NODE_LIMIT`; the HTML exporter refuses
  or degrades above the limit.
- The HTML embeds graph data inline, but not the rendering library.

**Assessment:** the interaction design is a useful reference (search, details, neighbors, filters,
themes). The delivery mechanism fails ZENLO's offline requirement. ZENLO will build a single-file
output with embedded, license-compatible assets and no external URLs (TD-06).

**Lesson for requirements:** an HTML file that *looks* self-contained can still fail on a plane, in
an air-gapped environment, or after a CDN outage. Offline must be tested, not assumed.

---

## 10. CLI, MCP, and host integrations

### 10.1 CLI surface

From `__main__.py` usage text, commands include:

`install`, `uninstall`, `path`, `explain`, `section`, `diagnose`, `clone`, `merge-driver`,
`merge-graphs`, `add`, `watch`, `update`, `cluster-only`, `label`, `query`, `affected`, `god-nodes`,
`prs`, `save-result`, `reflect`, `check-update`, `tree`, `extract`, plus export and MCP serving.

Observations:

- The command surface is broad and host-oriented.
- Several commands assume an agent host workflow (install skills, hooks, PR dashboards).
- Query commands return exit codes 0/3/4 for answer/ambiguous/no-match, which is agent-friendly.
- `--budget` caps query output tokens; `--depth` limits traversal. Good ideas for ZENLO's query API.

### 10.2 MCP tools

`serve.py` registers:

`query_graph`, `get_node`, `get_section`, `get_neighbors`, `get_community`, `god_nodes`,
`graph_stats`, `shortest_path`, `list_prs`, `get_pr_impact`, `triage_prs`.

**Adoption:** the core read tools map closely to ZENLO's needs. ZENLO will define its own tool names
and schemas (`project_brief`, `search`, `node`, `neighbors`, `path`, `impact`, `memory_search`,
`memory_propose`, `status`, `refresh`), add explicit provenance in responses, and make writes opt-in.

**Not adopted:** PR dashboards in v1. They add network, credentials, and a product surface unrelated
to local project intelligence.

### 10.3 Host installation

`install.py` (~2,848 lines) detects hosts and writes skill files into host-specific directories:
Claude, OpenCode (`.opencode/skills/graphify/SKILL.md` or
`~/.config/opencode/skills/graphify/SKILL.md`), Gemini, Codex, Cursor, Kilo, Kiro, and others. It
also injects always-on blocks into `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, and similar files.

**Assessment:** this is effective distribution, but it makes the product a guest in another
application. ZENLO is an independent application; integrations must be optional adapters that
generate configuration with consent, never the primary identity.

**Useful pattern:** the always-on context block is a good model for ZENLO's generated project brief.
ZENLO will generate a brief with citations and a freshness timestamp, and will not silently edit a
user's global instruction files.

---

## 11. Security and robustness

Positive findings in `security.py` and `detect.py`:

- URL validation with private/link-local IP blocking and DNS re-resolution (SSRF defense).
- Byte caps for fetched content and graph files.
- Path validation against a base directory.
- Secret redaction (`redact_secrets`) before caching or exporting.
- Label sanitization for generated HTML.
- Sensitive-file skip patterns and Office zip-bomb limits.
- Tests for these behaviors are present (test suite includes security and extraction tests).

Limitations relevant to ZENLO:

- Graph file cap defaults to 512 MiB, which is far above ZENLO's entire project budget.
- Secret redaction is pattern-based; it cannot guarantee detection of every credential format.
- The product is designed for a trusted local corpus; it is not a sandbox for hostile repositories.
- Generated HTML depends on third-party CDNs, which is also a supply-chain and privacy consideration.

**Adoption:** adopt the defensive posture and the specific controls (SSRF blocking, byte caps, path
confinement, redaction, HTML escaping). ZENLO adds a stricter threat model because it will send
selected content to AI providers only with consent.

---

## 12. Tests, CI, and engineering quality

- 630 test files, 8,656 test functions, `pytest`, `pytest-xdist`, `hypothesis`, `pytest-cov`.
- Markers distinguish serial tests (timing/concurrency sensitive) from parallel tests.
- CI workflows run on `ubuntu-latest` only. I checked all workflow files: no `windows-latest` or
  `macos-latest` job at the studied revision.
- The code contains Windows-specific handling (`msvcrt` locks, long-path helpers, mtime granularity,
  path normalization), but that behavior is not exercised by CI on Windows.
- `pyproject.toml` configures Ruff with a deliberately narrow rule set (`E9`, `F63`, `F7`, `F82`)
  and Pyright in basic mode.
- Pre-commit, Bandit, pip-audit, and build tooling are configured.
- Documentation includes a large `ARCHITECTURE.md`, a 665 KB `CHANGELOG.md`, and ADR-like design docs
  under `docs/superpowers/`.

**Assessment:** the test volume is exceptional and a real asset for upstream. The Windows CI gap is a
concrete lesson: ZENLO is Windows-first and must test on Windows from the first phase, including
long paths, case-insensitive collisions, file locking, and Unicode.

---

## 13. Licensing

Facts from the repository:

- `LICENSE` is the Apache License 2.0.
- `NOTICE` states: "Graphify, Copyright 2026 Safi Shamsi and the Graphify contributors. This product
  is licensed under the Apache License, Version 2.0. Portions of this software were contributed under
  the MIT License prior to the relicensing and remain available under those terms. The original MIT
  license text is retained in `LICENSE-MIT`."
- `pyproject.toml` declares `license = "Apache-2.0"` and includes `LICENSE`, `LICENSE-MIT`, `NOTICE`
  as license files.

### 13.1 What Apache-2.0 permits

- Commercial and non-commercial use, modification, and distribution.
- Private use without publishing modifications.
- A patent license from contributors, with termination if the licensee files patent litigation.
- Redistribution requires: a copy of the license, prominent notices on modified files, retention of
  NOTICE content, and attribution where required.

### 13.2 What it does not permit

- Using the project's trademarks as your own.
- Implying endorsement.
- Removing license or NOTICE notices from copied code.

### 13.3 ZENLO policy

1. No Graphify code is copied in Phase 0. This research report contains observations, not code.
2. Techniques and ideas are reimplemented independently.
3. If a small component is ever adapted:
   - it goes under `src/zenlo/vendor/graphify_<component>/`;
   - it keeps the Apache header, `LICENSE`, and `NOTICE`;
   - every modified file carries a prominent change notice;
   - it is wrapped by a ZENLO interface;
   - it has tests and a documented removal plan;
   - the decision is recorded in `DECISION_LOG.md`.
4. ZENLO's own license should be compatible (Apache-2.0 recommended, TD-14).
5. CI checks for license headers in vendored code and scans dependency licenses.

**Conclusion:** the license is permissive enough for research and for carefully attributed
adaptation, but ZENLO gains more from independent reimplementation than from copying a 97k-LOC
codebase with different architectural assumptions.

---

## 14. Technique adoption matrix

Legend for "Decision": **Adopt** (concept, reimplemented), **Adapt** (concept with material change),
**Defer** (not now), **Reject** (do not use).

| # | Technique | What it does | Why useful | Decision | License / fit |
|---|---|---|---|---|---|
| 1 | Staged pipeline | detect → extract → build → analyze → export | Clear seams and testability | Adopt | Idea; ZENLO-owned orchestration |
| 2 | tree-sitter extraction | Error-tolerant multi-language ASTs | Broad language coverage, no compiler setup | Adopt | Apache-2.0 grammars; separate dependencies |
| 3 | Per-language extractor modules | Isolate grammar quirks | Containment and testability | Adopt | Independent implementation |
| 4 | Sensitive-file skipping | Avoid indexing secrets | Safety by default | Adopt | Reimplement patterns |
| 5 | Content-hash cache | Skip unchanged files | Large speed and cost win | Adopt | Idea |
| 6 | Size+mtime fast path | Avoid hashing every file | Faster startup | Adopt | Idea; add granularity guard |
| 7 | Versioned cache namespaces | Invalidate on parser change | Correctness | Adapt | Per-extractor versioning, not one global schema |
| 8 | Manifest + reconciliation | Detect changes while offline | Correctness after downtime | Adopt | Idea |
| 9 | Debounced watchdog | Coalesce saves | Avoid rebuild storms | Adopt | `watchdog` Apache-2.0 |
| 10 | Git HEAD awareness | Detect commits without hooks | Cross-tool compatibility | Adopt | Subprocess only |
| 11 | Stable ID normalization | Prevent ghost nodes | Graph integrity | Adapt | Readable hierarchical IDs, explicit collisions |
| 12 | EXTRACTED/INFERRED/AMBIGUOUS | Communicate certainty | Trust | Adapt | Add `declared`, separate verification |
| 13 | Evidence spans on edges | Explain relationships | Auditability | Adopt | ZENLO schema |
| 14 | External stub nodes | Represent unresolved imports | Avoid dangling edges | Adopt | Independent |
| 15 | Reverse impact traversal | Find affected nodes | Core product value | Adopt | Independent |
| 16 | Community detection (Leiden/Louvain) | Group related nodes | Useful clustering | Defer | Optional; no `graspologic` requirement |
| 17 | Entity dedup (MinHash/LSH) | Merge near-duplicate labels | Helps semantic graphs | Defer | Not needed for structural v1 |
| 18 | JSON node-link graph | Portable graph export | Interoperability | Adapt | Export only, not authoritative store |
| 19 | CDN-based HTML graph | Rich UI with little code | Fast to build | Reject | Violates offline requirement |
| 20 | LLM subagent extraction | Understand docs/images | Enrichment | Reject as architecture | ZENLO uses provider adapters |
| 21 | LLM confidence rubric (0.95/0.85/...) | Quantify inference | Useful convention | Defer | Revisit in Phase 4 with calibration |
| 22 | Skill installation into hosts | Distribution | Convenient | Adapt | Optional integration, consent-based |
| 23 | Always-on agent context block | Keeps agents oriented | Reduces re-scanning | Adapt | Generated brief with citations and freshness |
| 24 | Outcome-weighted lessons | Learn from Q&A usefulness | Improves memory | Adapt | Provenance states + usefulness signals |
| 25 | Security utilities | SSRF, path, size, redaction | Baseline safety | Adopt | Reimplement |
| 26 | Process-pool extraction | Parallel parsing | Speed | Defer | Only with benchmarks |
| 27 | Wiki generation | Community articles | Documentation | Defer | Phase 6+ |
| 28 | PR dashboards | Review workflow | Adjacent product | Reject | Out of scope |
| 29 | Global AST cache schema counter | One invalidation switch | Simple | Reject | Coupling and churn |
| 30 | Module-level ambient state | Convenience | Fast to write | Reject | Hidden coupling, test pain |
| 31 | 512 MiB graph cap | Loose upper bound | Prevents catastrophe | Reject | Incompatible with 100 MiB budget |
| 32 | `directed: false` + arc order | JSON compatibility | NetworkX quirk | Reject | Ambiguous; use explicit direction |
| 33 | PYTHONHASHSEED re-exec | Deterministic output | Fixes ordering | Reject | Sort explicitly instead |

---

## 15. Limitations and weaknesses observed

### 15.1 Product-level

1. **Not a standalone application.** Value depends on an agent host and its skill installation.
2. **No project memory model.** No requirements, decisions, business rules, tasks, issue lifecycle, or
   verification workflow.
3. **No storage budget.** A 512 MiB graph cap is not a per-project quota, and caches/exports/logs are
   unbounded relative to ZENLO's constraint.
4. **No multi-project registry.** Per-folder output exists, but no first-class project management,
   isolation guarantees, or cross-project navigation.
5. **No independent updater or evolution engine.** Updates follow normal package management.
6. **Visualization requires the internet on first open.**
7. **No desktop dashboard.**

### 15.2 Technical

1. **Coarse incremental model.** Whole-graph rebuild and rewrite; merge logic is complex.
2. **Large modules and broad coupling.** `extract.py` at 13k lines, global caches, dict-based
   contracts.
3. **Cache schema churn.** 55 AST cache schema versions indicate how often extraction semantics
   changed; each bump forces reprocessing.
4. **Schema repair instead of schema enforcement.** Malformed semantic fields are coerced, which can
   hide upstream defects.
5. **Direction ambiguity in `graph.json`.** A serialization quirk that can corrupt analysis if loaded
   naively.
6. **Token-driven design in places.** Word-count warnings and LLM passes are central to the
   product's economics; ZENLO's core must be free and deterministic.
7. **Windows behavior is not CI-tested**, despite Windows-specific code.
8. **Static analysis depth varies by language.** Many language-specific resolution passes and known
   unresolved cases.
9. **No formal plugin boundary.** Host integrations and extractors are wired into the package.
10. **Potential supply-chain exposure** from CDN-loaded visualization assets.

### 15.3 Research limitations

- I did not install or execute Graphify. All behavioral claims come from source, docs, tests, and
  worked artifacts.
- I did not verify all ~40 language claims end-to-end.
- I did not benchmark performance. Quoted speed/token numbers are upstream claims, explicitly
  attributed.
- I read key modules and representative tests, not all 97,432 non-blank lines.
- The repository is active; findings are valid for the recorded commit only.

---

## 16. Lessons ZENLO will apply

1. **Keep the pipeline stages, replace the contracts.** Typed dataclasses, explicit contexts, no
   ambient state.
2. **Adopt content-hash caching, but version per extractor.** Avoid a global schema counter.
3. **Make incremental updates transactional and graph-local.** Do not rewrite the whole artifact on
   every save.
4. **Model direction and provenance explicitly in the schema.** Never rely on serialization order.
5. **Budget storage from day one.** A 512 MiB safety cap is not a product constraint.
6. **Test on Windows from day one.** Long paths, case-insensitivity, locks, Unicode, CRLF.
7. **Keep the core deterministic and free.** AI is an optional enrichment layer.
8. **Separate origin from verification.** Trust is a workflow, not a label.
9. **Ship offline visualization as a tested property.**
10. **Prefer a small native core over a broad, coupled one.** Add languages with fixtures, not
    aspiration.
11. **Keep modules small.** A 13k-line extractor is a maintenance liability.
12. **Treat the upstream as a research source, not an identity.**

---

## 17. What ZENLO will not take from Graphify

- Its package, CLI, runtime, prompts, or installation model.
- Its JSON-as-database architecture.
- Its whole-graph rebuild strategy.
- Its CDN-dependent visualization.
- Its global cache schema and module-level state.
- Its host-first product identity.
- Its PR dashboard, wiki, and media transcription scope in v1.
- Any source code, without a separate approved decision and full attribution.

---

## 18. References (paths in the studied checkout)

| Topic | Path |
|---|---|
| Metadata, dependencies, entry points | `pyproject.toml` |
| Architecture, schemas, confidence | `ARCHITECTURE.md` |
| Pipeline explanation, token benchmark claims | `docs/how-it-works.md` |
| Performance claims (upstream) | `BENCHMARKS.md` |
| License and attribution | `LICENSE`, `LICENSE-MIT`, `NOTICE` |
| Detection and sensitivity | `graphify/detect.py` |
| IDs | `graphify/ids.py` |
| Cache and versioning | `graphify/cache.py` |
| Build and schema repair | `graphify/build.py` |
| Watch and reconciliation | `graphify/watch.py` |
| Impact traversal | `graphify/affected.py` |
| Memory/lessons | `graphify/reflect.py`, `graphify/cli.py` |
| Visualization | `graphify/exporters/html.py`, `graphify/tree_html.py`, `graphify/callflow_html.py` |
| MCP tools | `graphify/serve.py` |
| Security | `graphify/security.py` |
| CI | `.github/workflows/ci.yml` and related workflows |
| Worked examples | `worked/*/graph.json`, `worked/*/GRAPH_REPORT.md` |

Repository snapshot details and the exact commands used are in
`research/graphify/UPSTREAM_SNAPSHOT.md` and `research/graphify/RESEARCH_NOTES.md`.
