import { convertFileSrc, invoke } from "@tauri-apps/api/core";

/** One registered project, as stored by the Rust shell. `status` is the raw
 *  JSON from `zenlo status --json` (stats live under status.stats). */
export interface ProjectRecord {
  path: string;
  name: string;
  slug: string;
  added_at: number;
  last_scan_at: number;
  map_html: string;
  status: Record<string, unknown>;
}

export function listProjects(): Promise<ProjectRecord[]> {
  return invoke<ProjectRecord[]>("list_projects");
}

export function addProject(path: string): Promise<ProjectRecord> {
  return invoke<ProjectRecord>("add_project", { path });
}

export function scanProject(
  path: string,
  full: boolean,
): Promise<ProjectRecord> {
  return invoke<ProjectRecord>("scan_project", { path, full });
}

export function connectAiTools(path: string): Promise<Record<string, unknown>> {
  return invoke<Record<string, unknown>>("connect_ai_tools", { path });
}

export function getStatus(path: string): Promise<Record<string, unknown>> {
  return invoke<Record<string, unknown>>("project_status", { path });
}

export function removeProject(path: string): Promise<ProjectRecord[]> {
  return invoke<ProjectRecord[]>("remove_project", { path });
}

/** URL the embedded frame can load the project's exported HTML map from
 *  (served locally via Tauri's asset protocol from ZENLO's app-data copy). */
export async function getMapUrl(path: string): Promise<string> {
  const file = await invoke<string>("map_file_path", { path });
  // Cache-buster: the central map.html is overwritten in place on rescan, so
  // always load a fresh copy instead of a stale WebView-cached one.
  return `${convertFileSrc(file)}?v=${Date.now()}`;
}

export function statNum(project: ProjectRecord, key: string): number | null {
  const stats = project.status?.stats as Record<string, unknown> | undefined;
  const value = stats?.[key];
  return typeof value === "number" ? value : null;
}
