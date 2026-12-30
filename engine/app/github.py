"""Read public GitHub repositories (and SKILL.md files) for the models.

Only GitHub's own hosts are contacted (api.github.com and raw.githubusercontent.com), so user input can't
point the server anywhere else. Only public repositories can be connected: GITHUB_TOKEN in .env just raises
GitHub's rate limit, and it must never let a user read a private repository the server's token can see.
"""
from __future__ import annotations

import re
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import quote

import httpx

from .config import env, settings

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,120}$")
MAX_TREE = 4_000
MAX_FILE_BYTES = 80_000
README_KEEP = 12_000
_SKIP_DIRS = re.compile(r"(^|/)(node_modules|vendor|dist|build|out|\.next|\.git|__pycache__|\.venv|venv|target|coverage|"
                        r"\.idea|\.vscode|bin|obj)(/|$)")
_SKIP_EXT = re.compile(r"\.(png|jpe?g|gif|webp|ico|svg|pdf|zip|gz|tar|7z|mp[34]|mov|wav|woff2?|ttf|otf|eot|exe|dll|so|"
                       r"dylib|jar|class|pyc|lock|min\.js|min\.css|map|bin|dat|db|sqlite|psd|ai)$", re.I)
_ENTRY = re.compile(r"(^|/)(readme\.md|package\.json|pyproject\.toml|requirements\.txt|cargo\.toml|go\.mod|"
                    r"(main|app|index|server|manage|setup)\.(py|ts|tsx|js|jsx|go|rs))$", re.I)


class GitHubError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"{settings.brand_name}-repo-reader",
               "X-GitHub-Api-Version": "2022-11-28"}
    token = env("GITHUB_TOKEN").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def parse_repo(text: str) -> tuple[str, str, str | None]:
    """(owner, repo, branch or None) from "owner/repo" or a github.com URL."""
    raw = text.strip().removesuffix("/").removesuffix(".git")
    match = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([^/\s]+)/([^/\s#?]+)(?:/tree/([^\s#?]+))?", raw, re.I)
    if match:
        owner, repo, branch = match.group(1), match.group(2), match.group(3)
    else:
        parts = raw.split("/")
        if len(parts) != 2:
            raise GitHubError("Paste a GitHub link like https://github.com/owner/repo, or owner/repo.")
        owner, repo, branch = parts[0], parts[1], None
    if not OWNER.match(owner) or not REPO.match(repo) or repo in (".", ".."):
        raise GitHubError("That doesn't look like a GitHub repository.")
    if branch is not None and (not BRANCH.match(branch) or ".." in branch):
        branch = None
    return owner, repo, branch


async def _get(http: httpx.AsyncClient, url: str, *, raw: bool = False, limit: int = 2_000_000) -> Any:
    try:
        resp = await http.get(url, headers=_headers() if not raw else {"User-Agent": _headers()["User-Agent"]},
                              timeout=15.0, follow_redirects=False)
    except httpx.HTTPError:
        raise GitHubError("GitHub couldn't be reached. Try again in a moment.") from None
    if resp.status_code == 404:
        raise GitHubError("Not found on GitHub. Only public repositories can be connected.")
    if resp.status_code in (403, 429):
        raise GitHubError("GitHub's rate limit was reached. Try again later (an admin can add GITHUB_TOKEN to raise it).")
    if resp.status_code >= 400:
        raise GitHubError(f"GitHub answered with an error ({resp.status_code}).")
    if len(resp.content) > limit:
        raise GitHubError("That file is too large.")
    return resp.text if raw else resp.json()


async def fetch_repo(http: httpx.AsyncClient, owner: str, repo: str, branch: str | None) -> dict[str, Any]:
    """Metadata, file list and README of a public repository."""
    meta = await _get(http, f"{API}/repos/{owner}/{repo}")
    if meta.get("private"):
        raise GitHubError("Only public repositories can be connected.")
    owner, repo = str(meta.get("owner", {}).get("login") or owner), str(meta.get("name") or repo)
    branch = branch or str(meta.get("default_branch") or "main")
    if not BRANCH.match(branch) or ".." in branch:
        raise GitHubError("That branch name isn't supported.")
    tree = await _get(http, f"{API}/repos/{owner}/{repo}/git/trees/{quote(branch, safe='')}?recursive=1", limit=20_000_000)
    files: list[list[Any]] = []
    for item in tree.get("tree") or []:
        path = str(item.get("path") or "")
        if item.get("type") != "blob" or not path or _SKIP_DIRS.search(path) or _SKIP_EXT.search(path):
            continue
        files.append([path, int(item.get("size") or 0)])
        if len(files) >= MAX_TREE:
            break
    readme = ""
    readme_path = next((p for p, _ in files if re.fullmatch(r"readme(\.md|\.rst|\.txt)?", p, re.I)), None)
    if readme_path:
        try:
            readme = (await read_file(http, owner, repo, branch, readme_path))[:README_KEEP]
        except GitHubError:
            readme = ""
    return {"owner": owner, "repo": repo, "branch": branch, "description": str(meta.get("description") or "")[:400],
            "language": str(meta.get("language") or "")[:60], "stars": int(meta.get("stargazers_count") or 0),
            "files": files, "readme": readme}


_CACHE: OrderedDict[tuple[str, str, str, str], tuple[float, str]] = OrderedDict()
_CACHE_MAX = 300
_CACHE_TTL = 600.0


async def read_file(http: httpx.AsyncClient, owner: str, repo: str, branch: str, path: str) -> str:
    if ".." in path.split("/") or path.startswith("/") or len(path) > 400:
        raise GitHubError("That file path isn't valid.")
    key = (owner, repo, branch, path)
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL:
        _CACHE.move_to_end(key)
        return hit[1]
    url = f"{RAW}/{owner}/{repo}/{quote(branch, safe='/')}/{quote(path, safe='/')}"
    text = await _get(http, url, raw=True, limit=MAX_FILE_BYTES * 4)
    text = text[:MAX_FILE_BYTES]
    _CACHE[key] = (time.monotonic(), text)
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return text


def skill_raw_url(url: str) -> str:
    """A raw.githubusercontent.com URL for a SKILL.md link on github.com (blob) or raw."""
    raw = url.strip()
    blob = re.match(r"^https://github\.com/([^/]+)/([^/]+)/blob/(.+)$", raw)
    if blob:
        owner, repo, rest = blob.groups()
        if OWNER.match(owner) and REPO.match(repo):
            return f"{RAW}/{owner}/{repo}/{rest}"
    if re.match(r"^https://raw\.githubusercontent\.com/[A-Za-z0-9-]+/[A-Za-z0-9._-]+/", raw):
        return raw
    raise GitHubError("Paste a link to a SKILL.md (or other .md) file on GitHub.")


async def fetch_skill(http: httpx.AsyncClient, url: str) -> str:
    raw_url = skill_raw_url(url)
    if ".." in raw_url or not re.search(r"\.(md|markdown|txt)$", raw_url.split("?")[0], re.I):
        raise GitHubError("Paste a link to a Markdown (.md) file on GitHub.")
    return await _get(http, raw_url, raw=True, limit=200_000)


# ------------------------------------------------------------------ choosing files for a question
def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]{3,}", text.lower())}


def pick_files(files: list[list[Any]], prompt: str, limit: int = 10) -> list[str]:
    """The files most likely to matter for this message: named ones first, then path words that match,
    then the project's entry points."""
    words = _tokens(prompt)
    lowered = prompt.lower()
    scored: list[tuple[float, str]] = []
    for path, size in files:
        if size > MAX_FILE_BYTES:
            continue
        p = path.lower()
        name = p.rsplit("/", 1)[-1]
        score = 0.0
        if name in lowered or p in lowered:
            score += 10
        stem = name.rsplit(".", 1)[0]
        if len(stem) >= 3 and stem in words:
            score += 4
        score += 1.5 * len(_tokens(p.replace("/", " ").replace(".", " ").replace("-", " ")) & words)
        if _ENTRY.search(p):
            score += 1.2
        if score:
            score -= p.count("/") * 0.1  # shallower first when tied
            scored.append((score, path))
    scored.sort(key=lambda pair: -pair[0])
    return [path for _, path in scored[:limit]]
