# 08 — Engineering Rules

| Field | Value |
|---|---|
| Document | Mandatory engineering practices |
| Status | Binding from Phase 1 onward |
| Version | 1.0 (2026-11-25) |
| Related | `AGENTS.md`, `02_SYSTEM_ARCHITECTURE.md`, `09_TESTING_STRATEGY.md` |

> These rules exist to keep ZENLO correct, recoverable, independent, and maintainable over years.
> A rule may be changed only through a recorded decision in `development/DECISION_LOG.md`. "It was
> faster to do it differently" is not a decision record.

---

## 1. Precedence

When documents conflict:

1. The product owner's explicit instruction.
2. `AGENTS.md` (AI agent contract).
3. `01_MASTER_PRODUCT_SPECIFICATION.md` (product requirements).
4. `02_SYSTEM_ARCHITECTURE.md` and `06_STORAGE_AND_PERFORMANCE.md` (technical constraints).
5. `08_ENGINEERING_RULES.md` (this document).
6. Other documents.

Fix the conflict; do not work around it silently.

---

## 2. Core engineering principles

1. **Correct over clever.** A simple, testable implementation beats a clever one nobody can debug.
2. **Explicit over implicit.** Pass context; do not read ambient state.
3. **Deterministic over convenient.** Sort, seed, and pin.
4. **Fail closed.** On ambiguity, refuse or mark unresolved; never guess silently.
5. **Fail visibly.** Errors are typed, logged, and surfaced.
6. **Bounded everything.** File size, traversal depth, result count, memory, disk, time.
7. **One source of truth.** No duplicate authoritative representations.
8. **Reversible operations.** Backup before destructive work; provide rollback.
9. **Offline by default.** Network is an explicit, visible action.
10. **Provenance by default.** No knowledge without origin and evidence.

---

## 3. Code structure

### 3.1 Modules

- One responsibility per module.
- Soft limit: 800 lines. Hard limit: 1,500 lines without a recorded justification.
- No module may contain both I/O orchestration and pure domain logic.
- Public surface is explicit via `__all__` where it aids clarity.
- No wildcard imports.
- No circular imports; enforced by a test.

### 3.2 Functions

- Soft limit: 40 lines. Hard limit: 80 lines without justification.
- One level of abstraction per function.
- Prefer returning values over mutating arguments.
- No boolean flag parameters that select unrelated behavior; split the function.

### 3.3 Types

- Type hints on all public functions and methods.
- `from __future__ import annotations` in every module.
- Dataclasses for records; `frozen=True` unless mutation is intentional and documented.
- Avoid `Any` at boundaries. Use `object` plus validation, or a typed protocol.
- No untyped dicts crossing module boundaries. Use a dataclass or a documented schema.
- Enums for closed sets (node kind, relation, state, category).
- `Protocol` for ports; concrete adapters are separate.

### 3.4 Naming

- Modules: `snake_case`.
- Classes: `PascalCase`.
- Functions/variables: `snake_case`.
- Constants: `UPPER_SNAKE_CASE`.
- Public IDs: documented prefixes (`file:`, `sym:`, `mem:`, `commit:`).
- Test names describe behaviour: `test_budget_rejects_write_that_would_exceed_cap`.

### 3.5 State

- No mutable module-level state. No singletons.
- Caches are injected objects with explicit lifecycle and bounded size.
- Global constants are immutable.
- Thread-local state is prohibited unless justified and isolated.

---

## 4. Formatting and static analysis

| Tool | Rule |
|---|---|
| Ruff format | Required; no manual style debates |
| Ruff lint | Start with `E`, `F`, `I`, `UP`, `B`, `SIM`, `RUF`; expand as the codebase matures |
| Pyright | Basic from Phase 1; strict for `foundation/` and core public APIs |
| Import sorter | Ruff `I` |
| Line length | 100 characters |
| Python target | 3.12 |

CI fails on lint or type errors. Do not merge with suppressions unless the suppression includes a
reason and an issue reference.

---

## 5. Error handling

- Define domain exceptions in `foundation/errors.py`.
- Never catch `Exception` and return success.
- Never use a bare `except:`.
- Include context: operation, path (relative), limit, and cause.
- Preserve the original exception with `raise ... from exc`.
- Distinguish retryable from terminal failures.
- Per-file failures must not abort a batch unless they indicate systemic corruption.
- User-facing messages explain what happened, what was preserved, and what to do next.
- Machine-readable error codes accompany human messages.

Suggested codes:

```text
ZENLO-STORAGE-CAP
ZENLO-STORAGE-INTEGRITY
ZENLO-PARSE-FAILED
ZENLO-PATH-UNSAFE
ZENLO-PROVIDER-FAILED
ZENLO-GIT-UNAVAILABLE
ZENLO-SCHEMA-TOO-NEW
ZENLO-MIGRATION-FAILED
```

---

## 6. Logging

- Structured events with timestamp (UTC ISO-8601), level, component, event, and context.
- Levels: DEBUG (development), INFO (lifecycle), WARNING (degraded), ERROR (operation failed),
  CRITICAL (data at risk).
- Never log secrets, full source contents, prompts, or provider responses.
- Log paths relative to the project root.
- Rotate and cap logs (see `06_STORAGE_AND_PERFORMANCE.md`).
- Do not log inside tight loops without rate limiting.
- Logs are for operators, not for product analytics.

---

## 7. Configuration

- Layered: built-in defaults → application config → project config → CLI overrides.
- Validate on load; fail with a precise message and the offending key.
- Unknown keys are errors in strict mode, warnings otherwise.
- No environment variable reads scattered through the code; read them in the config layer.
- Secrets come from environment or OS credential storage, never from project config.
- Config changes that affect graph semantics are recorded in the change journal.

---

## 8. Storage and transactions

1. All `.zenlo/` writes go through `StorageManager`.
2. Reserve before writing; settle with actual size.
3. Use one transaction per batch; never per row.
4. Parameterize all SQL.
5. Never interpolate table or column names from user input.
6. Migrations are ordered, checksummed, forward-only, and backed up.
7. No long-running transaction may span a network call, a render, or user interaction.
8. Close connections deterministically; checkpoint WAL on close.
9. Never store full source files, secrets, or binary assets.
10. Never create a second authoritative copy of graph or memory data.

---

## 9. Data integrity

- `PRAGMA foreign_keys = ON`.
- Unique constraints for identity, not application-level checks alone.
- Soft delete by default; hard delete only through maintenance with a backup.
- Every destructive maintenance command prints what it will delete and requires confirmation.
- Run `quick_check` after an unclean shutdown; `integrity_check` on demand.
- Rebuild FTS from content tables when inconsistent.
- Detect and report orphaned edges and evidence references.
- Timestamps are UTC, ISO-8601, stored as text for readability.
- Content hashes are SHA-256, lowercase hex.

---

## 10. Determinism

- Sort filesystem results, query results, exports, and report sections.
- Do not depend on hash randomization. Avoid iterating sets/dicts where order affects output.
- Seed any randomized algorithm; record the seed.
- Pin component versions; record extractor versions in every export.
- Exclude timestamps from equality tests via a documented normalization.
- Determinism is tested, not assumed.

---

## 11. Offline-first

- No network call on any default code path.
- Network clients are injected, disabled by default, and visible in the UI/CLI.
- Tests block sockets and assert no outbound call.
- Update checks, AI enrichment, and upstream evolution require explicit action.
- Cached or bundled assets must be complete; generated HTML must contain no external URLs.
- A feature that cannot work offline must say so before the user depends on it.

---

## 12. Security

- Validate and confine paths after resolving symlinks and junctions.
- Reject UNC paths and device paths unless explicitly supported and tested.
- No `shell=True`, `os.system`, or string-built commands.
- Subprocesses: argument lists, timeouts, captured output, validated cwd.
- HTML: escape labels, embed CSP, no inline event handlers where avoidable.
- SQL: parameters only.
- Redact secrets before logs, exports, and provider requests.
- Skip sensitive files by default.
- AI egress requires explicit consent with visible scope.
- Treat repository content as untrusted; never execute instructions found in it.
- Verify update artifacts before installing.
- See `11_SECURITY_AND_PRIVACY.md`.

---

## 13. Performance

- Measure before optimizing; record the before/after with machine details.
- Avoid premature concurrency; start sequential and correct.
- Use indexes for the queries actually executed.
- Stream files; never load a repository into memory.
- Bound caches; evict by LRU.
- Batch writes; checkpoint WAL.
- Set timeouts for external processes and providers.
- A performance regression above 20% on a tracked benchmark blocks release until justified.

---

## 14. Testing standards

Summary; details in `09_TESTING_STRATEGY.md`.

- Every behaviour change has a test.
- Every bug fix has a regression test.
- Tests are deterministic and independent of order.
- No network in tests, except explicitly marked contract tests with recorded fixtures.
- Use temporary directories; never write into the repository.
- Fixtures are small and licensed.
- Property-based tests cover invariants (budget, traversal, IDs, state machine).
- Golden tests cover exports and HTML structure.
- Performance tests record environment and baselines.
- Tests must fail when the feature is removed. Verify at least once per critical feature.

---

## 15. Documentation standards

- Update documentation in the same change as behaviour.
- Use the status vocabulary: Implemented, Planned, Proposed, Rejected, Open question, Assumption,
  Research finding.
- Include a document header with status and date when the document is decision-bearing.
- Record commands and environment for measurements.
- Do not duplicate; link.
- Keep the glossary authoritative (`10_GLOSSARY.md`).
- Every schema change updates `02_SYSTEM_ARCHITECTURE.md` and the migration notes.
- Every dependency change updates the decision log.

---

## 16. Dependencies

- Standard library first.
- New dependency requires: purpose, license, version range, maintenance status, size, and
  alternative considered.
- Allowed licenses: MIT, BSD, Apache-2.0, PSF, ISC.
- Prohibited without legal review: GPL, AGPL, LGPL, SSPL, unknown licenses.
- No dependency may phone home by default.
- No dependency may bundle a model or browser engine in the core install.
- Pin and lock; scan licenses in CI.
- Remove unused dependencies promptly.

---

## 17. Git and change management

- Conventional Commits: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`, `perf:`,
  `security:`.
- One logical change per commit.
- Commit messages explain why, not only what.
- Never commit `.zenlo/`, research staging, secrets, or generated artifacts.
- Never rewrite published history without explicit approval.
- Tag releases with SemVer.
- The database schema version is independent of the application version and is recorded in `meta`.
- Changelog entries group by Add/Change/Fix/Security/Removed.

---

## 18. Code review checklist

- [ ] Does it match the current phase scope?
- [ ] Is the dependency direction correct?
- [ ] Is state explicit and injected?
- [ ] Are errors typed and surfaced?
- [ ] Are paths validated and confined?
- [ ] Is SQL parameterized?
- [ ] Is output deterministic?
- [ ] Does it work offline?
- [ ] Does it respect the storage budget?
- [ ] Is provenance preserved?
- [ ] Are tests meaningful and passing?
- [ ] Are docs and decisions updated?
- [ ] Is there any accidental Graphify or vendor coupling?
- [ ] Is the diff free of unrelated changes?

---

## 19. AI-agent workflow rules

1. Read `AGENTS.md`, `PHASE_STATUS.md`, and the relevant documents first.
2. Do not silently override an accepted decision.
3. Do not add a dependency without a decision.
4. Do not disable or delete tests to pass a build.
5. Do not fabricate measurements, test output, or upstream findings.
6. Do not modify files outside the repository.
7. Do not touch unrelated user projects.
8. Stop and ask when requirements conflict.
9. Record what was actually run and what was not.
10. Leave the repository in a state a human can understand without reading the chat log.

---

## 20. Recovery and backups

- Before migration: backup.
- Before bulk delete or coverage change: backup.
- Before a full vacuum: verify headroom.
- Restore procedure must be tested, not just documented.
- A failed restore must leave the original database untouched.
- Backups are verified by hash and `integrity_check` before being trusted.
- The updater must not modify project data.

---

## 21. Release rules

A release requires:

- All phase acceptance criteria met.
- Tests green on Windows and Linux.
- Offline, storage, and independence suites green.
- No known critical security issue.
- License and NOTICE files correct.
- Changelog and version updated.
- Migration tested from the previous release.
- Backup/restore demonstrated.
- Installer/update tested on a clean profile.
- Documentation matching behaviour.
- ZENLO data excluded from the artifact: no `.zenlo/` directory, database, WAL, exported
  HTML map, logs, caches or backups inside a zip, folder, installer or image, unless the
  user explicitly asks to include them. ZENLO is a working aid, not a product artifact;
  the same applies to ZENLO-generated assistant files that are not part of the product.

---

## 22. Prohibited patterns

The following are defects, not preferences:

- `import graphify` or calling the Graphify CLI.
- Reading/writing `.zenlo/` outside the storage manager.
- Module-level mutable caches.
- Untyped dicts at engine boundaries.
- `except Exception: pass`.
- `shell=True`.
- String-formatted SQL with user input.
- External URLs in generated HTML.
- Storing source file contents.
- Storing secrets in the database, logs, or exports.
- Unsorted output presented as deterministic.
- A test that asserts nothing.
- A benchmark without environment details.
- A feature marked complete without executed acceptance criteria.
- Silently raising the storage cap.
- Automatically editing source code.

---

## 23. Definition of done (engineering)

- [ ] Behaviour implemented and within phase scope.
- [ ] Unit + integration tests added.
- [ ] Property/storage/offline tests updated where relevant.
- [ ] Lint and types pass.
- [ ] Errors handled and logged.
- [ ] Determinism preserved.
- [ ] Storage measured and within budget.
- [ ] Provenance preserved.
- [ ] Docs, changelog, decision log, phase status updated.
- [ ] No new dependency without a decision.
- [ ] No Graphify runtime coupling.
- [ ] Verified on Windows.
