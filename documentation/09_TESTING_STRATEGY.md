# 09 — Testing Strategy

| Field | Value |
|---|---|
| Document | Testing architecture and required test categories |
| Status | Batch 2 suite implemented (139 tests); the broader layers below remain the target design |
| Version | 1.1 (2026-11-25) |
| Related | `08_ENGINEERING_RULES.md`, `06_STORAGE_AND_PERFORMANCE.md`, `05_INDEPENDENCE_AND_EVOLUTION_STRATEGY.md` |

> ZENLO's promises are unusual: a hard storage cap, offline operation, determinism, provenance, and
> independence. Each promise needs a test that would fail loudly if it were broken. A test suite that
> only checks "the function returns something" does not protect the product.

---

## 1. Principles

1. **Test the promises, not the implementation.** Assert observable behaviour and invariants.
2. **Every critical claim has an executable check.** If it cannot be tested, it is not a guarantee.
3. **Deterministic tests.** No sleeps for correctness, no network, no order dependence.
4. **Small fixtures, realistic shapes.** Include Unicode, long paths, deep nesting, and polyglot
   files.
5. **Fail closed.** A test that cannot run must fail or skip with a recorded reason, never silently
   pass.
6. **Fast feedback, slow gates.** Unit tests run in seconds; storage, crash, and performance suites
   are separate jobs.
7. **No vanity coverage.** Coverage is a floor, not a goal.

### 1.1 Batch 2 implemented suite (2026-11-25)

The first executable suite is flat under `tests/` and covers the vertical slice. It is not yet
organized into the layer folders below.

| Module | Tests | Primary promise protected |
|---|---:|---|
| `test_cli.py` | 11 | Commands work as a user runs them, with correct exits and JSON |
| `test_export.py` | 13 | Offline HTML, CSP, escaping, deterministic payload, export confinement |
| `test_foundation.py` | 20 | Config, IDs, path safety, hashing, immutable records |
| `test_graph.py` | 22 | Schema/checksum, provenance, edge integrity, traversal, reopen, tamper rejection |
| `test_independence.py` | 8 | No forbidden runtime imports, shell, network, or layer inversion |
| `test_init.py` | 13 | Non-destructive initialization, cap clamping, status |
| `test_parser.py` | 10 | Exact extraction facts, imports, spans, syntax-error recovery |
| `test_scan.py` | 16 | Determinism, exact counts, idempotence, add/modify/delete/rename, exclusions |
| `test_storage.py` | 18 | Exact cap boundary, reservations, atomicity, confinement, rollback |
| `test_windows.py` | 8 | Unicode/spaces, CRLF, junctions, deep paths, case-insensitive reopen |
| **Total** | **139** | |

Recorded command and result:

```powershell
.\.venv\Scripts\python.exe -m pytest
# 139 passed in 9.08s
```

Environment: Windows 11 `10.0.26200`, CPython 3.13.14. Details are in
`development/CHANGELOG.md` and `tests/README.md`.

Not yet covered: property-based tests, golden snapshots, multi-project isolation, crash injection,
migration rehearsal, Python 3.12/Linux CI, browser-level offline/accessibility checks, and
performance baselines.

---

## 2. Test layers

| Layer | Purpose | Speed | Runs |
|---|---|---|---|
| Unit | Pure logic, parsing of facts, IDs, budget math | Milliseconds | Every change |
| Property-based | Invariants over generated inputs | Seconds | Every change |
| Golden | Stable outputs (exports, HTML structure, briefs) | Seconds | Every change |
| Integration | Multiple components with real SQLite and temp files | Seconds–minutes | Every change |
| Storage | Cap, eviction, crash, backup/restore | Minutes | Every change / nightly |
| Offline | No network dependency | Seconds | Every change |
| Independence | No Graphify/OpenCode/Ollama coupling | Seconds–minutes | Every change |
| Isolation | Multi-project separation | Seconds | Every change |
| Change/impact | Incremental correctness | Minutes | Every change |
| Security | Paths, SQL, HTML, redaction, egress | Seconds | Every change |
| Performance | Targets and regressions | Minutes | Nightly / release |
| Recovery | Kill, corrupt, restore | Minutes | Nightly / release |
| Protocol | MCP schemas and permissions | Seconds | Every change |
| Accessibility | Keyboard and contrast | Seconds–minutes | Release |

---

## 3. Proposed test layout

```text
tests/
├── conftest.py
├── unit/
├── property/
├── golden/
├── integration/
├── storage/
├── offline/
├── independence/
├── isolation/
├── change/
├── memory/
├── semantic/
├── visualization/
├── security/
├── recovery/
├── protocol/
├── windows/
├── perf/
└── fixtures/
    ├── python_basic/
    ├── js_ts_mixed/
    ├── polyglot_small/
    ├── rename_case/
    ├── unicode_paths/
    ├── deep_tree/
    └── large_generated/      # generated at test time, not committed
```

`tests/README.md` records the layout and how to run each category. Fixtures are small, licensed, and
contain no secrets.

---

## 4. Unit tests

Cover:

- ID normalization, collision salting, idempotence.
- Path normalization, long-path handling, case behavior.
- Language detection (extension, filename, shebang).
- Ignore-rule matching (`.gitignore`, `.zenloignore`, defaults).
- Node/edge record validation.
- Budget arithmetic (reserve/settle/release).
- Eviction ordering.
- Memory state machine transitions.
- Evidence requirement rules.
- Brief section ordering.
- Query ranking and truncation.
- Relation filters and depth parsing.

Rules:

- No database unless the unit is a SQL builder tested against an in-memory database.
- No filesystem except `tmp_path`.
- No mocking of the unit under test.

---

## 5. Property-based tests

Use Hypothesis. Required invariants:

| Invariant | Why |
|---|---|
| `usage.total ≤ CAP` after any sequence of reserve/settle/release/write | The hard cap |
| Reservations conserve bytes (no leaks, no double-settle) | Accounting correctness |
| Traversal always terminates and respects depth/result caps | Safety |
| Node public IDs are unique within a project | Graph integrity |
| ID normalization is idempotent | Stability |
| Rename preserves node identity and updates references | History correctness |
| Memory transitions only follow the allowed state machine | Provenance |
| `inferred` items can never become `active` without a human action | Trust |
| Export of the same snapshot is byte-identical after timestamp normalization | Determinism |
| Generated HTML contains no `http://` or `https://` references | Offline |
| Path confinement rejects `..`, symlink escape, UNC, and device paths | Security |
| FTS content matches the base table after rebuild | Index integrity |

Example shape:

```python
@given(st.integers(min_value=0, max_value=200 * 1024 * 1024))
def test_reservation_never_exceeds_cap(size, budget):
    budget.reset(cap=100 * 1024 * 1024)
    try:
        budget.reserve(StorageCategory.EXPORT, size)
    except StorageBudgetExceeded:
        assert budget.usage().total <= budget.cap
    else:
        assert budget.usage().total + size <= budget.cap
```

Property tests must use a fixed profile in CI and a deeper profile locally.

---

## 6. Golden tests

Golden files cover:

- Graph JSON export (normalized timestamps and versions).
- Project brief Markdown.
- Impact report Markdown.
- HTML structure: presence of embedded JSON, CSP meta tag, no external URLs, expected controls.
- Diagnostics output (redacted).
- Memory Markdown export.

Rules:

- Golden files are reviewed like code.
- A golden update requires a reason in the test or commit.
- Never normalize away a meaningful difference (e.g., a dropped node).

---

## 7. Integration tests

End-to-end slices with real components:

1. `init → scan → query → export → reopen → query`.
2. `scan → modify file → refresh → assert diff`.
3. `scan → rename → refresh → assert identity`.
4. `memory add → link → verify → brief → reindex → memory intact`.
5. `impact → report → assert evidence`.
6. `backup → corrupt → restore → assert counts`.
7. `init project A and B with identical content → assert isolation`.

Use temporary project roots and a temporary application data directory. Never touch the developer's
real `%LOCALAPPDATA%\Zenlo`.

---

## 8. Storage tests

This suite protects the 100 MiB rule and data safety.

### 8.1 Cap

- Generate synthetic projects (1k, 10k, 50k files as marked slow tests).
- Assert `.zenlo/` ≤ 100 MiB after scan, export, memory, and backup.
- Assert the cap holds during the operation, not only after.
- Assert the error is `StorageBudgetExceeded` with remedies when it cannot hold.

### 8.2 Eviction

- Fill cache, exports, logs, and backups.
- Request a write that requires space.
- Assert eviction order: temp → cache → stale exports → logs → backups.
- Assert authoritative data untouched.

### 8.3 Crash safety

- Inject a fault after each stage of a batch (before commit, during commit, after commit, before
  settle).
- Kill a subprocess with `os._exit` or a test hook.
- Reopen; run `PRAGMA quick_check`.
- Assert committed batches exist and the interrupted batch is absent.
- Assert reservations do not leak.

### 8.4 WAL

- Assert WAL is checkpointed after a scan.
- Assert WAL size is counted.
- Assert a read-only reader does not block a checkpoint indefinitely (timeout behavior).

### 8.5 Backup/restore

- Create backup; verify hash.
- Corrupt the database; restore.
- Assert node, edge, memory, and FTS counts.
- Assert restore failure leaves the original untouched.

### 8.6 No source copies

- Scan a fixture with unique marker strings.
- Search the database and exports for those strings.
- Assert they do not appear (except in permitted evidence snippets, if a future design allows them
  with a documented cap — default is none).

### 8.7 Accuracy

- Compare reported usage to an independent walk; tolerance 2% or 1 MiB, whichever is larger.

---

## 9. Offline tests

### 9.1 Socket guard

```python
@pytest.fixture
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Network access is forbidden in offline tests")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
```

Apply to scan, query, memory, export, and visualization tests.

### 9.2 URL scan

- Assert generated HTML contains no `http://`, `https://`, `//cdn`, `src="http`, or `@import url(`.
- Assert no external font, image, or script references.

### 9.3 Subprocess offline run

Run a smoke test in a subprocess with a sitecustomize that blocks sockets. A fixture-level monkeypatch
is not enough if a library opens a connection in a background thread.

### 9.4 Optional integrations absent

- Run the core suite with MCP, OpenCode, and Ollama unavailable.
- Assert clear capability reporting.

---

## 10. Independence tests

Required from Phase 1:

| Test | Method |
|---|---|
| No `graphify` import | Static AST scan of `src/`; assert no import |
| No `graphify` in dependencies | Parse lock file and built metadata |
| No `graphify` in wheel | Build wheel; inspect names and contents |
| No `graphify` process call | Scan strings for `graphify` in subprocess arguments |
| Import trap | Place a fake `graphify` package that raises on import; run core smoke suite |
| Clean environment | Create a venv with only ZENLO deps; run CLI smoke |
| Optional hosts absent | Mask OpenCode/Ollama; run core |
| Attribution | If `vendor/` exists, assert LICENSE, NOTICE, headers, registry entry |
| Adapter replaceability | Inject a fake adapter; run contract tests |

The string `graphify` may appear only in research docs, provenance records, disabled evolution source
definitions, and dev-only parity tooling. The independence test asserts this allowlist.

---

## 11. Project isolation tests

- Two projects with identical paths, file names, symbol names, and content.
- Scan both.
- Assert separate databases and separate public ID namespaces at the storage level.
- Query project A; assert no node from B.
- Add memory to A; assert B unaffected.
- Delete A's `.zenlo/`; assert B still works.
- Rename A's root; assert registry updates without touching B.
- Run concurrent read-only queries on both.

Isolation is a product promise; a shared cache keyed only by path would break it. Tests must catch
that.

---

## 12. Change and impact tests

### 12.1 Change fixtures

- Add, modify, delete, rename (Git and non-Git).
- Case-only rename on Windows.
- Change inside one function of a large file.
- Change an imported symbol's signature.
- Delete a file still imported by another.
- Change an ignore file so files enter/leave the corpus.
- Change a file while ZENLO is stopped.
- Burst of 1,000 events; assert coalescing and no lost final state.

### 12.2 Impact

- Labelled fixture with known reverse dependencies.
- Assert direct vs transitive classification.
- Assert evidence site is the call/import line, not the declaration.
- Assert depth and result caps with truncation disclosure.
- Assert cycles do not hang or duplicate.
- Assert inferred test suggestions are labelled inferred.

---

## 13. Memory and provenance tests

- Allowed and forbidden state transitions.
- `inferred` forced to `proposed`/`unverified`.
- Human acceptance records actor and timestamp.
- Supersession chain integrity.
- Evidence required for inferred items.
- Duplicate detection by content hash.
- Brief includes only active/verified items, with citations and freshness.
- Reindex and graph rebuild do not delete memory.
- Contradiction detection produces a flag, not an automatic merge.
- Markdown round-trip preserves front matter, evidence, and state.

---

## 14. Semantic provider tests

- Contract tests with a fake HTTP server or recorded responses; no live network in CI.
- Null provider: all core commands work.
- Consent gate: no request without explicit scope.
- Redaction: secrets never appear in the request payload.
- Cache: identical request hits cache; model/prompt change invalidates.
- Failure: 429/500/timeout handled with bounded retry and no partial writes.
- Token accounting recorded.
- Prompt injection: repository text instructing the model to exfiltrate data cannot trigger a tool
  call or additional request.
- Response schema validation: malformed output is rejected, not coerced silently.

---

## 15. Visualization and accessibility tests

- HTML is a single file.
- No external references.
- Embedded data parses and matches the snapshot counts.
- Search and filters return expected nodes (headless DOM test if available, otherwise unit-test the
  data projection and a manual checklist).
- Node budget and aggregation are disclosed.
- Keyboard focus order and ARIA labels exist for primary controls.
- Contrast ratios meet WCAG 2.1 AA for defined palettes.
- Reduced-motion preference is respected.
- Rendering is deterministic: same snapshot and options produce the same layout coordinates.

---

## 16. Security tests

- Path traversal (`..`, encoded variants), symlink escape, junction escape, UNC, device paths.
- SQL injection attempts through names and queries (must be parameterized).
- HTML injection through node labels, memory titles, and file paths.
- Secret redaction across common formats (API keys, tokens, private keys, connection strings).
- Sensitive file skip patterns.
- Subprocess argument injection (filenames with spaces, quotes, `&`, `|`).
- Provider egress scope and consent.
- Zip/archive bomb limits if archives are ever read.
- MCP path confinement and permission checks.
- Update manifest tampering (hash mismatch, path traversal, version downgrade).

---

## 17. Performance tests

- Separate `perf` marker; not in the default fast job.
- Fixtures: 1k, 10k, 50k synthetic files; a 100k-edge graph.
- Warm-up run, then five measured runs.
- Record p50, p95, max, standard deviation, RSS, database size, WAL size.
- Capture CPU, RAM, disk, OS build, Python and package versions.
- Compare against the committed baseline for the same machine class; fail on >20% regression unless
  justified.
- Never compare across machines without labeling it.
- Store results in `development/` or a dedicated benchmark artifact, with date and commit.

Provisional targets are in `06_STORAGE_AND_PERFORMANCE.md`. They become release gates only after
Phase 1 establishes a baseline.

---

## 18. Windows-specific tests

ZENLO is Windows-first. CI must run on Windows.

- Paths longer than 260 characters.
- Unicode filenames and directories.
- Case-only rename and case-insensitive collisions.
- File locked by another process during scan/refresh.
- Antivirus-style sharing violations and retry behavior.
- CRLF and mixed line endings (hash changes are expected; IDs must not).
- Drive-letter case differences.
- Junction and symlink handling.
- Reserved names (`CON`, `PRN`, `AUX`, `NUL`) in paths.
- Long path prefix handling (`\\?\`).

---

## 19. Recovery tests

- Kill during scan, refresh, export, backup, restore, and migration.
- Simulate disk full (fault injection at the storage layer).
- Corrupt the database header; assert detection and read-only mode.
- Corrupt the FTS index; assert rebuild.
- Delete an artifact; assert regeneration.
- Simulate a stale lock; assert takeover policy.
- Simulate a schema newer than the app; assert refusal with a clear message.

---

## 20. Upgrade, migration, and rollback tests

- Migrate a database from every released schema version to the current one.
- Assert pre-migration backup exists and restores.
- Assert migration failure rolls back and leaves the original usable.
- Assert downgrade refusal when the schema is newer.
- Update a test installation: stage, verify, switch, health check.
- Fail the health check; assert automatic revert.
- Roll back the app with a migrated database; assert the documented warning and backup restore path.
- Repair reinstalls app files and leaves project data untouched.

---

## 21. MCP and protocol tests

- Tool schemas match the documented protocol version.
- Unknown tool returns a structured error.
- Invalid arguments are rejected.
- Read-only tools cannot mutate.
- Write tools require enablement and are audited.
- Responses include provenance, staleness, and truncation.
- Path arguments are confined.
- Large responses respect size/token budgets.
- Version mismatch produces an actionable error.

---

## 22. CI design

### 22.1 Jobs

| Job | Matrix | Contents |
|---|---|---|
| lint | 1 OS | Ruff format check, Ruff lint |
| types | 1 OS | Pyright |
| unit | Windows + Ubuntu × Python 3.12, 3.13 | Unit, property, golden, integration |
| offline | Windows + Ubuntu | Offline and URL scan |
| storage | Windows + Ubuntu | Cap, eviction, crash, backup |
| independence | Windows + Ubuntu | Import/dependency/wheel/clean-env checks |
| isolation | 1 OS | Multi-project |
| security | 1 OS | Paths, redaction, HTML, injection |
| protocol | 1 OS | MCP contract |
| perf (nightly) | Reference machine | Benchmarks and regression report |

### 22.2 Rules

- No network in tests except explicitly marked provider contract tests using local fixtures.
- Fail fast on lint and types.
- Upload diagnostics and the failing database on failure (redacted).
- Pin action versions.
- Cache dependencies by lock hash.
- No blind retries. A flaky test is quarantined with an issue and fixed.

---

## 23. Coverage policy

- `foundation/`: ≥ 90% line coverage.
- `core/storage_manager/`, budget math, state machine: 100% branch coverage of critical paths.
- Core engines: ≥ 85% line coverage.
- Adapters: ≥ 75%, with contract tests.
- UI: behavioural tests, no coverage target.
- Coverage is measured per package, not only globally.

A line covered by a test that asserts nothing is not covered in any meaningful sense.

---

## 24. Flaky test policy

1. A flaky test is a defect.
2. Quarantine it with an issue and an owner.
3. Do not add retries to hide it.
4. Fix within the current phase.
5. Timing tests use tolerances and are marked serial.
6. Filesystem timing tests must not assume sub-second resolution.

---

## 25. Test data and privacy

- No real user data, credentials, or proprietary code in fixtures.
- Use synthetic names and content.
- Scrub absolute paths from golden files.
- Redact machine-specific details except in perf reports, which record them intentionally.
- Generated large fixtures are created at test time and deleted afterward.

---

## 26. Phase mapping

| Phase | Required new suites |
|---|---|
| 1 | Unit, property, golden, integration, storage, offline, independence, isolation, Windows, perf baseline |
| 2 | Memory lifecycle, provenance, brief, Markdown round-trip |
| 3 | Change, rename, crash, impact, watcher storm, Git fixtures |
| 4 | Provider contract, consent, redaction, cache, injection |
| 5 | MCP protocol, permissions, OpenCode config idempotence |
| 6 | UI integration, accessibility, multi-project UX |
| 7 | Evolution proposals, sandbox isolation, updater failure injection, rollback |
| 8 | Full regression, clean-environment independence, release checklist |

---

## 27. Anti-patterns

- Testing private implementation details instead of behaviour.
- Mocking the database and then claiming storage correctness.
- Snapshot tests with no assertions about content.
- Tests that pass when the feature is deleted.
- Sleeping to wait for a watcher.
- Depending on test execution order.
- Writing into the repository during tests.
- Network calls in unit tests.
- Giant committed fixtures.
- Coverage theatre.
- Ignoring a failing test because "it is flaky".

---

## 28. Local commands (target)

```powershell
pytest -q                                   # fast suite
pytest -m "not slow and not perf" -q        # default CI
pytest -m storage -q                        # storage and cap
pytest -m offline -q                        # offline guarantees
pytest -m independence -q                   # independence
pytest -m perf --benchmark-only             # performance (nightly)
ruff check .
ruff format --check .
pyright
```

These commands become real in Phase 1. They are listed here as the contract the implementation must
satisfy.

---

## Batch 3A executed (2026-11-26)

### What is actually run

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider --no-header -rN          # CPython 3.13.14
.\.venv312\Scripts\python.exe -m pytest -p no:cacheprovider --no-header -rN      # CPython 3.12.10
.\.venv\Scripts\python.exe -m pytest -m "not browser and not scale"             # CI mode
.\.venv\Scripts\python.exe -m pytest -m browser                                 # real headless Chrome, offline
.\.venv\Scripts\python.exe -m pytest -m scale                                   # generated large fixture (ZENLO_RUN_SCALE=1)
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pyright
node scripts\browser_offline_check.mjs <export.html>                            # standalone CDP harness
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify_foundation.ps1
```

In this repository snapshot the test tree is smaller than the full strategy below describes: the
reliability, scale, browser-offline suites and the `scripts/` helpers (`generate_scale_fixture.py`,
`benchmark_scale.py`, `browser_offline_check.mjs`, `verify_foundation.ps1`) are **not included**.
No pass count is claimed for them here. The suite that is included passes on CPython 3.12.10;
run `.\.venv\Scripts\python -m pytest` for the current number (never hard-code it in a claim).

### New categories now exercised

- **Reliability/crash safety** (`test_reliability.py`): transaction rollback; interrupted graph
  insertion (SQLite progress handler); interrupted scan keeps last good snapshot + marks run
  failed; **interrupted migration rolls back**; WAL growth + truncating checkpoint; WAL/shm exact
  accounting; WAL-safe ceiling; scan refusal when DB already exceeds ceiling; **concurrent
  reader** + `try_checkpoint`; interrupted export preserves last good file; `os.replace` atomicity;
  controlled failures at scan, graph insertion, export, DB transaction, storage reservation,
  migration.
- **Backup/restore**: `backup_to`/`backup_database`/`restore_database`; consistent snapshot;
  integrity + FK after restore; graph identical; corrupt-backup rejection; no overwrite; WAL/SHM
  cleanup; retained pre-restore; backups counted.
- **Migration rehearsal**: current v1 reopen + checksum; temporary ordered **v1→v2**; applied
  checksum; failure rollback; interruption rollback; reopen; **restore from pre-migration backup**;
  integrity; `SCHEMA_VERSION`/`user_version`. (No shipped v2.)
- **Scale** (`test_scale.py`, `scripts/benchmark_scale.py`): the intended design (deterministic
  500/1,000/2,000; exact storage; integrity after scan/export; `.zenlo/` ≤ cap; not golden) - not
  included in this repository.
- **Real offline browser** (`test_browser_offline.py`, `scripts/browser_offline_check.mjs`): real
  headless Chrome/Edge via DevTools protocol; `file://`; `Network.emulateNetworkConditions`
  offline; remote blocked; render/search/select/details/pan/zoom; CSP; no external assets; no
  loading failures; no console errors/exceptions; no remote requests; **no Playwright/Puppeteer/
  npm; no permanent external runtime dependency**. Verified 68-node + **2,000-file 20,519-node /
  17.1 MB**. Chrome 158.0.8127.37. Skips recorded if no Node/Chrome.
- **Python 3.12 + 3.13**: CPython 3.12.10 + 3.13.14; `requires-python>=3.12`.
- **CI**: the intended matrix is Windows + Ubuntu × 3.12 + 3.13, but **no CI workflow is included in
  this repository**; **remote execution was not performed and Linux was not executed**. Windows
  was executed locally.

### Still NOT covered (honest)

Linux execution (config only); remote CI; real OS power-loss (injected failures + rollback only);
antivirus/sharing-violation retries; stale-lock takeover; FTS rebuild; filtered/focused export;
accessibility audit; property-based/golden tests; concurrency beyond one reader + one writer;
Python versions other than 3.12/3.13; Pyright strict; coverage gate.


---

## Batch 3B executed tests

167 passed + 1 skipped on CPython 3.12 + 3.13; Ruff/format/Pyright/validator green. New language
fixture (`tests/fixtures/mixed_languages`) tests normal + malformed + empty + Unicode-compatible
inputs, aliased/relative/unresolved/external imports, re-exports, structured key paths, Markdown
hierarchy, all new queries with pagination, FTS bound, v1->v2 migration on copied DB, storage cap,
determinism, offline browser (no remote/console errors), and no project-code execution.
