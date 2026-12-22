/* Auto-update and error reports (ADR-056, host/service/api/routes_updates.py). Kept apart from client.ts so the
   feature stays in its own files. */
import { ApiError } from "./client";

const BASE = "/api/v1";

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(BASE + path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export type UpdateState = "IDLE" | "CHECKING" | "UP_TO_DATE" | "AVAILABLE" | "DOWNLOADING" | "READY" | "INSTALLING" | "ERROR";

export interface UpdateInfo {
  current: string; platform: string; can_install: boolean;
  check: boolean; auto: boolean; asked: boolean;
  state: UpdateState; error: string; progress: number; last_check: number | null;
  latest: { version: string; notes: string; published: string; firmware: string; installer: string | null;
    size: number | null; platforms: string[] } | null;
  available: boolean; install_requested: boolean; waiting_for: string[];
  just_updated: { from: string; to: string } | null;
  firmware: { bundled: string | null; device: string | null; linked: boolean; busy: boolean; offer: boolean };
}

export interface ReportSettings { crash_reports: boolean; problems: number; folder: string; can_send: boolean }
export type ReportKind = "bug" | "idea";
export interface ReportFile { name: string; text: string; bytes: number }
export interface ReportPreview { id: string; file_name: string; size: number; kind: ReportKind; files: ReportFile[] }
export interface ReportSaved extends ReportSettings { path: string; file_name: string; issue_url: string }

export const updatesApi = {
  status: () => req<UpdateInfo>("GET", "/updates"),
  setPrefs: (p: { check?: boolean; auto?: boolean }) => req<UpdateInfo>("PUT", "/updates/settings", p),
  check: () => req<UpdateInfo>("POST", "/updates/check"),
  install: () => req<UpdateInfo>("POST", "/updates/install"),
  dismiss: () => req<UpdateInfo>("POST", "/updates/dismiss"),
  reportSettings: () => req<ReportSettings>("GET", "/reports/settings"),
  setReportSettings: (crash_reports: boolean) => req<ReportSettings>("PUT", "/reports/settings", { crash_reports }),
  clearProblems: () => req<ReportSettings>("DELETE", "/reports/problems"),
  preview: (note: string, include_logs: boolean, kind: ReportKind) =>
    req<ReportPreview>("POST", "/reports/preview", { note, include_logs, kind }),
  send: (id: string, contact: string) => req<ReportSettings>("POST", `/reports/${id}/send`, { contact }),
  save: (id: string) => req<ReportSaved>("POST", `/reports/${id}/save`),
  reveal: (file_name: string) => req<{ shown: boolean }>("POST", "/reports/reveal", { file_name }),
};

/** Any part of the app can open the report dialog (the error banner, Settings). */
export const openErrorReport = (note = "", kind: ReportKind = "bug") =>
  window.dispatchEvent(new CustomEvent("pip:error-report", { detail: { note, kind } }));
