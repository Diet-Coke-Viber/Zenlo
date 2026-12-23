"""P03 regression checks: the desktop poll must ask the engine for live
status instead of trusting the status saved in the registry at scan time.
Rust/TypeScript cannot be unit-run from pytest, so these assert the wired
behavior in the sources; `npm run build` and `cargo check` are the compile
verification (run as part of P03, see ZENLO_FIX_PROGRESS.md).
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB_RS = ROOT / "desktop" / "src-tauri" / "src" / "lib.rs"
API_TS = ROOT / "desktop" / "src" / "api.ts"
APP_TSX = ROOT / "desktop" / "src" / "App.tsx"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _rust_function(source: str, name: str) -> str:
    start = source.index(f"async fn {name}")
    end = source.find("#[tauri::command]", start)
    return source[start : end if end > 0 else len(source)]


def test_rust_project_status_command_queries_engine_live():
    source = _read(LIB_RS)
    body = _rust_function(source, "project_status")
    assert 'run_engine(&["status", &path, "--json"])' in body
    # registry guard: only registered projects may be queried
    assert 'return Err("project is not in the list".to_string());' in body
    assert "project_status," in source  # registered in generate_handler!


def test_api_exports_get_status():
    source = _read(API_TS)
    assert "export function getStatus(path: string): Promise<Record<string, unknown>>" in source
    assert 'invoke<Record<string, unknown>>("project_status", { path })' in source


def _poll_block(source: str) -> str:
    start = source.index("// Auto-refresh")
    end = source.index("const remove", start)
    return source[start:end]


def test_poll_uses_live_status_not_registry_status():
    source = _read(APP_TSX)
    assert "getStatus," in source  # imported from ./api
    poll = _poll_block(source)
    assert "const status = await getStatus(selectedPath);" in poll
    assert "const index = status.index as { up_to_date?: boolean } | undefined;" in poll
    assert "if (!index || index.up_to_date !== false || busyRef.current) return;" in poll
    # the old registry-status path is gone from the poll
    assert "listProjects()" not in poll
    assert "record?.status?.index" not in poll


def test_poll_logs_only_first_failure_in_a_row():
    poll = _poll_block(_read(APP_TSX))
    assert "Polling stays quiet" not in poll
    assert "pollErrorLoggedRef.current = false" in poll  # reset on success
    assert "if (!pollErrorLoggedRef.current)" in poll
    assert 'log(`Auto-refresh check failed: ${String(e)}`, true);' in poll
