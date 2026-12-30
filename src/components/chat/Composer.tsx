"use client";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertCircle,
  ArrowUp,
  AudioLines,
  Check,
  ChevronDown,
  Eye,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  FolderUp,
  GitBranch,
  ImagePlus,
  Loader2,
  Lock,
  Mic,
  MicOff,
  Paperclip,
  Plus,
  Puzzle,
  RotateCw,
  SlidersHorizontal,
  Sparkles,
  Square,
  Undo2,
  PenLine,
  Users,
  Wand2,
  X,
} from "lucide-react";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { loadRepos, loadSkills } from "@/lib/addons";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/format";
import { toast } from "@/lib/toast";
import type { PublicModel, RepoInfo, User } from "@/lib/types";
import type { OutgoingAttachment, SentFile } from "@/lib/useChatEngine";
import { canRecord, speechCtor, SpeechRecorder, transcribe, type SpeechRecognitionLike } from "@/lib/voice";
import {
  FOLDER_MAX_FILES,
  IMAGE_ACCEPT,
  UPLOAD_ACCEPT,
  folderEntries,
  formatBytes,
  isImageFile,
  readDroppedFolder,
  uploadFile,
  uploadFolder,
  type UploadedFile,
} from "@/lib/uploads";
import { MODES, SLASH_COMMANDS, type ModeId } from "./modes";

/** Guests can't upload: their text files are read in the browser instead. */
const GUEST_TEXT_EXT =
  ".txt,.md,.markdown,.csv,.tsv,.json,.jsonl,.js,.jsx,.ts,.tsx,.mjs,.py,.ipynb,.html,.htm,.css,.scss,.xml,.yaml,.yml,.toml,.ini,.sql,.java,.kt,.c,.h,.cpp,.hpp,.cs,.go,.rs,.rb,.php,.swift,.sh,.ps1,.log";
const GUEST_MAX_CHARS = 400_000;
const MAX_ATTACHMENTS = 10;
const MB = 1024 * 1024;

type SlashEntry = { cmd: string; mode: string; text: string; icon: typeof Paperclip };

export interface ComposerSend {
  message: string;
  attachments: OutgoingAttachment[];
  files: SentFile[];
  /** Connected GitHub repositories to read for this message. */
  repoIds?: string[];
}

export interface ComposerHandle {
  focus: () => void;
  setText: (text: string) => void;
  /** Files or a folder dropped anywhere on the chat page. */
  attach: (data: DataTransfer) => void;
}


type Source = { type: "file"; file: File } | { type: "folder"; entries: { file: File; path: string }[] };

interface Pending {
  key: string;
  name: string;
  size: number;
  chip: "image" | "file" | "folder";
  status: "uploading" | "ready" | "error";
  progress: number;
  preview?: string;
  uploaded?: UploadedFile;
  local?: OutgoingAttachment;
  error?: string;
  abort?: AbortController;
  source?: Source;
}

function newKey(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function Menu({ open, onClose, children, className }: { open: boolean; onClose: () => void; children: React.ReactNode; className?: string }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    const onDown = () => onClose();
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
    };
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0, y: 6, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 6, scale: 0.98 }}
          transition={{ duration: 0.14 }}
          onPointerDown={(e) => e.stopPropagation()}
          className={cn("glass-strong scrollbar-thin absolute bottom-full z-40 mb-2 max-h-80 overflow-y-auto rounded-xl p-1 shadow-2xl", className)}
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function MenuItem({ icon: Icon, label, hint, onClick, locked, badge }: { icon: typeof Paperclip; label: string; hint: string; onClick: () => void; locked?: boolean; badge?: string }) {
  return (
    <button onClick={onClick} className="flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left hover:bg-white/10">
      <Icon className="size-4 shrink-0 text-accent" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm text-white/90">{label}</span>
        <span className="block truncate text-[11px] text-white/40">{hint}</span>
      </span>
      {badge && <span className="rounded-md bg-accent/20 px-1.5 py-0.5 text-[10px] text-accent">{badge}</span>}
      {locked && <Lock className="size-3.5 shrink-0 text-white/35" />}
    </button>
  );
}

function FileIcon({ kind }: { kind?: string }) {
  if (kind === "data") return <FileSpreadsheet className="size-4 text-mint" />;
  if (kind === "folder") return <FolderOpen className="size-4 text-amber" />;
  if (kind === "text") return <FileCode2 className="size-4 text-accent" />;
  return <FileText className="size-4 text-accent" />;
}

function Chip({ item, onRemove, onRetry }: { item: Pending; onRemove: () => void; onRetry: () => void }) {
  const percent = Math.round(item.progress * 100);
  const failed = item.status === "error";
  if (item.chip === "image") {
    return (
      <div className="group relative" title={failed ? item.error : item.name}>
        <div className={cn("relative size-14 overflow-hidden rounded-xl border bg-white/5", failed ? "border-rose/60" : "border-white/10")}>
          {item.preview && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={item.preview} alt={item.name} className="size-full object-cover" />
          )}
          {item.status === "uploading" && (
            <div className="absolute inset-0 grid place-items-center bg-black/55 text-[11px] font-medium text-white" aria-live="polite">
              {percent}%
            </div>
          )}
          {failed && (
            <button onClick={onRetry} className="absolute inset-0 grid place-items-center bg-black/60 text-rose" aria-label={`Retry uploading ${item.name}`}>
              <RotateCw className="size-4" />
            </button>
          )}
        </div>
        <button
          onClick={onRemove}
          className="absolute -top-1.5 -right-1.5 grid size-5 place-items-center rounded-full border border-white/15 bg-ink-850 text-white/70 hover:text-white"
          aria-label={`Remove ${item.name}`}
        >
          <X className="size-3" />
        </button>
      </div>
    );
  }
  return (
    <div
      className={cn(
        "relative flex max-w-[240px] items-center gap-2 overflow-hidden rounded-xl border bg-white/[0.04] py-1.5 pr-1 pl-2.5",
        failed ? "border-rose/50" : "border-white/10",
      )}
    >
      {item.status === "uploading" && (
        <span className="absolute inset-y-0 left-0 bg-accent/15 transition-[width]" style={{ width: `${percent}%` }} aria-hidden />
      )}
      <span className="relative">{failed ? <AlertCircle className="size-4 text-rose" /> : <FileIcon kind={item.uploaded?.kind ?? (item.chip === "folder" ? "folder" : undefined)} />}</span>
      <span className="relative min-w-0 flex-1">
        <span className="block truncate text-xs text-white/85">{item.name}</span>
        <span className={cn("block truncate text-[10px]", failed ? "text-rose" : "text-white/40")} aria-live="polite">
          {failed
            ? item.error
            : item.status === "uploading"
              ? `Uploading… ${percent}%`
              : item.uploaded?.kind === "folder"
                ? `${Number(item.uploaded.meta.included ?? 0)} files · ${formatBytes(item.size)}`
                : formatBytes(item.size)}
        </span>
      </span>
      {failed && item.source && (
        <button onClick={onRetry} className="relative rounded p-1 text-white/60 hover:bg-white/10 hover:text-white" aria-label={`Retry uploading ${item.name}`}>
          <RotateCw className="size-3.5" />
        </button>
      )}
      <button onClick={onRemove} className="relative rounded p-1 text-white/50 hover:bg-white/10 hover:text-white" aria-label={`Remove ${item.name}`}>
        <X className="size-3.5" />
      </button>
    </div>
  );
}

/** A mode, style or team that is on, above the usual. Click to switch it off. */
function Active({ icon: Icon, label, onOff }: { icon: typeof Users; label: string; onOff: () => void }) {
  return (
    <button
      type="button"
      onClick={onOff}
      aria-label={`${label} is on. Switch it off`}
      className="group/on inline-flex min-w-0 items-center gap-1.5 rounded-lg bg-accent/10 px-2.5 py-1.5 text-xs text-accent hover:bg-accent/15"
    >
      <Icon className="size-3.5 shrink-0" />
      <span className="hidden truncate min-[420px]:inline">{label}</span>
      <X className="size-3 shrink-0 opacity-60 group-hover/on:opacity-100" />
    </button>
  );
}

const STYLE_LABEL: Record<string, string> = { normal: "Normal", concise: "Concise", explanatory: "Explanatory", formal: "Formal" };
const STYLE_HINT: Record<string, string> = {
  normal: "The usual answers",
  concise: "Shorter, straight to the point",
  explanatory: "Teaches the why, with examples",
  formal: "Clear and professional",
};

export const Composer = forwardRef<
  ComposerHandle,
  {
    user: User | null;
    busy: boolean;
    mode: ModeId;
    setMode: (mode: ModeId) => void;
    team: boolean;
    setTeam: (on: boolean) => void;
    model: string | null;
    setModel: (id: string | null) => void;
    models: PublicModel[];
    onSend: (payload: ComposerSend) => void;
    onStop: () => void;
    onOpenPlugins?: () => void;
    activePlugins?: number;
    onVoiceChat?: () => void;
    /** The server can transcribe audio for this user (used when the browser has no speech recognition). */
    serverStt?: boolean;
    /** Answer style: normal | concise | explanatory | formal. */
    style?: string;
    setStyle?: (style: string) => void;
    /** There are messages already: the box asks for a reply. */
    started?: boolean;
  }
>(function Composer(
  { user, busy, mode, setMode, team, setTeam, model, setModel, models, onSend, onStop, onOpenPlugins, activePlugins, onVoiceChat, serverStt,
    style = "normal", setStyle, started = false },
  ref,
) {
  const [skillList, setSkillList] = useState<{ slug: string; name: string }[] | null>(null);
  const [repos, setRepos] = useState<RepoInfo[] | null>(null);
  const [repoPicker, setRepoPicker] = useState(false);
  const [chosenRepos, setChosenRepos] = useState<RepoInfo[]>([]);
  const [text, setText] = useState("");
  const [pending, setPending] = useState<Pending[]>([]);
  const [addOpen, setAddOpen] = useState(false);
  const [modeOpen, setModeOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [enhancing, setEnhancing] = useState(false);
  const [beforeEnhance, setBeforeEnhance] = useState<string | null>(null);
  const [listening, setListening] = useState(false);
  const [slashIndex, setSlashIndex] = useState(0);
  const area = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const photoInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const recognition = useRef<SpeechRecognitionLike | null>(null);
  const recorder = useRef<SpeechRecorder | null>(null);
  const preferServer = useRef(false);
  const pendingRef = useRef<Pending[]>([]);
  pendingRef.current = pending;
  const [browserSpeech, setBrowserSpeech] = useState(false);
  const [recordable, setRecordable] = useState(false);
  const [transcribing, setTranscribing] = useState(false);

  const guest = !user || user.is_guest;
  const maxFileBytes = (user && !user.is_guest && user.plan_id !== "free" ? 30 : 10) * MB;
  const canSpeak = browserSpeech || (Boolean(serverStt) && recordable);

  useEffect(() => {
    setBrowserSpeech(Boolean(speechCtor()));
    setRecordable(canRecord());
    return () => recorder.current?.cancel();
  }, []);

  // Folder picking needs a non-standard attribute React doesn't type.
  useEffect(() => {
    folderInput.current?.setAttribute("webkitdirectory", "");
    folderInput.current?.setAttribute("directory", "");
  }, []);

  // Free object URLs and stop uploads when the composer goes away.
  useEffect(
    () => () => {
      for (const p of pendingRef.current) {
        if (p.preview) URL.revokeObjectURL(p.preview);
        p.abort?.abort();
      }
    },
    [],
  );

  // Skills show up in the "/" menu: load them the first time someone types a slash.
  const wantsSkills = text.startsWith("/") && skillList === null;
  useEffect(() => {
    if (!wantsSkills) return;
    setSkillList([]);
    loadSkills()
      .then((res) => setSkillList([...res.custom, ...res.builtin].filter((s) => s.enabled).map((s) => ({ slug: s.slug, name: s.name }))))
      .catch(() => undefined);
  }, [wantsSkills]);

  // Auto-grow the textarea.
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 260)}px`;
  }, [text]);

  const patch = useCallback((key: string, changes: Partial<Pending>) => {
    setPending((list) => list.map((p) => (p.key === key ? { ...p, ...changes } : p)));
  }, []);

  const slashQuery = /^\/[a-z0-9-]*$/i.test(text) ? text.toLowerCase() : null;
  const slashMatches: SlashEntry[] = slashQuery
    ? [
        ...SLASH_COMMANDS.filter((c) => c.cmd.startsWith(slashQuery)),
        ...(skillList ?? [])
          .filter((s) => `/${s.slug}`.startsWith(slashQuery))
          .slice(0, 8)
          .map((s) => ({ cmd: `/${s.slug}`, mode: "skill", text: s.name, icon: Sparkles })),
      ]
    : [];
  const currentMode = MODES.find((m) => m.id === mode) ?? MODES[0];
  const pinned = models.find((m) => m.id === model);
  const uploading = pending.some((p) => p.status === "uploading");
  const ready = pending.filter((p) => p.status === "ready");
  const hasImages = ready.some((p) => p.chip === "image");
  const canSend = Boolean(text.trim() || ready.length) && !uploading;

  function room(count: number): boolean {
    if (pendingRef.current.length + count > MAX_ATTACHMENTS) {
      toast(`Up to ${MAX_ATTACHMENTS} attachments per message.`, "error");
      return false;
    }
    return true;
  }

  function upload(source: Source, key = newKey()) {
    const abort = new AbortController();
    const isFolder = source.type === "folder";
    const file = source.type === "file" ? source.file : null;
    const image = Boolean(file && isImageFile(file));
    const name = isFolder ? (source.entries[0]?.path.split("/")[0] ?? "folder") : file!.name || (image ? "pasted-image.png" : "file");
    const size = isFolder ? source.entries.reduce((n, e) => n + e.file.size, 0) : file!.size;
    setPending((list) => {
      const existing = list.find((p) => p.key === key);
      const item: Pending = {
        key,
        name,
        size,
        chip: isFolder ? "folder" : image ? "image" : "file",
        status: "uploading",
        progress: 0,
        preview: existing?.preview ?? (image && file ? URL.createObjectURL(file) : undefined),
        abort,
        source,
      };
      return existing ? list.map((p) => (p.key === key ? item : p)) : [...list, item];
    });
    const request = isFolder
      ? uploadFolder(source.entries, (f) => patch(key, { progress: f }), abort.signal)
      : uploadFile(file!, (f) => patch(key, { progress: f }), abort.signal);
    request
      .then((uploaded) => patch(key, { status: "ready", progress: 1, uploaded, abort: undefined }))
      .catch((err: unknown) => {
        if (abort.signal.aborted) return;
        patch(key, { status: "error", error: err instanceof Error ? err.message : "The upload failed.", abort: undefined });
      });
  }

  async function addLocalText(file: File) {
    if (file.size > GUEST_MAX_CHARS * 2) {
      toast(`${file.name} is too large. Create a free account to upload bigger files.`, "error");
      return;
    }
    const content = await file.text();
    if (content.slice(0, 2000).includes("\u0000")) {
      toast("Create a free account to attach images, PDFs and Office files.", "info");
      return;
    }
    setPending((list) => [
      ...list,
      { key: newKey(), name: file.name, size: file.size, chip: "file", status: "ready", progress: 1, local: { name: file.name, content: content.slice(0, GUEST_MAX_CHARS), size: file.size } },
    ]);
  }

  function addFiles(files: File[]) {
    if (!files.length || !room(files.length)) return;
    for (const file of files) {
      if (guest) {
        if (isImageFile(file)) toast("Create a free account to attach images.", "info");
        else void addLocalText(file);
        continue;
      }
      if (file.size > maxFileBytes) {
        toast(`${file.name} is too large for your plan (max ${maxFileBytes / MB} MB).`, "error");
        continue;
      }
      upload({ type: "file", file });
    }
  }

  function addFolder(entries: { file: File; path: string }[]) {
    if (guest) {
      toast("Create a free account to upload folders.", "info");
      return;
    }
    if (!entries.length) {
      toast("That folder is empty.", "error");
      return;
    }
    if (entries.length > FOLDER_MAX_FILES) {
      toast(`Folders can have up to ${FOLDER_MAX_FILES} files (after skipping node_modules, .git and build folders).`, "error");
      return;
    }
    if (room(1)) upload({ type: "folder", entries });
  }

  function attach(data: DataTransfer) {
    const items = Array.from(data.items ?? []).filter((i) => i.kind === "file");
    const entries = items.map((i) => (typeof i.webkitGetAsEntry === "function" ? i.webkitGetAsEntry() : null));
    const folders = entries.filter((e): e is FileSystemDirectoryEntry => Boolean(e?.isDirectory));
    const files = items
      .filter((_, index) => !entries[index]?.isDirectory)
      .map((i) => i.getAsFile())
      .filter((f): f is File => Boolean(f));
    if (files.length) addFiles(files);
    else if (!folders.length && data.files.length) addFiles(Array.from(data.files));
    for (const folder of folders) {
      readDroppedFolder(folder)
        .then(addFolder)
        .catch(() => toast("That folder couldn't be read.", "error"));
    }
  }

  function remove(key: string) {
    const item = pendingRef.current.find((p) => p.key === key);
    if (!item) return;
    item.abort?.abort();
    if (item.preview) URL.revokeObjectURL(item.preview);
    // Uploaded but never sent: don't leave it in the user's files.
    if (item.uploaded) void api(`/files/${item.uploaded.id}`, { method: "DELETE" }).catch(() => undefined);
    setPending((list) => list.filter((p) => p.key !== key));
  }

  function retry(key: string) {
    const item = pendingRef.current.find((p) => p.key === key);
    if (item?.source) upload(item.source, key);
  }

  useImperativeHandle(ref, () => ({
    focus: () => area.current?.focus(),
    setText: (value: string) => {
      setText(value);
      requestAnimationFrame(() => area.current?.focus());
    },
    attach,
  }));

  function submit() {
    const message = text.trim();
    if (busy) return;
    if (uploading) {
      toast("Wait a moment: your files are still uploading.", "info");
      return;
    }
    if (!message && !ready.length) return;
    const failed = pending.filter((p) => p.status === "error");
    onSend({
      message,
      attachments: ready.filter((p) => p.local).map((p) => p.local!),
      files: ready
        .filter((p) => p.uploaded)
        .map((p) => {
          const f = p.uploaded!;
          return { id: f.id, name: f.name, kind: f.kind, size: f.size, width: (f.meta.width as number) ?? null, height: (f.meta.height as number) ?? null };
        }),
      repoIds: chosenRepos.length ? chosenRepos.map((r) => r.id) : undefined,
    });
    for (const p of ready) if (p.preview) URL.revokeObjectURL(p.preview);
    setText("");
    setPending(failed);
    setBeforeEnhance(null);
  }

  async function openRepoPicker() {
    if (guest) {
      toast("Create a free account to connect GitHub repositories.", "info");
      return;
    }
    setRepoPicker((v) => !v);
    if (repos === null) {
      try {
        setRepos((await loadRepos()).repos);
      } catch {
        setRepos([]);
      }
    }
  }

  function toggleRepo(repo: RepoInfo) {
    setChosenRepos((list) =>
      list.some((r) => r.id === repo.id) ? list.filter((r) => r.id !== repo.id) : list.length >= 3 ? list : [...list, repo],
    );
  }

  function applySlash(index: number) {
    const command = slashMatches[index];
    if (!command) return;
    if (command.mode === "skill") {
      setText(`${command.cmd} `);
      requestAnimationFrame(() => area.current?.focus());
      return;
    }
    if (command.mode === "agent" && guest) {
      toast("Create a free account to use Agent mode.", "info");
      setText("");
      return;
    }
    if (command.mode === "team") {
      if (guest) toast("Create a free account to use Team mode.", "info");
      else turnTeamOn();
      setText("");
      return;
    }
    chooseMode(command.mode as ModeId);
    setText("");
  }

  // Models work together only in Auto. A picked model answers on its own, so picking one turns Team and
  // Compare off, and turning either of them on (or asking for an image) goes back to Auto.
  function chooseModel(id: string | null) {
    setModel(id);
    if (!id) return;
    if (team) setTeam(false);
    if (mode === "compare") setMode("auto");
    if (mode === "image" && !models.find((m) => m.id === id)?.capabilities.includes("image_gen")) setMode("auto");
  }

  function turnTeamOn() {
    setTeam(true);
    if (model) {
      setModel(null);
      toast("Team mode uses Auto, so several models can work on your answer together.", "info");
    }
  }

  function chooseMode(id: ModeId) {
    setMode(id);
    if (!pinned) return;
    if (id === "compare") {
      setModel(null);
      toast("Compare uses Auto, so several models can answer side by side.", "info");
    } else if (id === "image" && !pinned.capabilities.includes("image_gen")) {
      setModel(null);
      toast(`${pinned.name} doesn't create images, so Auto will pick an image model.`, "info");
    }
  }

  async function enhance() {
    const message = text.trim();
    if (!message || enhancing) return;
    setEnhancing(true);
    try {
      const run = () => api<{ prompt: string; model: string }>("/chat/enhance", { json: { message: message.slice(0, 8000) } });
      let res: { prompt: string; model: string };
      try {
        res = await run();
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          await api("/auth/guest", { method: "POST" });
          res = await run();
        } else throw err;
      }
      if (res.prompt) {
        setBeforeEnhance(text);
        setText(res.prompt);
        toast(`Prompt improved by ${res.model}.`, "success");
      }
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't enhance the prompt.", "error");
    } finally {
      setEnhancing(false);
    }
  }

  /** No usable speech recognition in the browser (Firefox, or its service is unreachable): record, then let the server transcribe. */
  async function dictateWithServer() {
    const rec = new SpeechRecorder();
    recorder.current = rec;
    setListening(true);
    try {
      const audio = await rec.record({ silenceMs: 2_000, maxMs: 120_000 });
      if (!audio) return;
      setTranscribing(true);
      const words = await transcribe(audio, navigator.language);
      if (words) setText((t) => (t ? `${t} ${words}` : words).trim());
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Couldn't use the microphone (permission denied or no microphone).", "error");
    } finally {
      recorder.current = null;
      setListening(false);
      setTranscribing(false);
    }
  }

  function toggleVoice() {
    if (listening) {
      recognition.current?.stop();
      recorder.current?.stop();
      return;
    }
    const Ctor = preferServer.current ? null : speechCtor();
    if (!Ctor) {
      if (serverStt && canRecord()) void dictateWithServer();
      return;
    }
    const rec = new Ctor();
    rec.lang = navigator.language || "en-US";
    rec.interimResults = false;
    rec.continuous = false;
    let fallback = false;
    rec.onresult = (event) => {
      let transcript = "";
      for (let i = event.resultIndex; i < event.results.length; i++) transcript += event.results[i][0].transcript;
      if (transcript) setText((t) => (t ? `${t} ${transcript}` : transcript).trim());
    };
    rec.onend = () => {
      recognition.current = null;
      setListening(false);
      if (fallback) void dictateWithServer();
    };
    rec.onerror = (event) => {
      const code = event.error ?? "";
      if (code === "no-speech" || code === "aborted") return;
      if ((code === "network" || code === "service-not-allowed") && serverStt && canRecord()) {
        preferServer.current = true; // this browser's speech service doesn't work here: use the server from now on
        fallback = true;
        return;
      }
      toast(
        code === "not-allowed" ? "Microphone access is blocked. Allow it in your browser's address bar." : "Voice input stopped (microphone unavailable).",
        "error",
      );
    };
    recognition.current = rec;
    setListening(true);
    try {
      rec.start();
    } catch {
      recognition.current = null;
      setListening(false);
    }
  }

  function pick(input: React.RefObject<HTMLInputElement | null>, membersOnly?: string) {
    setAddOpen(false);
    if (membersOnly && guest) toast(membersOnly, "info");
    else input.current?.click();
  }

  const showVoiceChat = Boolean(onVoiceChat) && !text.trim() && !pending.length;

  return (
    <div className="relative">
      <AnimatePresence>
        {slashMatches.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 6 }}
            className="glass-strong absolute bottom-full left-0 z-40 mb-2 w-full max-w-md rounded-xl p-1 shadow-2xl"
            role="listbox"
            aria-label="Slash commands"
          >
            {slashMatches.map((c, i) => (
              <button
                key={c.cmd}
                role="option"
                aria-selected={i === slashIndex}
                onMouseEnter={() => setSlashIndex(i)}
                onClick={() => applySlash(i)}
                className={cn("flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm", i === slashIndex ? "bg-white/10 text-white" : "text-white/70")}
              >
                <c.icon className="size-4 text-accent" />
                <span className="font-mono text-white">{c.cmd}</span>
                <span className="truncate text-white/50">{c.text}</span>
              </button>
            ))}
          </motion.div>
        )}
      </AnimatePresence>

      <div className="rounded-[20px] border border-white/10 bg-ink-850 shadow-[0_4px_20px_rgb(0_0_0/0.04)] transition hover:border-white/20 focus-within:border-white/20 focus-within:shadow-[0_4px_20px_rgb(0_0_0/0.08)]">
        {(pending.length > 0 || chosenRepos.length > 0) && (
          <div className="flex flex-wrap items-center gap-2 px-3 pt-3" aria-label="Attachments">
            {chosenRepos.map((r) => (
              <span key={r.id} className="inline-flex max-w-[260px] items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] py-1 pr-1 pl-2 text-xs text-white/80">
                <GitBranch className="size-3.5 shrink-0 text-white/50" />
                <span className="truncate">{r.full_name}</span>
                <button onClick={() => toggleRepo(r)} className="rounded p-0.5 text-white/45 hover:bg-white/10 hover:text-white" aria-label={`Stop reading ${r.full_name}`}>
                  <X className="size-3" />
                </button>
              </span>
            ))}
            {pending.map((item) => (
              <Chip key={item.key} item={item} onRemove={() => remove(item.key)} onRetry={() => retry(item.key)} />
            ))}
          </div>
        )}
        {hasImages && pinned && !pinned.capabilities.includes("vision") && (
          <p className="flex flex-wrap items-center gap-x-2 px-4 pt-2 text-[11px] text-amber/80">
            {pinned.name} can&apos;t read images.
            <button onClick={() => chooseModel(null)} className="underline underline-offset-2 hover:text-amber">
              Switch to Auto
            </button>
          </p>
        )}
        <label htmlFor="composer" className="sr-only">
          Message
        </label>
        <textarea
          id="composer"
          ref={area}
          rows={1}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setSlashIndex(0);
          }}
          onKeyDown={(e) => {
            if (slashMatches.length) {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setSlashIndex((i) => (i + 1) % slashMatches.length);
                return;
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                setSlashIndex((i) => (i - 1 + slashMatches.length) % slashMatches.length);
                return;
              }
              if (e.key === "Enter" || e.key === "Tab") {
                e.preventDefault();
                applySlash(slashIndex);
                return;
              }
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          onPaste={(e) => {
            if (e.clipboardData.files.length) {
              e.preventDefault();
              addFiles(Array.from(e.clipboardData.files));
            }
          }}
          placeholder={
            mode === "website"
              ? "Describe the website you want…"
              : mode === "image"
                ? "Describe the image…"
                : pending.length
                  ? "Ask about your files…"
                  : started
                    ? "Reply to Lumisk…"
                    : "What can I do for you? Type / for commands"
          }
          className="scrollbar-thin block max-h-[260px] w-full resize-none bg-transparent px-4 pt-4 pb-3 text-base leading-relaxed text-white placeholder:text-white/35 focus:outline-none"
          maxLength={120_000}
        />
        <div className="flex items-center gap-1 px-3 pb-3">
          <input
            ref={fileInput}
            type="file"
            multiple
            accept={guest ? GUEST_TEXT_EXT : UPLOAD_ACCEPT}
            className="hidden"
            aria-hidden
            tabIndex={-1}
            onChange={(e) => {
              addFiles(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
          <input
            ref={photoInput}
            type="file"
            multiple
            accept={IMAGE_ACCEPT}
            className="hidden"
            aria-hidden
            tabIndex={-1}
            onChange={(e) => {
              addFiles(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
          <input
            ref={folderInput}
            type="file"
            multiple
            className="hidden"
            aria-hidden
            tabIndex={-1}
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              addFolder(folderEntries(files));
            }}
          />

          {/* add: files, photos, folder, plugins */}
          <div className="relative">
            <button
              onClick={() => setAddOpen((v) => !v)}
              className={cn("rounded-lg border p-1.5 transition", addOpen ? "border-white/20 bg-white/10 text-white" : "border-white/10 text-white/60 hover:bg-white/[0.06] hover:text-white")}
              aria-label="Add files, photos, a folder or plugins"
              aria-expanded={addOpen}
              title="Add files, photos, a folder or plugins"
            >
              <Plus className={cn("size-[18px] transition-transform", addOpen && "rotate-45")} />
            </button>
            <Menu open={addOpen} onClose={() => setAddOpen(false)} className="left-0 w-72">
              <MenuItem icon={Paperclip} label="Upload files" hint={guest ? "Text and code files (sign up for PDF, Office, images)" : "PDF, Word, Excel, PowerPoint, CSV, code, images"} onClick={() => pick(fileInput)} />
              <MenuItem
                icon={ImagePlus}
                label="Add photos"
                hint="Screenshots, charts, handwriting, photos"
                locked={guest}
                onClick={() => pick(photoInput, "Create a free account to attach images.")}
              />
              <MenuItem
                icon={FolderUp}
                label="Upload a folder"
                hint="A whole project or a set of documents"
                locked={guest}
                onClick={() => pick(folderInput, "Create a free account to upload folders.")}
              />
              <MenuItem
                icon={GitBranch}
                label="GitHub repository"
                hint="Let the models read a repo you connected"
                locked={guest}
                badge={chosenRepos.length ? `${chosenRepos.length} on` : undefined}
                onClick={() => void openRepoPicker()}
              />
              {repoPicker && !guest && (
                <div className="mx-1 mb-1 rounded-lg border border-white/10 bg-white/[0.03] p-1">
                  {repos === null ? (
                    <p className="flex items-center gap-2 px-2 py-1.5 text-xs text-white/50">
                      <Loader2 className="size-3.5 animate-spin" /> Loading repositories…
                    </p>
                  ) : repos.length === 0 ? (
                    <a href="/plugins#github" className="block px-2 py-1.5 text-xs text-accent hover:underline">
                      Connect a repository in Plugins → GitHub
                    </a>
                  ) : (
                    <>
                      {repos.map((r) => {
                        const on = chosenRepos.some((c) => c.id === r.id);
                        return (
                          <button
                            key={r.id}
                            onClick={() => toggleRepo(r)}
                            className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs", on ? "bg-accent/10 text-white" : "text-white/70 hover:bg-white/[0.06]")}
                            aria-pressed={on}
                          >
                            <span className={cn("grid size-3.5 place-items-center rounded border text-[9px]", on ? "border-accent bg-accent text-ink-950" : "border-white/25")}>{on ? "✓" : ""}</span>
                            <span className="truncate">{r.full_name}</span>
                          </button>
                        );
                      })}
                      <a href="/plugins#github" className="block px-2 pt-1 pb-0.5 text-[11px] text-white/40 hover:text-white">
                        Manage repositories
                      </a>
                    </>
                  )}
                </div>
              )}
              {onOpenPlugins && (
                <>
                  <div className="my-1 h-px bg-white/10" />
                  <MenuItem
                    icon={Puzzle}
                    label="Plugins"
                    hint="Web search, web pages, calculator, date and time"
                    badge={activePlugins ? `${activePlugins} on` : undefined}
                    onClick={() => {
                      setAddOpen(false);
                      onOpenPlugins();
                    }}
                  />
                </>
              )}
            </Menu>
          </div>

          {/* tools: mode, style, team */}
          <div className="relative">
            <button
              onClick={() => setModeOpen((v) => !v)}
              className={cn("rounded-lg border p-1.5 transition", modeOpen ? "border-white/20 bg-white/10 text-white" : "border-white/10 text-white/60 hover:bg-white/[0.06] hover:text-white")}
              aria-expanded={modeOpen}
              aria-label="Mode, answer style and team"
              title="Mode, answer style and team"
            >
              <SlidersHorizontal className="size-[18px]" />
            </button>
            <Menu open={modeOpen} onClose={() => setModeOpen(false)} className="left-0 max-h-[min(30rem,60vh)] w-72">
              <button
                onClick={() => (guest ? toast("Create a free account to use Team mode.", "info") : team ? setTeam(false) : turnTeamOn())}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm text-white/80 hover:bg-white/10"
                role="switch"
                aria-checked={team}
              >
                <Users className="size-4 text-white/60" />
                <span className="flex-1">
                  Team <span className="block text-xs text-white/45">Several models draft, the strongest merges them</span>
                </span>
                {guest ? <Lock className="size-3.5 text-white/40" /> : <span className={cn("relative h-[18px] w-8 rounded-full transition", team ? "bg-accent" : "bg-white/20")}><span className={cn("absolute top-0.5 size-3.5 rounded-full bg-ink-850 transition-all", team ? "left-4" : "left-0.5")} /></span>}
              </button>
              <div className="my-1 h-px bg-white/10" />
              <p className="px-2.5 pt-1 pb-1 text-[11px] text-white/45">Mode</p>
              {MODES.map((m) => (
                <button
                  key={m.id}
                  onClick={() => {
                    chooseMode(m.id);
                    setModeOpen(false);
                  }}
                  className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-sm text-white/80 hover:bg-white/10"
                >
                  <m.icon className="size-4 text-white/60" />
                  <span className="flex-1">
                    {m.label} <span className="text-xs text-white/40">· {m.hint}</span>
                  </span>
                  {m.id === mode && <Check className="size-4 text-accent" />}
                </button>
              ))}
              {setStyle && (
                <>
                  <div className="my-1 h-px bg-white/10" />
                  <p className="px-2.5 pt-1 pb-1 text-[11px] text-white/45">Answer style</p>
                  {Object.entries(STYLE_LABEL).map(([id, label]) => (
                    <button
                      key={id}
                      onClick={() => {
                        setStyle(id);
                        setModeOpen(false);
                      }}
                      className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-sm text-white/80 hover:bg-white/10"
                    >
                      <PenLine className="size-4 text-white/60" />
                      <span className="flex-1">
                        {label} <span className="text-xs text-white/40">· {STYLE_HINT[id]}</span>
                      </span>
                      {id === style && <Check className="size-4 text-accent" />}
                    </button>
                  ))}
                </>
              )}
            </Menu>
          </div>

          {/* what is switched on, each with a way to switch it off */}
          <div className="flex min-w-0 items-center gap-1 overflow-hidden">
            {mode !== "auto" && <Active icon={currentMode.icon} label={currentMode.label} onOff={() => chooseMode("auto")} />}
            {team && <Active icon={Users} label="Team" onOff={() => setTeam(false)} />}
            {setStyle && style !== "normal" && <Active icon={PenLine} label={STYLE_LABEL[style] ?? style} onOff={() => setStyle("normal")} />}
          </div>

          <div className="ml-auto flex shrink-0 items-center gap-1">
            {beforeEnhance !== null && (
              <button
                onClick={() => {
                  setText(beforeEnhance);
                  setBeforeEnhance(null);
                }}
                className="inline-flex items-center gap-1 rounded-md px-2 py-1.5 text-xs text-white/50 hover:bg-white/10 hover:text-white"
              >
                <Undo2 className="size-3.5" /> Undo
              </button>
            )}
            <button
              onClick={() => void enhance()}
              disabled={!text.trim() || enhancing}
              className={cn(
                "rounded-full p-2 text-white/50 transition hover:bg-white/10 hover:text-white disabled:opacity-30",
                !text.trim() && "hidden", // only once there is something to improve
              )}
              aria-label="Improve my prompt"
              title="Improve my prompt (free)"
            >
              <Wand2 className={cn("size-[18px]", enhancing && "animate-pulse text-accent")} />
            </button>
            {/* model */}
            <div className="relative">
              <button
                onClick={() => setModelOpen((v) => !v)}
                className={cn(
                  "inline-flex max-w-[104px] items-center gap-1 rounded-lg px-2 py-1.5 text-sm transition sm:max-w-[190px]",
                  pinned ? "bg-white/[0.07] text-white/85 hover:bg-white/10" : "text-white/60 hover:bg-white/10",
                )}
                aria-expanded={modelOpen}
                aria-label={pinned ? `Model: ${pinned.name}` : "Model: Auto, all models work together"}
                title={pinned ? `${pinned.name} answers on its own` : "Auto: all models work together"}
              >
                <span className="truncate">{pinned ? pinned.name : "Auto"}</span>
                <ChevronDown className="size-3 shrink-0" />
              </button>
              <Menu open={modelOpen} onClose={() => setModelOpen(false)} className="-right-20 w-[min(18rem,calc(100vw-1.5rem))] sm:right-0">
                <button
                  onClick={() => {
                    chooseModel(null);
                    setModelOpen(false);
                  }}
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-sm text-white hover:bg-white/10"
                >
                  <span className="min-w-0">
                    <span className="block">
                      Auto: all models <span className="text-xs text-white/40">(recommended)</span>
                    </span>
                    <span className="block text-[11px] text-white/40">Picks the best model each time, teams up on hard questions, switches if one fails</span>
                  </span>
                  {!model && <Check className="size-4 shrink-0 text-mint" />}
                </button>
                <div className="my-1 h-px bg-white/10" />
                <p className="px-2.5 pt-1 pb-1.5 text-[11px] text-white/40">A model you pick answers on its own.</p>
                {models
                  .filter((m) => !m.capabilities.includes("image_gen") || m.capabilities.includes("text"))
                  .map((m) => (
                    <button
                      key={m.id}
                      disabled={m.locked}
                      onClick={() => {
                        chooseModel(m.id);
                        setModelOpen(false);
                      }}
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm text-white/80 hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      <span className="min-w-0">
                        <span className="flex items-center gap-1.5 truncate">
                          {m.name}
                          {m.capabilities.includes("vision") && <Eye className="size-3 shrink-0 text-accent/70" aria-label="can see images" />}
                        </span>
                        <span className="block text-[11px] text-white/35">
                          {m.provider}
                          {m.is_mock ? " · simulated" : m.is_local ? " · local" : ""}
                          {m.status !== "operational" ? ` · ${m.status}` : ""}
                        </span>
                      </span>
                      {m.locked ? <Lock className="size-3.5 shrink-0 text-white/40" /> : m.id === model ? <Check className="size-4 shrink-0 text-mint" /> : null}
                    </button>
                  ))}
              </Menu>
            </div>
            {canSpeak && (
              <button
                onClick={toggleVoice}
                disabled={transcribing}
                className={cn("rounded-full p-2 transition", listening ? "bg-rose/20 text-rose" : "text-white/50 hover:bg-white/10 hover:text-white")}
                aria-label={transcribing ? "Transcribing" : listening ? "Stop dictation" : "Dictate"}
                aria-pressed={listening}
                title={browserSpeech ? "Dictate: speak and your words are typed here" : "Dictate (transcribed on the server, 1 credit)"}
              >
                {transcribing ? (
                  <RotateCw className="size-[18px] animate-spin" />
                ) : listening ? (
                  <MicOff className="size-[18px]" />
                ) : (
                  <Mic className="size-[18px]" />
                )}
              </button>
            )}
            {busy ? (
              <button onClick={onStop} className="grid size-9 place-items-center rounded-[10px] border border-white/20 text-white transition hover:bg-white/[0.06]" aria-label="Stop generating">
                <Square className="size-3.5 fill-current" />
              </button>
            ) : !showVoiceChat ? (
              <button
                onClick={submit}
                disabled={!canSend}
                className={cn(
                  "grid size-9 place-items-center rounded-[10px] bg-accent text-accent-ink transition",
                  canSend ? "hover:bg-accent-strong" : "opacity-40",
                )}
                aria-label={uploading ? "Uploading files…" : "Send message"}
                title={uploading ? "Wait for the upload to finish" : undefined}
              >
                <ArrowUp className="size-5" />
              </button>
            ) : (
              <button
                onClick={onVoiceChat}
                className="grid size-9 place-items-center rounded-[10px] bg-accent text-accent-ink transition hover:bg-accent-strong"
                aria-label="Start a voice conversation"
                title="Voice chat: talk with Lumisk and hear the answers"
              >
                <AudioLines className="size-5" />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
});
