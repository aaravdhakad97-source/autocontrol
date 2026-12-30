/**
 * Uploads to the engine (POST /files, POST /files/folder) with progress.
 * XMLHttpRequest instead of fetch: only XHR reports upload progress in every browser.
 */
import { ApiError, ENGINE_BASE } from "./api";

export type UploadKind = "image" | "document" | "data" | "text" | "folder";

export interface UploadedFile {
  id: string;
  name: string;
  kind: UploadKind;
  mime: string;
  size: number;
  text_chars: number;
  meta: Record<string, unknown>;
  created_at: string | null;
}

export interface FilesResponse {
  files: UploadedFile[];
  used_bytes: number;
  storage_bytes: number;
  limits: { file_bytes: number; folder_bytes: number; storage_bytes: number; images_per_message: number; files_per_message: number };
}

/** What the composer's file picker accepts (the engine checks the real type from the bytes). */
export const UPLOAD_ACCEPT = [
  "image/png,image/jpeg,image/gif,image/webp",
  ".pdf,.docx,.xlsx,.pptx,.csv,.tsv,.json,.jsonl",
  ".txt,.md,.markdown,.html,.htm,.css,.scss,.xml,.yaml,.yml,.toml,.ini,.sql,.log,.svg",
  ".js,.jsx,.ts,.tsx,.mjs,.cjs,.py,.ipynb,.java,.kt,.c,.h,.cpp,.hpp,.cs,.go,.rs,.rb,.php,.swift,.sh,.ps1,.r,.m,.lua,.dart,.vue,.svelte",
].join(",");

export const IMAGE_ACCEPT = "image/png,image/jpeg,image/gif,image/webp";

/** Folders people almost never mean to send (the engine skips them too). */
const SKIP_DIRS = new Set([
  "node_modules", ".git", ".hg", ".svn", ".next", ".nuxt", "dist", "build", "out", "target", "coverage", "__pycache__",
  ".venv", "venv", "env", ".mypy_cache", ".pytest_cache", ".idea", ".vscode", ".cache", ".turbo", ".gradle", "Pods", "DerivedData",
]);

export const FOLDER_MAX_FILES = 300;

export function fileUrl(id: string, download = false): string {
  return `${ENGINE_BASE}/files/${id}/content${download ? "?download=true" : ""}`;
}

export function isImageFile(file: File): boolean {
  return /^image\/(png|jpe?g|gif|webp)$/.test(file.type);
}

export function formatBytes(n: number): string {
  if (n >= 1024 * 1024 * 1024) return `${(n / 1024 ** 3).toFixed(1)} GB`;
  if (n >= 1024 * 1024) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
}

/** Files of a picked or dropped folder, without dependency and build folders. */
export function folderEntries(files: File[]): { file: File; path: string }[] {
  return files
    .map((file) => ({ file, path: (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name }))
    .filter(({ path }) => !path.split("/").slice(0, -1).some((part) => SKIP_DIRS.has(part)))
    .filter(({ file }) => !file.name.startsWith(".DS_Store"));
}

function send(path: string, form: FormData, onProgress?: (fraction: number) => void, signal?: AbortSignal): Promise<UploadedFile> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${ENGINE_BASE}${path}`);
    xhr.withCredentials = true;
    xhr.responseType = "json";
    xhr.timeout = 180_000;
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress?.(Math.min(0.99, event.loaded / event.total));
    };
    xhr.onload = () => {
      const body = xhr.response as { file?: UploadedFile; error?: Record<string, unknown> } | null;
      if (xhr.status >= 200 && xhr.status < 300 && body?.file) {
        onProgress?.(1);
        resolve(body.file);
        return;
      }
      const error = body?.error ?? {};
      const fallback =
        xhr.status === 413
          ? "That file is too large."
          : xhr.status === 502 || xhr.status === 503
            ? "The engine isn't reachable. Is it running?"
            : "The upload failed. Please try again.";
      reject(new ApiError(xhr.status, String(error.code ?? "upload_failed"), String(error.message ?? fallback), error));
    };
    xhr.onerror = () => reject(new ApiError(0, "network", "The upload failed. Check your connection and try again."));
    xhr.ontimeout = () => reject(new ApiError(0, "timeout", "The upload took too long. Try a smaller file."));
    xhr.onabort = () => reject(new ApiError(0, "aborted", "Upload cancelled."));
    signal?.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(form);
  });
}

export function uploadFile(file: File, onProgress?: (fraction: number) => void, signal?: AbortSignal): Promise<UploadedFile> {
  const form = new FormData();
  form.append("file", file, file.name);
  return send("/files", form, onProgress, signal);
}

export function uploadFolder(entries: { file: File; path: string }[], onProgress?: (fraction: number) => void, signal?: AbortSignal): Promise<UploadedFile> {
  const form = new FormData();
  for (const { file, path } of entries) {
    form.append("files", file, file.name);
    form.append("paths", path);
  }
  return send("/files/folder", form, onProgress, signal);
}

/** Read every file of a folder dropped on the page (drag and drop gives entries, not a file list). */
export async function readDroppedFolder(entry: FileSystemDirectoryEntry): Promise<{ file: File; path: string }[]> {
  const out: { file: File; path: string }[] = [];
  async function walk(dir: FileSystemDirectoryEntry, prefix: string): Promise<void> {
    if (SKIP_DIRS.has(dir.name)) return;
    const reader = dir.createReader();
    for (;;) {
      const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) break;
      for (const child of batch) {
        if (out.length > FOLDER_MAX_FILES) return;
        const path = `${prefix}/${child.name}`;
        if (child.isDirectory) await walk(child as FileSystemDirectoryEntry, path);
        else {
          const file = await new Promise<File>((resolve, reject) => (child as FileSystemFileEntry).file(resolve, reject));
          out.push({ file, path });
        }
      }
    }
  }
  await walk(entry, entry.name);
  return out;
}
