"use client";
/**
 * The full chat app: sidebar history, streaming messages with the live "thinking" panel,
 * composer (modes, Team mode, model picker, files, voice, prompt enhancer, slash commands),
 * credit ring, paywall, share and the Ctrl/Cmd+K command palette.
 */
import { AnimatePresence, motion } from "framer-motion";
import { ArrowDown, BatteryLow, Ghost, Menu, PanelRight, Share2, UploadCloud, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { collectComputer } from "@/lib/agent";
import { useAskForComputerOnOpen } from "@/lib/connectComputer";
import { api, ApiError, ENGINE_BASE } from "@/lib/api";
import { takeFirstPrompt } from "@/lib/first-prompt";
import { cn } from "@/lib/format";
import { applyBalance, refreshSession, useSession } from "@/lib/session";
import { chime } from "@/lib/sound";
import { toast } from "@/lib/toast";
import { activeCount, loadPlugins, type PluginsResponse } from "@/lib/plugins";
import { loadVoiceCapabilities, type VoiceCapabilities } from "@/lib/voice";
import type { ChatMessage, Conversation, PublicModel } from "@/lib/types";
import { useChatEngine, type SendOptions } from "@/lib/useChatEngine";
import { VerifyBanner } from "../auth/VerifyBanner";
import type { ComputerTab } from "./AgentTimeline";
import { copyText } from "./CodeBlock";
import { ComputerPanel } from "./ComputerPanel";
import { CommandPalette } from "./CommandPalette";
import { Composer, type ComposerHandle, type ComposerSend } from "./Composer";
import { CreditRing } from "./CreditRing";
import { Greeting, Starters } from "./EmptyState";
import { FirstSteps } from "./FirstSteps";
import { MessageView } from "./MessageView";
import { MODES, type ModeId } from "./modes";
import { Paywall, type PaywallState } from "./Paywall";
import { PluginsDialog } from "./PluginsDialog";
import { Sidebar } from "./Sidebar";
import { VoiceChat } from "./VoiceChat";

const MODE_IDS = new Set<string>(MODES.map((m) => m.id));

export function ChatApp({
  initialId,
  initialMode,
  initialProject = null,
  memberHint = false,
}: {
  initialId: string | null;
  initialMode: string | null;
  initialProject?: string | null;
  /** The server saw a signed-in member: draw their menu and starters before the session has loaded. */
  memberHint?: boolean;
}) {
  // A new chat started from a project's page belongs to that project.
  const [project, setProject] = useState<{ id: string; name: string } | null>(null);
  const [style, setStyle] = useState<string>("normal");
  useEffect(() => {
    try {
      setStyle(localStorage.getItem("lumisk-style") || "normal");
    } catch {
      /* ignore */
    }
  }, []);
  const chooseStyle = (value: string) => {
    setStyle(value);
    try {
      localStorage.setItem("lumisk-style", value);
    } catch {
      /* ignore */
    }
  };
  useEffect(() => {
    if (!initialProject) return;
    api<{ project: { id: string; name: string } }>(`/projects/${initialProject}`)
      .then((res) => setProject({ id: res.project.id, name: res.project.name }))
      .catch(() => setProject(null));
  }, [initialProject]);
  const router = useRouter();
  const { user, loaded } = useSession();
  useAskForComputerOnOpen(Boolean(loaded && user && !user.is_guest));
  const [conversationId, setConversationId] = useState<string | null>(initialId);
  const [title, setTitle] = useState("");
  // A temporary chat stays out of the history; it is deleted when you leave it.
  const [temporary, setTemporary] = useState(false);
  const temporaryId = useRef<string | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [listLoaded, setListLoaded] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(Boolean(initialId));
  const [models, setModels] = useState<PublicModel[]>([]);
  const [mode, setMode] = useState<ModeId>(initialMode && MODE_IDS.has(initialMode) ? (initialMode as ModeId) : "auto");
  const [team, setTeam] = useState(false);
  const [model, setModel] = useState<string | null>(null);
  const [paywall, setPaywall] = useState<PaywallState | null>(null);
  const [palette, setPalette] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [lowCredits, setLowCredits] = useState(false);
  const [atBottom, setAtBottom] = useState(true);
  const [plugins, setPlugins] = useState<PluginsResponse | null>(null);
  const [pluginsOpen, setPluginsOpen] = useState(false);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [voiceCaps, setVoiceCaps] = useState<VoiceCapabilities | null>(null);
  const voiceWaiter = useRef<((answer: string | null) => void) | null>(null);
  const composer = useRef<ComposerHandle>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const search = useRef("");
  const openRequest = useRef(0);
  const lastPayload = useRef<SendOptions | null>(null);

  const loadList = useCallback(async () => {
    try {
      const q = search.current.trim();
      const res = await api<{ conversations: Conversation[] }>(`/conversations${q ? `?q=${encodeURIComponent(q)}` : ""}`);
      setConversations(res.conversations);
    } catch {
      /* no session yet */
    } finally {
      setListLoaded(true);
    }
  }, []);

  const engine = useChatEngine(conversationId, {
    onMeta: (data) => {
      if (data.new_conversation) {
        setConversationId(data.conversation_id);
        setTitle(data.title);
        if (data.temporary) {
          temporaryId.current = data.conversation_id; // no address of its own: nothing to come back to
          return;
        }
        window.history.replaceState(null, "", `/chat/${data.conversation_id}`);
        void loadList();
      }
      if (typeof data.trial_remaining === "number") applyBalance(undefined, data.trial_remaining);
    },
    onDone: (info) => {
      applyBalance(info.balance, info.trial_remaining);
      const waiter = voiceWaiter.current; // in voice chat the spoken answer is the signal, not a chime
      if (waiter) waiter(info.content ?? "");
      else chime("done");
      if (info.low_credits) setLowCredits(true);
      void loadList();
    },
    onError: (err) => {
      voiceWaiter.current?.(null);
      chime("error");
      if (typeof err.balance === "number") applyBalance(err.balance, err.trial_remaining);
      if (err.upgrade) setPaywall({ reason: "upgrade_required", message: err.message });
    },
    onBlocked: (info) => {
      if (info.code === "trial_over") setPaywall({ reason: "trial_over" });
      else if (info.code === "insufficient_credits")
        setPaywall({ reason: "insufficient_credits", balance: Number(info.data.balance ?? 0), needed: Number(info.data.needed ?? 0) });
      else if (info.code === "upgrade_required") setPaywall({ reason: "upgrade_required", message: info.message });
    },
  });
  const { messages, busy, send, stop, reset, setMessages } = engine;
  const isEmpty = !loadingConversation && messages.length === 0;
  const startWith = (prompt: string, pickMode: ModeId) => {
    setMode(pickMode);
    composer.current?.setText(prompt);
    composer.current?.focus();
  };

  // Agent mode: the agent's computer (Terminal, Browser, Files) beside the chat.
  const computer = useMemo(() => collectComputer(messages), [messages]);
  const hasComputer = computer.tools.length > 0 || computer.sandbox !== null || computer.working;
  const [computerOpen, setComputerOpen] = useState(false);
  const [computerTab, setComputerTab] = useState<ComputerTab>("terminal");
  const openComputer = useCallback((tab: ComputerTab) => {
    setComputerTab(tab);
    setComputerOpen(true);
  }, []);
  useEffect(() => {
    // A run starting opens it where it sits beside the chat; on smaller screens it would cover the chat,
    // so it waits for a tap there.
    if (computer.working && window.matchMedia("(min-width: 1280px)").matches) setComputerOpen(true);
  }, [computer.working]);

  // First visit: make sure there's a (guest) session so history, enhancer etc. work.
  useEffect(() => {
    if (loaded && !user) {
      api("/auth/guest", { method: "POST" })
        .then(() => refreshSession())
        .catch(() => undefined);
    }
  }, [loaded, user]);

  const userId = user?.id;
  useEffect(() => {
    if (!userId) return;
    void loadList();
    api<{ models: PublicModel[] }>("/engine/models")
      .then((res) => setModels(res.models))
      .catch(() => undefined);
    loadPlugins()
      .then(setPlugins)
      .catch(() => undefined);
    loadVoiceCapabilities()
      .then(setVoiceCaps)
      .catch(() => undefined);
  }, [userId, loadList]);
  const closePlugins = useCallback(() => setPluginsOpen(false), []);
  const closeVoice = useCallback(() => {
    setVoiceOpen(false);
    voiceWaiter.current?.(null); // stop waiting; a running answer still lands in the chat
  }, []);

  /** Voice chat: send what was said as a normal message and hand back the finished answer to speak. */
  const askByVoice = useCallback(
    (text: string) =>
      new Promise<string | null>((resolve) => {
        let settled = false;
        const finish = (answer: string | null) => {
          if (settled) return;
          settled = true;
          if (voiceWaiter.current === finish) voiceWaiter.current = null;
          resolve(answer);
        };
        voiceWaiter.current?.(null); // never leave an earlier turn hanging
        voiceWaiter.current = finish;
        // Voice keeps the picked model but skips team mode: a spoken reply should start fast.
        const options: SendOptions = { message: text, mode: "auto", model, voice: true };
        lastPayload.current = options;
        setAtBottom(true);
        void send(options).finally(() => finish(null));
      }),
    [send, model],
  );

  /** Leaving a temporary chat deletes it (the engine also removes any left open for a day). */
  const leaveTemporary = useCallback(() => {
    setTemporary(false);
    const id = temporaryId.current;
    temporaryId.current = null;
    if (id) void api(`/conversations/${id}`, { method: "DELETE" }).catch(() => undefined);
  }, []);

  const openConversation = useCallback(
    async (id: string, push = true) => {
      setSidebarOpen(false);
      leaveTemporary();
      if (push) window.history.pushState(null, "", `/chat/${id}`);
      const request = ++openRequest.current;
      setConversationId(id);
      setLoadingConversation(true);
      reset([]);
      try {
        const res = await api<{ conversation: Conversation; messages: ChatMessage[] }>(`/conversations/${id}`);
        if (request !== openRequest.current) return;
        setTitle(res.conversation.title);
        reset(res.messages.map((m) => ({ ...m, status: "done" as const })));
        requestAnimationFrame(() => scroller.current?.scrollTo({ top: scroller.current.scrollHeight }));
      } catch (err) {
        if (request !== openRequest.current) return;
        toast(err instanceof ApiError && err.status === 404 ? "That conversation doesn't exist (or belongs to another account)." : "Couldn't load the conversation.", "error");
        setConversationId(null);
        window.history.replaceState(null, "", "/chat");
      } finally {
        if (request === openRequest.current) setLoadingConversation(false);
      }
    },
    [reset, leaveTemporary],
  );

  const newChat = useCallback(
    (push = true) => {
      leaveTemporary();
      openRequest.current++;
      reset([]);
      setConversationId(null);
      setProject(null);
      setTitle("");
      setLoadingConversation(false);
      setSidebarOpen(false);
      if (push) window.history.pushState(null, "", "/chat");
      requestAnimationFrame(() => composer.current?.focus());
    },
    [reset, leaveTemporary],
  );

  // Initial conversation from the URL, and back/forward navigation.
  useEffect(() => {
    if (initialId) void openConversation(initialId, false);
    const onPop = () => {
      const match = window.location.pathname.match(/^\/chat\/([A-Za-z0-9_-]+)/);
      if (match) void openConversation(match[1], false);
      else newChat(false);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Checkout return.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("checkout") === "success") {
      toast("Payment received — your credits are on the way.", "success");
      void refreshSession();
      const url = new URL(window.location.href);
      url.searchParams.delete("checkout");
      window.history.replaceState(null, "", url.pathname + url.search);
    }
  }, []);

  // Keyboard: Ctrl/Cmd+K palette, "/" focuses the composer.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((v) => !v);
      } else if (e.key === "/" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault();
        composer.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Stick to the bottom while streaming unless the user scrolled up.
  useEffect(() => {
    const el = scroller.current;
    if (el && atBottom) el.scrollTop = el.scrollHeight;
  }, [messages, atBottom]);

  function onScroll() {
    const el = scroller.current;
    if (!el) return;
    setAtBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 80);
  }

  function dispatch(options: SendOptions) {
    const full = { style, projectId: conversationId ? null : project?.id ?? null, temporary: !conversationId && temporary, ...options };
    lastPayload.current = full;
    setAtBottom(true);
    void send(full);
  }

  // A message typed on the landing page is sent as soon as we know who is asking.
  useEffect(() => {
    if (!user || initialId) return;
    const first = takeFirstPrompt();
    if (first) dispatch({ message: first, mode, team: false, model: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId]);

  function editLast(text: string) {
    if (!conversationId || busy) return;
    dispatch({ message: text, regenerate: true, edit: true, mode, team, model });
  }

  function onSend(payload: ComposerSend) {
    dispatch({ message: payload.message, attachments: payload.attachments, files: payload.files, mode, team, model, repoIds: payload.repoIds });
  }

  // Drop files or a folder anywhere on the chat column.
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
  const carriesFiles = (e: React.DragEvent) => Array.from(e.dataTransfer.types).includes("Files");
  const dropHandlers = {
    onDragEnter: (e: React.DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      dragDepth.current += 1;
      setDragging(true);
    },
    onDragOver: (e: React.DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
    },
    onDragLeave: () => {
      dragDepth.current = Math.max(0, dragDepth.current - 1);
      if (!dragDepth.current) setDragging(false);
    },
    onDrop: (e: React.DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      dragDepth.current = 0;
      setDragging(false);
      composer.current?.attach(e.dataTransfer);
    },
  };

  function regenerate(modelOverride?: string | null, useAuto = false) {
    const lastUser = [...messages].reverse().find((m) => m.role === "user");
    if (!lastUser || !conversationId) return;
    dispatch({ message: lastUser.content, regenerate: true, mode, team, model: useAuto ? null : (modelOverride ?? model) });
  }

  /** Send the failed message again; with `useAuto`, let Auto answer it (and keep Auto selected). */
  function retry(index: number, useAuto = false) {
    if (useAuto) setModel(null);
    const failed = messages[index];
    if (failed?.error?.phase === "stream" && conversationId) {
      regenerate(undefined, useAuto);
      return;
    }
    const previous = lastPayload.current;
    const userMessage = messages[index - 1];
    setMessages((list) => list.slice(0, Math.max(0, index - 1)));
    const payload = previous && previous.message === userMessage?.content ? previous : { message: userMessage?.content ?? "", mode, team, model };
    dispatch(useAuto ? { ...payload, model: null } : payload);
  }

  async function share() {
    if (!conversationId) return;
    if (!user || user.is_guest) {
      toast("Create a free account to share conversations.", "info");
      return;
    }
    try {
      const res = await api<{ url: string }>(`/conversations/${conversationId}/share`, { method: "POST" });
      const ok = await copyText(res.url);
      toast(ok ? "Share link copied — anyone with the link can view this chat." : res.url, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't create a share link.", "error");
    }
  }

  const lastUserIndex = messages.map((m) => m.role).lastIndexOf("user");

  return (
    <div className="flex h-dvh overflow-hidden bg-ink-950">
      <Sidebar
        user={user}
        sessionLoaded={loaded}
        memberHint={memberHint}
        historyLoaded={listLoaded || (loaded && !user)}
        conversations={conversations}
        activeId={conversationId}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        onNew={() => newChat()}
        onOpen={(id) => void openConversation(id)}
        onSearch={(q) => {
          search.current = q;
          void loadList();
        }}
        onChanged={(c) => {
          setConversations((list) => list.map((x) => (x.id === c.id ? c : x)));
          if (c.id === conversationId) setTitle(c.title);
        }}
        onDeleted={(id) => {
          setConversations((list) => list.filter((x) => x.id !== id));
          if (id === conversationId) newChat();
        }}
        onOpenSearch={() => setPalette(true)}
        onOpenPlugins={() => setPluginsOpen(true)}
      />

      <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden" {...dropHandlers}>
        <AnimatePresence>
          {dragging && (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.12 }}
              className="pointer-events-none absolute inset-3 z-30 grid place-items-center rounded-xl border-2 border-dashed border-accent/50 bg-ink-950/85 backdrop-blur-sm"
            >
              <div className="text-center">
                <UploadCloud className="mx-auto size-9 text-accent" />
                <p className="mt-3 text-sm font-medium text-white">Drop to attach</p>
                <p className="mt-1 text-xs text-white/50">Images, PDFs, Office files, data, code or a whole folder</p>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
        <header className="relative z-10 flex min-h-[52px] items-center gap-2 px-3 py-2 sm:px-4">
          <button onClick={() => setSidebarOpen(true)} className="rounded-lg p-2 text-white/70 hover:bg-white/10 lg:hidden" aria-label="Open sidebar">
            <Menu className="size-5" />
          </button>
          {title && !isEmpty ? <h1 className="min-w-0 flex-1 truncate text-sm font-medium text-white/85">{title}</h1> : <span className="flex-1" />}
          {hasComputer && (
            <button
              type="button"
              onClick={() => setComputerOpen((v) => !v)}
              aria-pressed={computerOpen}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs hover:bg-white/10 hover:text-white",
                computerOpen ? "bg-white/[0.08] text-white" : "text-white/60",
              )}
            >
              <PanelRight className="size-3.5" />
              Computer
              {computer.working && <span className="size-1.5 animate-pulse rounded-full bg-accent" aria-label="working" />}
            </button>
          )}
          {(temporary || (!conversationId && isEmpty)) && (
            <button
              type="button"
              onClick={() => (conversationId ? newChat() : setTemporary((v) => !v))}
              aria-pressed={temporary}
              title={temporary ? "Leave the temporary chat" : "Temporary chat: not saved to your history"}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs hover:bg-white/10 hover:text-white",
                temporary ? "bg-white/[0.08] text-white" : "text-white/60",
              )}
            >
              <Ghost className="size-3.5" />
              <span className="hidden sm:inline">Temporary</span>
            </button>
          )}
          {conversationId && !temporary && user && !user.is_guest && (
            <button onClick={() => void share()} className="hidden items-center gap-1.5 rounded-md px-3 py-1.5 text-xs text-white/60 hover:bg-white/10 hover:text-white sm:inline-flex">
              <Share2 className="size-3.5" /> Share
            </button>
          )}
          {user && <CreditRing user={user} />}
          {user?.is_guest && (
            <Link href="/signup" className="bg-brand inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-ink-950">
              Sign up free
            </Link>
          )}
        </header>

        <div
          ref={scroller}
          onScroll={onScroll}
          className={cn("scrollbar-thin relative flex flex-1 flex-col overflow-y-auto", isEmpty && "justify-end")}
        >
          {loadingConversation ? (
            <div className="mx-auto w-full max-w-3xl space-y-4 px-4 py-10" aria-busy="true" aria-label="Loading conversation">
              {[0, 1, 2].map((i) => (
                <div key={i} className="space-y-2">
                  <div className="skeleton h-4 w-1/3 rounded" />
                  <div className="skeleton h-4 w-5/6 rounded" />
                  <div className="skeleton h-4 w-2/3 rounded" />
                </div>
              ))}
            </div>
          ) : messages.length === 0 ? (
            <Greeting user={user} loaded={loaded} temporary={temporary} project={temporary ? null : project} onLeaveProject={() => setProject(null)} />
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-7 px-4 pt-8 pb-10">
              {messages.map((m, i) => (
                <MessageView
                  key={m.id}
                  message={m}
                  isLast={i === messages.length - 1}
                  models={models}
                  downloadUrl={conversationId && !m.id.startsWith("local-") ? `${ENGINE_BASE}/conversations/${conversationId}/messages/${m.id}/site.zip` : null}
                  actions={{
                    onRegenerate: (modelId) => regenerate(modelId),
                    onRetry: () => retry(i),
                    onUseAuto: () => retry(i, true),
                    onOpenComputer: openComputer,
                    onEditMessage: i === lastUserIndex && conversationId && !busy ? editLast : undefined,
                    onEdit: (instruction) => dispatch({ message: instruction, mode: "website", team: false, model }),
                    onUpgrade: () =>
                      setPaywall(m.error?.code === "trial_over" ? { reason: "trial_over" } : { reason: "insufficient_credits", message: m.error?.message }),
                  }}
                />
              ))}
            </div>
          )}
        </div>

        <AnimatePresence>
          {!atBottom && messages.length > 0 && (
            <motion.button
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              onClick={() => {
                setAtBottom(true);
                scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" });
              }}
              className="glass-strong absolute bottom-36 left-1/2 z-20 grid size-9 -translate-x-1/2 place-items-center rounded-full text-white/80 shadow-xl"
              aria-label="Scroll to the latest message"
            >
              <ArrowDown className="size-4" />
            </motion.button>
          )}
        </AnimatePresence>

        <div className="relative z-10 mx-auto w-full max-w-3xl px-3 pb-3 sm:px-4">
          {user?.needs_verification && <VerifyBanner user={user} />}
          <AnimatePresence>
            {lowCredits && user && !user.is_guest && (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 8 }}
                className="mb-2 flex items-center gap-2 rounded-xl border border-amber/25 bg-amber/[0.07] px-3 py-2 text-xs text-amber"
              >
                <BatteryLow className="size-4 shrink-0" />
                <span className="flex-1">You&apos;re running low on credits ({user.credits} left).</span>
                <Link href="/pricing" className="font-medium underline underline-offset-2">
                  Top up
                </Link>
                <button onClick={() => setLowCredits(false)} aria-label="Dismiss" className="rounded p-0.5 hover:bg-white/10">
                  <X className="size-3.5" />
                </button>
              </motion.div>
            )}
          </AnimatePresence>
          <Composer
            ref={composer}
            user={user}
            busy={busy}
            mode={mode}
            setMode={setMode}
            team={team}
            setTeam={setTeam}
            model={model}
            setModel={setModel}
            models={models}
            onSend={onSend}
            onStop={() => void stop()}
            onOpenPlugins={() => setPluginsOpen(true)}
            activePlugins={activeCount(plugins)}
            onVoiceChat={() => setVoiceOpen(true)}
            serverStt={Boolean(voiceCaps?.stt && voiceCaps.server_voice)}
            style={style}
            setStyle={chooseStyle}
            started={!isEmpty}
          />
          <p className="mt-2 text-center text-[11px] leading-relaxed text-white/35">
            Lumisk can make mistakes. Check important answers, and don&apos;t share passwords.
            <span className="hidden md:inline"> Ctrl/⌘ K for commands.</span>
          </p>
        </div>
        {isEmpty && (
          <div className="flex-1">
            <Starters member={user ? !user.is_guest : memberHint && !loaded} onPick={startWith} />
            {user && !user.is_guest && !temporary && <FirstSteps user={user} onPick={startWith} />}
          </div>
        )}
      </div>

      {computerOpen && hasComputer && (
        <ComputerPanel
          conversationId={conversationId}
          computer={computer}
          tab={computerTab}
          onTab={setComputerTab}
          onClose={() => setComputerOpen(false)}
        />
      )}

      <Paywall state={paywall} onClose={() => setPaywall(null)} />
      <PluginsDialog open={pluginsOpen} data={plugins} onClose={closePlugins} onChange={setPlugins} />
      <VoiceChat open={voiceOpen} onClose={closeVoice} ask={askByVoice} member={Boolean(user && !user.is_guest)} />
      <CommandPalette
        open={palette}
        onClose={() => setPalette(false)}
        user={user}
        conversations={conversations}
        onNewChat={() => newChat()}
        onOpenConversation={(id) => void openConversation(id)}
        navigate={(href) => router.push(href)}
        onMode={(m) => {
          if (m === "team") {
            if (!user || user.is_guest) toast("Create a free account to use Team mode.", "info");
            else setTeam(true);
          } else if (MODE_IDS.has(m)) setMode(m as ModeId);
          composer.current?.focus();
        }}
      />
    </div>
  );
}
