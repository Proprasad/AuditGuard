"""
Format detection, validation and extraction for knowledge ingestion (RAG Phase 3).

Every format becomes the same structure: an ordered list of `Block`s (heading, text or table row), each carrying
the location a citation can point to (page, line range, sheet range, slide, JSON pointer, element path). Chunking
(`chunking.py`) works only on blocks, so it never needs to know the source format.

Parsers: the standard library for TXT, Markdown, CSV, JSON, HTML (`html.parser`) and XML (`xml.etree`, with any
DOCTYPE/ENTITY declaration rejected), `extract_office.py` for DOCX/XLSX/PPTX (`zipfile` + `xml.etree`), and the
optional `pypdf` for PDF (text layer only; scanned pages are rejected as `NEEDS_OCR`). Nothing in a document is
executed or fetched: no macros, no scripts, no external entities or resources.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
from typing import Any, Literal
import xml.etree.ElementTree as ET  # noqa: S405 - DOCTYPE/ENTITY declarations are rejected before parsing

FORMATS = ("txt", "md", "csv", "json", "html", "xml", "pdf", "docx", "xlsx", "pptx")
EXTENSIONS = {
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".csv": "csv",
    ".json": "json",
    ".html": "html",
    ".htm": "html",
    ".xml": "xml",
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".pptx": "pptx",
}
TEXT_FORMATS = frozenset({"txt", "md", "csv", "json", "html", "xml", "jsonl_passages"})
OFFICE_FORMATS = frozenset({"docx", "xlsx", "pptx"})
LEGACY_EXTENSIONS = frozenset({".doc", ".xls", ".ppt"})
MACRO_EXTENSIONS = frozenset({".docm", ".xlsm", ".pptm", ".dotm", ".xltm", ".potm"})
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"
DTD_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)

BlockKind = Literal["heading", "text", "row"]


@dataclass(frozen=True)
class Block:
    """One structural unit of a document."""

    kind: BlockKind
    text: str
    locator: str
    level: int = 0  # heading level, 1 = top
    header: tuple[str, ...] = ()  # column names of a table row


@dataclass(frozen=True)
class Limits:
    max_bytes: int
    max_pdf_pages: int
    max_zip_members: int
    max_zip_uncompressed: int
    max_rows: int
    max_json_depth: int

    @classmethod
    def from_policy(cls, cfg: Any) -> Limits:
        mb = 1024 * 1024
        return cls(
            max_bytes=int(cfg.max_file_mb) * mb,
            max_pdf_pages=int(cfg.max_pdf_pages),
            max_zip_members=int(cfg.max_zip_members),
            max_zip_uncompressed=int(cfg.max_zip_uncompressed_mb) * mb,
            max_rows=int(cfg.max_rows),
            max_json_depth=int(cfg.max_json_depth),
        )


class SourceError(Exception):
    """One source cannot be ingested; the other sources still can be checked."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def detect_format(path: Path, data: bytes, declared: str, limits: Limits) -> str:
    """Check the bytes, the extension and the sidecar's `format` agree; return the format."""
    ext = path.suffix.lower()
    if len(data) > limits.max_bytes:
        raise SourceError("FILE_TOO_LARGE", f"{path.name}: {len(data)} bytes > {limits.max_bytes}")
    if ext in MACRO_EXTENSIONS:
        raise SourceError("MACRO_CONTENT_REJECTED", f"{path.name}: macro-enabled Office files are not ingested")
    if data.startswith(OLE2_MAGIC) or ext in LEGACY_EXTENSIONS:
        raise SourceError(
            "UNSUPPORTED_LEGACY_FORMAT",
            f"{path.name}: legacy binary Office or password-protected OOXML; save as .docx/.xlsx/.pptx",
        )
    expected = EXTENSIONS.get(ext)
    if expected is None:
        raise SourceError("UNSUPPORTED_FORMAT", f"{path.name}: extension {ext or '(none)'} is not supported")
    if declared != expected:
        raise SourceError("FORMAT_MISMATCH", f"{path.name}: sidecar format {declared!r}, file is {expected!r}")
    if expected == "pdf" and not data.startswith(b"%PDF-"):
        raise SourceError("FORMAT_MISMATCH", f"{path.name}: not a PDF (no %PDF- header)")
    if expected in OFFICE_FORMATS and not data.startswith(ZIP_MAGIC):
        raise SourceError("FORMAT_MISMATCH", f"{path.name}: not an Office Open XML package")
    if expected in TEXT_FORMATS and (b"\x00" in data[:8192] or data.startswith((ZIP_MAGIC, b"%PDF-"))):
        raise SourceError("FORMAT_MISMATCH", f"{path.name}: binary content in a {expected} file")
    return expected


def decode_text(name: str, data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SourceError("INVALID_ENCODING", f"{name}: not UTF-8 ({exc.reason} at byte {exc.start})") from exc
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _paragraphs(lines: list[str]) -> list[tuple[int, int, str]]:
    """(first line, last line, text) of each blank-line-separated paragraph (1-based line numbers)."""
    out: list[tuple[int, int, str]] = []
    start, buf = 0, list[str]()
    for no, line in enumerate([*lines, ""], start=1):
        if line.strip():
            if not buf:
                start = no
            buf.append(line.strip())
        elif buf:
            out.append((start, no - 1, " ".join(buf)))
            buf = []
    return out


def extract_txt(name: str, data: bytes) -> list[Block]:
    lines = decode_text(name, data).split("\n")
    return [Block("text", text, f"lines {a}-{b}" if a != b else f"line {a}") for a, b, text in _paragraphs(lines)]


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _md_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def extract_md(name: str, data: bytes) -> list[Block]:
    """ATX headings, paragraphs, fenced code kept whole, pipe tables as rows with their header."""
    lines = decode_text(name, data).split("\n")
    blocks: list[Block] = []
    buf: list[tuple[int, str]] = []
    header: tuple[str, ...] = ()
    fence: list[tuple[int, str]] | None = None

    def flush() -> None:
        if buf:
            a, b = buf[0][0], buf[-1][0]
            locator = f"lines {a}-{b}" if a != b else f"line {a}"
            blocks.append(Block("text", " ".join(t.strip() for _, t in buf), locator))
            buf.clear()

    for no, line in enumerate(lines, start=1):
        if fence is not None:
            if line.strip().startswith("```"):
                blocks.append(Block("text", "\n".join(t for _, t in fence), f"lines {fence[0][0]}-{no}"))
                fence = None
            else:
                fence.append((no, line))
            continue
        if line.strip().startswith("```"):
            flush()
            fence = [(no, "")]
            continue
        heading = _MD_HEADING.match(line)
        if heading:
            flush()
            header = ()
            blocks.append(Block("heading", heading.group(2), f"line {no}", level=len(heading.group(1))))
        elif line.strip().startswith("|"):
            flush()
            if _MD_TABLE_SEP.match(line):
                continue
            if not header:
                header = tuple(_md_cells(line))
            else:
                blocks.append(Block("row", " | ".join(_md_cells(line)), f"line {no}", header=header))
        elif not line.strip():
            flush()
            header = ()
        else:
            header = ()
            buf.append((no, line))
    flush()
    if fence:
        blocks.append(Block("text", "\n".join(t for _, t in fence), f"lines {fence[0][0]}-{len(lines)}"))
    return blocks


def extract_csv(name: str, data: bytes, limits: Limits) -> list[Block]:
    text = decode_text(name, data)
    try:
        dialect: Any = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    if len(rows) > limits.max_rows + 1:
        raise SourceError("TOO_MANY_ROWS", f"{name}: {len(rows) - 1} rows > {limits.max_rows}")
    if not rows:
        return []
    header = tuple(c.strip() or f"column {i + 1}" for i, c in enumerate(rows[0]))
    return [
        Block("row", " | ".join(c.strip() for c in row), f"row {i + 1}", header=header)
        for i, row in enumerate(rows[1:], start=1)
    ]


def _json_depth(value: Any, limit: int, depth: int = 0) -> None:
    if depth > limit:
        raise SourceError("JSON_TOO_DEEP", f"nesting deeper than {limit}")
    if isinstance(value, dict):
        for v in value.values():
            _json_depth(v, limit, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _json_depth(v, limit, depth + 1)


def _pointer(parts: list[str]) -> str:
    return "/" + "/".join(p.replace("~", "~0").replace("/", "~1") for p in parts) if parts else "/"


def _json_blocks(value: Any, parts: list[str], out: list[Block]) -> None:
    """One block per object or array whose own scalar fields belong together; nested containers recurse."""
    if isinstance(value, dict):
        scalars = [f"{k}: {v}" for k, v in value.items() if not isinstance(v, (dict, list))]
        scalars += [
            f"{k}: {', '.join(str(x) for x in v)}"
            for k, v in value.items()
            if isinstance(v, list) and v and all(not isinstance(x, (dict, list)) for x in v)
        ]
        if scalars:
            out.append(Block("text", "; ".join(scalars), _pointer(parts)))
        for k, v in value.items():
            if isinstance(v, dict) or (isinstance(v, list) and any(isinstance(x, (dict, list)) for x in v)):
                _json_blocks(v, [*parts, str(k)], out)
    elif isinstance(value, list):
        scalars = [str(x) for x in value if not isinstance(x, (dict, list))]
        if scalars:
            out.append(Block("text", "; ".join(scalars), _pointer(parts)))
        for i, v in enumerate(value):
            if isinstance(v, (dict, list)):
                _json_blocks(v, [*parts, str(i)], out)
    elif value is not None:
        out.append(Block("text", str(value), _pointer(parts)))


def extract_json(name: str, data: bytes, limits: Limits) -> list[Block]:
    try:
        value = json.loads(decode_text(name, data))
    except json.JSONDecodeError as exc:
        raise SourceError("MALFORMED_DOCUMENT", f"{name}: invalid JSON ({exc})") from exc
    except RecursionError as exc:
        raise SourceError("JSON_TOO_DEEP", f"{name}: nesting too deep") from exc
    try:
        _json_depth(value, limits.max_json_depth)
    except SourceError as exc:
        raise SourceError(exc.code, f"{name}: {exc}") from exc
    out: list[Block] = []
    _json_blocks(value, [], out)
    return out


_HTML_SKIP = frozenset({"script", "style", "noscript", "template", "nav", "footer", "form", "svg", "iframe", "object"})
_HTML_BREAK = frozenset({"p", "div", "li", "dd", "dt", "blockquote", "pre", "section", "article", "br", "caption"})


class _HtmlBlocks(HTMLParser):
    """Collects headings, paragraph-like text and table rows; skips scripts, styles, navigation and forms."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._buf: list[str] = []
        self._skip = 0
        self._heading: int = 0
        self._anchor = ""
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._header: tuple[str, ...] = ()
        self._row_is_header = False
        self._n = 0

    def _locator(self) -> str:
        self._n += 1
        return f"#{self._anchor} · block {self._n}" if self._anchor else f"block {self._n}"

    def _flush(self) -> None:
        text = " ".join(" ".join(self._buf).split())
        self._buf = []
        if not text:
            return
        if self._heading:
            self.blocks.append(Block("heading", text, self._locator(), level=self._heading))
        else:
            self.blocks.append(Block("text", text, self._locator()))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _HTML_SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self._flush()
            self._heading = int(tag[1])
            self._anchor = next((v for k, v in attrs if k in ("id", "name") and v), "") or self._anchor
        elif tag == "table":
            self._flush()
            self._header = ()
        elif tag == "tr":
            self._row, self._row_is_header = [], False
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            self._row_is_header = self._row_is_header or tag == "th"
        elif tag in _HTML_BREAK and self._cell is None:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _HTML_SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self._flush()
            self._heading = 0
        elif tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join(" ".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self._end_row()
        elif tag in _HTML_BREAK and self._cell is None:
            self._flush()

    def _end_row(self) -> None:
        cells, self._row = self._row or [], None
        if not any(cells):
            return
        if self._row_is_header and not self._header:
            self._header = tuple(c or f"column {i + 1}" for i, c in enumerate(cells))
            return
        self.blocks.append(Block("row", " | ".join(cells), self._locator(), header=self._header))

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._cell is not None:
            self._cell.append(data)
        else:
            self._buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def extract_html(name: str, data: bytes) -> list[Block]:
    parser = _HtmlBlocks()
    parser.feed(decode_text(name, data))
    parser.close()
    return parser.blocks


def parse_xml_safely(name: str, data: bytes) -> ET.Element:
    """Parse XML with every DOCTYPE/ENTITY declaration refused (no entity expansion, no external fetches)."""
    if DTD_RE.search(data):
        raise SourceError("XML_DTD_REJECTED", f"{name}: DOCTYPE/ENTITY declarations are not accepted")
    try:
        return ET.fromstring(data)  # noqa: S314 - DTDs rejected above; expat never fetches external resources
    except ET.ParseError as exc:
        raise SourceError("MALFORMED_DOCUMENT", f"{name}: invalid XML ({exc})") from exc


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


_XML_HEADINGS = frozenset({"title", "heading", "head", "caption", "h1", "h2", "h3", "h4", "h5", "h6"})


def _xml_walk(el: ET.Element, path: str, depth: int, out: list[Block]) -> None:
    name = local_name(el.tag)
    own = " ".join((el.text or "").split())
    children = list(el)
    if own:
        kind: BlockKind = "heading" if name.lower() in _XML_HEADINGS else "text"
        out.append(Block(kind, own if kind == "heading" else f"{name}: {own}", path, level=max(1, depth)))
    counts: dict[str, int] = {}
    for child in children:
        cname = local_name(child.tag)
        counts[cname] = counts.get(cname, 0) + 1
        _xml_walk(child, f"{path}/{cname}[{counts[cname]}]", depth + 1, out)
        tail = " ".join((child.tail or "").split())
        if tail:
            out.append(Block("text", f"{name}: {tail}", path, level=max(1, depth)))


def extract_xml(name: str, data: bytes) -> list[Block]:
    root = parse_xml_safely(name, data)
    out: list[Block] = []
    _xml_walk(root, f"/{local_name(root.tag)}", 0, out)
    return out


def _line_key(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split()))


def drop_repeated_lines(
    pages: list[list[str]], *, min_pages: int = 3, share: float = 0.6, edge: int = 2, max_words: int = 12
) -> list[list[str]]:
    """Remove running headers/footers: short lines in the top or bottom `edge` lines of a page that repeat
    (numbers ignored, so "Page 3" matches "Page 4") on at least `share` of the pages and `min_pages` pages."""
    if len(pages) < min_pages:
        return pages

    def edges(lines: list[str]) -> set[int]:
        filled = [i for i, ln in enumerate(lines) if ln.strip()]
        return {i for i in filled[:edge] + filled[-edge:] if len(lines[i].split()) <= max_words}

    seen: dict[str, int] = {}
    for lines in pages:
        for key in {_line_key(lines[i]) for i in edges(lines)}:
            seen[key] = seen.get(key, 0) + 1
    repeated = {k for k, n in seen.items() if n >= max(min_pages, int(share * len(pages)))}
    return [
        [ln for i, ln in enumerate(lines) if not (i in edges(lines) and _line_key(ln) in repeated)] for lines in pages
    ]


def pdf_page_blocks(pages: list[list[str]]) -> list[Block]:
    """Blocks of a PDF's text layer: running headers/footers removed, lines rejoined into paragraphs per page."""
    blocks: list[Block] = []
    for no, lines in enumerate(drop_repeated_lines(pages), start=1):
        for _, _, text in _paragraphs([ln.rstrip() for ln in lines]):
            blocks.append(Block("text", re.sub(r"(\w)- ([a-z])", r"\1\2", text), f"p. {no}"))
    return blocks


def extract_pdf(name: str, data: bytes, limits: Limits) -> list[Block]:
    """Text layer via pypdf (optional dependency). Encrypted → ENCRYPTED_DOCUMENT; image-only → NEEDS_OCR."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise SourceError("PARSER_UNAVAILABLE", f"{name}: install pypdf (the [kb] extra) to ingest PDF") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise SourceError("ENCRYPTED_DOCUMENT", f"{name}: encrypted PDFs are not ingested")
        if len(reader.pages) > limits.max_pdf_pages:
            raise SourceError("TOO_MANY_PAGES", f"{name}: {len(reader.pages)} pages > {limits.max_pdf_pages}")
        pages = [(page.extract_text() or "").split("\n") for page in reader.pages]
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise SourceError("MALFORMED_DOCUMENT", f"{name}: unreadable PDF ({type(exc).__name__}: {exc})"[:300]) from exc
    with_text = sum(1 for lines in pages if len("".join(lines).strip()) >= 20)
    if not pages or with_text < max(1, len(pages) // 2):
        raise SourceError("NEEDS_OCR", f"{name}: {with_text}/{len(pages)} pages have a text layer (scanned?)")
    return pdf_page_blocks(pages)


def extract(path: Path, data: bytes, declared: str, limits: Limits) -> list[Block]:
    """Validate and extract one source file into blocks."""
    fmt = detect_format(path, data, declared, limits)
    name = path.name
    if fmt in OFFICE_FORMATS:
        from src.knowledge.extract_office import extract_office

        blocks = extract_office(name, data, fmt, limits)
    elif fmt == "pdf":
        blocks = extract_pdf(name, data, limits)
    elif fmt == "csv":
        blocks = extract_csv(name, data, limits)
    elif fmt == "json":
        blocks = extract_json(name, data, limits)
    else:
        blocks = {"txt": extract_txt, "md": extract_md, "html": extract_html, "xml": extract_xml}[fmt](name, data)
    if not any(b.text.strip() for b in blocks):
        raise SourceError("EMPTY_DOCUMENT", f"{name}: no extractable text")
    return blocks
