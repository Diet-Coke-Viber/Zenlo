# ZENLO Desktop (portable launcher)

![ZENLO banner](../assets/zenlo-banner.svg)

**ZENLO — a calm, local-first memory for your software project.**

A double-click launcher around the existing `zenlo` engine:
a Tauri 2 shell (window, system-tray icon, folder picker,
drag-and-drop) with a React 19 + TypeScript + Tailwind CSS 4 UI, Lucide icons
and Framer Motion. The shell does **not** reimplement scanning/storage — it
calls the Python engine (`zenlo init/scan/export/status --json`).

## Portable shape (no installer)

```text
Zenlo/
├── Zenlo.exe          ← double-click this; embedded UI + Rust shell
└── zenlo-engine.exe   ← frozen Python engine sidecar (same folder)
```

- Closing the window hides ZENLO to the **system tray**; quit from the tray
  menu. Tray menu: *Open ZENLO* / *Quit ZENLO*.
- Drag any project folder onto the window (or use **Add project**) to scan it.
- The project list lives on the right; selecting a project opens its map.
  The log panel at the bottom-right records every scan.
- The authoritative map/memory stays in `<project>/.zenlo/` (SQLite, 100 MiB
  cap — unchanged ZENLO rules). ZENLO's app-data folder keeps only the project
  registry (`projects.json`) and a derived copy of each exported HTML map.
  No project source code is ever copied there.
- **Embedded build:** source changes appear after a rebuild
  (`build.ps1`) — run it after source changes. It also produces the NSIS installer (`Zenlo-Setup.exe`).

## Develop

```powershell
cd desktop
npm install
npm run tauri dev
```

In development the shell falls back to the repo `.venv` Python engine
(`-m zenlo` with `PYTHONPATH=src`) when no sidecar sits next to the exe.

## Build the portable folder

```powershell
powershell -ExecutionPolicy Bypass -File .\desktop\build.ps1
```

Output: `desktop\release\Zenlo\Zenlo.exe` + `zenlo-engine.exe`.
(PyInstaller is installed into the repo `.venv` by the script — build-only,
not a runtime dependency of the `zenlo` package.)

## Layout

| Path | What |
|---|---|
| `src/App.tsx` | Window UI: header, map area, project list, log |
| `src/api.ts` | Typed Tauri command wrappers |
| `src-tauri/src/lib.rs` | Tray, drag-and-drop host, engine calls, registry |
| `build.ps1` | One-command portable build (no installer) |
