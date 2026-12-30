"""Uploaded files: recognise the type from the bytes, extract text, clean images, store.

Nothing here trusts the file name or the browser's content type. Each file is recognised from
its first bytes, and anything we can't read safely is refused.

* Images are decoded and re-encoded, which also drops EXIF data such as GPS location. They are
  scaled to at most 2048 px and kept under 3.7 MB, so every vision model accepts them.
* PDF, Word and PowerPoint files become plain text.
* CSV, TSV and Excel files also get a data profile computed here: row counts, column types,
  min, max, mean and the most common values. Models are unreliable at arithmetic over raw
  rows, so they get exact numbers to work from.
* A folder becomes one bundle: a file tree plus the text of every readable file.

Extracted text reaches models wrapped as data (see engine/prompts.attachments_block), never
as instructions.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import posixpath
import re
import shutil
import statistics
import warnings
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .config import DATA_DIR, settings

UPLOAD_DIR = DATA_DIR / "uploads"
MB = 1024 * 1024

MAX_TEXT_CHARS = 400_000  # extracted text kept per file
MAX_PDF_PAGES = 500
MAX_ZIP_PART = 50 * MB  # uncompressed bytes read from one part of a .docx/.xlsx/.pptx
MAX_TABLE_ROWS = 20_000  # rows read per sheet or CSV for the profile
MAX_COLUMNS = 60
SAMPLE_CHARS = 60_000  # raw rows shown to models; the profile covers the rest
MAX_IMAGE_SIDE = 2048
MAX_IMAGE_BYTES = 3_700_000  # base64 adds a third: stays under Anthropic's 5 MB per image
MAX_IMAGE_PAYLOAD = 24_000_000  # base64 bytes of all images in one request (provider body limits ~32 MB)
MAX_IMAGE_PIXELS = 60_000_000
FOLDER_MAX_FILES = 300

# Folders people rarely mean to send a model (the browser skips them too).
SKIP_DIRS = frozenset({
    "node_modules", ".git", ".hg", ".svn", ".next", ".nuxt", "dist", "build", "out", "target", "coverage",
    "__pycache__", ".venv", "venv", "env", ".mypy_cache", ".pytest_cache", ".idea", ".vscode", ".cache",
    ".turbo", ".gradle", "Pods", "DerivedData",
})

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})

_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f<>:\"|?*\\]")
_EXT = re.compile(r"\.[a-z0-9]{1,8}")

csv.field_size_limit(10_000_000)


class UploadError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass
class Processed:
    kind: str  # image | document | data | text
    mime: str
    ext: str
    data: bytes  # what gets stored: the cleaned image, or the original bytes
    text: str | None
    meta: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------------- limits
def limits(plan_id: str) -> dict[str, int]:
    paid = plan_id != "free"
    if settings.hosted:  # Vercel refuses requests over 4.5 MB, and the files share the database's space
        return {"file_bytes": 4 * MB, "folder_bytes": 4 * MB, "storage_bytes": 100 * MB,
                "images_per_message": 8 if paid else 4, "files_per_message": 10}
    return {
        "file_bytes": (30 if paid else 10) * MB,
        "folder_bytes": (80 if paid else 25) * MB,
        "storage_bytes": (2048 if paid else 200) * MB,
        "images_per_message": 8 if paid else 4,
        "files_per_message": 10,
    }


# -------------------------------------------------------------------------- names
def clean_name(name: str, fallback: str = "file") -> str:
    base = (name or "").replace("\\", "/").split("/")[-1]
    base = _UNSAFE_NAME.sub("", base).strip().strip(".")
    return (base or fallback)[:200]


def clean_rel_path(path: str) -> str | None:
    """A folder-relative path from the browser, made safe for display (never used on disk)."""
    parts = [p for p in (path or "").replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    parts = [_UNSAFE_NAME.sub("", p).strip()[:120] for p in parts]
    if any(not p for p in parts):
        return None
    return "/".join(parts)[:400]


def skipped_dir(rel_path: str) -> bool:
    return any(part in SKIP_DIRS for part in rel_path.split("/")[:-1])


# ----------------------------------------------------------------------- storage
def user_dir(user_id: str) -> Path:
    return UPLOAD_DIR / user_id


def stored_path(user_id: str, upload_id: str, ext: str) -> Path:
    return user_dir(user_id) / f"{upload_id}{ext}"


def remove_user_files(user_id: str) -> None:
    shutil.rmtree(user_dir(user_id), ignore_errors=True)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------- detection
def is_image(head: bytes) -> bool:
    return (head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff")
            or head[:6] in (b"GIF87a", b"GIF89a") or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"))


def process(data: bytes, name: str) -> Processed:
    """Recognise one file and turn it into something models can use. Raises UploadError."""
    if not data:
        raise UploadError("empty", "That file is empty.")
    ext = PurePosixPath(name.lower()).suffix
    if is_image(data[:16]):
        return _image(data)
    if data.startswith(b"%PDF-"):
        text, meta = _pdf(data)
        return Processed("document", "application/pdf", ".pdf", data, text, meta)
    if data.startswith(b"PK\x03\x04"):
        return _office(data)
    text = _decode_text(data)
    if text is None:
        raise UploadError("unsupported_type", "This file type isn't supported. Upload images, PDF, Word, Excel, "
                                              "PowerPoint, CSV, or text and code files.", 415)
    text = text.replace("\r\n", "\n")
    if ext in (".csv", ".tsv"):
        out, meta = _delimited(text, "\t" if ext == ".tsv" else None)
        return Processed("data", "text/csv" if ext == ".csv" else "text/tab-separated-values", ext, data, out, meta)
    if ext == ".json":
        out, meta = _json(text)
        return Processed("data", "application/json", ".json", data, out, meta)
    safe_ext = ext if _EXT.fullmatch(ext) else ".txt"
    # SVG and HTML stay text: they can carry scripts, so they are never shown as images or pages.
    return Processed("text", "text/plain", safe_ext, data, _cap(text), {"lines": text.count("\n") + 1})


def _decode_text(data: bytes) -> str | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    text = data.decode("cp1252", errors="replace")
    sample = text[:20_000]
    bad = sum(1 for ch in sample if (ord(ch) < 32 and ch not in "\r\n\t\f") or ch == "\ufffd")
    return text if bad <= len(sample) * 0.02 else None


def _cap(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n[… truncated: {len(text) - limit:,} more characters weren't included]"


# -------------------------------------------------------------------------- images
def _image(data: bytes) -> Processed:
    try:
        from PIL import Image, ImageOps
    except ImportError:  # pragma: no cover - Pillow is in requirements.txt
        raise UploadError("unavailable", "Image uploads need the Pillow package on the server.", 503) from None

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                fmt = (probe.format or "").upper()
                probe.verify()
            if fmt not in {"PNG", "JPEG", "GIF", "WEBP"}:
                raise UploadError("unsupported_type", "Upload images as PNG, JPEG, GIF or WebP.", 415)
            with Image.open(io.BytesIO(data)) as im:
                frames = int(getattr(im, "n_frames", 1) or 1)
                im.seek(0)
                img = ImageOps.exif_transpose(im)  # keep the camera's rotation before EXIF is dropped
                img.load()
    except UploadError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise UploadError("too_large", "That image has too many pixels. Resize it below 60 megapixels.", 413) from None
    except Exception:
        raise UploadError("bad_image", "That image couldn't be read. It may be damaged.") from None

    has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    img = img.convert("RGBA" if has_alpha else "RGB")
    img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
    lossless = fmt in ("PNG", "GIF")  # screenshots and diagrams stay sharp
    for _ in range(6):
        out = io.BytesIO()
        if lossless or has_alpha:
            img.save(out, "PNG", compress_level=6)
            mime, ext = "image/png", ".png"
        else:
            img.save(out, "JPEG", quality=88, optimize=True, progressive=True)
            mime, ext = "image/jpeg", ".jpg"
        if out.tell() <= MAX_IMAGE_BYTES:
            break
        if lossless and not has_alpha:
            lossless = False  # a big photo saved as PNG: JPEG first, before shrinking
            continue
        img.thumbnail((max(64, int(img.width * 0.75)), max(64, int(img.height * 0.75))), Image.Resampling.LANCZOS)
    else:
        raise UploadError("too_large", "That image is too large, even after resizing.", 413)
    meta: dict[str, Any] = {"width": img.width, "height": img.height, "format": fmt.lower()}
    if frames > 1:
        meta["note"] = "Animated image: models see the first frame."
    return Processed("image", mime, ext, out.getvalue(), None, meta)


# ---------------------------------------------------------------------------- PDF
def _pdf(data: bytes) -> tuple[str, dict[str, Any]]:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                opened = reader.decrypt("")
            except Exception:
                opened = 0
            if not opened:
                raise UploadError("protected", "This PDF is password-protected. Remove the password and upload it again.")
        total = len(reader.pages)
        chunks: list[str] = []
        size = empty = 0
        for index in range(min(total, MAX_PDF_PAGES)):
            try:
                text = (reader.pages[index].extract_text() or "").strip()
            except Exception:
                text = ""
            empty += not text
            chunk = f"[Page {index + 1}]\n{text}"
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_TEXT_CHARS:
                break
    except UploadError:
        raise
    except Exception:
        raise UploadError("bad_pdf", "That PDF couldn't be read. It may be damaged.") from None
    meta: dict[str, Any] = {"pages": total}
    if chunks and empty == len(chunks):
        meta["note"] = "No selectable text (probably a scan). Upload the pages as images so a vision model can read them."
        return "[This PDF has no selectable text. It is probably a scanned document.]", meta
    if len(chunks) < total:
        meta["note"] = f"Read the first {len(chunks)} of {total} pages."
    return _cap("\n\n".join(chunks)), meta


# ------------------------------------------------------------ Word, Excel, PowerPoint
def _office(data: bytes) -> Processed:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = set(archive.namelist())
    except zipfile.BadZipFile:
        raise UploadError("unsupported_type", "That file couldn't be read.", 415) from None
    with archive:
        if "word/document.xml" in names:
            text = _xml_text(_zip_text(archive, "word/document.xml"), "</w:p>")
            return Processed("document", DOCX_MIME, ".docx", data, _cap(text), {"words": len(text.split())})
        if "xl/workbook.xml" in names:
            text, meta = _xlsx(archive, names)
            return Processed("data", XLSX_MIME, ".xlsx", data, text, meta)
        if "ppt/presentation.xml" in names:
            slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                            key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))  # type: ignore[union-attr]
            parts = [f"[Slide {i}]\n{_xml_text(_zip_text(archive, n), '</a:p>')}" for i, n in enumerate(slides, 1)]
            return Processed("document", PPTX_MIME, ".pptx", data, _cap("\n\n".join(parts)), {"slides": len(slides)})
    raise UploadError("unsupported_type", "ZIP archives aren't supported. Unzip it and upload the folder instead.", 415)


def _zip_text(archive: zipfile.ZipFile, name: str) -> str:
    info = archive.getinfo(name)
    if info.file_size > MAX_ZIP_PART:
        raise UploadError("too_large", "That document is too large to read.", 413)
    with archive.open(info) as handle:
        raw = handle.read(MAX_ZIP_PART + 1)  # the size in the header can lie (zip bombs)
    if len(raw) > MAX_ZIP_PART:
        raise UploadError("too_large", "That document is too large to read.", 413)
    return raw.decode("utf-8", "ignore")


def _xml_text(xml: str, paragraph_end: str) -> str:
    """Text of an Office XML part: paragraphs become lines, tags go, entities are decoded."""
    xml = re.sub(r"<w:(instrText|delText)\b[^>]*>.*?</w:\1>", "", xml, flags=re.S)  # field codes, deleted text
    xml = xml.replace(paragraph_end, "\n")
    xml = re.sub(r"<(?:w|a):tab\b[^>]*/>", "\t", xml)
    xml = re.sub(r"<(?:w|a):br\b[^>]*/>|<w:cr\b[^>]*/>", "\n", xml)
    text = html.unescape(re.sub(r"<[^>]+>", "", xml))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


_ROW = re.compile(r"<row\b[^>]*>(.*?)</row>", re.S)
_CELL = re.compile(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", re.S)
_ATTR = re.compile(r'([\w:]+)="([^"]*)"')
_T = re.compile(r"<t(?:\s[^>]*)?>([^<]*)</t>")


def _column(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    if not letters:
        return -1
    index = 0
    for ch in letters.group(0):
        index = index * 26 + (ord(ch) - 64)
    return index - 1


def _xlsx(archive: zipfile.ZipFile, names: set[str]) -> tuple[str, dict[str, Any]]:
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        for item in re.finditer(r"<si>(.*?)</si>", _zip_text(archive, "xl/sharedStrings.xml"), re.S):
            shared.append(html.unescape("".join(_T.findall(item.group(1)))))
    targets: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names:
        for rel in re.finditer(r"<Relationship\b([^>]*)/?>", _zip_text(archive, "xl/_rels/workbook.xml.rels")):
            attrs = dict(_ATTR.findall(rel.group(1)))
            if "Id" in attrs and "Target" in attrs:
                targets[attrs["Id"]] = attrs["Target"]
    sheets: list[tuple[str, str]] = []
    for sheet in re.finditer(r"<sheet\b([^>]*)/?>", _zip_text(archive, "xl/workbook.xml")):
        attrs = dict(_ATTR.findall(sheet.group(1)))
        target = targets.get(attrs.get("r:id", ""), "")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else f"xl/{target}")
        if path in names:
            sheets.append((html.unescape(attrs.get("name", "Sheet")), path))
    if not sheets:
        found = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        sheets = [(f"Sheet{i}", n) for i, n in enumerate(found, 1)]

    sections: list[str] = []
    meta_sheets: list[dict[str, Any]] = []
    budget = MAX_TEXT_CHARS
    for name, path in sheets[:20]:
        rows, total = _sheet_rows(_zip_text(archive, path), shared)
        text, info = table_text(name, rows, total, sample_chars=max(4_000, min(SAMPLE_CHARS, budget // 2)))
        meta_sheets.append({"name": name, **info})
        sections.append(text)
        budget -= len(text)
        if budget <= 0:
            sections.append("[More sheets weren't included: the text limit was reached.]")
            break
    meta: dict[str, Any] = {"sheets": meta_sheets}
    if any(s.get("columns") for s in meta_sheets):
        meta["note"] = "Dates may appear as Excel serial numbers (days since 1899-12-30)."
    return _cap("\n\n".join(sections)), meta


def _sheet_rows(xml: str, shared: list[str]) -> tuple[list[list[str]], int]:
    rows: list[list[str]] = []
    total = 0
    for row in _ROW.finditer(xml):
        total += 1
        if len(rows) >= MAX_TABLE_ROWS:
            continue  # keep counting
        cells: dict[int, str] = {}
        for cell in _CELL.finditer(row.group(1)):
            attrs = dict(_ATTR.findall(cell.group(1)))
            inner = cell.group(2) or ""
            kind = attrs.get("t", "n")
            if kind == "inlineStr":
                value = "".join(_T.findall(inner))
            else:
                found = re.search(r"<v>([^<]*)</v>", inner)
                value = found.group(1) if found else ""
                if kind == "s" and value.isdigit():
                    index = int(value)
                    value = shared[index] if index < len(shared) else ""
                elif kind == "b":
                    value = "TRUE" if value == "1" else "FALSE"
            column = _column(attrs.get("r", "")) if attrs.get("r") else len(cells)
            if 0 <= column < MAX_COLUMNS:
                cells[column] = html.unescape(value)
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows, total


# ------------------------------------------------------------------ data profiles
def _delimited(text: str, delimiter: str | None) -> tuple[str, dict[str, Any]]:
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(text[:65_536], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    rows: list[list[str]] = []
    total = 0
    try:
        for row in csv.reader(io.StringIO(text), delimiter=delimiter):
            total += 1
            if len(rows) < MAX_TABLE_ROWS:
                rows.append(row[:MAX_COLUMNS])
    except csv.Error:
        return _cap(text), {"note": "The file couldn't be read as a table, so it was kept as text."}
    out, info = table_text("data", rows, total)
    return out, info


def _json(text: str) -> tuple[str, dict[str, Any]]:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return _cap(text), {"valid_json": False}
    meta: dict[str, Any] = {"valid_json": True, "top_level": type(data).__name__}
    if isinstance(data, list):
        meta["items"] = len(data)
    elif isinstance(data, dict):
        meta["keys"] = len(data)
    try:
        pretty = json.dumps(data, indent=2, ensure_ascii=False)
    except (ValueError, RecursionError):
        pretty = text
    return _cap(pretty), meta


_NUMBER = re.compile(r"^[\s$€£¥₹+]*-?[\d,]*\.?\d+(?:[eE][-+]?\d+)?\s*%?\s*$")


def _number(value: str) -> float | None:
    v = value.strip()
    if not v or not _NUMBER.match(v):
        return None
    cleaned = re.sub(r"[\s$€£¥₹%+]", "", v).replace(",", "")
    try:
        number = float(cleaned)
    except ValueError:
        return None
    return number if number == number and abs(number) != float("inf") else None


def _fmt(x: float) -> str:
    if float(x).is_integer() and abs(x) < 1e15:
        return f"{int(x):,}"
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def table_text(name: str, rows: list[list[str]], total_rows: int, sample_chars: int = SAMPLE_CHARS) -> tuple[str, dict[str, Any]]:
    """A data profile (computed exactly here) plus the first rows, as text for models."""
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        return f"[Table {name}: empty]", {"rows": 0, "columns": 0}
    width = min(MAX_COLUMNS, max(len(r) for r in rows))
    first = (rows[0] + [""] * width)[:width]
    named = [cell for cell in first if cell.strip()]
    header_like = len(named) >= max(1, 0.6 * width) and not any(_number(cell) is not None for cell in named)
    header = [c.strip() or f"Column {i + 1}" for i, c in enumerate(first)] if header_like else [f"Column {i + 1}" for i in range(width)]
    body = rows[1:] if header_like else rows

    lines = [f"[Data profile of {name}, computed exactly by the server]",
             f"Rows: {len(body):,} data rows · Columns: {width}"]
    if total_rows > len(rows):
        lines.append(f"(The file has {total_rows:,} rows; the profile covers the first {len(rows):,}.)")
    columns_meta = []
    for index in range(width):
        values = [r[index].strip() if index < len(r) else "" for r in body]
        filled = [v for v in values if v]
        numbers = [n for n in (_number(v) for v in filled) if n is not None]
        label = header[index] if index < len(header) else f"Column {index + 1}"
        if filled and len(numbers) >= 0.9 * len(filled):
            summary = (f"min {_fmt(min(numbers))} · max {_fmt(max(numbers))} · mean {_fmt(statistics.fmean(numbers))}"
                       f" · median {_fmt(statistics.median(numbers))} · sum {_fmt(sum(numbers))}")
            lines.append(f"{index + 1}. {label} (number): {len(filled):,} filled · {summary}")
            columns_meta.append({"name": label, "type": "number"})
        else:
            counts = Counter(filled)
            top = ", ".join(f'"{v[:40]}" ({n:,}×)' for v, n in counts.most_common(3))
            lines.append(f"{index + 1}. {label} (text): {len(filled):,} filled · {len(counts):,} distinct"
                         + (f" · most common: {top}" if top else ""))
            columns_meta.append({"name": label, "type": "text"})

    sample = io.StringIO()
    writer = csv.writer(sample, lineterminator="\n")
    writer.writerow(header)
    shown = 0
    for row in body:
        if sample.tell() > sample_chars:
            break
        writer.writerow(row[:width])
        shown += 1
    lines += ["", f"[First {shown:,} rows]", sample.getvalue().rstrip("\n")]
    if shown < len(body):
        lines.append(f"[… {len(body) - shown:,} more rows not shown here; the profile above covers them]")
    return "\n".join(lines), {"rows": len(body), "columns": width, "column_types": columns_meta[:MAX_COLUMNS]}


# ------------------------------------------------------------------------ folders
def _size(n: int) -> str:
    return f"{n / MB:.1f} MB" if n >= MB else f"{max(1, round(n / 1024))} KB"


def bundle_folder(entries: list[tuple[str, bytes]], folder_name: str) -> tuple[str, dict[str, Any]]:
    """One text bundle for a folder: the file tree, then the text of each readable file."""
    tree: list[str] = []
    sections: list[str] = []
    included = skipped = images = 0
    budget = MAX_TEXT_CHARS
    for path, data in sorted(entries, key=lambda e: e[0].lower()):
        label = f"{path}  ({_size(len(data))}"
        if is_image(data[:16]):
            tree.append(label + ", image not included)")
            images += 1
            continue
        try:
            result = process(data, PurePosixPath(path).name)
        except UploadError:
            tree.append(label + ", skipped: not a readable file)")
            skipped += 1
            continue
        body = result.text or ""
        if budget <= 0:
            tree.append(label + ", not included: the folder's text limit was reached)")
            skipped += 1
            continue
        if len(body) > budget:
            body = body[:budget] + "\n[… truncated]"
        budget -= len(body)
        sections.append(f"----- {path} -----\n{body}")
        tree.append(label + ")")
        included += 1
    head = (f"Folder: {folder_name} ({included} file{'s' if included != 1 else ''} included"
            + (f", {skipped + images} not included" if skipped or images else "") + ")")
    text = head + "\n\nFiles:\n" + "\n".join(f"  {line}" for line in tree) + "\n\n" + "\n\n".join(sections)
    return text, {"files": len(entries), "included": included, "skipped": skipped, "images": images}
