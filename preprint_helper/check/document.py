"""Read a .docx as it would look with every tracked change accepted.

Each character of a paragraph's text remembers the <w:t> element it came from, so a
match that spans several runs can be anchored precisely. That makes merging runs
unnecessary, and leaves the document untouched apart from the comments added later.
"""
from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


# Content that disappears, or is duplicated, in the accepted-changes view.
_SKIP = {w("del"), w("moveFrom"), w("pPr"), w("rPr"), w("txbxContent"), f"{{{MC_NS}}}Fallback"}
_LITERALS = {w("tab"): "\t", w("br"): "\n", w("cr"): "\n", w("noBreakHyphen"): "-"}


@dataclass
class Paragraph:
    index: int
    text: str = ""
    # One entry per character: (w:t element, offset in its raw text), or None.
    origin: list = field(default_factory=list)
    superscript: list = field(default_factory=list)


@dataclass(frozen=True)
class Span:
    para: int
    start: int
    end: int


@dataclass
class Document:
    path: Path
    root: etree._Element
    paragraphs: list[Paragraph]

    def text(self, span: Span) -> str:
        return self.paragraphs[span.para].text[span.start:span.end]


def parse_xml(data: bytes) -> etree._Element:
    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))


def load(path: str | Path) -> Document:
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        root = parse_xml(z.read("word/document.xml"))
    return Document(path, root, read_paragraphs(root))


def read_paragraphs(root) -> list[Paragraph]:
    out: list[Paragraph] = []
    current: Paragraph | None = None
    for p in root.iter(w("p")):
        if _is_hidden(p):
            continue
        if current is None:
            current = Paragraph(len(out))
        _collect(p, current, False)
        # A deleted paragraph mark joins this paragraph to the next one.
        if p.find(f"{w('pPr')}/{w('rPr')}/{w('del')}") is None:
            out.append(current)
            current = None
    if current is not None:
        out.append(current)
    return out


def _is_hidden(p) -> bool:
    hidden = _SKIP - {w("txbxContent")}
    return any(a.tag in hidden for a in p.iterancestors())


def _collect(node, para: Paragraph, sup: bool) -> None:
    for child in node:
        tag = child.tag
        if tag in _SKIP or not isinstance(tag, str):
            continue
        if tag == w("r"):
            va = child.find(f"{w('rPr')}/{w('vertAlign')}")
            _collect(child, para, va is not None and va.get(w("val")) == "superscript")
        elif tag == w("t"):
            raw = child.text or ""
            # Word trims the edges of text that is not marked as space-preserving.
            lo, hi = 0, len(raw)
            if child.get(XML_SPACE) != "preserve":
                lo = len(raw) - len(raw.lstrip(" \t\r\n"))
                hi = max(lo, len(raw.rstrip(" \t\r\n")))
            para.text += raw[lo:hi]
            para.origin += [(child, i) for i in range(lo, hi)]
            para.superscript += [sup] * (hi - lo)
        elif tag in _LITERALS:
            para.text += _LITERALS[tag]
            para.origin.append(None)
            para.superscript.append(sup)
        else:
            _collect(child, para, sup)
