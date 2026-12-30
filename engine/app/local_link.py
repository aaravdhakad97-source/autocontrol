"""Start Lumisk Link on the computer Lumisk itself runs on (the owner's one-click "connect this computer").

The only place the engine starts a program. It is always the same one, Lumisk Link from this copy of Lumisk,
with fixed arguments: nothing a user types ever reaches it. The caller checks that it's the owner, at the
computer itself (localhost), in a local (non-production) install. Link gets a clean environment without the
engine's secrets.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

LINK_SCRIPT = Path(__file__).resolve().parents[2] / "companion" / "lumisk-link.mjs"

# Lumisk Link gets a clean environment: never the engine's own variables (API keys, secrets).
_SAFE_ENV = {
    "ALLUSERSPROFILE", "APPDATA", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "COMPUTERNAME",
    "COMSPEC", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "NUMBER_OF_PROCESSORS", "ONEDRIVE", "OS", "PATH", "PATHEXT",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PSMODULEPATH", "PUBLIC", "SYSTEMDRIVE",
    "SYSTEMROOT", "TEMP", "TMP", "USERDOMAIN", "USERNAME", "USERPROFILE", "WINDIR", "HOME", "LANG", "SHELL", "USER",
}


def node_path() -> str | None:
    return shutil.which("node")


_BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB: keep running when the terminal that started Lumisk closes


def _spawn(args: list[str]) -> None:
    env = {k: v for k, v in os.environ.items()
           if k.upper() in _SAFE_ENV or k.upper().startswith(("PROCESSOR_", "LUMISK_LINK_"))}
    base = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0
    for flags in ((base | _BREAKAWAY, base) if sys.platform == "win32" else (base,)):
        try:
            subprocess.Popen(  # noqa: S603 - Lumisk Link only, with the fixed arguments below
                [node_path() or "node", str(LINK_SCRIPT), *args],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                creationflags=flags, close_fds=True, start_new_session=sys.platform != "win32",
                cwd=str(LINK_SCRIPT.parent))
            return
        except PermissionError:
            continue  # this job doesn't allow breaking away: start it inside it instead
    raise OSError("Couldn't start Lumisk Link.")


def start_link(code: str, server: str, name: str, asked_by: str) -> None:
    """Run Lumisk Link's "connect": it shows an Allow / Deny window on this computer's screen naming `asked_by`;
    on Allow it pairs with full access, starts at sign-in and starts now (hidden); on Deny it tells Lumisk."""
    _spawn(["connect", code, "--server", server, "--name", name, "--ask", asked_by])


def resume_link() -> None:
    """Start the Lumisk Link this computer already allowed (its saved settings and key), as at Windows sign-in."""
    _spawn(["start"])
