"""Table scoring: parse a table out of model output, then score it with TEDS.

**TEDS** (Tree-Edit-Distance-based Similarity) is the standard table metric, and it is
not the same thing as comparing table text. It builds a tree — `table → tr → td` — from
each table and computes the tree edit distance between them, where renaming a cell costs
the normalized edit distance of that cell's text and changing a cell's `colspan`/`rowspan`
costs a full edit. So a table that gets every character right but merges two cells is
penalised, and one that misreads a digit in a correctly-shaped table is barely dinged.
That's the property text similarity can't express.

    TEDS = 1 − edit_distance(tree_ref, tree_pred) / max(nodes_ref, nodes_pred)

1.0 is a perfect table; higher is better (unlike the edit-distance metrics elsewhere in
this bench, where lower is better).

Models emit tables two ways — HTML (what most document-VLMs are prompted for) and
Markdown pipe tables — so both are parsed into the same tree shape. Markdown can't
express merged cells, so tables parsed from it always carry `colspan=rowspan=1`; a model
that answers in Markdown therefore cannot score a perfect TEDS on a table whose ground
truth has merged cells. That's a real limitation of its output format, not a scoring bug.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

from apted import APTED, Config
from rapidfuzz.distance import Levenshtein


class _Node:
    """A tree node APTED can walk: a tag, span attributes, and cell text."""

    __slots__ = ("tag", "colspan", "rowspan", "content", "children")

    def __init__(self, tag: str, colspan: int = 1, rowspan: int = 1, content: str = ""):
        self.tag = tag
        self.colspan = colspan
        self.rowspan = rowspan
        self.content = content
        self.children: list["_Node"] = []

    def bracket(self) -> str:
        """APTED's canonical string form; also what makes two nodes comparable."""
        if self.tag == "td":
            head = f'"tag": {self.tag}, "colspan": {self.colspan}, "rowspan": {self.rowspan}, "text": {self.content}'
        else:
            head = f'"tag": {self.tag}'
        return "{" + head + "".join(c.bracket() for c in self.children) + "}"

    def count(self) -> int:
        return 1 + sum(c.count() for c in self.children)


class _TedsConfig(Config):
    """Cell renames cost their text edit distance; structural changes cost a full edit."""

    def rename(self, node1: _Node, node2: _Node) -> float:
        if node1.tag != node2.tag or node1.colspan != node2.colspan or node1.rowspan != node2.rowspan:
            return 1.0
        if node1.tag == "td" and (node1.content or node2.content):
            return Levenshtein.normalized_distance(node1.content, node2.content)
        return 0.0

    def children(self, node: _Node):
        return node.children


_WS = re.compile(r"\s+")


def _clean_cell(text: str) -> str:
    """Cell text, tags and layout whitespace removed — TEDS compares this per cell."""
    text = re.sub(r"<[^>]+>", "", text or "")
    return _WS.sub(" ", text).strip()


class _TableHtmlParser(HTMLParser):
    """Collect `<tr>`/`<td>` structure from an HTML fragment, ignoring styling tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[tuple[int, int, str]]] = []
        self._cell: list[str] | None = None
        self._span = (1, 1)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            self._close_cell()
            self._cell = []
            self._span = (_int(a.get("colspan"), 1), _int(a.get("rowspan"), 1))

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self._close_cell()

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def _close_cell(self):
        if self._cell is not None:
            if not self.rows:
                self.rows.append([])
            self.rows[-1].append((self._span[0], self._span[1], _clean_cell("".join(self._cell))))
            self._cell = None

    def close(self):
        super().close()
        self._close_cell()


def _int(value, default: int) -> int:
    try:
        return max(1, int(str(value).strip()))
    except (TypeError, ValueError):
        return default


def _tree_from_rows(rows: list[list[tuple[int, int, str]]]) -> _Node | None:
    rows = [r for r in rows if r]
    if not rows:
        return None
    table = _Node("table")
    for row in rows:
        tr = _Node("tr")
        for colspan, rowspan, text in row:
            tr.children.append(_Node("td", colspan, rowspan, text))
        table.children.append(tr)
    return table


def parse_html_table(html: str) -> _Node | None:
    p = _TableHtmlParser()
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed generated HTML — score what parsed, don't crash the run
        pass
    return _tree_from_rows(p.rows)


_MD_SEP = re.compile(r"^\s*\|?[\s:\-|]+\|?\s*$")


def parse_markdown_table(block: str) -> _Node | None:
    """Parse a Markdown pipe table. Merged cells aren't expressible, so spans are 1."""
    rows: list[list[tuple[int, int, str]]] = []
    for line in block.splitlines():
        if "|" not in line:
            continue
        if _MD_SEP.match(line) and set(line.strip()) <= set("|-: \t"):
            continue  # the |---|---| header rule carries no content
        cells = line.strip().strip("|").split("|")
        rows.append([(1, 1, _clean_cell(c)) for c in cells])
    return _tree_from_rows(rows)


_HTML_TABLE = re.compile(r"<table\b.*?</table>", re.DOTALL | re.IGNORECASE)


def extract_tables(text: str) -> list[str]:
    """Pull every table out of model output, in document order, HTML or Markdown."""
    if not text:
        return []
    found: list[tuple[int, str]] = [(m.start(), m.group(0)) for m in _HTML_TABLE.finditer(text)]

    # Blank out the HTML tables — preserving line count so offsets still line up — so
    # their rows aren't picked up a second time as Markdown pipe tables.
    remaining = _HTML_TABLE.sub(lambda m: "\n" * m.group(0).count("\n"), text)

    block: list[str] = []
    start = offset = 0
    for line in remaining.splitlines(keepends=True):
        if "|" in line:
            if not block:
                start = offset
            block.append(line)
        else:
            if len(block) >= 2:  # a header row plus at least one more
                found.append((start, "".join(block)))
            block = []
        offset += len(line)
    if len(block) >= 2:
        found.append((start, "".join(block)))

    found.sort(key=lambda t: t[0])
    return [t[1] for t in found]


def to_tree(table: str) -> _Node | None:
    """Parse one table string, whichever notation it's in."""
    if "<table" in table.lower() or "<tr" in table.lower():
        return parse_html_table(table)
    return parse_markdown_table(table)


def teds(reference: str, prediction: str) -> float:
    """TEDS between two tables (HTML or Markdown). 1.0 = identical, 0.0 = nothing right."""
    ref = to_tree(reference)
    pred = to_tree(prediction)
    if ref is None:
        return float("nan")   # nothing to score against
    if pred is None:
        return 0.0            # the table simply wasn't produced
    n = max(ref.count(), pred.count())
    if n == 0:
        return float("nan")
    dist = APTED(ref, pred, _TedsConfig()).compute_edit_distance()
    return max(0.0, 1.0 - dist / n)
