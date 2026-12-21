# 06 — Storage and Performance

| Field | Value |
|---|---|
| Document | Storage budget, SQLite design, incremental indexing, performance |
| Status | Design plus Batch 2 implementation of exact-byte accounting, reservations, atomic writes, and hard-cap enforcement; category budgets, eviction, backups, and reconciliation remain proposed |
| Version | 1.2 (2026-11-26) |
| Related | `02_SYSTEM_ARCHITECTURE.md`, `03_TECHNICAL_DECISIONS.md`, `09_TESTING_STRATEGY.md` |

> **Hard rule.** All ZENLO-generated data for one project must stay at or below **100 MiB
> (104,857,600 bytes)**. This is an enforced limit, not a warning. The design below explains how the
> limit is measured, reserved, enforced, and recovered from.

---

## 1. Scope of the limit

### 1.1 Counted

Everything under `<project>/.zenlo/`:

- the SQLite database, including FTS tables and free pages;
- the write-ahead log (WAL) and shared-memory file;
- parse caches and any derived indexes;
- generated HTML, Markdown reports, briefs, and exports;
- logs;
- backups;
- temporary files and lock files;
- any other file ZENLO creates for that project.

### 1.2 Not counted

- The user's source code, dependencies, build outputs, and `.git/`.
- The shared ZENLO application installation (`%LOCALAPPDATA%\Zenlo\app\...`).
- Application-level registry, update staging, and evolution staging (bounded separately).
- The user's own backups stored outside `.zenlo/`.

If ZENLO itself is analysed as a project, its `.zenlo/` counts against the ZENLO project, not
against the application installation.

### 1.3 Unit definition

- 1 MiB = 1,048,576 bytes.
- 100 MiB = 104,857,600 bytes.
- All budget math uses bytes; display may use MB/MiB with a label.

---

## 2. Project data layout

Implemented in Batch 2:

```text
<project>/.zenlo/
├── zenlo.db              # authoritative: code facts, graph, metadata
├── zenlo.db-wal          # SQLite WAL (transient, counted)
├── zenlo.db-shm          # SQLite shared memory (transient, counted)
├── zenlo.toml            # project configuration
├── exports/
│   └── zenlo-graph.html  # offline visualization (configurable filename)
├── logs/                 # created; no log writer yet
└── tmp/                  # atomic-write staging, counted
```

Planned, not yet created:

```text
<project>/.zenlo/
├── lock                  # writer lock (PID, timestamp, host)
├── VERSION               # data format version
├── exports/
│   ├── BRIEF.md          # deterministic project brief
│   └── impact-*.md       # generated impact reports
├── cache/
│   ├── parse/            # only if a file-based cache is used
│   └── artifacts/        # rendered/temporary artifacts
├── logs/
│   └── zenlo.log         # bounded, rotated
└── backups/
    └── zenlo-<ts>.db.gz  # bounded rolling backups
```

The database is the authoritative store. Files outside it are derived, disposable, or backups.
Batch 2 stores extracted facts in SQLite, so there is no parse cache directory. Only one
authoritative representation exists.

### 2.1 Implemented enforcement (Batch 2)

- `StorageManager` measures every regular file under `.zenlo/` with `st_size`, does not follow
  symlinks or junctions, and counts `-wal`/`-shm` files when present.
- `reserve(bytes)` holds space before a write; `write_bytes()` reserves the full payload and writes
  through `tmp/` followed by `os.replace`.
- The cap is `min(requested_limit, 104,857,600)`. A project cannot raise it.
- SQLite is additionally constrained with `PRAGMA max_page_count` and a budget check before commit.
- A failed write or graph replace rolls back and does not leave a partial file or half-deleted graph.
- Export targets are confined to `.zenlo/exports/*.html`.

Measured on the 12-file fixture after scan + export (2026-11-25): 276,968 bytes across 5 files
(database 176,128; shared memory 32,768; WAL 0; HTML 67,472; TOML 600). After close, transient WAL
and shared-memory files disappear; the remaining tree was 244,200 bytes.

Not implemented: category soft budgets, eviction, backups, parse cache, application-level ledger
reconciliation, and the `zenlo storage` command. The category allocation below remains a proposal.

---

## 3. Budget allocation (proposed, not implemented)

Default allocation of the 100 MiB cap:

| Category | Budget | Notes |
|---|---:|---|
| SQLite main database | 62 MiB | Graph, memory, FTS, ledger |
| SQLite WAL | 6 MiB | Checkpointed aggressively |
| Exports (HTML, briefs, reports) | 12 MiB | HTML is the largest |
| Regenerable cache | 6 MiB | Parse/artifact cache |
| Logs | 2 MiB | Rotated |
| Backups | 8 MiB | Rolling, compressed |
| Temp/headroom | 2 MiB | Temporary writes |
| **Subtotal** | **98 MiB** | |
| Safety reserve | 2 MiB | Never allocated |
| **Total** | **100 MiB** | Hard cap |

Rules:

- Category budgets are soft limits used for planning and eviction. The **total** is hard.
- A category may borrow unused space from another category, except the safety reserve.
- The database may exceed its soft budget only if the total remains under the hard cap and no
  eviction can recover space; it must then warn and reduce other categories first.
- The safety reserve exists because filesystem metadata, SQLite page rounding, and concurrent
  temporary writes make exact accounting impossible.

These splits are **proposals**. They must be validated by the Phase 1 storage benchmark and approved
before release.

---

## 4. Accounting

### 4.1 Measurement (implemented)

`StorageManager.usage()` returns the total bytes of regular files under `.zenlo/`.
`StorageManager.summary()` returns a dictionary with:

```text
root             # absolute .zenlo path
limit_bytes      # effective cap
used_bytes       # sum of regular-file sizes
available_bytes  # limit - used - reserved
reserved_bytes   # active reservations
file_count       # number of measured files
```

`StorageManager.file_usage()` returns a path-to-size map. Measurement rules:

1. Walk `.zenlo/` without following symlinks or junctions.
2. Skip link-like entries; count regular files.
3. Sum `st_size`; include `-wal` and `-shm` when present.
4. Treat the filesystem as truth for enforcement.
5. Never use `st_blocks` alone; Windows allocation and compression vary.

The richer `StorageUsage` model with per-category totals, freelist counts, and a database ledger is
planned, not implemented.

### 4.2 Checks (implemented)

- `check_budget(operation)` raises `StorageBudgetExceeded` when usage is already above the cap.
- `reserve(bytes)` refuses a reservation that would exceed the cap.
- `headroom()` returns free bytes after reservations and an optional extra reserve.
- The graph writer calls a budget check before commit.
- Scan and export call the check before and after their writes.
- `zenlo status` reports usage, limit, available bytes, and database file size.

Planned reconciliation on project open, after scan/export, and on demand is not implemented. There
is no application-level ledger to reconcile yet.

### 4.3 Transparency (implemented subset)

`zenlo status` prints total used, cap, available space, database/WAL/shared-memory sizes, last
indexing run, schema version, and integrity result. `--json` exposes the same data.

`zenlo storage`, per-category usage, eviction candidates, and a reconciliation result are planned.

---

## 5. Reservation protocol

Every write that can grow `.zenlo/` must pass through the storage manager.

Batch 2 implements a simpler version than the target below: `reserve(bytes, purpose)` is a context
manager, `write_bytes()` reserves the full payload, and reservations are released on exit. There is
no category argument, settle step, or eviction planning yet. The API and algorithms in this section
are the target design.

### 5.1 Target API

```python
class Reservation:
    id: str
    category: StorageCategory
    bytes: int
    created_at: str


def reserve(category: StorageCategory, estimated_bytes: int) -> Reservation: ...
def settle(reservation: Reservation, actual_bytes: int) -> None: ...
def release(reservation: Reservation) -> None: ...
```

### 5.2 Algorithm

```text
reserve(category, n):
    usage = measure_or_cached()
    held = sum(active reservations)
    available = cap - safety - usage.total - held

    if n <= available:
        record reservation
        return reservation

    need = n - available
    plan = eviction_plan(need, exclude=category)
    if plan is feasible and approved_by_policy:
        execute plan
        usage = measure()
        available = cap - safety - usage.total - held
        if n <= available:
            record reservation
            return reservation

    raise StorageBudgetExceeded(
        requested=n, available=available, remedy=remedies()
    )
```

### 5.3 Write protocol

```text
1. Estimate the write size (conservative).
2. reserve(category, estimate)
3. Write to .zenlo/tmp/<uuid>, flush and fsync where supported.
4. Measure actual size.
5. If actual > reservation: attempt reserve(delta); if that fails, delete temp and raise.
6. Atomically replace the target.
7. settle(reservation, actual)
8. For SQLite, commit the transaction, checkpoint if needed, then settle with the measured delta.
```

### 5.4 Estimating writes

| Write | Estimate |
|---|---|
| Node upsert | 200 bytes + index overhead, per node |
| Edge upsert | 170 bytes + index overhead, per edge |
| File row | 260 bytes, per file |
| Memory item | body bytes × 2.0 (FTS + row) + 512 |
| HTML export | 1.5 × projected JSON bytes + 200 KiB renderer |
| Backup | current database bytes × 0.6 (compressed) + 64 KiB |
| Log line | actual UTF-8 bytes + 32 |
| Parse cache entry | payload bytes × 1.1 + 256 |

Estimates are deliberately conservative and calibrated in Phase 1. Overestimating is safer than
underestimating.

### 5.5 SQLite specifics

- A transaction's WAL growth is reserved before the batch, based on estimated rows.
- After commit, checkpoint according to policy and settle with measured WAL size.
- If WAL cannot be checkpointed because a reader is active, wait up to the busy timeout, then abort
  the next batch and report.

---

## 6. Eviction policy (planned, not implemented)

Batch 2 does not evict data. It refuses a write that would exceed the cap and reports the condition.
The policy below is the target design for later batches. `purge_temp()` exists as a manual
maintenance helper for `tmp/` only.

Eviction happens only to make room for new writes, never as routine cleanup of authoritative data.

| Priority | Class | Examples | Evictable |
|---|---|---|---|
| 1 | Disposable | `tmp/`, stale lock files, orphaned temp artifacts | Always |
| 2 | Regenerable cache | parse cache, artifact cache | Yes, LRU |
| 3 | Stale exports | old impact reports, old HTML versions, regenerable briefs | Yes beyond the latest 1–2 |
| 4 | Logs | rotated logs beyond the retention window | Yes |
| 5 | Backups | oldest backup beyond the newest 2 | Yes, unless it is the only pre-migration backup |
| 6 | Authoritative | graph nodes/edges, memory, decisions, ledger | **Never automatically** |

Rules:

- Evict the minimum needed, then stop.
- Never evict a backup that is the only pre-migration safeguard; if space is needed, ask the user.
- Never evict memory items or verified knowledge.
- If graph data itself is the problem, switch coverage mode and require a rebuild with consent; do
  not silently delete facts.
- Record every eviction with reason, bytes, and artifacts in the change journal.

### 6.1 Remedies presented to the user

When the cap blocks a write:

1. Purge caches (safe).
2. Delete old exports and logs (safe).
3. Reduce backup retention (safe, with warning).
4. Exclude large directories (requires user choice).
5. Switch to `directory` or `summary` coverage (requires rebuild).
6. Move backups outside `.zenlo/` (requires explicit path).
7. Raise the cap (requires a product decision; conflicts with a core requirement).

ZENLO never silently performs options 4–7.

---

## 7. SQLite physical design

### 7.1 Connection settings

| Setting | Value | Reason |
|---|---|---|
| `journal_mode` | `WAL` | Readers do not block the writer |
| `synchronous` | `NORMAL` | Durable enough with WAL; faster |
| `foreign_keys` | `ON` | Referential integrity |
| `auto_vacuum` | `INCREMENTAL` | Reclaim space without a full rewrite |
| `page_size` | 4096 | Good default; set before first table |
| `temp_store` | `MEMORY` | Avoid temp files on disk |
| `cache_size` | `-16000` (about 16 MiB) | Bounded memory |
| `busy_timeout` | `5000` ms | Handle short lock contention |
| `wal_autocheckpoint` | 1000 pages (about 4 MiB) | Bound WAL growth |
| `mmap_size` | 0 | Avoid mapped memory surprises on Windows |
| `secure_delete` | `OFF` | Performance; secrets are never stored |

### 7.2 Tables and indexes

Logical schema is in `02_SYSTEM_ARCHITECTURE.md`. Physical rules:

- Integer primary keys; `WITHOUT ROWID` only where measurement justifies it.
- Enumerations stored as short `TEXT` (readable) or `INTEGER` (compact). Phase 1 decides; do not mix.
- JSON only for genuinely variable metadata; never for fields that are queried.
- FTS5 external-content tables to avoid duplicating text.
- Partial indexes for active rows (`WHERE deleted_at IS NULL`).
- `ANALYZE` after large imports; store statistics.
- No BLOBs larger than 64 KiB; larger payloads are compressed or rejected.

### 7.3 Size model (estimates, not measurements)

Planning estimates for Phase 1 calibration:

| Entity | Row estimate | Index share | Effective |
|---|---:|---:|---:|
| File | 200 B + path | 60 B | ~260 B + path |
| Node | 140 B | 60 B | ~200 B |
| Edge | 90 B | 80 B | ~170 B |
| Memory item | 1–4 KiB body | FTS ~ body | 2–5 KiB |
| FTS node entry | ~120 B | included | ~120 B |

Projected totals (illustrative, to be validated):

| Project size | Mode | Files | Nodes | Edges | Estimated DB | Est. total `.zenlo/` | Verdict |
|---|---|---:|---:|---:|---:|---:|---|
| Small | full | 2,000 | 15,000 | 30,000 | ~11 MiB | ~21 MiB | Comfortable |
| Medium | full | 10,000 | 80,000 | 200,000 | ~56 MiB | ~80 MiB | Near cap |
| Large | directory | 50,000 | 70,000 | 120,000 | ~35 MiB | ~65 MiB | Fits |
| Very large | summary | 200,000 | 220,000 | 20,000 | ~45 MiB | ~75 MiB | Fits, low fidelity |
| Extreme | summary | 500,000 | 520,000 | 30,000 | ~106 MiB | > cap | Must exclude or reduce |

**Do not present these numbers as measured.** They are a design budget. Phase 1 must build synthetic
fixtures and replace this table with measured values, including the machine and versions.

### 7.4 Compaction

- `PRAGMA incremental_vacuum(N)` after deletions, bounded per run.
- Full `VACUUM` only when free space ≥ database size + safety reserve; otherwise skip and report.
- `VACUUM INTO` a temp file is not allowed inside `.zenlo/` unless the reserve covers both copies.
- Backups are the preferred way to compact: create a backup, verify it, then rebuild the database
  from it if necessary.

---

## 8. Backups and recovery

### 8.1 What is backed up

- The SQLite database (authoritative).
- `config.toml` and `VERSION`.
- Not caches, logs, or exports (regenerable).

### 8.2 When

- Before a schema migration.
- Before destructive maintenance (full vacuum, bulk delete, coverage change).
- On a user request (`zenlo backup`).
- Optionally on a schedule if the user enables it and space permits.

### 8.3 Format

- SQLite backup API or a consistent copy via `VACUUM INTO` when space allows.
- Compress with zlib/gzip; store SHA-256 and schema version alongside.
- Name: `zenlo-YYYYMMDDTHHMMSSZ-<schema>.db.gz`.
- Keep the newest two by default; keep the newest pre-migration backup until the next successful
  migration.

### 8.4 Restore

1. Verify the archive hash.
2. Refuse if the backup schema is newer than the application supports.
3. Copy the current database aside if space permits; otherwise require explicit confirmation.
4. Restore into `zenlo.db` atomically.
5. Run `PRAGMA integrity_check`.
6. Rebuild FTS and derived artifacts.
7. Record the restore event.

### 8.5 Recovery scenarios

| Scenario | Detection | Recovery |
|---|---|---|
| Crash during transaction | WAL replay on open | Automatic; verify `quick_check` |
| Corrupt database | `integrity_check` failure | Read-only mode; restore newest valid backup |
| Corrupt FTS | FTS consistency check | Rebuild FTS from content tables |
| Missing artifact | Manifest/hash mismatch | Regenerate or delete record |
| WAL too large | Size audit | Checkpoint; if blocked, stop writes and report |
| Antivirus file lock | Windows sharing violation | Retry with backoff; then fail with guidance |
| Disk full | OS error | Roll back batch; report; do not corrupt DB |

---

## 9. Incremental indexing design

### 9.1 Goals

- A save updates only what changed and what depends on it.
- No full-project rescan after a save.
- Crash safety: committed batches remain valid.
- Bounded memory: stream files, batch writes.

### 9.2 Refresh algorithm

```text
1. Receive a ChangeBatch (watcher, Git, or reconciliation).
2. Normalize paths; drop .zenlo/, ignored paths, and duplicates.
3. For each path, stat size + mtime_ns.
   - If size and mtime match the stored record, and mtime is older than the
     filesystem granularity guard, mark "touched" and skip hashing.
   - Otherwise hash the content.
4. Compare hash with the stored hash.
   - Same hash: update mtime only; no reparse.
   - Different/absent: reparse.
5. Parse changed files with the extractor registry.
6. Produce FileFacts and a fact-level diff against the stored file facts.
7. Classify: added / modified / deleted / renamed.
8. Apply in one transaction:
   - upsert files;
   - upsert/soft-delete nodes;
   - upsert/soft-delete edges;
   - record change journal entry.
9. Re-resolve affected edges:
   - files that import the changed file (reverse import index);
   - symbols whose qualified names changed;
   - unresolved references that now match.
10. Update FTS for changed nodes.
11. Mark dependent artifacts stale.
12. Checkpoint WAL if the batch was large.
13. Reconcile storage if the batch was large.
```

### 9.3 Dependency invalidation

- Maintain a reverse index: `(imported_file_id) → [importer_file_id]`.
- When a file's exported symbol set changes, mark importers' resolution results stale.
- Re-resolve importers in the same batch if the count is below a threshold (e.g., 200).
- Above the threshold, mark stale and re-resolve lazily on query, recording the staleness in the
  response.

### 9.4 Rename handling

- Prefer Git rename status when available.
- Otherwise match deleted and added files by content hash.
- Preserve the file node's internal ID and public path, updating the path and recording the rename.
- Update edges that referenced the old path; keep a `changed_in` record for history.

### 9.5 Mtime granularity guard

A stat signature is trustworthy only if the filesystem clock is finer than the observed edit
interval. ZENLO uses a conservative rule:

- Treat `(size, mtime_ns)` as unchanged only if the mtime is at least 2 seconds older than the
  current time and the stored record was written after the previous mtime.
- Otherwise hash the file.
- Allow configuration for network/FAT filesystems.

This is informed by Graphify's documented mtime hazards (NTFS ~15.6 ms, FAT 2 s), but implemented
with ZENLO's own policy.

### 9.6 Batch sizing

- Target 200–1,000 files or 10,000 edges per transaction, whichever comes first.
- Cap WAL growth by reserving and checkpointing.
- On cancellation, finish the current batch and stop cleanly.

---

## 10. Performance targets and measurement

All targets are **provisional** and must be replaced by measured values in Phase 1.

| Operation | Target | Conditions |
|---|---|---|
| Project open | ≤ 200 ms | Existing DB, no migration |
| Cold scan throughput | ≥ 100 files/s | Small source files, warm cache, SSD |
| Incremental refresh (one 500-line file) | p95 ≤ 300 ms | Excludes HTML regeneration |
| Graph query, depth ≤ 3 | p95 ≤ 100 ms | 100k edges, indexed |
| Neighbor query, depth 1 | p95 ≤ 30 ms | 100k edges |
| Impact report, depth 3 | p95 ≤ 500 ms | 100k edges, capped results |
| HTML first render | ≤ 2 s | 3,000 nodes, mid-range laptop |
| Storage audit | ≤ 1 s | 100 MiB project |
| Memory during scan | ≤ 300 MiB RSS | 50k files, streaming |
| Full backup | ≤ 5 s | 60 MiB database |

### 10.1 Measurement protocol

- Fixtures: 1k, 10k, and 50k synthetic files with realistic path lengths and imports.
- Machine: record CPU, RAM, disk, OS build, Python version, and package versions.
- Warm-up: one run, then five measured runs.
- Report p50, p95, max, and standard deviation.
- Store results in `development/` with date and commit; never invent or extrapolate.

### 10.2 Performance principles

1. Hash streaming, never load whole files.
2. Parse per file; release trees promptly.
3. Batch writes; avoid per-row commits.
4. Index for the queries actually used.
5. Render from a snapshot; never hold a write transaction.
6. Avoid quadratic resolution passes; use indexes and caps.
7. Measure before optimizing; record the before/after.

---

## 11. Storage failure modes

| Failure | Behaviour | Recovery |
|---|---|---|
| Cap reached during scan | Current batch aborts and rolls back; previous data intact | Evict, change coverage, or exclude; resume |
| Cap reached during export | Export skipped; graph remains available | Purge old exports; retry |
| Cap reached during backup | Backup skipped; migration blocked if backup is required | Free space or choose external backup |
| WAL cannot checkpoint | Stop new write batches after timeout | Close readers; retry; report |
| Disk full | OS error; rollback; no partial artifact | Free disk space; retry |
| Ledger drift > 2% | Reconcile to filesystem; log | Investigate if repeated |
| Database corruption | Read-only mode; writes blocked | Restore backup |
| Backup restore exceeds cap | Refuse; explain required space | User frees space or moves backup |

Every failure produces a machine-readable error code and a human explanation. Never a silent skip.

---

## 12. Logging and observability

- Logs are structured (JSON lines or key-value), with timestamp, level, component, event, and
  context.
- No source content, secrets, prompts, or full file paths beyond the project root.
- Rotation: 1 MiB per file, 2 files, hard cap 2 MiB total.
- Events recorded: scan start/end, counts, durations, storage before/after, errors, evictions,
  migrations, backups, restores.
- `zenlo diagnostics` produces a redacted report for support.

---

## 13. Acceptance tests (Phase 1+)

1. **Cap invariant.** After every operation in a randomized test, `usage.total ≤ cap`. Hypothesis
   generates file sizes, node counts, and export sizes.
2. **Reservation failure.** A write that would exceed the cap raises `StorageBudgetExceeded` and
   leaves no partial file.
3. **Eviction order.** Cache is evicted before exports, exports before logs, logs before backups;
   authoritative data is never evicted.
4. **Crash injection.** Kill the process during a batch; reopen; `quick_check` passes; prior
   commits are present; the killed batch is absent.
5. **Backup restore.** Create, corrupt, restore, verify node/edge/memory counts and FTS.
6. **WAL accounting.** After a scan, WAL is checkpointed and counted.
7. **No source copies.** A scan of a fixture does not store file contents; assert by searching the
   database for unique source strings.
8. **Large-project modes.** 1k/10k/50k fixtures produce the expected coverage and stay under cap.
9. **Storage report accuracy.** Reported usage is within 2% of an independent filesystem walk.
10. **Concurrent reader.** A read-only query succeeds during a write batch.
11. **Windows specifics.** Long paths (>260 chars), case-only filename differences, locked files,
    and Unicode paths behave correctly.
12. **No duplicate representation.** The same edge or memory item is not stored twice.

---

## 14. Open decisions

| Question | Options | Recommendation |
|---|---|---|
| Category split | Fixed vs adaptive | Fixed defaults with borrowing; validate in Phase 1 |
| Coverage thresholds | 15k/80k vs 20k/100k | Measure, then approve |
| Backup compression | None vs gzip | gzip, with hash verification |
| External backup path | Disallowed vs opt-in | Opt-in outside `.zenlo/`, clearly labelled |
| Parse cache location | SQLite table vs files | SQLite if size is competitive; one representation only |
| Full `VACUUM` policy | Never vs conditional | Conditional with headroom check |
| Cap overrides | None vs user override | No silent override; a raised cap is a product decision |

These are tracked in `development/DECISION_LOG.md`.

---

## Batch 3A measured storage, WAL, backup, and export limits (2026-11-26)

### Hard cap reaffirmed and verified

- Absolute cap remains **100 MiB (104,857,600 bytes)** `PRODUCT_LIMIT_BYTES`; configuration cannot
  raise it. Everything under `.zenlo/` counts: DB, FTS/free pages, `-wal`, `-shm`, exports, HTML,
  logs, **backups**, temp, locks. Source/dependencies/shared install excluded. `StorageManager`
  re-measures real bytes; reservations before growth; exact-accounting + boundary tests.
- **Never silently delete verified knowledge** to fit. On cap, non-essential writes pause, the
  condition is reported; authoritative graph facts are kept. Backups are derived and removable but
  migration is **blocked** if a verified backup cannot fit.

### WAL-safe database ceiling

SQLite WAL-mode full-snapshot rebuild can dirty every page; the WAL cannot checkpoint uncommitted
frames. To keep DB + worst-case-WAL + other files ≤ cap:

```
ceiling = max(0, (PRODUCT_LIMIT_BYTES - other_bytes_under_.zenlo) // 2)
PRAGMA max_page_count = ceiling // page_size        (absolute, not additive)
```

- `StorageManager.database_ceiling()`, `database_growth_headroom()`, `database_bytes()`
  (db + `-wal` + `-shm`), `other_bytes()`; `PRODUCT_LIMIT_BYTES` constant.
- `Database.set_database_ceiling(total_bytes)`. `max_page_count` never below current page count.
- `scan_project` best-effort `try_checkpoint()` **before** and **after**; strict `checkpoint()`
  (`PRAGMA wal_checkpoint(TRUNCATE)`, error on busy) retained; concurrent reader does not abort a
  scan; strict checkpoint after reader ends.
- scan refuses (`StorageBudgetExceeded`) if DB already exceeds WAL-safe ceiling; reserved WAL
  headroom via `storage.reserve`.
- **Investigation result:** WAL does not permanently grow `.zenlo/`. Test `test_wal_grows_then_
  truncates`: ~1 MiB WAL after commit → 0 after `wal_checkpoint(TRUNCATE)`; reopen clean. With a
  concurrent reader, strict checkpoint can report busy; `try_checkpoint` is used for scans; WAL is
  truncated once the reader ends. Combined DB + `-shm` + `-wal` + exports stayed ≤ cap in all
  measured runs; half-budget ceiling reserves worst case. See benchmark WAL columns (measured 0
  WAL after checkpoint at 500/1,000/2,000; 64 KiB `-shm`).

### Backup & restore (reliability)

- `Database.backup_to(dest)`, `backup_database(src,dst)`, `restore_database(backup,target)`.
  SQLite online backup; consistent snapshot; atomic partial→`os.replace`; refuse overwrite;
  verified `PRAGMA integrity_check == ok` + `PRAGMA foreign_key_check` empty; reject corrupt;
  clear `-wal/-shm/-journal`; retained `*.pre-restore-*`; backups are counted storage.
- **Automatic pre-migration backup**: `open_project(...)` → `.zenlo/backups/pre-migration-vN-<ts>.db`
  before forward migration; verified; budget-reserved; blocks migration if it cannot fit.
- **Recovery procedure**: close contexts; `restore_database(backup, <project>/.zenlo/zenlo.db)`;
  reopen; `PRAGMA integrity_check` + `foreign_key_check` + graph snapshot compare. See
  `development/BATCH_3A_COMPLETION_REPORT.md`.

### HTML export limits (under the cap)

- `MAX_EXPORT_NODES = 25_000`, `MAX_EXPORT_BYTES = 48 MiB`, `ExportLimitError`. Checked before
  layout and before write; **authoritative DB preserved; existing export not overwritten**;
  message says too large + **filtered/focused export is future work**. Further reduced by remaining
  `.zenlo/` budget via `StorageManager` reservation. No huge file / crash.
- **Measured (Windows 11, CPython 3.13.14, SQLite 3.50.4, Chrome 158, 2026-11-26):**
  2,000 requested modules → 2,100 Python files → **20,519 nodes / 38,070 edges** → **17,156,730-byte
  HTML**; scan ~10.1 s, export ~2.7 s; `.zenlo/` ~40.9 MiB after export (DB ~23.7 MiB + HTML
  ~17.2 MiB + `-shm`); **offline browser render ~0.4 s**, no console/network errors. Practical
  single-file target verified at 2,000 files; limit set conservatively above it.
- Scale tables: `development/BATCH_3A_BENCHMARK_RESULTS.md`, raw `development/batch3a_benchmark_raw.json`.
  Peak memory via `tracemalloc` (Python heap, not RSS). 3 repeats + warm-up. Local, not SLAs.


---

## Batch 3B storage impact (measured)

Mixed 10-file fixture: DB 204,800 B, WAL 0, FTS sampled text 4,123 B / 57 rows,
total `.zenlo/` 323,410 B (cap 32 MiB in test); HTML 85,144 B; peak `tracemalloc` 0.07 MiB;
scan 19.3 ms. FTS index is bounded to 50,000 documents; no vector store; all content still under
the hard 100 MiB cap. Schema v2 widened kind vocabularies and added `search_docs`; migration tested
on a real v1 database with preserved rows, integrity, FKs and automatic backup.
