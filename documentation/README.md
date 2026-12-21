# Documentation Index

This folder is the authoritative design set for ZENLO. It describes what the product is, how it
must be built, what was researched, and what remains undecided. The Batch 2 vertical slice is
implemented; every document distinguishes that subset from planned work. Implementation status and
evidence live in `../development/PHASE_STATUS.md` and
`../development/CHANGELOG.md`.

---

## 1. Reading order

| Order | Document | Read it for | Status |
|---:|---|---|---|
| 1 | `01_MASTER_PRODUCT_SPECIFICATION.md` | Vision, users, scope, functional and non-functional requirements | Phase 0 baseline |
| 2 | `02_SYSTEM_ARCHITECTURE.md` | Layers, module charters, interfaces, data model, key flows | Target design plus Batch 2 implementation status |
| 3 | `03_TECHNICAL_DECISIONS.md` | Candidate stacks, comparisons, recommendations, approval gates | Seven decisions approved and implemented in Batch 2; remainder proposed |
| 4 | `04_GRAPHIFY_RESEARCH.md` | Evidence-based upstream findings and the adoption matrix | Research complete at a recorded commit |
| 5 | `05_INDEPENDENCE_AND_EVOLUTION_STRATEGY.md` | Independence levels, milestones, vendoring rules, updater design | Phase 0 strategy |
| 6 | `06_STORAGE_AND_PERFORMANCE.md` | The 100 MiB cap, budget, eviction, SQLite settings, performance targets | Batch 2 enforcement implemented; category budgets/eviction planned |
| 7 | `07_DEVELOPMENT_ROADMAP.md` | Phases 0-8, acceptance criteria, exclusions | Phase 1 partially implemented; later phases planned |
| 8 | `08_ENGINEERING_RULES.md` | Binding engineering practice from Phase 1 onward | Binding |
| 9 | `09_TESTING_STRATEGY.md` | Required test layers, invariants, and release gates | Batch 2 suite implemented; broader layers planned |
| 10 | `10_GLOSSARY.md` | Canonical terminology | Living document |
| 11 | `11_SECURITY_AND_PRIVACY.md` | Threat model, path/command/HTML safety, secrets, AI egress | Phase 0 baseline |

Supporting records:

- `../README.md` - product overview and repository map.
- `../AGENTS.md` - operating contract for AI coding agents.
- `../development/DECISION_LOG.md` - authoritative decision history.
- `../development/CHANGELOG.md` - what changed, by version.
- `../development/PHASE_STATUS.md` - current phase, evidence, blockers, next task.
- `../development/CHANGELOG.md` - measured vertical-slice results and limitations.
- `../tests/README.md` - implemented suite layout, commands, and fixture rules.
- `../research/graphify/` - upstream snapshot and raw research notes.

---

## 2. Status vocabulary

Every document must use these labels precisely:

| Label | Meaning |
|---|---|
| **Implemented** | Code exists, is tested, and the behaviour has been observed. |
| **Planned** | Approved for a named future phase; no code yet. |
| **Proposed** | Recommended, awaiting a product-owner or architect decision. |
| **Rejected** | Considered and declined; the reason is recorded. |
| **Research finding** | Observed in a named upstream revision or measured locally. |
| **Assumption** | Believed but not verified; must be tested before it becomes a guarantee. |
| **Open question** | Unresolved and tracked in `../development/DECISION_LOG.md`. |

A design document is not evidence of implementation. A benchmark claim without a command,
environment, and date is not evidence at all.

---

## 3. Document rules

1. Keep terminology consistent with `10_GLOSSARY.md`.
2. Cross-reference instead of duplicating. If two documents disagree, the more specific accepted
   decision wins, and the conflict must be fixed in the same change.
3. Record measurements with the command, environment, and date.
4. Attribute upstream claims; do not present them as local measurements.
5. Update the affected document, `CHANGELOG.md`, `DECISION_LOG.md`, and `PHASE_STATUS.md` together.
6. Never describe a planned capability as working.
7. Do not add a new top-level document without adding it to this index and the repository map.

---

## 4. Document ownership

| Area | Primary document | Change requires |
|---|---|---|
| Product scope and requirements | `01_MASTER_PRODUCT_SPECIFICATION.md` | Product-owner approval |
| Architecture and boundaries | `02_SYSTEM_ARCHITECTURE.md` | Architecture decision record |
| Technology choices | `03_TECHNICAL_DECISIONS.md` | Decision log entry and approval where marked |
| Upstream research | `04_GRAPHIFY_RESEARCH.md` | Recorded commit and evidence |
| Independence and evolution | `05_INDEPENDENCE_AND_EVOLUTION_STRATEGY.md` | Decision log entry |
| Storage and performance | `06_STORAGE_AND_PERFORMANCE.md` | Measured evidence and decision log entry |
| Phase scope | `07_DEVELOPMENT_ROADMAP.md` | Product-owner approval |
| Engineering practice | `08_ENGINEERING_RULES.md` | Decision log entry |
| Testing | `09_TESTING_STRATEGY.md` | Architecture review |
| Terminology | `10_GLOSSARY.md` | Consistency review |
| Security and privacy | `11_SECURITY_AND_PRIVACY.md` | Security review and decision log entry |
