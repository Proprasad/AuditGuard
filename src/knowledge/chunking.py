"""
Normalisation, structure and clause-level chunking for knowledge ingestion (RAG Phase 3).

Input is the format-independent block list from `extract.py`. Rules:
  * a heading starts a new section; chunks never cross a heading;
  * a paragraph that opens with a clause marker ("Section 12A", "Rule 3(1)(D)", "Paragraph 38", "38. ...")
    starts a new chunk, so a numbered clause is one chunk (longer clauses split into windows);
  * other paragraphs are packed into windows of about `chunk_target_words`, never above `chunk_max_words`;
  * table rows are grouped under their header, which is repeated at the top of every chunk of that table.

IDs: `KB-{DOC_KEY}-{TOKEN}-{NN}`, where TOKEN is the clause (`S12A`, `R3-1-D`, `P38`), else the page or slide
(`PG12`, `SL3`), else the section number (`SEC04`), and NN counts chunks with that token. Every ID matches the
verifier's citation rules (`src/core/verifier_patterns.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import unicodedata

from src.knowledge.extract import Block

CLAUSE_RE = re.compile(
    r"^\s*(?:(?P<kind>section|sec\.?|rule|regulation|paragraph|para\.?|article|clause|chapter|recommendation)\s+"
    r"(?P<num>[0-9]{1,4}[A-Za-z]{0,3}(?:\s*\([0-9A-Za-z]{1,4}\))*)"
    r"|(?P<bare>[0-9]{1,3}[A-Za-z]?)\.\s+(?=[A-Z(]))",
    re.IGNORECASE,
)
_TOKEN_PREFIX = {
    "section": ("S", "Section"),
    "sec": ("S", "Section"),
    "rule": ("R", "Rule"),
    "regulation": ("REG", "Regulation"),
    "paragraph": ("P", "Paragraph"),
    "para": ("P", "Paragraph"),
    "article": ("A", "Article"),
    "clause": ("C", "Clause"),
    "chapter": ("CH", "Chapter"),
    "recommendation": ("REC", "Recommendation"),
}
_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def normalise(text: str) -> str:
    """NFKC, soft hyphens and control characters removed, hyphenated line breaks rejoined, whitespace collapsed."""
    text = unicodedata.normalize("NFKC", text).replace("­", "")
    text = _CONTROL.sub(" ", text)
    text = re.sub(r"(\w)-\n([a-z])", r"\1\2", text)
    return " ".join(text.split())


def clause_of(text: str) -> tuple[str, str] | None:
    """(label, ID token) when `text` opens with a clause marker, e.g. ("Rule 3(1)(D)", "R3-1-D")."""
    match = CLAUSE_RE.match(text)
    if not match:
        return None
    if match.group("bare"):
        num = match.group("bare")
        prefix, word = "P", "Paragraph"
    else:
        prefix, word = _TOKEN_PREFIX[match.group("kind").lower().rstrip(".")]
        num = re.sub(r"\s+", "", match.group("num"))
    token = prefix + re.sub(r"[^0-9A-Z]+", "-", num.upper()).strip("-")
    return f"{word} {num}", token


def _words(text: str) -> int:
    return len(text.split())


@dataclass
class Chunk:
    text: str
    heading_path: tuple[str, ...]
    clause: str  # clause label, "" when the chunk is not a numbered clause
    token: str
    locator: str
    kind: str = "text"  # "text" | "table"
    chunk_id: str = ""


@dataclass
class _Unit:
    heading_path: tuple[str, ...]
    section: int
    clause: tuple[str, str] | None = None
    header: tuple[str, ...] = ()
    kind: str = "text"
    parts: list[str] = field(default_factory=list)
    locators: list[str] = field(default_factory=list)

    def words(self) -> int:
        return sum(_words(p) for p in self.parts)


def _span(locators: list[str]) -> str:
    return locators[0] if locators[0] == locators[-1] else f"{locators[0]} – {locators[-1]}"


def _fallback_token(locator: str, section: int) -> str:
    page = re.match(r"p\. (\d+)", locator)
    if page:
        return f"PG{page.group(1)}"
    slide = re.match(r"slide (\d+)", locator)
    if slide:
        return f"SL{slide.group(1)}"
    return f"SEC{section:02d}"


def _windows(sentences: list[str], target: int, max_words: int) -> list[str]:
    """Pack sentences into windows of about `target` words (hard cap `max_words`), one sentence of overlap."""
    pieces: list[str] = []
    for s in sentences:  # a single over-long sentence is cut by words
        words = s.split()
        pieces += [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)] if words else []
    out: list[str] = []
    window: list[str] = []
    for piece in pieces:
        if window and sum(_words(w) for w in window) + _words(piece) > target:
            out.append(" ".join(window))
            window = [window[-1]] if _words(window[-1]) + _words(piece) <= max_words else []
        window.append(piece)
    if window:
        out.append(" ".join(window))
    return out


class _Chunker:
    def __init__(self, target: int, max_words: int, min_words: int) -> None:
        self.target, self.max_words, self.min_words = target, max_words, min_words
        self.chunks: list[Chunk] = []
        self.stack: list[tuple[int, str]] = []
        self.section = 0
        self.unit = _Unit((), 0)
        self._last_section = -1

    def path(self) -> tuple[str, ...]:
        return tuple(text for _, text in self.stack)

    def new_unit(
        self, *, kind: str = "text", header: tuple[str, ...] = (), clause: tuple[str, str] | None = None
    ) -> None:
        self.flush()
        self.unit = _Unit(self.path(), self.section, clause=clause, header=header, kind=kind)

    def flush(self) -> None:
        unit = self.unit
        if not unit.parts:
            return
        token = unit.clause[1] if unit.clause else _fallback_token(unit.locators[0], unit.section)
        label = unit.clause[0] if unit.clause else ""
        if unit.kind == "table":
            columns = "Columns: " + " | ".join(unit.header) if unit.header else ""
            body = "\n".join([columns, *unit.parts] if columns else unit.parts)
            if _words(body) <= self.max_words:
                pieces = [body]
            else:  # the header is repeated at the top of every window of the table
                budget = max(1, self.max_words - _words(columns))
                windows = _windows(unit.parts, min(self.target, budget), budget)
                pieces = [f"{columns}\n{w}" if columns else w for w in windows]
        else:
            text = " ".join(unit.parts)
            pieces = [text] if _words(text) <= self.max_words else _windows(
                _SENTENCE_END.split(text), self.target, self.max_words
            )
        previous = self.chunks[-1] if self.chunks else None
        mergeable = (
            previous is not None
            and unit.kind == "text"
            and not unit.clause
            and len(pieces) == 1
            and _words(pieces[0]) < self.min_words
            and previous.kind == "text"
            and previous.heading_path == unit.heading_path
            and _words(previous.text) + _words(pieces[0]) <= self.max_words
            and self._last_section == unit.section
        )
        if mergeable and previous is not None:
            previous.text = f"{previous.text} {pieces[0]}"
            previous.locator = _span([previous.locator.split(" – ")[0], unit.locators[-1]])
        else:
            for piece in pieces:
                self.chunks.append(Chunk(piece, unit.heading_path, label, token, _span(unit.locators), unit.kind))
        self._last_section = unit.section
        unit.parts, unit.locators = [], []

    def add(self, block: Block) -> None:
        text = normalise(block.text)
        if not text:
            return
        if block.kind == "heading":
            self.flush()
            level = max(1, block.level)
            while self.stack and self.stack[-1][0] >= level:
                self.stack.pop()
            self.stack.append((level, text))
            self.section += 1
            self.unit = _Unit(self.path(), self.section)
            return
        if block.kind == "row":
            full = self.unit.kind == "table" and self.unit.words() + _words(text) > self.target
            if self.unit.kind != "table" or self.unit.header != block.header or full:
                self.new_unit(kind="table", header=block.header)
        else:
            clause = clause_of(text)
            too_big = not self.unit.clause and self.unit.words() >= self.min_words and (
                self.unit.words() + _words(text) > self.target
            )
            if clause or self.unit.kind == "table" or too_big:
                self.new_unit(clause=clause)
        self.unit.parts.append(text)
        self.unit.locators.append(block.locator)


def chunk_blocks(
    blocks: list[Block], *, target: int, max_words: int, min_words: int, tables: str = "rows"
) -> list[Chunk]:
    """Chunks of one document, in document order. `tables="text"` treats table rows as plain paragraphs."""
    if tables == "text":
        blocks = [Block("text", b.text, b.locator) if b.kind == "row" else b for b in blocks]
    chunker = _Chunker(target, max_words, min_words)
    for block in blocks:
        chunker.add(block)
    chunker.flush()
    return chunker.chunks


def assign_ids(chunks: list[Chunk], doc_key: str) -> list[Chunk]:
    """Set `chunk_id` = `KB-{doc_key}-{token}-{NN}` (NN counts chunks sharing the token, in document order)."""
    seen: dict[str, int] = {}
    for chunk in chunks:
        seen[chunk.token] = seen.get(chunk.token, 0) + 1
        chunk.chunk_id = f"KB-{doc_key}-{chunk.token}-{seen[chunk.token]:02d}"
    return chunks
