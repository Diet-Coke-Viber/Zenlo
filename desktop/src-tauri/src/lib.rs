//! ZENLO desktop shell (Tauri 2).
//!
//! The shell owns only the window, system tray, folder picker and drag-and-drop.
//! All project intelligence stays in the existing Python engine (`zenlo` CLI):
//! this file invokes it with `--json` and never reimplements scanning, storage
//! or graph logic. In the portable release the engine ships as a frozen
//! sidecar (`zenlo-engine.exe`) next to `Zenlo.exe`; in development it falls
//! back to the repository `.venv` interpreter.
//!
//! Storage honouring ZENLO's rules: the project's own `.zenlo/zenlo.db` stays
//! the single authoritative store. The app-data folder keeps only a project
//! registry plus a derived copy of each exported HTML map (no source code).

use std::collections::hash_map::DefaultHasher;
use std::fs;
use std::hash::{Hash, Hasher};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::menu::{MenuBuilder, MenuItemBuilder};
use tauri::tray::TrayIconBuilder;
use tauri::{Manager, WindowEvent};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProjectRecord {
    pub path: String,
    pub name: String,
    pub slug: String,
    pub added_at: u64,
    pub last_scan_at: u64,
    /// Absolute path of the authoritative exported map inside the project.
    pub map_html: String,
    /// Raw `zenlo status --json` payload (stats under `.stats`).
    pub status: Value,
}

fn now_unix() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// FNV-1a based slug: readable folder name + stable hash of the full path.
fn slug_for(path: &Path) -> String {
    let full = path.to_string_lossy();
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for byte in full.as_bytes() {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    let mut hasher = DefaultHasher::new();
    full.hash(&mut hasher);
    let _ = hasher.finish();
    let stem = path
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| "project".to_string());
    let clean: String = stem
        .chars()
        .map(|c| if c.is_alphanumeric() || c == '-' || c == '_' { c } else { '-' })
        .collect();
    format!("{}-{:016x}", clean.to_lowercase(), hash)
}

fn clean_windows_prefix(p: &Path) -> String {
    let s = p.to_string_lossy().to_string();
    s.strip_prefix(r"\\?\").unwrap_or(&s).to_string()
}

fn registry_file(app_data: &Path) -> PathBuf {
    app_data.join("projects.json")
}

fn load_registry(app_data: &Path) -> Vec<ProjectRecord> {
    let file = registry_file(app_data);
    let Ok(text) = fs::read_to_string(&file) else {
        return Vec::new();
    };
    serde_json::from_str(&text).unwrap_or_default()
}

fn save_registry(app_data: &Path, records: &[ProjectRecord]) -> Result<(), String> {
    fs::create_dir_all(app_data).map_err(|e| e.to_string())?;
    let file = registry_file(app_data);
    let tmp = app_data.join("projects.json.tmp");
    let body = serde_json::to_string_pretty(records).map_err(|e| e.to_string())?;
    fs::write(&tmp, body).map_err(|e| e.to_string())?;
    fs::rename(&tmp, &file).map_err(|e| e.to_string())
}

/// Locate the repository root at runtime (development only).
///
/// Deliberately not `env!("CARGO_MANIFEST_DIR")`: that macro bakes the build
/// machine's absolute path into the shipped binary. Walking up from the
/// executable / working directory finds the checkout without embedding it.
fn find_repo_root() -> Option<PathBuf> {
    let mut starts: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            starts.push(dir.to_path_buf());
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        starts.push(cwd);
    }
    for start in starts {
        for candidate in start.ancestors() {
            if candidate.join("pyproject.toml").is_file()
                && candidate.join("src").join("zenlo").is_dir()
            {
                return Some(candidate.to_path_buf());
            }
        }
    }
    None
}

/// Build the engine command. Preference order:
/// 1. frozen sidecar `zenlo-engine.exe` beside this executable (release),
/// 2. repository `.venv` python with `PYTHONPATH=src` (development),
/// 3. system `python` (last resort, development only).
fn engine_command() -> (Command, Vec<String>) {
    #[cfg(windows)]
    use std::os::windows::process::CommandExt;
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let sidecar = dir.join("zenlo-engine.exe");
            if sidecar.is_file() {
                let mut cmd = Command::new(sidecar);
                #[cfg(windows)]
                {
                    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
                }
                return (cmd, Vec::new());
            }
        }
    }
    let repo = find_repo_root();
    let pythonpath = repo.as_ref().map(|root| root.join("src"));
    let venv_python = repo.as_ref().map(|root| root.join(".venv/Scripts/python.exe"));
    let mut cmd = match venv_python {
        Some(path) if path.is_file() => Command::new(path),
        _ => Command::new("python"),
    };
    if let Some(src) = pythonpath {
        cmd.env("PYTHONPATH", src);
    }
    #[cfg(windows)]
    {
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    (cmd, vec!["-m".to_string(), "zenlo".to_string()])
}

fn run_engine(args: &[&str]) -> Result<Value, String> {
    let (mut cmd, prefix) = engine_command();
    cmd.args(&prefix).args(args);
    let output = cmd
        .output()
        .map_err(|e| format!("could not start the ZENLO engine: {e}"))?;
    let stdout = String::from_utf8_lossy(&output.stdout).to_string();
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        let detail = if stderr.trim().is_empty() {
            stdout.trim().to_string()
        } else {
            stderr.trim().to_string()
        };
        return Err(format!("ZENLO engine failed: {detail}"));
    }
    serde_json::from_str(stdout.trim())
        .map_err(|e| format!("engine returned unreadable output: {e}"))
}

/// Core add/scan flow shared by `add_project` and `scan_project`.
/// Runs on a blocking thread so the UI never freezes during a scan.
fn add_or_scan(
    app_data: &Path,
    raw_path: &str,
    full: bool,
    init_if_needed: bool,
) -> Result<ProjectRecord, String> {
    let canonical = fs::canonicalize(raw_path)
        .map_err(|e| format!("cannot open folder {raw_path}: {e}"))?;
    if !canonical.is_dir() {
        return Err(format!("not a folder: {raw_path}"));
    }
    let path_str = clean_windows_prefix(&canonical);
    let folder_name = canonical
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| path_str.clone());

    if init_if_needed && !canonical.join(".zenlo").is_dir() {
        run_engine(&["init", &path_str, "--name", &folder_name, "--json"])?;
    }

    let mut scan_args: Vec<&str> = vec!["scan"];
    if full {
        scan_args.push("--full");
    }
    scan_args.push(&path_str);
    scan_args.push("--json");
    run_engine(&scan_args)?;

    let export = run_engine(&["export", &path_str, "--json"])?;
    let map_html = export
        .get("path")
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_string();

    let status = run_engine(&["status", &path_str, "--json"])?;

    // Derived copy of the map in ZENLO's own app-data area (display copy only;
    // the project's .zenlo remains authoritative, and no code is copied).
    let slug = slug_for(&canonical);
    let central_dir = app_data.join("projects").join(&slug);
    if !map_html.is_empty() {
        if fs::create_dir_all(&central_dir).is_ok() {
            let _ = fs::copy(&map_html, central_dir.join("map.html"));
        }
    }

    let now = now_unix();
    let mut records = load_registry(app_data);
    let added_at = records
        .iter()
        .find(|r| r.path == path_str)
        .map(|r| r.added_at)
        .unwrap_or(now);
    let record = ProjectRecord {
        path: path_str.clone(),
        name: folder_name,
        slug,
        added_at,
        last_scan_at: now,
        map_html,
        status,
    };
    records.retain(|r| r.path != path_str);
    records.push(record.clone());
    records.sort_by_key(|r| r.added_at);
    save_registry(app_data, &records)?;
    Ok(record)
}

fn app_data_dir(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_data_dir()
        .map_err(|e| e.to_string())
}

#[tauri::command]
async fn list_projects(app: tauri::AppHandle) -> Result<Vec<ProjectRecord>, String> {
    let data = app_data_dir(&app)?;
    Ok(load_registry(&data))
}

#[tauri::command]
async fn add_project(app: tauri::AppHandle, path: String) -> Result<ProjectRecord, String> {
    let data = app_data_dir(&app)?;
    tauri::async_runtime::spawn_blocking(move || add_or_scan(&data, &path, false, true))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn scan_project(
    app: tauri::AppHandle,
    path: String,
    full: bool,
) -> Result<ProjectRecord, String> {
    let data = app_data_dir(&app)?;
    tauri::async_runtime::spawn_blocking(move || add_or_scan(&data, &path, full, true))
        .await
        .map_err(|e| e.to_string())?
}

/// Explicit, user-confirmed install of the managed AI-tool files into a
/// registered project. Nothing writes into a project until this is called
/// from the "Connect AI tools" button.
#[tauri::command]
async fn connect_ai_tools(app: tauri::AppHandle, path: String) -> Result<Value, String> {
    let data = app_data_dir(&app)?;
    if !load_registry(&data).iter().any(|r| r.path == path) {
        return Err("project is not in the list".to_string());
    }
    tauri::async_runtime::spawn_blocking(move || {
        run_engine(&["integrate", "install", "--project", &path, "--json"])
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Live status from the engine (`zenlo status --json`), so the auto-refresh
/// poll sees current on-disk freshness instead of the status saved in the
/// registry at the last scan.
#[tauri::command]
async fn project_status(app: tauri::AppHandle, path: String) -> Result<Value, String> {
    let data = app_data_dir(&app)?;
    if !load_registry(&data).iter().any(|r| r.path == path) {
        return Err("project is not in the list".to_string());
    }
    tauri::async_runtime::spawn_blocking(move || run_engine(&["status", &path, "--json"]))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn remove_project(
    app: tauri::AppHandle,
    path: String,
) -> Result<Vec<ProjectRecord>, String> {
    let data = app_data_dir(&app)?;
    let mut records = load_registry(&data);
    let removing = records.iter().find(|r| r.path == path).map(|r| r.path.clone());
    records.retain(|r| r.path != path);
    save_registry(&data, &records)?;
    if let Some(path) = removing {
        // Only ZENLO's marked skill is removed; a user's own file is kept.
        let _ = tauri::async_runtime::spawn_blocking(move || {
            run_engine(&["integrate", "remove", "--project", &path, "--json"])
        })
        .await;
    }
    Ok(records)
}

/// Absolute path of the project's HTML map (central derived copy preferred),
/// for display through the asset protocol. The project's own exported file in
/// `.zenlo/exports/` remains the authoritative copy.
#[tauri::command]
async fn map_file_path(app: tauri::AppHandle, path: String) -> Result<String, String> {
    let data = app_data_dir(&app)?;
    let records = load_registry(&data);
    let record = records
        .iter()
        .find(|r| r.path == path)
        .ok_or_else(|| "project is not in the list".to_string())?;
    let central = data.join("projects").join(&record.slug).join("map.html");
    let file = if central.is_file() {
        central
    } else {
        PathBuf::from(&record.map_html)
    };
    if !file.is_file() {
        return Err("no map file yet — try Rescan".to_string());
    }
    Ok(clean_windows_prefix(&file))
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            // System tray: closing the window hides to the tray; quit from here.
            let open_item = MenuItemBuilder::with_id("open", "Open ZENLO").build(app)?;
            let quit_item = MenuItemBuilder::with_id("quit", "Quit ZENLO").build(app)?;
            let menu = MenuBuilder::new(app)
                .items(&[&open_item, &quit_item])
                .build()?;
            let mut tray = TrayIconBuilder::with_id("main-tray")
                .tooltip("ZENLO — local-first project memory")
                .menu(&menu)
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "open" => {
                        if let Some(window) = app.get_webview_window("main") {
                            let _ = window.show();
                            let _ = window.set_focus();
                        }
                    }
                    "quit" => app.exit(0),
                    _ => {}
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;

            if let Some(window) = app.get_webview_window("main") {
                let win = window.clone();
                window.on_window_event(move |event| {
                    if let WindowEvent::CloseRequested { api, .. } = event {
                        api.prevent_close();
                        let _ = win.hide();
                    }
                });
            }

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            list_projects,
            add_project,
            scan_project,
            connect_ai_tools,
            project_status,
            remove_project,
            map_file_path
        ])
        .run(tauri::generate_context!())
        .expect("error while running ZENLO desktop");
}
