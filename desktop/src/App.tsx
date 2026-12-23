import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Bot,
  Check,
  Copy,
  FolderOpen,
  FolderPlus,
  Loader2,
  Map as MapIcon,
  RefreshCw,
  Trash2,
  X,
} from "lucide-react";
import logoUrl from "./assets/zenlo-icon.svg";
import bannerUrl from "./assets/zenlo-banner.svg";
import { open } from "@tauri-apps/plugin-dialog";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import {
  addProject,
  connectAiTools,
  getMapUrl,
  getStatus,
  listProjects,
  removeProject,
  scanProject,
  statNum,
  type ProjectRecord,
} from "./api";

interface Toast {
  id: number;
  time: string;
  text: string;
  error?: boolean;
  expanded: boolean;
  copied: boolean;
}

export default function App() {
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [mapSrc, setMapSrc] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [showConnect, setShowConnect] = useState(false);
  const [connectResult, setConnectResult] = useState<string[] | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toastIdRef = useRef(0);
  const busyRef = useRef(false);
  const pollErrorLoggedRef = useRef(false);

  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);

  // Notices appear as toasts (no persistent log panel on a memory map):
  // click a toast to expand it, then copy its full text to the clipboard.
  const log = useCallback((text: string, error = false) => {
    const id = ++toastIdRef.current;
    const time = new Date().toLocaleTimeString();
    setToasts((prev) => [...prev.slice(-2), { id, time, text, error, expanded: false, copied: false }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id || t.expanded));
    }, 7000);
  }, []);

  const copyToast = useCallback(async (toast: Toast) => {
    const full = `[${toast.time}] ${toast.text}`;
    try {
      await navigator.clipboard.writeText(full);
    } catch {
      const area = document.createElement("textarea");
      area.value = full;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    setToasts((prev) => prev.map((t) => (t.id === toast.id ? { ...t, copied: true } : t)));
    window.setTimeout(() => {
      setToasts((prev) => prev.map((t) => (t.id === toast.id ? { ...t, copied: false } : t)));
    }, 2000);
  }, []);

  const loadMap = useCallback(
    async (path: string) => {
      try {
        const url = await getMapUrl(path);
        setMapSrc(url);
      } catch (e) {
        setMapSrc(null);
        log(`No map loaded for ${path}: ${String(e)}`, true);
      }
    },
    [log],
  );

  const refreshList = useCallback(async (selectPath?: string) => {
    const list = await listProjects();
    setProjects(list);
    const target = selectPath ?? list[0]?.path;
    if (target) {
      setSelectedPath(target);
      await loadMap(target);
    }
    return list;
  }, [loadMap]);

  const register = useCallback(
    async (path: string) => {
      setBusy(true);
      log(`Scanning ${path} …`);
      try {
        const record = await addProject(path);
        log(
          `Ready: ${record.name} — ${statNum(record, "nodes") ?? "?"} nodes, ` +
            `${statNum(record, "files") ?? "?"} files.`,
        );
        await refreshList(record.path);
      } catch (e) {
        log(`Failed to add ${path}: ${String(e)}`, true);
      } finally {
        setBusy(false);
      }
    },
    [log, refreshList],
  );

  useEffect(() => {
    refreshList().catch((e) => log(`Startup failed: ${String(e)}`, true));
    // Drag-and-drop: dropping a project folder anywhere adds it.
    let unlisten: (() => void) | undefined;
    getCurrentWebview()
      .onDragDropEvent((event) => {
        if (event.payload.type === "over") setDragOver(true);
        if (event.payload.type === "leave") setDragOver(false);
        if (event.payload.type === "drop") {
          setDragOver(false);
          const paths = event.payload.paths;
          if (paths.length > 0) void register(paths[0]);
        }
      })
      .then((fn) => {
        unlisten = fn;
      })
      .catch(() => undefined);
    return () => unlisten?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const pickFolder = async () => {
    const picked = await open({ directory: true, multiple: false });
    if (typeof picked === "string" && picked) void register(picked);
  };

  const rescan = async (full: boolean) => {
    if (!selectedPath) return;
    setBusy(true);
    log(`${full ? "Full rescan" : "Rescanning"} ${selectedPath} …`);
    try {
      const record = await scanProject(selectedPath, full);
      log(`Updated: ${record.name} map and memory refreshed.`);
      await refreshList(record.path);
    } catch (e) {
      log(`Rescan failed: ${String(e)}`, true);
    } finally {
      setBusy(false);
    }
  };

  // Explicit opt-in only: adding/scanning/starting the app never writes
  // AI-tool files into a project; this button (after confirmation) does.
  const connectTools = async () => {
    if (!selectedPath) return;
    setBusy(true);
    try {
      const result = await connectAiTools(selectedPath);
      const targets = (result.targets ?? {}) as Record<string, unknown>;
      const lines = Object.entries(targets).map(
        ([name, state]) => `${name}: ${String(state)}`,
      );
      setConnectResult(lines.length > 0 ? lines : ["No per-file result returned."]);
      log(`Connect AI tools: ${lines.join(", ")}`);
    } catch (e) {
      const text = `Connect AI tools failed: ${String(e)}`;
      setConnectResult([text]);
      log(text, true);
    } finally {
      setBusy(false);
    }
  };

  // Auto-refresh: poll the selected project's live index freshness every
  // 20 s and rescan incrementally in the background when files changed on
  // disk. The map iframe only reloads as part of that rescan (via
  // refreshList), never on a plain poll. A poll failure is logged once per
  // run of consecutive failures (pollErrorLoggedRef resets on success).
  useEffect(() => {
    if (!selectedPath) return;
    const timer = window.setInterval(async () => {
      if (document.hidden || busyRef.current) return;
      try {
        const status = await getStatus(selectedPath);
        pollErrorLoggedRef.current = false;
        const index = status.index as { up_to_date?: boolean } | undefined;
        if (!index || index.up_to_date !== false || busyRef.current) return;
        busyRef.current = true;
        setBusy(true);
        const scanned = await scanProject(selectedPath, false);
        log(`Auto-refreshed ${scanned.name} (files changed on disk).`);
        await refreshList(scanned.path);
      } catch (e) {
        if (!pollErrorLoggedRef.current) {
          pollErrorLoggedRef.current = true;
          log(`Auto-refresh check failed: ${String(e)}`, true);
        }
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    }, 20000);
    return () => window.clearInterval(timer);
  }, [selectedPath, log, refreshList]);

  const remove = async (path: string, name: string) => {
    // Registry only — the project's own .zenlo/ data is never deleted.
    const list = await removeProject(path);
    log(`Removed ${name} from the list (its .zenlo/ data is untouched).`);
    setProjects(list);
    if (selectedPath === path) {
      const next = list[0];
      setSelectedPath(next?.path ?? null);
      setMapSrc(null);
      if (next) await loadMap(next.path);
    }
  };

  const selected = projects.find((p) => p.path === selectedPath) ?? null;

  return (
    <div className="flex h-full flex-col bg-app">
      {/* Header */}
      <header className="flex items-center gap-3 border-b border-line bg-panel/80 px-5 py-3 shadow-[0_1px_18px_rgb(34_216_245/0.12)] backdrop-blur">
        <img
          src={logoUrl}
          alt="ZENLO logo"
          className="h-9 w-9 rounded-[22%] bg-[#1E1B4B] shadow-[0_0_14px_rgb(34_216_245/0.35)]"
        />
        <div className="min-w-0 flex-1">
          <h1 className="hud-label truncate text-sm font-semibold text-accent">
            ZENLO
          </h1>
          <p className="truncate text-xs text-cyan-100/50">
            A calm, local-first memory for your software project.
          </p>
        </div>
        <button
          onClick={pickFolder}
          disabled={busy}
          className="hud-btn flex items-center gap-2 bg-accent px-4 py-2 text-sm font-semibold text-[#00131a] transition hover:bg-accent2 hover:text-white disabled:opacity-50"
        >
          {busy ? <Loader2 size={16} className="animate-spin" /> : <FolderPlus size={16} />}
          Add project
        </button>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* Map area */}
        <main
          className={`relative min-w-0 flex-1 ${dragOver ? "ring-2 ring-inset ring-accent" : ""}`}
        >
          <AnimatePresence mode="wait">
            {mapSrc ? (
              <motion.iframe
                key={selectedPath ?? "map"}
                title="Project map"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.25 }}
                className="h-full w-full border-0 bg-panel"
                src={mapSrc}
              />
            ) : (
              <motion.div
                key="empty"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center"
              >
                <img
                  src={bannerUrl}
                  alt="ZENLO banner"
                  className="hud-clip w-[420px] max-w-full shadow-[0_0_24px_rgb(34_216_245/0.18)]"
                />
                <p className="text-base font-medium text-zinc-300">
                  Drop a project folder here
                </p>
                <p className="max-w-sm text-sm text-zinc-500">
                  ZENLO scans the folder, builds its map and memory, and keeps
                  it in the project list. Nothing leaves this PC.
                </p>
                <button
                  onClick={pickFolder}
                  className="hud-btn mt-2 flex items-center gap-2 border border-accent/40 bg-panel2 px-4 py-2 text-sm text-cyan-50 transition hover:border-accent hover:shadow-[0_0_14px_rgb(34_216_245/0.35)]"
                >
                  <FolderOpen size={16} /> Choose a folder instead
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        </main>

        {/* Project list (right side) */}
        <aside className="flex w-80 shrink-0 flex-col border-l border-line bg-panel/90 backdrop-blur">
          <div className="flex items-center gap-2 border-b border-line px-4 py-3">
            <MapIcon size={15} className="text-accent" />
            <span className="hud-label text-[11px] font-semibold text-accent/80">
              Projects ({projects.length})
            </span>
            {selected && (
              <div className="ml-auto flex items-center gap-1">
                <button
                  title="Connect AI tools (asks first, then writes managed files into this project)"
                  onClick={() => {
                    setConnectResult(null);
                    setShowConnect(true);
                  }}
                  disabled={busy}
                  className="flex items-center gap-1 rounded-md border border-accent/40 px-2 py-1.5 text-[11px] font-semibold text-cyan-50 transition hover:border-accent disabled:opacity-50"
                >
                  <Bot size={13} />
                  Connect AI tools
                </button>
                <button
                  title="Rescan (refresh map + memory)"
                  onClick={() => void rescan(false)}
                  disabled={busy}
                  className="rounded-md p-1.5 text-zinc-400 transition hover:bg-panel3 hover:text-white disabled:opacity-50"
                >
                  <RefreshCw size={14} />
                </button>
              </div>
            )}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-2">
            {projects.length === 0 && (
              <p className="px-2 py-4 text-sm text-zinc-500">
                No projects yet. Drop a folder, or use “Add project”.
              </p>
            )}
            {projects.map((p) => (
              <div
                key={p.path}
                onClick={() => {
                  setSelectedPath(p.path);
                  void loadMap(p.path);
                }}
                className={`hud-clip-sm group mb-1 cursor-pointer border px-3 py-2.5 transition ${
                  p.path === selectedPath
                    ? "border-accent/70 bg-accent/10 shadow-[0_0_14px_rgb(34_216_245/0.18)]"
                    : "border-line/60 hover:border-accent/40 hover:bg-panel2"
                }`}
              >
                <div className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate text-sm font-medium text-zinc-100">
                    {p.name}
                  </span>
                  <button
                    title="Remove from list (project data is kept)"
                    onClick={(e) => {
                      e.stopPropagation();
                      void remove(p.path, p.name);
                    }}
                    className="rounded p-1 text-zinc-600 opacity-0 transition hover:text-red-400 group-hover:opacity-100"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
                <p className="truncate font-mono text-[11px] text-zinc-500" title={p.path}>
                  {p.path}
                </p>
                <p className="mt-1 text-[11px] text-zinc-400">
                  {statNum(p, "nodes") ?? "?"} nodes · {statNum(p, "files") ?? "?"} files ·{" "}
                  {statNum(p, "edges") ?? "?"} edges
                </p>
              </div>
            ))}
          </div>
        </aside>
      </div>

      {/* Connect AI tools: confirmation before anything is written, then
          the per-file result (including unreadable and foreign). */}
      {showConnect && selected && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4">
          <div className="hud-clip w-full max-w-md border border-accent/50 bg-panel/95 p-4 shadow-[0_0_18px_rgb(34_216_245/0.25)] backdrop-blur">
            <h2 className="hud-label text-sm font-semibold text-accent">
              Connect AI tools
            </h2>
            {connectResult ? (
              <>
                <p className="mt-3 text-xs text-zinc-300">Per-file result:</p>
                <ul className="mt-2 space-y-1 font-mono text-[11px] text-cyan-50/90">
                  {connectResult.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </>
            ) : (
              <>
                <p className="mt-3 text-xs leading-relaxed text-zinc-300">
                  ZENLO will write into <span className="text-cyan-50">{selected.name}</span>:
                </p>
                <ul className="mt-2 list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-zinc-300">
                  <li>
                    A marked ZENLO block appended to <code>AGENTS.md</code>,{" "}
                    <code>CLAUDE.md</code>, <code>GEMINI.md</code> and{" "}
                    <code>.github/copilot-instructions.md</code>
                  </li>
                  <li>
                    Cursor rule <code>.cursor/rules/zenlo.mdc</code>
                  </li>
                  <li>
                    OpenCode skill <code>.opencode/skills/zenlo/SKILL.md</code> and
                    command <code>.opencode/commands/zencontrols.md</code>
                  </li>
                  <li>
                    Claude command <code>.claude/commands/zencontrols.md</code>
                  </li>
                </ul>
                <p className="mt-3 text-[11px] leading-relaxed text-zinc-500">
                  Foreign or unreadable existing files are never rewritten; their
                  per-file result is shown instead.
                </p>
              </>
            )}
            <div className="mt-4 flex justify-end gap-2">
              {!connectResult && (
                <button
                  onClick={() => setShowConnect(false)}
                  disabled={busy}
                  className="rounded-md border border-line px-3 py-1.5 text-xs text-zinc-300 transition hover:bg-panel3 disabled:opacity-50"
                >
                  Cancel
                </button>
              )}
              {connectResult ? (
                <button
                  onClick={() => setShowConnect(false)}
                  className="hud-btn bg-accent px-3 py-1.5 text-xs font-semibold text-[#00131a] transition hover:bg-accent2"
                >
                  Close
                </button>
              ) : (
                <button
                  onClick={() => void connectTools()}
                  disabled={busy}
                  className="hud-btn flex items-center gap-1.5 bg-accent px-3 py-1.5 text-xs font-semibold text-[#00131a] transition hover:bg-accent2 disabled:opacity-50"
                >
                  {busy ? <Loader2 size={13} className="animate-spin" /> : <Bot size={13} />}
                  Connect AI tools
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Toasts: notices/errors; click to expand, copy full text */}
      <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-[340px] flex-col gap-2">
        <AnimatePresence>
          {toasts.map((toast) => (
            <motion.div
              key={toast.id}
              initial={{ opacity: 0, x: 24 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: 24 }}
              transition={{ duration: 0.2 }}
              onClick={() =>
                setToasts((prev) =>
                  prev.map((t) => (t.id === toast.id ? { ...t, expanded: !t.expanded } : t)),
                )
              }
              className={`hud-clip-sm pointer-events-auto cursor-pointer border bg-panel/95 px-3.5 py-2.5 backdrop-blur ${
                toast.error
                  ? "border-accent2/70 shadow-[0_0_16px_rgb(255_123_28/0.25)]"
                  : "border-accent/50 shadow-[0_0_16px_rgb(34_216_245/0.18)]"
              }`}
              title="Click to expand / collapse"
            >
              <div className="flex items-center gap-2">
                <span
                  className={`hud-label text-[10px] font-semibold ${
                    toast.error ? "text-accent2" : "text-accent"
                  }`}
                >
                  {toast.error ? "Error" : "Notice"}
                </span>
                <span className="font-mono text-[10px] text-cyan-100/40">[{toast.time}]</span>
                <button
                  title="Dismiss"
                  onClick={(e) => {
                    e.stopPropagation();
                    setToasts((prev) => prev.filter((t) => t.id !== toast.id));
                  }}
                  className="ml-auto rounded-sm p-0.5 text-cyan-100/50 transition hover:text-white"
                >
                  <X size={13} />
                </button>
              </div>
              <p
                className={`mt-1 text-xs leading-relaxed text-cyan-50/90 ${
                  toast.expanded ? "whitespace-pre-wrap break-words" : "line-clamp-2"
                }`}
              >
                {toast.text}
              </p>
              {toast.expanded && (
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    void copyToast(toast);
                  }}
                  className="hud-btn mt-2 flex items-center gap-1.5 bg-accent px-3 py-1.5 text-[11px] font-semibold text-[#00131a] transition hover:bg-accent2 hover:text-white"
                >
                  {toast.copied ? <Check size={12} /> : <Copy size={12} />}
                  {toast.copied ? "Copied" : "Copy message"}
                </button>
              )}
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </div>
  );
}
