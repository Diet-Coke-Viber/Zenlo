# Zenlo fix progress

Source plan: `ZENLO_AUDIT_FOR_OPENCODE.md` (22 Dec 2026), Section A rules.
Resume at the first part not marked DONE. One part at a time: verify old code,
add tests, see them fail, change code, run tests, save, record, report.

| Part | Status | Files changed | Test result | Notes |
|---|---|---|---|---|
| P00 | DONE | `tests/conftest.py`, `ZENLO_FIX_PROGRESS.md`; created `.venv/` (gitignored) | `pip install -e ".[dev]"` OK (Python 3.12.10); baseline `pytest` exit 5 — no tests collected (no `tests/` folder existed), re-run after `conftest.py`: exit 5, no tests ran | Read `README.md`; `AGENTS.md`, `development/PHASE_STATUS.md` absent. Backup targets `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md` all absent — nothing to back up. Git repo, clean tree at start (`f515fad`). No product code changed. Owner decision (P00 step 6): local commit after each part, never push. |
| P01 | TODO | — | — | Stop wiping instruction files (critical). Never run `zenlo integrate` before this is DONE. |
| P02 | TODO | — | — | Make project file writing opt-in. |
| P03 | TODO | — | — | Fix desktop auto-refresh. |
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
