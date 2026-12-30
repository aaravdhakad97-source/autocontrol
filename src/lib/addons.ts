/** Skills, GitHub repositories and Apps (MCP servers): the engine's add-ons a member can manage. */
import { api } from "./api";
import type { AppInfo, CatalogApp, RepoInfo, SkillInfo } from "./types";

export function loadSkills() {
  return api<{ builtin: SkillInfo[]; custom: SkillInfo[] }>("/skills");
}
export function createSkill(body: { name: string; description: string; instructions: string }) {
  return api<{ skill: SkillInfo }>("/skills", { json: body });
}
export function importSkill(url: string) {
  return api<{ skill: SkillInfo }>("/skills/import", { json: { url } });
}
export function updateSkill(id: string, patch: Partial<Pick<SkillInfo, "name" | "description" | "instructions" | "enabled">>) {
  return api<{ skill: SkillInfo }>(`/skills/${encodeURIComponent(id)}`, { method: "PATCH", json: patch });
}
export function deleteSkill(id: string) {
  return api<{ ok: boolean }>(`/skills/${encodeURIComponent(id)}`, { method: "DELETE" });
}
export function toggleBuiltinSkill(slug: string, enabled: boolean) {
  return api<{ ok: boolean }>(`/skills/builtin/${encodeURIComponent(slug)}`, { method: "PUT", json: { enabled } });
}

export function loadRepos() {
  return api<{ repos: RepoInfo[]; token?: boolean }>("/repos");
}
export function addRepo(url: string) {
  return api<{ repo: RepoInfo }>("/repos", { json: { url } });
}
export function syncRepo(id: string) {
  return api<{ repo: RepoInfo }>(`/repos/${encodeURIComponent(id)}/sync`, { method: "POST" });
}
export function deleteRepo(id: string) {
  return api<{ ok: boolean }>(`/repos/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function loadApps() {
  return api<{ apps: AppInfo[]; catalog?: CatalogApp[]; redirect_uri?: string }>("/apps");
}
export function addApp(body: { name: string; url: string; token?: string }) {
  return api<{ app: AppInfo }>("/apps", { json: body });
}
export function refreshApp(id: string) {
  return api<{ app: AppInfo }>(`/apps/${encodeURIComponent(id)}/refresh`, { method: "POST" });
}
export function patchApp(id: string, patch: { enabled?: boolean; auto?: boolean }) {
  return api<{ app: AppInfo }>(`/apps/${encodeURIComponent(id)}`, { method: "PATCH", json: patch });
}
/** Start signing in: gives the app's own page to go to, or the app itself when it needs no sign-in. */
export function signInToApp(body: { id?: string; app_id?: string; name?: string; url?: string; client_id?: string; client_secret?: string }) {
  return api<{ url?: string; app?: AppInfo }>("/apps/signin", { json: body });
}
export function deleteApp(id: string) {
  return api<{ ok: boolean }>(`/apps/${encodeURIComponent(id)}`, { method: "DELETE" });
}
