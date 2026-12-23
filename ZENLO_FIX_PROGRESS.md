# Zenlo fix progress

Source plan: `ZENLO_AUDIT_FOR_OPENCODE.md` (22 Dec 2026), Section A rules.
Resume at the first part not marked DONE. One part at a time: verify old code,
add tests, see them fail, change code, run tests, save, record, report.

| Part | Status | Files changed | Test result | Notes |
|---|---|---|---|---|
| P00 | DONE | `tests/conftest.py`, `ZENLO_FIX_PROGRESS.md`; created `.venv/` (gitignored) | `pip install -e ".[dev]"` OK (Python 3.12.10); baseline `pytest` exit 5 — no tests collected (no `tests/` folder existed), re-run after `conftest.py`: exit 5, no tests ran | Read `README.md`; `AGENTS.md`, `development/PHASE_STATUS.md` absent. Backup targets `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md` all absent — nothing to back up. Git repo, clean tree at start (`f515fad`). No product code changed. Owner decision (P00 step 6): local commit after each part, never push. |
| P01 | DONE | `src/zenlo/app/integration.py`, `tests/test_integration_safety.py` (new) | Before: 9 failed / 1 passed (unreadable files wiped, BOM/CRLF normalized). After: 10 passed; full suite 10 passed; `ruff check` clean on both files | `_read_existing` (bytes-exact, `None` if unreadable), binary `_atomic_write` via `tempfile.mkstemp` + `shutil.copymode`, `_install_block`/`_remove_block` return `"unreadable"` and preserve file newline style. Step 5 callers: CLI `integrate` prints full result JSON (`cli/main.py` ~1674) so `unreadable` is shown — verified `targets.agents == "unreadable"` with bytes intact on a temp cp1252 file; desktop discards output (addressed in P02). Full-file targets unchanged: `_is_managed` is now False for unreadable files, so they report `"foreign"` and are never rewritten. |
| P02 | DONE | `src/zenlo/app/integration.py`, `src/zenlo/cli/main.py`, `desktop/src-tauri/src/lib.rs`, `desktop/src/api.ts`, `desktop/src/App.tsx`, `tests/test_integration_optin.py` (new) | Before: 6 failed / 2 passed. After: full suite 18 passed, `ruff check` clean, `npm run build` passes (needed `npm install` first — `node_modules` absent), `cargo check` passes after staging existing `zenlo-engine.exe` into gitignored `desktop/build/engine/` (as `desktop/build.ps1` does; without it `cargo check` fails pre-existing on the missing tauri resource) | `install_skill(only=...)`: unknown names rejected with `IntegrationError` before any write, others `"skipped"`, `path`/`managed` safe when opencode skipped (`managed` False). CLI `integrate install --only NAME` repeatable. Rust: automatic install deleted from `add_or_scan` and startup continuous-sync deleted from `run`; new registered `connect_ai_tools` command (registry-checked). `api.ts`: `connectAiTools`. `App.tsx`: "Connect AI tools" button next to Rescan opens an in-app confirmation listing all 8 files (marked blocks appended to the 4 instruction files), then shows per-file result incl. `unreadable`/`foreign`. Step 8: only `_body` changed per plan — when `zenlo` is on PATH (`shutil.which`) and no explicit engine, uses `zenlo` / `.zenlo/zenlo.db`; `_block_content` still absolute. Caveat: on Windows `which("zenlo")` can match the desktop `Zenlo.exe` when run from its folder. Manual GUI check (add/scan/restart create nothing; button+confirm does) not performed here — code paths verified by grep/builds. |
| P03 | DONE | `desktop/src-tauri/src/lib.rs`, `desktop/src/api.ts`, `desktop/src/App.tsx`, `tests/test_desktop_autorefresh.py` (new) | Before: 4 failed. After: full suite 22 passed; `npm run build` passes; `cargo check` passes (engine resource staged in gitignored `desktop/build/engine/` since P02) | New registered `project_status` Rust command runs live `zenlo status --json` (registry-checked); `api.ts` `getStatus`; the 20 s poll now uses `getStatus(selectedPath)` + `status.index.up_to_date` instead of the registry-saved status, and the silent catch now logs only the first failure in a row (`pollErrorLoggedRef`, reset on success). Manual GUI check (edit a file with app open, map refreshes within ~40 s) still needs user confirmation — not run here. |
| P04 | TODO | — | — | Redact secrets. |
| P05 | TODO | — | — | Python: stop guessing method calls. |
| P06 | TODO | — | — | JS/Go/Java/Rust: same rule. |
| P07 | TODO | — | — | Say how each link was found. |
| P08 | TODO | — | — | Remove risk score and invented commands. |
| P09 | TODO | — | — | Detect tests in all supported languages. |
| P10 | TODO | — | — | Report truncation (done together with P11). |
| P11 | TODO | — | — | Parse YAML properly (done together with P10). |
| P12 | TODO | — | — | Resolve TypeScript path aliases. |
| P13 | TODO | — | — | Always report blind spots. |
| P14 | TODO | — | — | Limit source file size. |
| P15 | TODO | — | — | AI findings usable without approval. |
| P16 | TODO | — | — | Flag stale notes. |
| P17 | TODO | — | — | Simple entry point. |
| P18 | TODO | — | — | Better task search. |
| P19 | TODO | — | — | Node view in the map. |
| P20 | TODO | — | — | Release and documentation. |
| P21 | TODO | — | — | Final verification. |
