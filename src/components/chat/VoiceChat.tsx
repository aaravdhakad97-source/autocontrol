"use client";
/**
 * Hands-free voice conversation: listen -> answer -> speak -> listen again.
 * Listening uses the browser's speech recognition when it has one. Without it (or when its service
 * isn't reachable) members can record and let the server transcribe, if the server has a key.
 * Speaking uses the browser's voice, or a natural server voice if the user turns it on.
 * Every turn lands in the normal chat history.
 */
import { AnimatePresence, motion } from "framer-motion";
import { Loader2, Mic, MicOff, PhoneOff, Settings2, Volume2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/format";
import {
  browserVoices,
  canRecord,
  canSpeak,
  fetchSpeech,
  loadVoiceCapabilities,
  speakable,
  speakWithBrowser,
  speechCtor,
  SpeechRecorder,
  transcribe,
  type SpeechRecognitionLike,
  type VoiceCapabilities,
} from "@/lib/voice";

type Phase = "starting" | "listening" | "transcribing" | "thinking" | "speaking" | "paused" | "error" | "unsupported";

const LABEL: Record<Phase, string> = {
  starting: "Getting the microphone ready…",
  listening: "Listening…",
  transcribing: "Got it…",
  thinking: "Thinking…",
  speaking: "Speaking · tap the circle to interrupt",
  paused: "Microphone paused",
  error: "Something went wrong",
  unsupported: "Voice isn't available here",
};

const MIC_BLOCKED = "Microphone access is blocked. Allow it in your browser's address bar, then press Try again.";
const NO_MIC = "No microphone was found. Connect one, or check your system's sound settings.";
const PREFS_KEY = "lumisk.voice";

interface Prefs {
  natural: boolean;
  voice: string;
  browserVoice: string | null;
}

const DEFAULT_PREFS: Prefs = { natural: false, voice: "alloy", browserVoice: null };

function loadPrefs(): Prefs {
  try {
    return { ...DEFAULT_PREFS, ...JSON.parse(localStorage.getItem(PREFS_KEY) ?? "{}") };
  } catch {
    return DEFAULT_PREFS;
  }
}

export function VoiceChat({
  open,
  onClose,
  ask,
  member,
}: {
  open: boolean;
  onClose: () => void;
  /** Sends the words as a chat message and resolves with the finished answer (null if it failed). */
  ask: (text: string) => Promise<string | null>;
  member: boolean;
}) {
  const [phase, setPhase] = useState<Phase>("starting");
  const [heard, setHeard] = useState("");
  const [interim, setInterim] = useState("");
  const [answer, setAnswer] = useState("");
  const [problem, setProblem] = useState("");
  const [notice, setNotice] = useState("");
  const [level, setLevel] = useState(0);
  const [caps, setCaps] = useState<VoiceCapabilities | null>(null);
  const [usingServer, setUsingServer] = useState(false);
  const [prefs, setPrefs] = useState<Prefs>(() => (typeof window === "undefined" ? DEFAULT_PREFS : loadPrefs()));
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);

  const active = useRef(false); // the overlay is open and the conversation is running
  const paused = useRef(false);
  const serverMode = useRef(false); // the browser's recognizer failed: record and transcribe on the server
  const quickEnds = useRef(0); // recognition rounds that ended at once (a broken mic would loop forever)
  const speechId = useRef(0); // bumps on every interruption so a late answer never starts playing
  const recognition = useRef<SpeechRecognitionLike | null>(null);
  const recorder = useRef<SpeechRecorder | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const stopBrowserVoice = useRef<(() => void) | null>(null);
  const capsRef = useRef<VoiceCapabilities | null>(null);
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;
  const panel = useRef<HTMLDivElement>(null);
  // Listening and answering call each other, so they meet through a ref.
  const listenRef = useRef<() => void>(() => undefined);

  const savePrefs = (next: Partial<Prefs>) => {
    setPrefs((p) => {
      const merged = { ...p, ...next };
      try {
        localStorage.setItem(PREFS_KEY, JSON.stringify(merged));
      } catch {
        /* private mode */
      }
      return merged;
    });
  };

  const fail = useCallback((message: string) => {
    setProblem(message);
    setPhase("error");
  }, []);

  const serverCanListen = useCallback(() => member && Boolean(capsRef.current?.stt) && canRecord(), [member]);

  const stopListening = useCallback(() => {
    const rec = recognition.current;
    recognition.current = null;
    try {
      if (rec?.abort) rec.abort();
      else rec?.stop();
    } catch {
      /* already stopped */
    }
    recorder.current?.cancel();
    recorder.current = null;
    setLevel(0);
  }, []);

  const silence = useCallback(() => {
    stopListening();
    speechId.current += 1;
    stopBrowserVoice.current?.();
    stopBrowserVoice.current = null;
    if (audio.current) {
      audio.current.pause();
      URL.revokeObjectURL(audio.current.src);
      audio.current = null;
    }
  }, [stopListening]);

  // ------------------------------------------------------------ speaking
  const speak = useCallback(
    async (text: string, then: () => void) => {
      const words = speakable(text);
      if (!words) return then();
      stopListening(); // never transcribe our own voice
      const id = ++speechId.current;
      const current = () => active.current && speechId.current === id;
      setPhase("speaking");
      const p = prefsRef.current;
      if (p.natural && member && capsRef.current?.tts) {
        try {
          const blob = await fetchSpeech(words, p.voice);
          if (!current()) return;
          const player = new Audio(URL.createObjectURL(blob));
          audio.current = player;
          player.onended = () => {
            URL.revokeObjectURL(player.src);
            if (audio.current === player) audio.current = null;
            if (current()) then();
          };
          await player.play();
          setNotice("");
          return;
        } catch (err) {
          if (!current()) return;
          if (audio.current) {
            URL.revokeObjectURL(audio.current.src);
            audio.current = null;
          }
          const why = err instanceof ApiError ? err.message : "Natural voice isn't available right now.";
          setNotice(`${why} Using your browser's voice instead.`);
        }
      }
      if (!current()) return;
      stopBrowserVoice.current = speakWithBrowser(words, { voiceURI: p.browserVoice, onEnd: () => current() && then() });
    },
    [member, stopListening],
  );

  // ------------------------------------------------------------ one turn
  const respond = useCallback(
    async (words: string): Promise<void> => {
      const said = words.trim();
      if (!active.current) return;
      if (!said) return listenRef.current();
      setHeard(said);
      setInterim("");
      setAnswer("");
      setPhase("thinking");
      const reply = await ask(said);
      if (!active.current) return;
      if (reply === null) {
        fail("The answer didn't come through. The chat shows what happened.");
        return;
      }
      setAnswer(reply);
      await speak(reply, () => {
        if (!active.current) return;
        if (paused.current) setPhase("paused");
        else listenRef.current();
      });
    },
    [ask, fail, speak],
  );

  // ------------------------------------------------------------ listening
  const listen = useCallback((): void => {
    if (!active.current || paused.current) return;
    silence();
    setInterim("");
    setProblem("");
    const Ctor = serverMode.current ? null : speechCtor();
    if (Ctor) {
      const rec = new Ctor();
      recognition.current = rec;
      rec.lang = navigator.language || "en-US";
      rec.interimResults = true;
      rec.continuous = false;
      const startedAt = performance.now();
      let finalText = "";
      let outcome: "ok" | "failed" | "fallback" = "ok";
      rec.onresult = (event) => {
        let live = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const result = event.results[i];
          if (result.isFinal) finalText += result[0].transcript;
          else live += result[0].transcript;
        }
        quickEnds.current = 0;
        setInterim(`${finalText} ${live}`.trim());
        setLevel(0.6);
      };
      rec.onerror = (event) => {
        const code = event.error ?? "";
        if (code === "network" || code === "service-not-allowed" || code === "language-not-supported") {
          if (serverCanListen()) {
            outcome = "fallback";
            return;
          }
          outcome = "failed";
          fail(
            code === "language-not-supported"
              ? "This browser can't recognise speech in your language. Try Chrome or Edge."
              : "This browser's speech service isn't reachable. Check your connection, or try Chrome or Edge.",
          );
        } else if (code === "not-allowed") {
          outcome = "failed";
          fail(MIC_BLOCKED);
        } else if (code === "audio-capture") {
          outcome = "failed";
          fail(NO_MIC);
        }
        // "no-speech" and "aborted" just end this round; onend listens again.
      };
      rec.onend = () => {
        if (recognition.current !== rec) return; // stopped on purpose
        recognition.current = null;
        setLevel(0);
        if (outcome === "failed" || !active.current) return;
        if (outcome === "fallback") {
          serverMode.current = true;
          setUsingServer(true);
          listenRef.current();
          return;
        }
        if (finalText.trim()) {
          void respond(finalText);
          return;
        }
        if (paused.current) return;
        quickEnds.current = performance.now() - startedAt < 1_000 ? quickEnds.current + 1 : 0;
        if (quickEnds.current >= 3) {
          fail("The microphone keeps stopping. Check that no other app is using it, then press Try again.");
          return;
        }
        window.setTimeout(() => listenRef.current(), 150);
      };
      setPhase("listening");
      try {
        rec.start();
      } catch {
        recognition.current = null;
        fail("The microphone couldn't start. Close other apps using it and try again.");
      }
      return;
    }
    if (serverCanListen()) {
      const rec = new SpeechRecorder();
      recorder.current = rec;
      setPhase("listening");
      rec
        .record({ onLevel: setLevel })
        .then(async (clip) => {
          if (recorder.current !== rec || !active.current) return;
          recorder.current = null;
          setLevel(0);
          if (!clip) return listenRef.current();
          setPhase("transcribing");
          const words = await transcribe(clip, navigator.language);
          if (!active.current) return;
          setInterim(words);
          await respond(words);
        })
        .catch((err: unknown) => {
          if (!active.current) return;
          recorder.current = null;
          fail(
            err instanceof ApiError
              ? err.message
              : err instanceof Error && err.name === "NotAllowedError"
                ? MIC_BLOCKED
                : err instanceof Error && err.name === "NotFoundError"
                  ? NO_MIC
                  : "The microphone couldn't start.",
          );
        });
      return;
    }
    setPhase("unsupported");
  }, [fail, respond, serverCanListen, silence]);
  listenRef.current = listen;

  // ------------------------------------------------------------ open / close
  useEffect(() => {
    if (!open) return;
    active.current = true;
    paused.current = false;
    quickEnds.current = 0;
    setHeard("");
    setAnswer("");
    setInterim("");
    setProblem("");
    setNotice("");
    setPhase("starting");
    const before = document.activeElement as HTMLElement | null;
    requestAnimationFrame(() => panel.current?.focus());
    const refreshVoices = () => setVoices(browserVoices());
    refreshVoices();
    if (canSpeak()) window.speechSynthesis.addEventListener("voiceschanged", refreshVoices);
    loadVoiceCapabilities()
      .then((c) => {
        capsRef.current = c;
        setCaps(c);
      })
      .catch(() => undefined)
      .finally(() => active.current && listenRef.current());
    return () => {
      active.current = false;
      if (canSpeak()) window.speechSynthesis.removeEventListener("voiceschanged", refreshVoices);
      silence();
      before?.focus?.();
    };
  }, [open, silence]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  /** Keep Tab inside the overlay while it's open. */
  function trapFocus(e: React.KeyboardEvent) {
    if (e.key !== "Tab" || !panel.current) return;
    const items = Array.from(panel.current.querySelectorAll<HTMLElement>("button:not([disabled]), select:not([disabled]), input:not([disabled])"));
    if (!items.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    const at = document.activeElement;
    if (e.shiftKey && (at === first || at === panel.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (at === last || at === panel.current)) {
      e.preventDefault();
      first.focus();
    }
  }

  function resume() {
    paused.current = false;
    quickEnds.current = 0;
    listen();
  }

  function togglePause() {
    if (paused.current) return resume();
    paused.current = true;
    silence();
    setPhase("paused");
  }

  function tapOrb() {
    if (phase === "speaking") {
      silence();
      listen(); // interrupt and take the next question
    } else if (phase === "listening") {
      recognition.current?.stop(); // "I'm done talking"
      recorder.current?.stop();
    } else if (phase === "paused" || phase === "error") {
      resume();
    }
  }

  const naturalAvailable = Boolean(member && caps?.tts);
  const busy = phase === "starting" || phase === "thinking" || phase === "transcribing";
  const scale = phase === "listening" ? 1 + level * 0.35 : phase === "speaking" ? 1.08 : 1;

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          ref={panel}
          tabIndex={-1}
          role="dialog"
          aria-modal="true"
          aria-label="Voice chat"
          onKeyDown={trapFocus}
          className="fixed inset-0 z-[80] flex flex-col bg-ink-950 outline-none"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
        >
          <div className="flex items-center justify-between px-4 py-3 sm:px-6">
            <span className="text-sm font-medium text-white/70">Voice chat</span>
            <div className="flex items-center gap-1">
              <button
                onClick={() => setSettingsOpen((v) => !v)}
                className="rounded-full p-2 text-white/55 hover:bg-white/10 hover:text-white"
                aria-label="Voice settings"
                aria-expanded={settingsOpen}
              >
                <Settings2 className="size-5" />
              </button>
              <button onClick={onClose} className="rounded-full p-2 text-white/55 hover:bg-white/10 hover:text-white" aria-label="Close voice chat">
                <X className="size-5" />
              </button>
            </div>
          </div>

          <AnimatePresence>
            {settingsOpen && (
              <motion.div
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                className="glass-strong mx-auto w-[min(92vw,420px)] rounded-xl p-4 text-sm"
              >
                <label className={cn("flex items-start gap-3", !naturalAvailable && "opacity-50")}>
                  <input
                    type="checkbox"
                    className="mt-1 accent-accent-500"
                    checked={prefs.natural && naturalAvailable}
                    disabled={!naturalAvailable}
                    onChange={(e) => savePrefs({ natural: e.target.checked })}
                  />
                  <span>
                    <span className="text-white">Natural voice</span>
                    <span className="block text-xs text-white/50">
                      {naturalAvailable
                        ? `Sounds like a person. ${caps?.credits_per_call ?? 1} credit per spoken answer.`
                        : member
                          ? "Not available on this server yet."
                          : "Create a free account to use natural voices."}
                    </span>
                  </span>
                </label>
                {prefs.natural && naturalAvailable ? (
                  <select
                    value={prefs.voice}
                    onChange={(e) => savePrefs({ voice: e.target.value })}
                    className="mt-3 w-full rounded-xl border border-white/10 bg-white/[0.04] px-3 py-2 text-white"
                    aria-label="Natural voice"
                  >
                    {(caps?.voices ?? []).map((v) => (
                      <option key={v} value={v} className="bg-ink-850">
                        {v[0].toUpperCase() + v.slice(1)}
                      </option>
                    ))}
                  </select>
                ) : voices.length > 0 ? (
                  <select
                    value={prefs.browserVoice ?? ""}
                    onChange={(e) => savePrefs({ browserVoice: e.target.value || null })}
                    className="mt-3 w-full rounded-xl border border-white/10 bg-white/[0.04] px-3 py-2 text-white"
                    aria-label="Browser voice"
                  >
                    <option value="" className="bg-ink-850">
                      Automatic (best for your language)
                    </option>
                    {voices.map((v) => (
                      <option key={v.voiceURI} value={v.voiceURI} className="bg-ink-850">
                        {v.name} · {v.lang}
                      </option>
                    ))}
                  </select>
                ) : null}
              </motion.div>
            )}
          </AnimatePresence>

          <div className="flex flex-1 flex-col items-center justify-center gap-8 px-6">
            <button
              onClick={tapOrb}
              disabled={busy || phase === "unsupported"}
              className="relative grid size-32 place-items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-accent/60"
              aria-label={phase === "speaking" ? "Interrupt" : phase === "listening" ? "I'm done talking" : "Start listening"}
            >
              {/* One plain ring that grows with the sound. */}
              <motion.span
                className={cn("absolute inset-0 rounded-full border-2", phase === "error" ? "border-rose/60" : phase === "paused" ? "border-white/15" : "border-accent/70")}
                animate={{ scale }}
                transition={{ type: "spring", stiffness: 160, damping: 15 }}
              />
              <span className="relative grid size-full place-items-center rounded-full bg-white/[0.05]">
                {busy ? (
                  <Loader2 className="size-10 animate-spin text-white/80" />
                ) : phase === "speaking" ? (
                  <Volume2 className="size-10 text-white/90" />
                ) : phase === "paused" || phase === "unsupported" ? (
                  <MicOff className="size-10 text-white/50" />
                ) : (
                  <Mic className="size-10 text-white/90" />
                )}
              </span>
            </button>

            <div className="w-full max-w-xl text-center" aria-live="polite">
              <p className={cn("text-sm font-medium", phase === "error" || phase === "unsupported" ? "text-amber" : "text-white/70")}>{LABEL[phase]}</p>
              {usingServer && phase === "listening" && (
                <p className="mt-1 text-xs text-white/40">Transcribed on the server · {caps?.credits_per_call ?? 1} credit each time you speak</p>
              )}
              {phase === "unsupported" && (
                <p className="mt-2 text-sm text-white/55">
                  This browser can&apos;t turn speech into text by itself. Use Chrome, Edge or Safari.
                  {caps?.stt && !member ? " Or create a free account to use server transcription." : ""}
                </p>
              )}
              {problem && <p className="mt-2 text-sm text-white/60">{problem}</p>}
              {notice && phase !== "error" && <p className="mt-2 text-xs text-amber/80">{notice}</p>}
              {(interim || heard) && (
                <p className="mt-4 text-lg leading-relaxed text-white">
                  <span className="mr-2 text-xs tracking-wider text-white/35 uppercase">You</span>
                  {phase === "listening" || phase === "transcribing" ? interim : heard}
                </p>
              )}
              {answer && (phase === "speaking" || phase === "paused" || phase === "listening") && (
                <p className="mt-3 max-h-40 overflow-y-auto text-base leading-relaxed text-white/70">{speakable(answer)}</p>
              )}
            </div>
          </div>

          <div className="flex items-center justify-center gap-4 pb-10">
            {phase === "error" ? (
              <button onClick={resume} className="rounded-lg border border-white/15 px-5 py-3 text-sm text-white hover:bg-white/10">
                Try again
              </button>
            ) : (
              <button
                onClick={togglePause}
                disabled={busy || phase === "unsupported"}
                className={cn(
                  "grid size-14 place-items-center rounded-full border transition disabled:opacity-40",
                  phase === "paused" ? "border-amber/40 bg-amber/15 text-amber" : "border-white/15 bg-white/[0.05] text-white hover:bg-white/10",
                )}
                aria-label={phase === "paused" ? "Resume listening" : "Pause the microphone"}
                aria-pressed={phase === "paused"}
              >
                {phase === "paused" ? <MicOff className="size-6" /> : <Mic className="size-6" />}
              </button>
            )}
            <button
              onClick={onClose}
              className="grid size-14 place-items-center rounded-full bg-rose/90 text-white hover:bg-rose"
              aria-label="End voice chat"
            >
              <PhoneOff className="size-6" />
            </button>
          </div>
          <p className="px-6 pb-4 text-center text-[11px] text-white/30">
            Everything you say is sent as a chat message and saved in this conversation. AI answers can be wrong.
          </p>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
