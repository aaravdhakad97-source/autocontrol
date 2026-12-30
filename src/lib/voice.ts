/**
 * Voice helpers. The browser's own speech engine is the free default: SpeechRecognition to
 * listen (Chrome, Edge, Safari) and speechSynthesis to speak. When the server has an OpenAI or
 * Groq key, members can also use server transcription (any browser that can record) and
 * natural voices, at 1 credit per call.
 */
import { api, ApiError, ENGINE_BASE } from "./api";

// ---------------------------------------------------------------- speech recognition (browser)
export interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  start: () => void;
  stop: () => void;
  abort?: () => void;
  onresult: ((event: { resultIndex: number; results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void) | null;
  onend: (() => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
}
type SpeechCtor = new () => SpeechRecognitionLike;

export function speechCtor(): SpeechCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: SpeechCtor; webkitSpeechRecognition?: SpeechCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function canRecord(): boolean {
  return typeof window !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia) && typeof MediaRecorder !== "undefined";
}

export function canSpeak(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

// ---------------------------------------------------------------- server capabilities
export interface VoiceCapabilities {
  stt: string | null;
  tts: string | null;
  voices: string[];
  credits_per_call: number;
  max_tts_chars: number;
  server_voice: boolean;
}

export function loadVoiceCapabilities(): Promise<VoiceCapabilities> {
  return api<VoiceCapabilities>("/voice/capabilities");
}

export async function transcribe(audio: Blob, language?: string): Promise<string> {
  const form = new FormData();
  const ext = audio.type.includes("ogg") ? "ogg" : audio.type.includes("mp4") ? "m4a" : "webm";
  form.append("audio", audio, `speech.${ext}`);
  if (language) form.append("language", language);
  const res = await api<{ text: string }>("/voice/transcribe", { method: "POST", body: form, signal: AbortSignal.timeout(120_000) });
  return res.text;
}

export async function fetchSpeech(text: string, voice: string, signal?: AbortSignal): Promise<Blob> {
  const res = await fetch(`${ENGINE_BASE}/voice/speak`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text, voice }),
    credentials: "same-origin",
    signal: signal ?? AbortSignal.timeout(90_000),
  });
  if (!res.ok) {
    let message = "Natural voice isn't available right now.";
    let code = "voice_failed";
    try {
      const body = (await res.json()) as { error?: { code?: string; message?: string } };
      message = body.error?.message ?? message;
      code = body.error?.code ?? code;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, code, message);
  }
  return res.blob();
}

// ---------------------------------------------------------------- recording until the speaker pauses
/** Records one utterance: starts when you speak, stops after a pause (or at maxMs, or on stop()). */
export class SpeechRecorder {
  private stream: MediaStream | null = null;
  private recorder: MediaRecorder | null = null;
  private context: AudioContext | null = null;
  private timer = 0;
  private cancelled = false;

  async record(opts: { silenceMs?: number; maxMs?: number; onLevel?: (level: number) => void } = {}): Promise<Blob | null> {
    const silenceMs = opts.silenceMs ?? 1_300;
    const maxMs = opts.maxMs ?? 60_000;
    this.cancelled = false;
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported?.(t));
    const recorder = new MediaRecorder(this.stream, type ? { mimeType: type } : undefined);
    this.recorder = recorder;
    const chunks: Blob[] = [];
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);

    this.context = new AudioContext();
    const analyser = this.context.createAnalyser();
    analyser.fftSize = 1024;
    this.context.createMediaStreamSource(this.stream).connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    const started = performance.now();
    let heard = false;
    let quietSince = 0;

    const done = new Promise<Blob | null>((resolve) => {
      recorder.onstop = () => {
        this.release();
        resolve(this.cancelled || !heard || !chunks.length ? null : new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
      };
    });
    recorder.start(250);
    this.timer = window.setInterval(() => {
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (const s of samples) sum += ((s - 128) / 128) ** 2;
      const level = Math.min(1, Math.sqrt(sum / samples.length) * 4);
      opts.onLevel?.(level);
      const now = performance.now();
      if (level > 0.12) {
        heard = true;
        quietSince = 0;
      } else if (heard) {
        quietSince ||= now;
        if (now - quietSince > silenceMs) this.stop();
      }
      if (now - started > maxMs || (!heard && now - started > 15_000)) this.stop();
    }, 80);
    return done;
  }

  /** Finish now and keep what was said. */
  stop(): void {
    window.clearInterval(this.timer);
    if (this.recorder?.state === "recording") this.recorder.stop();
    else this.release();
  }

  /** Stop and throw the recording away. */
  cancel(): void {
    this.cancelled = true;
    this.stop();
  }

  private release(): void {
    window.clearInterval(this.timer);
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    void this.context?.close().catch(() => undefined);
    this.context = null;
  }
}

// ---------------------------------------------------------------- speaking
/** Markdown answer -> something pleasant to hear (no code, symbols, links or citation marks). */
export function speakable(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?(```|$)/g, " I've put the code in the chat. ")
    .replace(/<[^>]+>/g, " ")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " a link ")
    .replace(/\$([^$\n]+)\$/g, "$1")
    .replace(/\\times|\\cdot/g, " times ")
    .replace(/\\div/g, " divided by ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^\s{0,3}>\s?/gm, "")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\|?[-:\s|]{3,}\|?\s*$/gm, " ")
    .replace(/^\s*\|/gm, "")
    .replace(/\|\s*$/gm, ".")
    .replace(/\|/g, ", ")
    .replace(/(\*\*|__|\*|_|~~)(?=\S)([^*_~\n]+?)\1/g, "$2")
    .replace(/\s*\[\d+\]/g, "")
    .replace(/[🔌🖼️]/gu, "")
    .replace(/\s+/g, " ")
    .replace(/\s+([,.!?;:])/g, "$1")
    .trim()
    .slice(0, 3_800);
}

/** Sentence-sized chunks: long single utterances stall in some browsers. */
export function chunkForSpeech(text: string, max = 220): string[] {
  const sentences = text.match(/[^.!?。！？]+[.!?。！？]+["')\]]*\s*|[^.!?。！？]+$/g) ?? [text];
  const out: string[] = [];
  let current = "";
  for (const sentence of sentences) {
    if ((current + sentence).length > max && current) {
      out.push(current.trim());
      current = "";
    }
    if (sentence.length > max) {
      for (let i = 0; i < sentence.length; i += max) out.push(sentence.slice(i, i + max).trim());
    } else current += sentence;
  }
  if (current.trim()) out.push(current.trim());
  return out.filter(Boolean);
}

export function browserVoices(): SpeechSynthesisVoice[] {
  if (!canSpeak()) return [];
  return window.speechSynthesis.getVoices();
}

/** Speak with the browser's voice. Returns a function that stops it. */
export function speakWithBrowser(text: string, opts: { voiceURI?: string | null; onEnd: () => void }): () => void {
  if (!canSpeak()) {
    opts.onEnd();
    return () => undefined;
  }
  const synth = window.speechSynthesis;
  synth.cancel();
  const lang = navigator.language || "en-US";
  const voices = synth.getVoices();
  const voice =
    voices.find((v) => v.voiceURI === opts.voiceURI) ??
    voices.find((v) => v.lang === lang && /natural|neural|online|google/i.test(v.name)) ??
    voices.find((v) => v.lang === lang) ??
    voices.find((v) => v.lang.startsWith(lang.split("-")[0])) ??
    null;
  const parts = chunkForSpeech(text);
  let stopped = false;
  let index = 0;
  const next = () => {
    if (stopped) return;
    if (index >= parts.length) {
      opts.onEnd();
      return;
    }
    const u = new SpeechSynthesisUtterance(parts[index++]);
    if (voice) u.voice = voice;
    u.lang = voice?.lang ?? lang;
    u.rate = 1.04;
    u.onend = next;
    u.onerror = next;
    synth.speak(u);
  };
  next();
  return () => {
    stopped = true;
    synth.cancel();
  };
}
