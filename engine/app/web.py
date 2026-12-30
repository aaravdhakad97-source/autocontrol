"""Safe web access for plugins: reading pages people paste, and web search.

Reading a URL from a chat message is the dangerous part (SSRF): a link must never reach this
server's own network or a cloud metadata endpoint. So every hop is checked: http/https only,
standard ports only, no credentials in the URL, the host must resolve to public addresses only,
and the connection goes to the exact address that was checked (no second DNS lookup that could
be rebound to a private address). Redirects are followed by hand and checked the same way.
Bodies are size-capped and time-limited. Page text is always handed to models as untrusted data.
"""
from __future__ import annotations

import asyncio
import functools
import html
import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from .config import env, settings

MAX_REDIRECTS = 3
FETCH_TIMEOUT_S = 10.0
MAX_TEXT_BYTES = 2_000_000
MAX_PDF_BYTES = 5_000_000
TEXT_TYPES = {
    "text/html", "application/xhtml+xml", "text/plain", "text/markdown", "text/csv", "application/json",
    "application/xml", "text/xml", "application/rss+xml", "application/atom+xml",
}
_PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".corp", ".intranet", ".home.arpa")
_URL = re.compile(r"https?://[^\s<>\"'`]+", re.I)
_CHARSET = re.compile(rb"""<meta[^>]+charset=["']?([\w-]+)""", re.I)


class FetchError(Exception):
    """A plain-language reason a page couldn't be read. Safe to show to the user."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class Page:
    url: str  # where the content finally came from (after redirects)
    title: str
    text: str
    kind: str  # html | text | pdf
    truncated: bool = False


# ------------------------------------------------------------------ URLs in messages
def find_urls(text: str, limit: int = 3) -> list[str]:
    """Links in a message, without trailing punctuation or an unbalanced closing bracket."""
    out: list[str] = []
    for match in _URL.finditer(text or ""):
        url = match.group(0).rstrip(".,;:!?*_~")
        while url and url[-1] in ")]}" and url.count(url[-1]) > url.count({")": "(", "]": "[", "}": "{"}[url[-1]]):
            url = url[:-1].rstrip(".,;:!?")
        if len(url) > 2_000 or url in out:
            continue
        out.append(url)
        if len(out) >= limit:
            break
    return out


def display_host(url: str) -> str:
    host = (urlsplit(url).hostname or url).lower()
    return host[4:] if host.startswith("www.") else host


# ------------------------------------------------------------------ SSRF guard
def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip.sixtofour is not None or ip.teredo is not None:
            return False  # tunnels that can wrap a private IPv4 address
    return bool(
        ip.is_global and not ip.is_private and not ip.is_loopback and not ip.is_link_local
        and not ip.is_multicast and not ip.is_reserved and not ip.is_unspecified
    )


def _parse(url: str) -> tuple[str, str, int, str]:
    """(scheme, ascii host, port, path+query). Raises FetchError for anything we won't fetch."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise FetchError("That link isn't valid.") from None
    if parts.scheme not in ("http", "https"):
        raise FetchError("Only http and https links can be read.")
    if parts.username or parts.password:
        raise FetchError("Links with a username or password in them can't be read.")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise FetchError("That link isn't valid.")
    default = 443 if parts.scheme == "https" else 80
    if port not in (None, default):
        raise FetchError("Only links on the standard web ports can be read.")
    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise FetchError("That link isn't valid.") from None
    if ascii_host == "localhost" or ascii_host.endswith(_PRIVATE_SUFFIXES) or "." not in ascii_host.strip("[]"):
        if not _ip_literal(ascii_host):
            raise FetchError("That link points to a private network, so it can't be read.")
    path = parts.path or "/"
    target = urlunsplit(("", "", path, parts.query, ""))
    return parts.scheme, ascii_host, default, target


def _ip_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


async def resolve_public(host: str, port: int) -> str:
    """One public address for host, or FetchError. Every address the name resolves to must be public."""
    literal = _ip_literal(host)
    if literal is not None:
        addresses = [literal]
    else:
        loop = asyncio.get_running_loop()
        try:
            infos = await asyncio.wait_for(loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout=8)
        except (OSError, asyncio.TimeoutError):
            raise FetchError("That site couldn't be found.") from None
        addresses = []
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(str(info[4][0]).split("%")[0]))
            except ValueError:
                continue
    if not addresses:
        raise FetchError("That site couldn't be found.")
    if not all(is_public_ip(a) for a in addresses):
        raise FetchError("That link points to a private network, so it can't be read.")
    addresses.sort(key=lambda a: a.version)  # IPv4 first: more often reachable
    return str(addresses[0])


# ------------------------------------------------------------------ fetching
@functools.lru_cache(maxsize=1)
def certificates() -> ssl.SSLContext:
    """Loaded once and shared: reading them takes most of a second, and nothing else in the engine moves meanwhile."""
    return httpx.create_ssl_context(trust_env=False)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        verify=certificates(),
        follow_redirects=False,
        trust_env=False,  # never through an env proxy: the address check must be the real destination
        timeout=httpx.Timeout(connect=8.0, read=8.0, write=5.0, pool=5.0),
        headers={
            "User-Agent": f"Mozilla/5.0 (compatible; {settings.brand_name}-Reader/1.0; reads pages users share)",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,application/pdf;q=0.8,*/*;q=0.5",
            "Accept-Language": "en;q=0.9,*;q=0.5",
        },
    )


async def fetch_page(url: str, client: httpx.AsyncClient | None = None, max_chars: int = 20_000) -> Page:
    own = client is None
    http = client or _client()
    try:
        return await asyncio.wait_for(_fetch(http, url, max_chars), timeout=FETCH_TIMEOUT_S + 4)
    except asyncio.TimeoutError:
        raise FetchError("The site took too long to answer.") from None
    finally:
        if own:
            await http.aclose()


async def _fetch(http: httpx.AsyncClient, url: str, max_chars: int) -> Page:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        scheme, host, port, target = _parse(current)
        ip = await resolve_public(host, port)
        ip_host = f"[{ip}]" if ":" in ip else ip
        request_url = f"{scheme}://{ip_host}{target}"
        extensions = {"sni_hostname": host} if scheme == "https" else {}  # TLS still checks the real name
        host_header = f"[{host}]" if ":" in host else host
        try:
            async with http.stream("GET", request_url, headers={"Host": host_header}, extensions=extensions) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise FetchError("The site redirected without saying where.")
                    current = urljoin(current, location)
                    continue
                if resp.status_code >= 400:
                    raise FetchError(f"The site answered with an error ({resp.status_code}).")
                return await _read(resp, current, max_chars)
        except httpx.TimeoutException:
            raise FetchError("The site took too long to answer.") from None
        except httpx.HTTPError:
            raise FetchError("The site couldn't be reached.") from None
    raise FetchError("The site redirected too many times.")


async def _read(resp: httpx.Response, url: str, max_chars: int) -> Page:
    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
    is_pdf = ctype == "application/pdf"
    if ctype and not is_pdf and not ctype.startswith("text/") and ctype not in TEXT_TYPES:
        raise FetchError(f"That link isn't a web page or text (it's {ctype[:60]}).")
    limit = MAX_PDF_BYTES if is_pdf else MAX_TEXT_BYTES
    declared = resp.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit and is_pdf:
        raise FetchError("That PDF is too large to read here. Download it and attach it instead.")
    body = bytearray()
    truncated = False
    async for chunk in resp.aiter_bytes():
        body.extend(chunk)
        if len(body) > limit:
            if is_pdf:
                raise FetchError("That PDF is too large to read here. Download it and attach it instead.")
            del body[limit:]
            truncated = True
            break
    data = bytes(body)
    if is_pdf or data[:5] == b"%PDF-":
        from . import uploads  # local import: uploads pulls in Pillow/pypdf

        try:
            processed = await asyncio.wait_for(asyncio.to_thread(uploads.process, data, "page.pdf"), timeout=15)
        except (uploads.UploadError, asyncio.TimeoutError):
            raise FetchError("That PDF couldn't be read.") from None
        text = processed.text or ""
        return Page(url, display_host(url), _clip(text, max_chars)[0], "pdf", len(text) > max_chars)
    encoding = resp.charset_encoding or _sniff_charset(data) or "utf-8"
    try:
        raw = data.decode(encoding, errors="replace")
    except LookupError:
        raw = data.decode("utf-8", errors="replace")
    if ctype in ("text/html", "application/xhtml+xml") or (not ctype and "<html" in raw[:2000].lower()):
        title, text = html_to_text(raw)
        kind = "html"
    else:
        title, text, kind = "", raw.strip(), "text"
    text, clipped = _clip(text, max_chars)
    if not text.strip():
        raise FetchError("That page has no readable text (it may need JavaScript to show anything).")
    return Page(url, title or display_host(url), text, kind, truncated or clipped)


def _sniff_charset(data: bytes) -> str | None:
    match = _CHARSET.search(data[:4096])
    return match.group(1).decode("ascii", errors="ignore") if match else None


def _clip(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    cut = text.rfind("\n", 0, max_chars)
    return text[: cut if cut > max_chars * 0.8 else max_chars].rstrip(), True


# ------------------------------------------------------------------ HTML -> text
class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "canvas", "nav", "footer", "object"}
    BLOCK = {
        "p", "div", "section", "article", "main", "header", "aside", "ul", "ol", "table", "tr", "blockquote",
        "pre", "figure", "figcaption", "dl", "dd", "dt", "form", "fieldset", "address", "details", "summary",
    }
    HEADINGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### ", "h5": "##### ", "h6": "###### "}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.in_title = False
        self.title = ""
        self.description = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.skip += 1
            return
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            values = {k.lower(): (v or "") for k, v in attrs}
            if values.get("name", "").lower() == "description" or values.get("property", "").lower() == "og:description":
                self.description = self.description or values.get("content", "")[:400]
        elif tag in self.HEADINGS:
            self.parts.append("\n\n" + self.HEADINGS[tag])
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in ("br", "hr"):
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "title":
            self.in_title = False
        elif tag in self.HEADINGS or tag in self.BLOCK or tag == "li":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def html_to_text(markup: str) -> tuple[str, str]:
    """(title, readable text) from an HTML page. Scripts, styles, navigation and footers are dropped."""
    parser = _TextExtractor()
    try:
        parser.feed(markup)
        parser.close()
    except Exception:  # malformed markup: keep whatever was parsed
        pass
    lines: list[str] = []
    for line in "".join(parser.parts).split("\n"):
        line = re.sub(r"[ \t\r\f\v ]+", " ", line).strip()
        if line in ("-", "|", "#", "##", "###"):
            continue
        if line or (lines and lines[-1]):
            lines.append(line)
    text = "\n".join(lines).strip()
    if parser.description and parser.description not in text[:2000]:
        text = f"{parser.description.strip()}\n\n{text}"
    return re.sub(r"\s+", " ", parser.title).strip()[:200], text


def strip_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


# ------------------------------------------------------------------ web search
@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


SEARCH_PROVIDERS = (("tavily", "TAVILY_API_KEY"), ("brave", "BRAVE_SEARCH_API_KEY"), ("serper", "SERPER_API_KEY"))
SEARCH_COST_USD = {"tavily": 0.008, "brave": 0.005, "serper": 0.001}  # rough list price per query
SEARCH_NAMES = {"tavily": "Tavily", "brave": "Brave Search", "serper": "Serper (Google)"}


def search_provider() -> tuple[str, str] | None:
    """(provider, key) of the first configured search API. Read live, so a key added to .env works at once."""
    for name, var in SEARCH_PROVIDERS:
        key = env(var)
        if key:
            return name, key
    return None


async def search(query: str, http: httpx.AsyncClient, count: int = 6) -> tuple[str, list[SearchResult]]:
    provider = search_provider()
    if provider is None:
        raise FetchError("Web search isn't set up on this server.")
    name, key = provider
    try:
        if name == "tavily":
            resp = await http.post(
                "https://api.tavily.com/search", timeout=12,
                headers={"Authorization": f"Bearer {key}"},
                json={"query": query, "max_results": count, "search_depth": "basic"},
            )
            resp.raise_for_status()
            items = [SearchResult(str(i.get("title") or ""), str(i.get("url") or ""), str(i.get("content") or ""))
                     for i in resp.json().get("results") or []]
        elif name == "brave":
            resp = await http.get(
                "https://api.search.brave.com/res/v1/web/search", timeout=12,
                headers={"X-Subscription-Token": key, "Accept": "application/json"},
                params={"q": query, "count": count},
            )
            resp.raise_for_status()
            items = [SearchResult(strip_tags(str(i.get("title") or "")), str(i.get("url") or ""),
                                  strip_tags(str(i.get("description") or "")))
                     for i in (resp.json().get("web") or {}).get("results") or []]
        else:
            resp = await http.post(
                "https://google.serper.dev/search", timeout=12,
                headers={"X-API-KEY": key}, json={"q": query, "num": count},
            )
            resp.raise_for_status()
            items = [SearchResult(str(i.get("title") or ""), str(i.get("link") or ""), str(i.get("snippet") or ""))
                     for i in resp.json().get("organic") or []]
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        reason = "its key was rejected" if code in (401, 403) else "it ran out of quota" if code in (402, 429, 432, 433) \
            else f"it answered with an error ({code})"
        raise FetchError(f"Web search failed: {reason}.") from None
    except (httpx.HTTPError, ValueError):
        raise FetchError("Web search couldn't be reached.") from None
    results = []
    for item in items:
        if not item.url.startswith(("https://", "http://")) or any(r.url == item.url for r in results):
            continue
        results.append(SearchResult(item.title[:200] or display_host(item.url), item.url[:1_000], item.snippet[:900]))
    return name, results[:count]
