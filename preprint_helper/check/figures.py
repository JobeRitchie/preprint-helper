"""Find figure legends, their panels, and figure references in the body text."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .document import Document, Span

LEGEND = re.compile(r"\s*(Supp(?:lementary|lemental|l)?\.?\s+)?Fig(?:ure)?\.?\s*(S?)(\d+)\s*[.:|]", re.I)
_DASH = "-‐‑‒–—"
MARKER = re.compile(rf"\(([A-Za-z](?:\s*[{_DASH},]\s*[A-Za-z])*)\)")

# A panel letter must not be the start of a word or statistic: "Fig. 1b, n = 5", "Fig. 1b, t-test".
_END = rf"(?![\w('’]|\s*[=<>≤≥]|[{_DASH}][A-Za-z]{{2}})"
_PANELS = rf"[A-Za-z]{_END}(?:\s*[{_DASH},]\s*[A-Za-z]{_END})*"
REFERENCE = re.compile(
    rf"\b(?P<supp>Supp(?:lementary|lemental|l)?\.?\s+)?(?P<word>Fig(?:ure)?s?)(?P<dot>\.?)\s*"
    rf"(?:(?P<s>S?)(?P<num>\d+)(?P<panels>(?:\s(?=[A-Za-z]\s*[{_DASH},;)]))?{_PANELS})?(?![\w])"
    rf"|(?P<bare>{_PANELS}))",
    re.I,
)
# A second figure under the same "Fig.": "Fig. 2b, S1a-t" or "Figs. 1a and 2b".
CONTINUATION = re.compile(
    rf"\s*(?:,|&|and\b)\s*(?:(?P<s>S)(?P<num>\d+)(?P<panels>{_PANELS})?|(?P<num2>\d+)(?P<panels2>{_PANELS}))(?!\w)"
)
REFERENCE_HEADING = re.compile(r"\s*(?:\d+\.?\s*)?(references|bibliography|literature cited|works cited)\s*:?\s*$", re.I)
AFTER_REFERENCES = re.compile(
    r"\s*(supplement\w*|figure legends?|figures?|tables?|appendi\w+|acknowledge?ments?|extended data)\b", re.I
)


def expand(letters: str) -> list[str]:
    """'b-d' -> b, c, d;  'd, g' -> d, g."""
    out: list[str] = []
    tokens = re.findall(rf"[A-Za-z]|[{_DASH}]", letters)
    for i, tok in enumerate(tokens):
        if not tok.isalpha():
            continue
        tok = tok.lower()
        if i and not tokens[i - 1].isalpha() and out and tok > out[-1]:
            out += [chr(c) for c in range(ord(out[-1]) + 1, ord(tok) + 1)]
        else:
            out.append(tok)
    return out


def compact(letters) -> str:
    """b, c, d -> 'b-d';  d, g -> 'd, g'."""
    groups: list[list[str]] = []
    for letter in sorted(set(letters)):
        if groups and ord(letter) == ord(groups[-1][-1]) + 1:
            groups[-1].append(letter)
        else:
            groups.append([letter])
    return ", ".join(g[0] if len(g) == 1 else f"{g[0]}-{g[-1]}" for g in groups)


@dataclass
class Marker:
    letters: list[str]          # as printed
    effective: list[str]        # after repairing a legend whose lettering restarts
    span: Span
    text: str
    group: bool = False         # "(f-g) ..." heading that later (f) and (g) refine
    duplicate: bool = False


@dataclass
class Legend:
    figure: str                 # "3" or "S3"
    para: int
    markers: list[Marker]
    text: str
    uppercase: bool
    restart: Marker | None = None
    gaps: list[tuple[Marker, list[str]]] = field(default_factory=list)

    @property
    def panels(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for m in self.markers:
            for letter in m.effective:
                out[letter] = (out.get(letter, "") + " " + m.text).strip()
        return out

    def marker_for(self, letter: str) -> Marker:
        return next(m for m in self.markers if letter in m.effective)


@dataclass
class Reference:
    span: Span
    figure: str | None          # None when the number is missing
    panels: list[str]
    raw_panels: str
    word: str
    dot: bool
    continuation: bool = False

    @property
    def supplementary(self) -> bool:
        return bool(self.figure and self.figure.startswith("S"))


@dataclass
class Figures:
    legends: dict[str, Legend]
    legend_paras: set[int]
    reference_paras: list[int]
    refs: list[Reference]
    body: list[int]

    def in_para(self, para: int) -> list[Reference]:
        return [r for r in self.refs if r.span.para == para]

    def modal_figure(self, para: int) -> str | None:
        """The main figure a paragraph is about: the one it cites strictly most often."""
        counts = Counter(r.figure for r in self.in_para(para) if r.figure and not r.supplementary)
        top = counts.most_common(2)
        if not top or (len(top) == 2 and top[0][1] == top[1][1]):
            return None
        return top[0][0]


def analyze(doc: Document) -> Figures:
    reference_paras = _reference_list(doc)
    skip = set(reference_paras)
    legends: dict[str, Legend] = {}
    legend_paras: set[int] = set()
    for p in doc.paragraphs:
        m = None if p.index in skip else LEGEND.match(p.text)
        if m:
            figure = ("S" if m[1] or m[2] else "") + str(int(m[3]))
            legend_paras.add(p.index)
            legends.setdefault(figure, _parse_legend(doc, figure, p.index, m.end()))
    body = [p.index for p in doc.paragraphs if p.index not in skip and p.index not in legend_paras]
    refs = [r for i in body for r in find_references(doc.paragraphs[i].text, i)]
    return Figures(legends, legend_paras, reference_paras, refs, body)


def _reference_list(doc: Document) -> list[int]:
    out: list[int] = []
    inside = False
    for p in doc.paragraphs:
        if REFERENCE_HEADING.match(p.text):
            inside = True
        elif inside and (LEGEND.match(p.text) or (len(p.text) < 60 and AFTER_REFERENCES.match(p.text))):
            inside = False
        elif inside and p.text.strip():
            out.append(p.index)
    return out


def _parse_legend(doc: Document, figure: str, para: int, start: int) -> Legend:
    text = doc.paragraphs[para].text
    found = list(MARKER.finditer(text, start))
    markers = []
    for m, following in zip(found, found[1:] + [None]):
        letters = expand(m[1])
        markers.append(Marker(letters, list(letters), Span(para, m.start(), m.end()),
                              text[m.end():following.start() if following else len(text)].strip()))
    upper = sum(m[1][0].isupper() for m in found) > len(found) / 2
    legend = Legend(figure, para, markers, text, upper)
    _check_sequence(legend)
    return legend


def _check_sequence(legend: Legend) -> None:
    """Mark duplicates, gaps and restarts, and work out what restarted letters should be."""
    seen: set[str] = set()
    refining: set[str] = set()
    last = chr(ord("a") - 1)
    shift = 0
    previous_raw = ""
    for i, m in enumerate(legend.markers):
        first = m.letters[0]
        if len(m.letters) == 1 and first in refining:
            refining.discard(first)
            previous_raw = first
            continue
        refining = set()
        if len(m.letters) > 1:
            later = [x.letters for x in legend.markers[i + 1:i + 1 + len(m.letters)]]
            if [first] in later:
                m.group = True
                refining = set(m.letters)
        m.duplicate = bool(seen & set(m.letters))
        if m.duplicate and first < previous_raw and not shift:
            shift = ord(last) + 1 - ord(first)
            legend.restart = m
        elif shift and not m.duplicate:
            shift = 0
        if shift and ord(m.letters[-1]) + shift <= ord("z"):
            m.effective = [chr(ord(x) + shift) for x in m.letters]
        seen |= set(m.letters)
        if ord(m.effective[0]) > ord(last) + 1:
            legend.gaps.append((m, [chr(c) for c in range(ord(last) + 1, ord(m.effective[0]))]))
        last = max(last, m.effective[-1])
        previous_raw = m.letters[-1]


def find_references(text: str, para: int) -> list[Reference]:
    out = []
    for m in REFERENCE.finditer(text):
        word, dot = m["word"], bool(m["dot"])
        if m["bare"]:
            # Without a number only a letter or letter range counts: "Fig. f-g".
            if not (m["dot"] and m["bare"]):
                continue
            out.append(Reference(Span(para, m.start(), m.end()), None, expand(m["bare"]), m["bare"], word, dot))
            continue
        supp = bool(m["supp"] or m["s"])
        panels = (m["panels"] or "").strip()
        out.append(Reference(Span(para, m.start(), m.end()), ("S" if supp else "") + str(int(m["num"])),
                             expand(panels), panels, word, dot))
        pos = m.end()
        while c := CONTINUATION.match(text, pos):
            panels = c["panels"] or c["panels2"] or ""
            start = c.start("s") if c["s"] else c.start("num2")
            out.append(Reference(Span(para, start, c.end()), (c["s"] or "") + str(int(c["num"] or c["num2"])),
                                 expand(panels), panels, word, dot, True))
            pos = c.end()
    return out
