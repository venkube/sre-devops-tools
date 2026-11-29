"""Small, dependency-free readers for documented upstream formats."""

from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
import json
import re


class SourceError(RuntimeError):
    """A public source is unavailable or no longer has the expected format."""


MINOR = r"[0-9]+\.[0-9]+"
PATCH_TAG = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)")
VOID_ELEMENTS = frozenset(
    ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
     "param", "source", "track", "wbr")
)
PARAGRAPH_BREAKS = frozenset(
    ("address", "article", "aside", "blockquote", "div", "dl", "fieldset", "footer",
     "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "main", "nav",
     "ol", "p", "pre", "section", "table", "ul")
)
MONTHS = {
    name: index
    for index, name in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
        1,
    )
}


def parse_text(content):
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise SourceError("Expected UTF-8 text") from error


def parse_json(content):
    try:
        return json.loads(parse_text(content))
    except json.JSONDecodeError as error:
        raise SourceError(f"Invalid JSON at line {error.lineno}") from error


def reported_date(value, *, optional=False):
    """Use exact published dates; leave month-only and policy-based dates unknown."""
    if value is None or value == "":
        if optional:
            return None
        raise SourceError("Missing published date")
    if not isinstance(value, str):
        raise SourceError(f"Unexpected date: {value!r}")
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError as error:
            raise SourceError(f"Invalid published date: {value!r}") from error
    month_first = re.fullmatch(r"([A-Za-z]+) ([0-9]{1,2}),? ([0-9]{4})(?: \(Expected\))?", value)
    day_first = re.fullmatch(r"([0-9]{1,2}) ([A-Za-z]+) ([0-9]{4})(?: \(Expected\))?", value)
    if month_first or day_first:
        month, day, year = (month_first.groups() if month_first
                            else (day_first[2], day_first[1], day_first[3]))
        try:
            return date(int(year), MONTHS[month[:3].lower()], int(day)).isoformat()
        except (KeyError, ValueError) as error:
            raise SourceError(f"Invalid published date: {value!r}") from error
    if optional and re.fullmatch(
        r"~?[A-Za-z]+ [0-9]{4}(?: \(Expected\))?|Release of [0-9]+\.[0-9]+|TBD",
        value,
    ):
        return None
    raise SourceError(f"Unrecognized published date: {value!r}")


def minor_key(label):
    match = re.match(rf"v?({MINOR})(?![0-9])", label)
    if not match:
        raise SourceError(f"Unrecognized release line: {label!r}")
    return match[1]


def version_key(label):
    return tuple(int(segment) for segment in label.removeprefix("v").split("."))


@dataclass
class Element:
    tag: str
    attrs: dict = field(default_factory=dict)
    parent: "Element | None" = None
    children: list = field(default_factory=list)

    def descendants(self, tag):
        for child in self.children:
            if isinstance(child, Element):
                if child.tag == tag:
                    yield child
                yield from child.descendants(tag)

    def text(self):
        raw = "".join(child.text() if isinstance(child, Element) else child for child in self.children)
        return " ".join(raw.split())

    def siblings_after(self):
        if self.parent is None:
            return
        found_self = False
        for element in self.parent.children:
            if element is self:
                found_self = True
            elif found_self and isinstance(element, Element):
                yield element


class _HTMLReader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Element("document")
        self.current = self.root

    def handle_starttag(self, tag, attrs):
        # HTML permits these end tags to be omitted, including in minified docs.
        if tag in ("thead", "tbody", "tfoot"):
            self._close_open(("thead", "tbody", "tfoot"), ("table",))
        elif tag == "tr":
            self._close_open(("tr",), ("thead", "tbody", "tfoot", "table"))
        elif tag in ("td", "th"):
            self._close_open(("td", "th"), ("tr", "table"))
        elif tag == "li":
            self._close_open(("li",), ("ul", "ol"))
        if tag in PARAGRAPH_BREAKS:
            self._close_open(("p",), ("td", "th", "li"))
        node = Element(tag, dict(attrs), self.current)
        self.current.children.append(node)
        if tag not in VOID_ELEMENTS:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        self._close_open((tag,), ())

    def _close_open(self, tags, stops):
        candidate = self.current
        while candidate.parent is not None:
            if candidate.tag in stops:
                return
            if candidate.tag in tags:
                self.current = candidate.parent
                return
            candidate = candidate.parent

    def handle_data(self, data):
        self.current.children.append(data)


def html_document(content):
    reader = _HTMLReader()
    reader.feed(parse_text(content))
    reader.close()
    return reader.root


def table_rows(table):
    """Extract one table's rows without including content from nested tables."""
    rows = []
    for child in table.children:
        if not isinstance(child, Element):
            continue
        candidates = child.children if child.tag in ("thead", "tbody", "tfoot") else (child,)
        for row in candidates:
            if isinstance(row, Element) and row.tag == "tr":
                cells = [
                    node.text() for node in row.children
                    if isinstance(node, Element) and node.tag in ("td", "th")
                ]
                if cells:
                    rows.append(cells)
    return rows


def tables_with_header(document, header):
    tables = [table_rows(table) for table in document.descendants("table")]
    return [rows[1:] for rows in tables if rows and rows[0] == list(header)]


def require_table(document, header):
    tables = tables_with_header(document, header)
    if len(tables) != 1 or not tables[0]:
        raise SourceError(f"Expected one nonempty table headed {list(header)!r}; found {len(tables)}")
    if any(len(row) != len(header) for row in tables[0]):
        raise SourceError(f"Unexpected column count in table headed {list(header)!r}")
    return tables[0]


def release_record(line, metadata, evidence_url, kubernetes_range=None, claim="needs-review", **details):
    record = {
        "line": line,
        "latest": None,
        "releaseDate": None,
        "eolDate": None,
        "lifecycle": "unknown",
        "kubernetesRange": kubernetes_range,
        "claim": claim,
        "evidenceUrl": evidence_url,
        "sourceCommit": None,
        "reviewDate": None,
        "caveat": None,
    }
    record.update(metadata)
    record.update(details)
    return record
