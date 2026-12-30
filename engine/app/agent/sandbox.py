"""Sandboxes for Agent mode: one private Linux machine per conversation.

Commands NEVER run on this server (the original brief: "Never run user commands on the main server",
"Sandbox isolation for terminal and code, resource limits, no access to internal networks").

* E2B (E2B_API_KEY, read live from .env): a cloud microVM per conversation, created on first use.
  It pauses after SANDBOX_IDLE_MINUTES (paused sandboxes aren't billed) and resumes with its files
  on the next message. It runs in E2B's cloud, so it can't reach this machine or its network.
* Demo (no key, development only): an in-memory file system with a few shell built-ins (ls, cat,
  echo, mkdir, touch, rm, cd, pwd). Nothing executes; real programs say a real sandbox needs a key.
* Off: SANDBOX=off, or production without E2B.
"""
from __future__ import annotations

import asyncio
import logging
import os
import posixpath
import re
import shlex
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Protocol

from dotenv import dotenv_values

from ..config import ENV_FILE, settings
from ..db import SessionLocal
from ..models import Sandbox as SandboxRow
from ..models import utcnow

log = logging.getLogger("engine.sandbox")

HOME = "/home/user/project"
OUTPUT_KEEP = 40_000  # characters of a command's output kept for the model (head + tail)
FILE_READ_MAX = 80_000  # characters returned when reading a file
LIST_LIMIT = 400
HEAVY_DIRS = ("node_modules", ".git", "__pycache__", ".venv", "venv", ".next", "dist", "build", ".cache")

Sink = Callable[[str, str], None]  # (stream "stdout" | "stderr", text)


class SandboxError(Exception):
    """The sandbox couldn't start or answer. The message is safe to show to the user."""


@dataclass
class CommandOutput:
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    duration_ms: int = 0
    timed_out: bool = False
    blocked: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.blocked


@dataclass
class FileEntry:
    path: str  # relative to HOME
    is_dir: bool
    size: int = 0

    def public(self) -> dict:
        return {"path": self.path, "dir": self.is_dir, "size": self.size}


class Box(Protocol):
    kind: str
    id: str

    async def run(self, command: str, *, timeout: float, sink: Sink | None = None) -> CommandOutput: ...
    async def write(self, path: str, content: str) -> int: ...
    async def read(self, path: str) -> str: ...
    async def list(self) -> list[FileEntry]: ...
    def preview_url(self, port: int) -> str | None: ...
    async def alive(self) -> bool: ...
    async def touch(self) -> None: ...
    async def close(self) -> None: ...


# ------------------------------------------------------------------ shared rules
_BLOCKED = re.compile(
    r"\b(xmrig|minerd|cpuminer|ethminer|nbminer|lolminer|t-rex|nicehash|masscan|zmap|nmap|hping3|slowloris|"
    r"goldeneye|ufonet|thc-hydra)\b|stratum\+tcp://", re.I)
_FORK_BOMB = re.compile(r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:")


def policy_problem(command: str) -> str | None:
    """Commands the usage policy never allows, even in a disposable sandbox."""
    if _FORK_BOMB.search(command) or _BLOCKED.search(command):
        return "Blocked by the usage policy: no mining, flooding, scanning or attacking other machines."
    return None


def clip(text: str, keep: int = OUTPUT_KEEP) -> str:
    """Long output keeps its start and (most of) its end, where errors usually are."""
    if len(text) <= keep:
        return text
    head = keep // 4
    return f"{text[:head]}\n… [{len(text) - keep:,} characters cut] …\n{text[-(keep - head):]}"


def resolve(path: str) -> str:
    """An agent's file path inside the project folder (relative paths start there)."""
    raw = (path or "").strip().strip("\"'")
    if not raw:
        raise ValueError("No file path was given.")
    full = posixpath.normpath(raw if raw.startswith("/") else posixpath.join(HOME, raw))
    if not (full == HOME or full.startswith(HOME + "/") or full.startswith("/tmp/")):
        raise ValueError(f"Keep files inside the project folder ({HOME}).")
    return full


def relative(full: str) -> str:
    return posixpath.relpath(full, HOME) if full == HOME or full.startswith(HOME + "/") else full


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def e2b_key() -> str:
    """Read live, so adding the key to .env turns real sandboxes on without a restart."""
    key = os.environ.get("E2B_API_KEY", "").strip()
    if key:
        return key
    try:
        return str(dotenv_values(ENV_FILE).get("E2B_API_KEY") or "").strip()
    except OSError:
        return ""


# ------------------------------------------------------------------ E2B (real sandboxes)
def _explain(exc: Exception) -> str:
    name = type(exc).__name__
    text = str(exc).lower()
    if name == "AuthenticationException" or "401" in text or "unauthorized" in text:
        return "The sandbox provider rejected the E2B API key. Check E2B_API_KEY in .env."
    if name == "RateLimitException" or "429" in text or "concurrent" in text:
        return "Too many sandboxes are running right now. Try again in a minute."
    if "credit" in text or "billing" in text or "payment" in text:
        return "The sandbox account is out of credit (E2B billing)."
    return "The sandbox didn't start. Try again in a moment."


class E2BBox:
    kind = "e2b"

    def __init__(self, sbx) -> None:  # noqa: ANN001 (e2b.AsyncSandbox, imported lazily)
        self._sbx = sbx
        self.id: str = sbx.sandbox_id

    @staticmethod
    def _idle_s() -> int:
        return max(60, settings.sandbox_idle_minutes * 60)

    @classmethod
    async def start(cls, key: str, metadata: dict[str, str]) -> "E2BBox":
        from e2b import AsyncSandbox

        try:
            sbx = await AsyncSandbox.create(timeout=cls._idle_s(), metadata=metadata, api_key=key,
                                            lifecycle={"on_timeout": "pause"})
            await sbx.files.make_dir(HOME)
        except Exception as exc:  # the SDK raises many kinds; the user gets one clear sentence
            log.warning("E2B sandbox didn't start: %s: %s", type(exc).__name__, exc)
            raise SandboxError(_explain(exc)) from exc
        return cls(sbx)

    @classmethod
    async def resume(cls, sandbox_id: str, key: str) -> "E2BBox | None":
        from e2b import AsyncSandbox

        try:  # a paused sandbox resumes with its files; a deleted one can't
            return cls(await AsyncSandbox.connect(sandbox_id, timeout=cls._idle_s(), api_key=key))
        except Exception as exc:
            log.info("Sandbox %s can't be resumed (%s); starting a new one", sandbox_id, type(exc).__name__)
            return None

    async def alive(self) -> bool:
        try:
            return bool(await self._sbx.is_running(request_timeout=10))
        except Exception:
            return False

    async def touch(self) -> None:
        try:
            await self._sbx.set_timeout(self._idle_s())
        except Exception:
            pass

    async def run(self, command: str, *, timeout: float, sink: Sink | None = None) -> CommandOutput:
        from e2b import CommandExitException, TimeoutException

        out: list[str] = []
        err: list[str] = []

        def on_out(chunk: str) -> None:
            out.append(chunk)
            if sink:
                sink("stdout", chunk)

        def on_err(chunk: str) -> None:
            err.append(chunk)
            if sink:
                sink("stderr", chunk)

        started = time.monotonic()
        try:
            res = await self._sbx.commands.run(command, cwd=HOME, timeout=timeout, on_stdout=on_out, on_stderr=on_err)
            return CommandOutput(clip(res.stdout or ""), clip(res.stderr or ""), int(res.exit_code or 0), _ms(started))
        except CommandExitException as exc:
            return CommandOutput(clip(exc.stdout or ""), clip(exc.stderr or ""), int(exc.exit_code or 1), _ms(started))
        except TimeoutException:
            return CommandOutput(clip("".join(out)), clip("".join(err)), 124, _ms(started), timed_out=True)
        except Exception as exc:
            log.warning("Sandbox command failed: %s: %s", type(exc).__name__, exc)
            raise SandboxError("The sandbox stopped answering. Send the message again to start a fresh one.") from exc

    async def write(self, path: str, content: str) -> int:
        full = resolve(path)
        await self._sbx.files.make_dir(posixpath.dirname(full))
        await self._sbx.files.write(full, content)
        return len(content.encode())

    async def read(self, path: str) -> str:
        from e2b import FileNotFoundException, NotFoundException

        full = resolve(path)
        try:
            return clip(await self._sbx.files.read(full), FILE_READ_MAX)
        except (FileNotFoundException, NotFoundException):
            raise ValueError(f"{relative(full)} doesn't exist.") from None

    async def list(self) -> list[FileEntry]:
        prune = " -o ".join(f"-name {shlex.quote(d)}" for d in HEAVY_DIRS)
        cmd = f"find . -mindepth 1 -maxdepth 5 \\( {prune} \\) -prune -print -o -printf '%y %s %P\\n' | head -n {LIST_LIMIT}"
        result = await self.run(cmd, timeout=20)
        return parse_find(result.stdout)

    def preview_url(self, port: int) -> str | None:
        try:
            return f"https://{self._sbx.get_host(port)}"
        except Exception:
            return None

    async def close(self) -> None:
        try:
            await self._sbx.kill()
        except Exception:
            pass


def parse_find(listing: str) -> list[FileEntry]:
    """Lines from `find -printf '%y %s %P'` (pruned heavy folders arrive as bare './name' paths)."""
    entries: list[FileEntry] = []
    for line in listing.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("./"):  # a pruned folder: shown, never expanded
            entries.append(FileEntry(line[2:], True, 0))
            continue
        kind, _, rest = line.partition(" ")
        size, _, path = rest.partition(" ")
        if path:
            entries.append(FileEntry(path, kind == "d", int(size) if size.isdigit() else 0))
    return sorted(entries, key=lambda e: e.path)[:LIST_LIMIT]


# ------------------------------------------------------------------ demo (nothing executes)
DEMO_HINT = ("this is the demo sandbox, which keeps files but can't run programs. "
             "Add E2B_API_KEY to .env for a real Linux sandbox.")


class DemoBox:
    """An in-memory stand-in so Agent mode can be tried without a sandbox account. It parses a few shell
    built-ins itself; it never starts a process."""

    kind = "demo"

    def __init__(self) -> None:
        self.id = f"demo-{uuid.uuid4().hex[:12]}"
        self.files: dict[str, str] = {}
        self.dirs: set[str] = {HOME}
        self.cwd = HOME

    async def alive(self) -> bool:
        return True

    async def touch(self) -> None:
        return None

    async def close(self) -> None:
        self.files.clear()

    def preview_url(self, port: int) -> str | None:
        return None

    async def write(self, path: str, content: str) -> int:
        full = resolve(path)
        self._mkdirs(posixpath.dirname(full))
        self.files[full] = content
        return len(content.encode())

    async def read(self, path: str) -> str:
        full = resolve(path)
        if full not in self.files:
            raise ValueError(f"{relative(full)} doesn't exist.")
        return clip(self.files[full], FILE_READ_MAX)

    async def list(self) -> list[FileEntry]:
        entries = [FileEntry(relative(d), True) for d in self.dirs if d != HOME and d.startswith(HOME + "/")]
        entries += [FileEntry(relative(p), False, len(c.encode())) for p, c in self.files.items() if p.startswith(HOME + "/")]
        return sorted(entries, key=lambda e: e.path)[:LIST_LIMIT]

    async def run(self, command: str, *, timeout: float, sink: Sink | None = None) -> CommandOutput:
        started = time.monotonic()
        out: list[str] = []
        err: list[str] = []
        code = 0
        for part in re.split(r"\s*(?:&&|;|\n)\s*", command.strip()):
            if not part:
                continue
            o, e, code = self._one(part)
            out.append(o)
            err.append(e)
            if code != 0:
                break
        stdout, stderr = "".join(out), "".join(err)
        if sink:
            if stdout:
                sink("stdout", stdout)
            if stderr:
                sink("stderr", stderr)
        return CommandOutput(stdout, stderr, code, _ms(started))

    # -- built-ins
    def _path(self, arg: str) -> str:
        return posixpath.normpath(arg if arg.startswith("/") else posixpath.join(self.cwd, arg))

    def _mkdirs(self, full: str) -> None:
        while full.startswith(HOME) and full not in self.dirs:
            self.dirs.add(full)
            full = posixpath.dirname(full)

    def _one(self, line: str) -> tuple[str, str, int]:
        redirect, target = None, None
        match = re.match(r"^(.*?)\s*(>>|>)\s*(\S+)\s*$", line)
        if match:
            line, redirect, target = match.group(1), match.group(2), match.group(3)
        try:
            args = shlex.split(line)
        except ValueError:
            return "", f"sh: can't parse: {line}\n", 2
        if not args:
            return "", "", 0
        cmd, rest = args[0], args[1:]
        if cmd == "echo":
            text = " ".join(a for a in rest if a != "-n") + ("" if "-n" in rest else "\n")
            if redirect and target:
                full = self._path(target)
                if not full.startswith(HOME):
                    return "", f"sh: {target}: outside the project folder\n", 1
                self._mkdirs(posixpath.dirname(full))
                self.files[full] = (self.files.get(full, "") if redirect == ">>" else "") + text
                return "", "", 0
            return text, "", 0
        if cmd == "pwd":
            return self.cwd + "\n", "", 0
        if cmd == "cd":
            full = self._path(rest[0] if rest else HOME)
            if full not in self.dirs:
                return "", f"cd: {rest[0] if rest else full}: No such directory\n", 1
            self.cwd = full
            return "", "", 0
        if cmd == "ls":
            paths = [a for a in rest if not a.startswith("-")] or ["."]
            lines: list[str] = []
            for arg in paths:
                full = self._path(arg)
                if full in self.files:
                    lines.append(posixpath.basename(full))
                    continue
                if full not in self.dirs:
                    return "", f"ls: {arg}: No such file or directory\n", 2
                children: dict[str, bool] = {}  # name -> is a folder
                for p in [*self.files, *self.dirs]:
                    if p.startswith(full + "/"):
                        rest = p[len(full) + 1:]
                        name = rest.split("/")[0]
                        children[name] = children.get(name, False) or "/" in rest or p in self.dirs
                lines.extend(f"{name}/" if is_dir else name for name, is_dir in sorted(children.items()))
            return ("\n".join(lines) + "\n") if lines else "", "", 0
        if cmd == "cat":
            out = []
            for arg in rest:
                full = self._path(arg)
                if full not in self.files:
                    return "".join(out), f"cat: {arg}: No such file\n", 1
                out.append(self.files[full])
            return "".join(out), "", 0
        if cmd == "mkdir":
            for arg in (a for a in rest if not a.startswith("-")):
                self._mkdirs(self._path(arg))
            return "", "", 0
        if cmd == "touch":
            for arg in rest:
                full = self._path(arg)
                self._mkdirs(posixpath.dirname(full))
                self.files.setdefault(full, "")
            return "", "", 0
        if cmd == "rm":
            for arg in (a for a in rest if not a.startswith("-")):
                full = self._path(arg)
                self.files = {p: c for p, c in self.files.items() if p != full and not p.startswith(full + "/")}
                self.dirs = {d for d in self.dirs if d == HOME or (d != full and not d.startswith(full + "/"))}
            return "", "", 0
        return "", f"{cmd}: {DEMO_HINT}\n", 127


# ------------------------------------------------------------------ one sandbox per conversation
@dataclass
class _Slot:
    box: Box
    user_id: str
    used: float = field(default_factory=time.monotonic)


class SandboxManager:
    def __init__(self) -> None:
        self._slots: dict[str, _Slot] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def mode(self) -> tuple[str, str | None]:
        """("e2b" | "demo" | "off", why it's off)."""
        choice = settings.sandbox_mode
        if choice == "off":
            return "off", "Agent mode is switched off on this server."
        if e2b_key() and choice in ("auto", "e2b"):
            return "e2b", None
        if choice == "e2b":
            return "off", "Add E2B_API_KEY to .env to start sandboxes."
        if choice == "demo" or (choice == "auto" and settings.is_dev):
            return "demo", None
        return "off", "Agent mode needs a sandbox provider. Add E2B_API_KEY to .env."

    def peek(self, conversation_id: str) -> Box | None:
        slot = self._slots.get(conversation_id)
        return slot.box if slot else None

    async def get(self, conversation_id: str, user_id: str, *, max_per_user: int = 1) -> Box:
        lock = self._locks.setdefault(conversation_id, asyncio.Lock())
        async with lock:
            kind, why = self.mode()
            if kind == "off":
                raise SandboxError(why or "Agent mode is off.")
            slot = self._slots.get(conversation_id)
            if slot and slot.box.kind == kind and await slot.box.alive():
                slot.used = time.monotonic()
                await slot.box.touch()
                return slot.box
            await self._make_room(user_id, max_per_user)
            box: Box
            if kind == "e2b":
                key = e2b_key()
                stored = await _stored_id(conversation_id)
                resumed = await E2BBox.resume(stored, key) if stored else None
                box = resumed or await E2BBox.start(key, {"lumisk_conversation": conversation_id})
                await _store(conversation_id, user_id, box.id)
            else:
                box = DemoBox()
            self._slots[conversation_id] = _Slot(box, user_id)
            return box

    async def _make_room(self, user_id: str, limit: int) -> None:
        """A user keeps at most `limit` sandboxes: the least recently used one stops first."""
        mine = sorted(((cid, s) for cid, s in self._slots.items() if s.user_id == user_id), key=lambda item: item[1].used)
        while len(mine) >= max(1, limit):
            cid, slot = mine.pop(0)
            self._slots.pop(cid, None)
            await slot.box.close()

    async def close(self, conversation_id: str) -> None:
        slot = self._slots.pop(conversation_id, None)
        if slot:
            await slot.box.close()

    async def sweep(self) -> None:
        """Forget demo sandboxes nobody used for a while (E2B ones pause themselves)."""
        cutoff = time.monotonic() - settings.sandbox_idle_minutes * 60
        for cid, slot in list(self._slots.items()):
            if slot.box.kind == "demo" and slot.used < cutoff:
                self._slots.pop(cid, None)


async def _stored_id(conversation_id: str) -> str | None:
    async with SessionLocal() as session:
        row = await session.get(SandboxRow, conversation_id)
        return str((row.meta or {}).get("sandbox_id") or "") or None if row else None


async def _store(conversation_id: str, user_id: str, sandbox_id: str) -> None:
    async with SessionLocal() as session:
        row = await session.get(SandboxRow, conversation_id)
        if row is None:
            row = SandboxRow(id=conversation_id, user_id=user_id, kind="e2b", status="running", meta={})
            session.add(row)
        row.meta = {"sandbox_id": sandbox_id, "provider": "e2b"}
        row.status = "running"
        row.expires_at = None
        row.created_at = row.created_at or utcnow()
        await session.commit()


sandboxes = SandboxManager()
