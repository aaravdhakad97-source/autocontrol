"use client";
/**
 * The app's left sidebar (Claude-style): new chat, search, Chats / Projects / Library / Plugins, starred
 * and recent chats with a menu each, and the account menu (settings, theme, plan, sign out). Collapses to
 * an icon rail on desktop and slides in as a drawer on phones.
 */
import { AnimatePresence, motion } from "framer-motion";
import {
  BookOpen, CalendarClock, ChevronsUpDown, CircleHelp, FolderClosed, FolderInput, Library, LogIn, LogOut, MessagesSquare,
  Monitor, Moon, MoreHorizontal, PanelLeft, Pencil, Plus, Puzzle, Search, Settings, Share2, Shield, Star, StarOff, Sun, Trash2, X, Zap,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/format";
import { logout } from "@/lib/session";
import { useTheme, type ThemeChoice } from "@/lib/theme";
import { toast } from "@/lib/toast";
import type { Conversation, Project, User } from "@/lib/types";
import { LogoMark } from "../brand/Logo";
import { copyText } from "./CodeBlock";

const COLLAPSE_KEY = "lumisk-sidebar-collapsed";

function useOutside(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("pointerdown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, close]);
  return ref;
}

function ChatItem({
  conv,
  active,
  member,
  onOpen,
  onChanged,
  onDeleted,
}: {
  conv: Conversation;
  active: boolean;
  member: boolean;
  onOpen: () => void;
  onChanged: (c: Conversation) => void;
  onDeleted: () => void;
}) {
  const [menu, setMenu] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(conv.title);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [picking, setPicking] = useState(false);
  const ref = useOutside(menu, () => {
    setMenu(false);
    setConfirm(false);
    setPicking(false);
  });

  async function patch(body: { title?: string; pinned?: boolean; project_id?: string }) {
    try {
      const res = await api<{ conversation: Conversation }>(`/conversations/${conv.id}`, { method: "PATCH", json: body });
      onChanged(res.conversation);
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't update.", "error");
    }
  }

  async function share() {
    setMenu(false);
    try {
      const res = await api<{ url: string }>(`/conversations/${conv.id}/share`, { method: "POST" });
      const ok = await copyText(res.url);
      toast(ok ? "Share link copied. Anyone with the link can view this chat." : res.url, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't create a link.", "error");
    }
  }

  async function remove() {
    setMenu(false);
    try {
      await api(`/conversations/${conv.id}`, { method: "DELETE" });
      onDeleted();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't delete.", "error");
    }
  }

  async function openPicker() {
    setPicking(true);
    if (projects === null) {
      try {
        setProjects((await api<{ projects: Project[] }>("/projects")).projects);
      } catch {
        setProjects([]);
      }
    }
  }

  if (editing) {
    return (
      <form
        className="px-1 py-0.5"
        onSubmit={(e) => {
          e.preventDefault();
          setEditing(false);
          if (title.trim() && title.trim() !== conv.title) void patch({ title: title.trim() });
        }}
      >
        <input
          autoFocus
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onBlur={() => setEditing(false)}
          onKeyDown={(e) => e.key === "Escape" && setEditing(false)}
          aria-label="Chat name"
          className="w-full rounded-md border border-accent/50 bg-ink-850 px-2 py-1.5 text-sm text-white focus:outline-none"
        />
      </form>
    );
  }

  return (
    <div ref={ref} className="group/item relative">
      <button
        onClick={onOpen}
        className={cn(
          "flex w-full items-center rounded-lg py-1.5 pr-8 pl-2.5 text-left text-sm",
          active ? "bg-white/[0.08] text-white" : "text-white/75 hover:bg-white/[0.05] hover:text-white",
        )}
        aria-current={active ? "page" : undefined}
      >
        <span className="truncate">{conv.title}</span>
      </button>
      <button
        onClick={() => setMenu((v) => !v)}
        aria-label={`More options for ${conv.title}`}
        aria-expanded={menu}
        className={cn(
          "absolute top-1/2 right-1 -translate-y-1/2 rounded-md p-1 text-white/50 hover:bg-white/10 hover:text-white",
          menu || active ? "opacity-100" : "opacity-0 group-hover/item:opacity-100 focus:opacity-100",
        )}
      >
        <MoreHorizontal className="size-4" />
      </button>
      {menu && (
        <div role="menu" className="glass-strong absolute top-full right-0 z-30 mt-1 w-52 rounded-xl p-1 text-sm">
          {picking ? (
            <>
              <p className="px-2.5 py-1.5 text-xs text-white/45">Move to a project</p>
              {projects === null ? (
                <p className="px-2.5 py-1.5 text-white/45">Loading…</p>
              ) : projects.length === 0 ? (
                <Link href="/projects" className="block rounded-md px-2.5 py-1.5 text-accent hover:bg-white/[0.06]">
                  Create a project first
                </Link>
              ) : (
                projects.map((p) => (
                  <button
                    key={p.id}
                    role="menuitem"
                    onClick={() => {
                      setMenu(false);
                      void patch({ project_id: p.id });
                      toast(`Moved to ${p.name}.`, "success");
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-white/85 hover:bg-white/[0.06]"
                  >
                    <FolderClosed className="size-4 shrink-0 text-white/45" />
                    <span className="truncate">{p.name}</span>
                    {conv.project_id === p.id && <span className="ml-auto text-xs text-white/40">current</span>}
                  </button>
                ))
              )}
              {conv.project_id && (
                <button
                  role="menuitem"
                  onClick={() => {
                    setMenu(false);
                    void patch({ project_id: "" });
                  }}
                  className="mt-1 w-full rounded-md border-t border-white/[0.06] px-2.5 py-1.5 text-left text-white/70 hover:bg-white/[0.06]"
                >
                  Remove from project
                </button>
              )}
            </>
          ) : confirm ? (
            <div className="p-2">
              <p className="text-white/80">Delete this chat? This can&apos;t be undone.</p>
              <div className="mt-2 flex gap-2">
                <button onClick={() => void remove()} className="rounded-md bg-rose px-2.5 py-1 text-xs font-medium text-white">
                  Delete
                </button>
                <button onClick={() => setConfirm(false)} className="rounded-md px-2.5 py-1 text-xs text-white/70 hover:bg-white/[0.06]">
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <>
              <MenuButton icon={conv.pinned ? StarOff : Star} onClick={() => (setMenu(false), void patch({ pinned: !conv.pinned }))}>
                {conv.pinned ? "Unstar" : "Star"}
              </MenuButton>
              <MenuButton icon={Pencil} onClick={() => (setMenu(false), setEditing(true))}>
                Rename
              </MenuButton>
              {member && (
                <MenuButton icon={FolderInput} onClick={() => void openPicker()}>
                  {conv.project_id ? "Change project" : "Add to project"}
                </MenuButton>
              )}
              {member && (
                <MenuButton icon={Share2} onClick={() => void share()}>
                  Share
                </MenuButton>
              )}
              <MenuButton icon={Trash2} danger onClick={() => setConfirm(true)}>
                Delete
              </MenuButton>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function MenuButton({ icon: Icon, children, onClick, danger }: { icon: typeof Star; children: React.ReactNode; onClick: () => void; danger?: boolean }) {
  return (
    <button
      role="menuitem"
      onClick={onClick}
      className={cn("flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left hover:bg-white/[0.06]", danger ? "text-rose" : "text-white/85")}
    >
      <Icon className="size-4 shrink-0 opacity-70" />
      {children}
    </button>
  );
}

const THEMES: { id: ThemeChoice; label: string; icon: typeof Sun }[] = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: Monitor },
];

function AccountMenu({ user, collapsed }: { user: User; collapsed: boolean }) {
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useTheme();
  const router = useRouter();
  const ref = useOutside(open, () => setOpen(false));
  const initial = (user.name || user.email || "?").slice(0, 1).toUpperCase();
  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-label="Account menu"
        className={cn("flex w-full items-center gap-2.5 rounded-lg p-1.5 text-left hover:bg-white/[0.05]", collapsed && "justify-center")}
      >
        <span className="grid size-8 shrink-0 place-items-center rounded-full bg-white text-sm font-semibold text-ink-950">{initial}</span>
        {!collapsed && (
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm text-white">{user.name || user.email}</span>
            <span className="block text-xs text-white/45">{user.plan_name} plan</span>
          </span>
        )}
        {!collapsed && <ChevronsUpDown className="size-4 shrink-0 text-white/40" aria-hidden />}
      </button>
      {open && (
        <div role="menu" className={cn("glass-strong absolute bottom-full z-40 mb-2 w-64 rounded-xl p-1 text-sm", collapsed ? "left-0" : "inset-x-0")}>
          <p className="truncate px-2.5 py-2 text-xs text-white/45">{user.email}</p>
          <Link href="/settings" role="menuitem" className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-white/85 hover:bg-white/[0.06]">
            <Settings className="size-4 opacity-70" /> Settings
          </Link>
          <div className="px-2.5 py-1.5">
            <p className="mb-1.5 text-xs text-white/45">Theme</p>
            <div className="grid grid-cols-3 gap-1" role="radiogroup" aria-label="Theme">
              {THEMES.map((t) => (
                <button
                  key={t.id}
                  role="radio"
                  aria-checked={theme === t.id}
                  onClick={() => setTheme(t.id)}
                  className={cn(
                    "flex flex-col items-center gap-1 rounded-md border px-1 py-1.5 text-xs",
                    theme === t.id ? "border-accent/60 text-white" : "border-white/10 text-white/60 hover:text-white",
                  )}
                >
                  <t.icon className="size-4" />
                  {t.label}
                </button>
              ))}
            </div>
          </div>
          <Link href="/pricing" role="menuitem" className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-white/85 hover:bg-white/[0.06]">
            <Zap className="size-4 opacity-70" /> {user.plan_id === "free" ? "Upgrade plan" : "Plans & credits"}
          </Link>
          {user.is_admin && (
            <Link href="/admin" role="menuitem" className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-white/85 hover:bg-white/[0.06]">
              <Shield className="size-4 opacity-70" /> Admin
            </Link>
          )}
          <Link href="/docs" role="menuitem" className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-white/85 hover:bg-white/[0.06]">
            <CircleHelp className="size-4 opacity-70" /> Help & docs
          </Link>
          <button
            role="menuitem"
            onClick={async () => {
              await logout();
              router.push("/");
            }}
            className="flex w-full items-center gap-2.5 rounded-md border-t border-white/[0.06] px-2.5 py-1.5 text-left text-white/85 hover:bg-white/[0.06]"
          >
            <LogOut className="size-4 opacity-70" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}

function NavLink({
  href,
  onClick,
  icon: Icon,
  label,
  active,
  collapsed,
}: {
  href?: string;
  onClick?: () => void;
  icon: typeof Search;
  label: string;
  active?: boolean;
  collapsed: boolean;
}) {
  const cls = cn(
    "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-sm",
    collapsed && "justify-center px-0",
    active ? "bg-white/[0.08] text-white" : "text-white/75 hover:bg-white/[0.05] hover:text-white",
  );
  const inner = (
    <>
      <Icon className="size-4 shrink-0" />
      {!collapsed && <span>{label}</span>}
    </>
  );
  return href ? (
    <Link href={href} className={cls} title={collapsed ? label : undefined} aria-label={collapsed ? label : undefined}>
      {inner}
    </Link>
  ) : (
    <button onClick={onClick} className={cls} title={collapsed ? label : undefined} aria-label={collapsed ? label : undefined}>
      {inner}
    </button>
  );
}

export function Sidebar({
  user,
  sessionLoaded,
  memberHint = false,
  historyLoaded,
  conversations,
  activeId,
  open,
  onClose,
  onNew,
  onOpen,
  onChanged,
  onDeleted,
  onOpenSearch,
  onOpenPlugins,
}: {
  user: User | null;
  /** False until we know who is signed in: show neither the account nor the sign-up prompt yet. */
  sessionLoaded: boolean;
  /** The server already knew this is a signed-in member, so the full menu shows from the first paint. */
  memberHint?: boolean;
  /** False until the chat list has loaded once: don't claim there are no chats yet. */
  historyLoaded: boolean;
  conversations: Conversation[];
  activeId: string | null;
  open: boolean;
  onClose: () => void;
  onNew: () => void;
  onOpen: (id: string) => void;
  /** Kept for older callers; searching happens in the search dialog now. */
  onSearch?: (q: string) => void;
  onChanged: (c: Conversation) => void;
  onDeleted: (id: string) => void;
  onOpenSearch?: () => void;
  onOpenPlugins?: () => void;
}) {
  const pathname = usePathname() ?? "";
  const router = useRouter();
  const [collapsed, setCollapsed] = useState(false);
  const member = user ? !user.is_guest : memberHint && !sessionLoaded;
  const starred = conversations.filter((c) => c.pinned);
  const recents = conversations.filter((c) => !c.pinned);

  useEffect(() => {
    try {
      setCollapsed(localStorage.getItem(COLLAPSE_KEY) === "1");
    } catch {
      /* ignore */
    }
  }, []);
  function toggleCollapsed() {
    setCollapsed((v) => {
      try {
        localStorage.setItem(COLLAPSE_KEY, v ? "0" : "1");
      } catch {
        /* ignore */
      }
      return !v;
    });
  }

  const body = (rail: boolean) => (
    <div className={cn("flex h-full flex-col border-r border-white/[0.07] bg-ink-900 transition-[width] duration-200", rail ? "w-[60px]" : "w-72")}>
      <div className={cn("flex items-center px-3 pt-3 pb-2", rail ? "flex-col gap-2" : "justify-between")}>
        <Link
          href={member ? "/chat" : "/"}
          onClick={(e) => {
            // Already in the chat: start a new one instead of "navigating" to the same page.
            if (!member || !/^\/chat(\/|$)/.test(pathname)) return;
            e.preventDefault();
            onNew();
          }}
          className="flex items-center gap-2.5 rounded-lg p-1" aria-label={member ? "Lumisk, new chat" : "Lumisk home"}>
          {rail ? <LogoMark className="size-7" /> : <span className="px-1 font-display text-[1.4rem] leading-none font-medium tracking-tight text-white">Lumisk</span>}
        </Link>
        <button
          onClick={() => (open ? onClose() : toggleCollapsed())}
          className="rounded-lg p-1.5 text-white/50 hover:bg-white/10 hover:text-white"
          aria-label={open ? "Close sidebar" : rail ? "Expand sidebar" : "Collapse sidebar"}
        >
          {open ? <X className="size-5" /> : <PanelLeft className="size-[18px]" />}
        </button>
      </div>

      <div className="space-y-0.5 px-2">
        <button
          onClick={onNew}
          className={cn("flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-sm font-medium text-white hover:bg-white/[0.05]", rail && "justify-center px-0")}
          aria-label="New chat"
          title={rail ? "New chat" : undefined}
        >
          <span className="grid size-6 shrink-0 place-items-center rounded-full bg-accent text-accent-ink">
            <Plus className="size-4" />
          </span>
          {!rail && <span className="text-accent">New chat</span>}
        </button>
        <NavLink icon={Search} label="Search" collapsed={rail} onClick={onOpenSearch ?? (() => router.push("/chats"))} />
        <NavLink icon={MessagesSquare} label="Chats" href="/chats" collapsed={rail} active={pathname.startsWith("/chats")} />
        {member && <NavLink icon={FolderClosed} label="Projects" href="/projects" collapsed={rail} active={pathname.startsWith("/projects")} />}
        {member && <NavLink icon={Library} label="Library" href="/library" collapsed={rail} active={pathname.startsWith("/library")} />}
        {member && <NavLink icon={CalendarClock} label="Scheduled" href="/scheduled" collapsed={rail} active={pathname.startsWith("/scheduled")} />}
        {member ? (
          <NavLink icon={Puzzle} label="Plugins" href="/plugins" collapsed={rail} active={pathname.startsWith("/plugins")} />
        ) : (
          onOpenPlugins && <NavLink icon={Puzzle} label="Plugins" collapsed={rail} onClick={onOpenPlugins} />
        )}
      </div>

      {!rail && (
        <nav className="scrollbar-thin mt-4 flex-1 overflow-y-auto px-2 pb-3" aria-label="Chat history">
          {!historyLoaded ? (
            <div className="space-y-2 px-2.5 pt-2" aria-busy="true" aria-label="Loading chats">
              {["w-3/4", "w-1/2", "w-2/3", "w-3/5"].map((width) => (
                <div key={width} className={`skeleton h-4 rounded ${width}`} />
              ))}
            </div>
          ) : conversations.length === 0 ? (
            <p className="px-2.5 py-4 text-sm text-white/40">Your chats will appear here.</p>
          ) : (
            <>
              {starred.length > 0 && (
                <section className="mb-4">
                  <h2 className="px-2.5 pb-1 text-xs font-medium text-white/45">Starred</h2>
                  {starred.map((c) => (
                    <ChatItem key={c.id} conv={c} active={c.id === activeId} member={member} onOpen={() => onOpen(c.id)}
                              onChanged={onChanged} onDeleted={() => onDeleted(c.id)} />
                  ))}
                </section>
              )}
              {recents.length > 0 && (
                <section>
                  <h2 className="px-2.5 pb-1 text-xs font-medium text-white/45">Recents</h2>
                  {recents.slice(0, 40).map((c) => (
                    <ChatItem key={c.id} conv={c} active={c.id === activeId} member={member} onOpen={() => onOpen(c.id)}
                              onChanged={onChanged} onDeleted={() => onDeleted(c.id)} />
                  ))}
                  {recents.length > 40 && (
                    <Link href="/chats" className="block px-2.5 py-1.5 text-sm text-white/50 hover:text-white">
                      All chats →
                    </Link>
                  )}
                </section>
              )}
            </>
          )}
        </nav>
      )}
      {rail && <div className="flex-1" />}

      <div className="border-t border-white/[0.07] p-2">
        {!sessionLoaded ? (
          <div className="flex items-center gap-2 p-1.5" aria-busy="true" aria-label="Loading your account">
            <div className="skeleton size-8 shrink-0 rounded-full" />
            {!rail && <div className="skeleton h-3.5 flex-1 rounded" />}
          </div>
        ) : member && user ? (
          <AccountMenu user={user} collapsed={rail} />
        ) : rail ? (
          <Link href="/login" className="grid place-items-center rounded-lg p-2 text-white/70 hover:bg-white/[0.05]" aria-label="Sign in">
            <LogIn className="size-4" />
          </Link>
        ) : (
          <div className="space-y-2 p-1">
            <p className="text-xs text-white/50">Sign in to keep your chats, use projects and get 50 free credits.</p>
            <div className="grid grid-cols-2 gap-2">
              <Link href="/signup" className="bg-brand rounded-lg px-3 py-2 text-center text-sm font-medium text-ink-950">
                Sign up
              </Link>
              <Link href="/login" className="rounded-lg border border-white/15 px-3 py-2 text-center text-sm text-white/85">
                Sign in
              </Link>
            </div>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden h-dvh shrink-0 lg:block">{body(collapsed)}</aside>
      <AnimatePresence>
        {open && (
          <>
            <motion.div className="fixed inset-0 z-40 bg-black/50 lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
            <motion.aside
              className="fixed inset-y-0 left-0 z-50 lg:hidden"
              initial={{ x: "-100%" }}
              animate={{ x: 0 }}
              exit={{ x: "-100%" }}
              transition={{ type: "spring", stiffness: 380, damping: 36 }}
            >
              {body(false)}
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </>
  );
}

/** Icon used by pages that show the library elsewhere. */
export const LibraryIcon = BookOpen;
