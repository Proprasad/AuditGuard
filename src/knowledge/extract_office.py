"""
DOCX, XLSX and PPTX extraction with the standard library (`zipfile` + `xml.etree`), for `extract.py`.

Office Open XML files are zip packages of XML parts. Before any part is parsed the package is checked: member
count and total uncompressed size are capped (zip bombs), encrypted members and VBA projects are rejected, and
every XML part goes through `parse_xml_safely` (no DOCTYPE/ENTITY). Text boxes, footnotes, comments, headers and
footers, charts and merged-cell spans are not extracted (stated limitation).
"""

from __future__ import annotations

import io
import posixpath
import re
from xml.etree.ElementTree import Element  # noqa: S405 - parsing goes through parse_xml_safely
import zipfile

from src.knowledge.extract import Block, BlockKind, Limits, SourceError, local_name, parse_xml_safely

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MAIN_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}


class _Package:
    """A validated OOXML zip whose parts are read with size checks."""

    def __init__(self, name: str, data: bytes, fmt: str, limits: Limits) -> None:
        self.name = name
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise SourceError("MALFORMED_DOCUMENT", f"{name}: not a valid zip package") from exc
        infos = self._zip.infolist()
        if len(infos) > limits.max_zip_members:
            raise SourceError("ARCHIVE_TOO_LARGE", f"{name}: {len(infos)} parts > {limits.max_zip_members}")
        if sum(i.file_size for i in infos) > limits.max_zip_uncompressed:
            raise SourceError("ARCHIVE_TOO_LARGE", f"{name}: uncompressed size above {limits.max_zip_uncompressed}")
        if any(i.flag_bits & 0x1 for i in infos):
            raise SourceError("ENCRYPTED_DOCUMENT", f"{name}: encrypted package parts")
        if any(i.filename.lower().endswith("vbaproject.bin") for i in infos):
            raise SourceError("MACRO_CONTENT_REJECTED", f"{name}: contains a VBA macro project")
        self._names = {i.filename for i in infos}
        if MAIN_PART[fmt] not in self._names:
            raise SourceError("FORMAT_MISMATCH", f"{name}: missing {MAIN_PART[fmt]} (not a {fmt} package)")

    def has(self, part: str) -> bool:
        return part in self._names

    def xml(self, part: str) -> Element:
        if part not in self._names:
            raise SourceError("MALFORMED_DOCUMENT", f"{self.name}: missing part {part}")
        return parse_xml_safely(f"{self.name}:{part}", self._zip.read(part))

    def rels(self, part: str) -> dict[str, str]:
        """Relationship id → target part path for `part`."""
        folder, base = posixpath.split(part)
        rel_part = posixpath.join(folder, "_rels", base + ".rels")
        if not self.has(rel_part):
            return {}
        out: dict[str, str] = {}
        for rel in self.xml(rel_part).iter(f"{REL}Relationship"):
            target = rel.get("Target", "")
            resolved = target.lstrip("/") if target.startswith("/") else posixpath.join(folder, target)
            out[rel.get("Id", "")] = posixpath.normpath(resolved)
        return out


def _text(el: Element, tag: str) -> str:
    return " ".join("".join(t.text or "" for t in el.iter(tag)).split())


def _docx_styles(pkg: _Package) -> dict[str, str]:
    if not pkg.has("word/styles.xml"):
        return {}
    styles: dict[str, str] = {}
    for st in pkg.xml("word/styles.xml").iter(f"{W}style"):
        name = st.find(f"{W}name")
        styles[st.get(f"{W}styleId", "")] = (name.get(f"{W}val", "") if name is not None else "").lower()
    return styles


def _docx_heading_level(p: Element, styles: dict[str, str]) -> int:
    ppr = p.find(f"{W}pPr")
    if ppr is None:
        return 0
    outline = ppr.find(f"{W}outlineLvl")
    if outline is not None and (outline.get(f"{W}val") or "").isdigit():
        return int(outline.get(f"{W}val") or "0") + 1
    style = ppr.find(f"{W}pStyle")
    name = styles.get(style.get(f"{W}val", ""), "") if style is not None else ""
    if name == "title":
        return 1
    match = re.fullmatch(r"heading\s*(\d)", name)
    return int(match.group(1)) if match else 0


def _docx(pkg: _Package) -> list[Block]:
    body = pkg.xml(MAIN_PART["docx"]).find(f"{W}body")
    styles = _docx_styles(pkg)
    blocks: list[Block] = []
    paragraph = table = 0
    for child in list(body) if body is not None else []:
        tag = local_name(child.tag)
        if tag == "p":
            paragraph += 1
            text = _text(child, f"{W}t")
            if text:
                level = _docx_heading_level(child, styles)
                blocks.append(Block("heading" if level else "text", text, f"¶{paragraph}", level=level))
        elif tag == "tbl":
            table += 1
            rows = [[_text(tc, f"{W}t") for tc in tr.iter(f"{W}tc")] for tr in child.iter(f"{W}tr")]
            rows = [r for r in rows if any(r)]
            if rows:
                header = tuple(c or f"column {i + 1}" for i, c in enumerate(rows[0]))
                for n, row in enumerate(rows[1:], start=2):
                    blocks.append(Block("row", " | ".join(row), f"table {table} row {n}", header=header))
    return blocks


def _column_letters(ref: str) -> str:
    return re.sub(r"\d+", "", ref)


def _xlsx_shared(pkg: _Package) -> list[str]:
    if not pkg.has("xl/sharedStrings.xml"):
        return []
    return [_text(si, f"{S}t") for si in pkg.xml("xl/sharedStrings.xml").iter(f"{S}si")]


def _xlsx_cell(c: Element, shared: list[str]) -> str:
    kind = c.get("t", "")
    if kind == "inlineStr":
        return _text(c, f"{S}t")
    value = c.find(f"{S}v")
    raw = (value.text or "") if value is not None else ""
    if kind == "s" and raw.isdigit() and int(raw) < len(shared):
        return shared[int(raw)]
    if kind == "b":
        return "TRUE" if raw == "1" else "FALSE"
    return raw.strip()


def _xlsx(pkg: _Package, limits: Limits) -> list[Block]:
    """Each sheet: the first non-empty row is the header, every later row is one block (cached values only)."""
    workbook = MAIN_PART["xlsx"]
    rels = pkg.rels(workbook)
    shared = _xlsx_shared(pkg)
    blocks: list[Block] = []
    total = 0
    for sheet in pkg.xml(workbook).iter(f"{S}sheet"):
        part = rels.get(sheet.get(f"{R}id", ""), "")
        if not part or not pkg.has(part):
            continue
        name = sheet.get("name", "Sheet")
        header: tuple[str, ...] = ()
        for row in pkg.xml(part).iter(f"{S}row"):
            cells = [(c.get("r", ""), _xlsx_cell(c, shared)) for c in row.iter(f"{S}c")]
            cells = [(ref, v) for ref, v in cells if v]
            if not cells:
                continue
            if not header:
                header = tuple(v for _, v in cells)
                continue
            total += 1
            if total > limits.max_rows:
                raise SourceError("TOO_MANY_ROWS", f"{pkg.name}: more than {limits.max_rows} rows")
            r = row.get("r", "?")
            span = f"{_column_letters(cells[0][0])}{r}:{_column_letters(cells[-1][0])}{r}"
            blocks.append(Block("row", " | ".join(v for _, v in cells), f"{name}!{span}", header=header))
    return blocks


def _pptx(pkg: _Package) -> list[Block]:
    """Slides in presentation order: the title placeholder is a heading, other text frames and tables follow."""
    pres = MAIN_PART["pptx"]
    rels = pkg.rels(pres)
    blocks: list[Block] = []
    for number, sld in enumerate(pkg.xml(pres).iter(f"{P}sldId"), start=1):
        part = rels.get(sld.get(f"{R}id", ""), "")
        if not part or not pkg.has(part):
            continue
        for shape in pkg.xml(part).iter(f"{P}sp"):
            ph = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
            is_title = ph is not None and ph.get("type", "") in ("title", "ctrTitle")
            paragraphs = [_text(p, f"{A}t") for p in shape.iter(f"{A}p")]
            text = " ".join(t for t in paragraphs if t)
            if text:
                kind: BlockKind = "heading" if is_title else "text"
                blocks.append(Block(kind, text, f"slide {number}", level=1 if is_title else 0))
        for tbl in pkg.xml(part).iter(f"{A}tbl"):
            rows = [[_text(tc, f"{A}t") for tc in tr.iter(f"{A}tc")] for tr in tbl.iter(f"{A}tr")]
            rows = [r for r in rows if any(r)]
            if rows:
                header = tuple(rows[0])
                blocks += [Block("row", " | ".join(r), f"slide {number}", header=header) for r in rows[1:]]
    return blocks


def extract_office(name: str, data: bytes, fmt: str, limits: Limits) -> list[Block]:
    pkg = _Package(name, data, fmt, limits)
    if fmt == "docx":
        return _docx(pkg)
    if fmt == "xlsx":
        return _xlsx(pkg, limits)
    return _pptx(pkg)
