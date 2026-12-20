"""Lay a manuscript out as a two-column PDF.

Text flows through two columns. A figure spans both, at the top of the first page that
has room near its citation, with its legend set in two columns underneath.
"""
from __future__ import annotations

import re
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import unescape

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph as _Paragraph

from .reader import Figure, Manuscript, ManuscriptError

INCH = 72
MARGIN, GUTTER = 0.75 * INCH, 0.25 * INCH
TOP, BOTTOM = 0.8 * INCH, 0.75 * INCH
ACCENT, GRAY = HexColor("#1F4E79"), HexColor("#5A5A5A")
MIN_DPI = 300
FIGURE_SPACE = 32         # around a figure, its legend and the rule below them
PAGES = {"letter": letter, "a4": A4}

# Regular, bold, italic, bold italic. The first family found on this computer is used.
SERIF = [("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
         ("Times New Roman.ttf", "Times New Roman Bold.ttf", "Times New Roman Italic.ttf",
          "Times New Roman Bold Italic.ttf"),
         tuple(f"LiberationSerif-{s}.ttf" for s in ("Regular", "Bold", "Italic", "BoldItalic"))]
SANS = [("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
        ("Arial.ttf", "Arial Bold.ttf", "Arial Italic.ttf", "Arial Bold Italic.ttf"),
        tuple(f"LiberationSans-{s}.ttf" for s in ("Regular", "Bold", "Italic", "BoldItalic"))]


def _register(family: str, choices) -> None:
    folders = [""]
    if sys.platform == "win32":
        folders = ["C:/Windows/Fonts/"]
    elif sys.platform == "darwin":
        folders = ["/System/Library/Fonts/Supplemental/", "/Library/Fonts/"]
    else:
        folders = [f"{p}/" for p in Path("/usr/share/fonts").rglob("*") if p.is_dir()]
    for files in choices:
        for folder in folders:
            try:
                for suffix, file in zip(("", "-B", "-I", "-BI"), files):
                    pdfmetrics.registerFont(TTFont(family + suffix, folder + file))
            except (TTFError, OSError):
                continue
            pdfmetrics.registerFontFamily(family, family, f"{family}-B", f"{family}-I", f"{family}-BI")
            return
    raise ManuscriptError("no usable font found; install Times New Roman and Arial, or the Liberation fonts")


def _styles() -> dict[str, ParagraphStyle]:
    def style(name, font, size, leading, **kw):
        # Keep hyphenation off: reportlab 5.1 drops real hyphens ("front-loading" loses its one).
        return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading, splitLongWords=0,
                              embeddedHyphenation=0, hyphenationLang="", **kw)
    body = dict(alignment=TA_JUSTIFY, allowWidows=0, allowOrphans=0)
    return {
        "title": style("title", "Sans-B", 18, 22, textColor=ACCENT),
        "authors": style("authors", "Sans", 10, 13.5, spaceBefore=9),
        "affiliation": style("affiliation", "Serif", 8, 9.8, textColor=GRAY),
        "abstract": style("abstract", "Serif", 9.5, 12.2, **body),
        "section": style("section", "Sans-B", 11, 13, textColor=ACCENT, spaceBefore=11, spaceAfter=3),
        "heading": style("heading", "Sans-B", 8.8, 11, spaceBefore=7, spaceAfter=2),
        "text": style("text", "Serif", 9.5, 11.6, firstLineIndent=10, **body),
        "first": style("first", "Serif", 9.5, 11.6, **body),
        "reference": style("reference", "Serif", 7.8, 9.3, leftIndent=15, bulletIndent=0, bulletFontName="Serif",
                           bulletFontSize=7.8, spaceAfter=1.5, **body),
        "legend": style("legend", "Sans", 7.3, 9.1),
    }


class Paragraph(_Paragraph):
    """A justified paragraph that leaves a line ragged rather than open wide gaps in it."""

    MAX_STRETCH = 0.45      # extra space per gap, as a fraction of the type size

    def breakLines(self, width):
        result = super().breakLines(width)
        limit = self.MAX_STRETCH * self.style.fontSize
        for i, line in enumerate(result.lines):
            if isinstance(line, tuple):
                if line[0] > limit * max(len(line[1]) - 1, 1):
                    result.lines[i] = (0, *line[1:])
            elif line.extraSpace > limit * max(line.wordCount - 1, 1):
                line.extraSpace = 0
        return result


@dataclass
class Item:
    flowable: Paragraph | None = None
    heading: bool = False
    figure: Figure | None = None
    outline: tuple[str, int] | None = None


@dataclass
class Placed:
    item: Item
    column: int
    offset: float           # from the top of the column to the top of the paragraph


def fill(items: list[Item], width: float, height: float) -> tuple[list[Placed], list[Item], list[Figure]]:
    """Flow items into two columns. Returns what was placed, what is left, and figures passed."""
    left, placed, figures = deque(items), [], []
    for column in (0, 1):
        used = 0.0
        while left:
            item = left[0]
            if item.figure:
                figures.append(left.popleft().figure)
                continue
            p = item.flowable
            gap = p.getSpaceBefore() if used else 0.0
            _, h = p.wrap(width, 1e6)
            room = height - used - gap
            need = h
            if item.heading:
                # Keep a heading with the headings under it and two lines of text.
                for following in list(left)[1:]:
                    if following.figure:
                        continue
                    _, fh = following.flowable.wrap(width, 1e6)
                    need += following.flowable.getSpaceBefore() + (
                        fh if following.heading else min(fh, 2 * following.flowable.style.leading))
                    if not following.heading:
                        break
            if need <= room + 0.01:
                placed.append(Placed(left.popleft(), column, used + gap))
                used += gap + h + p.getSpaceAfter()
                continue
            if not item.heading:
                parts = p.split(width, room)
                if len(parts) == 2:
                    _, h = parts[0].wrap(width, 1e6)
                    placed.append(Placed(Item(parts[0]), column, used + gap))
                    left[0] = Item(parts[1])
            break
    return placed, list(left), figures


def balance(items: list[Item], width: float, height: float) -> float | None:
    """The smallest column height that holds everything, or None if it does not fit."""
    if fill(items, width, height)[1]:
        return None
    low, high = 0.0, height
    while high - low > 1:
        mid = (low + high) / 2
        if fill(items, width, mid)[1]:
            low = mid
        else:
            high = mid
    return high


class Renderer:
    def __init__(self, ms: Manuscript, output: Path, page: str = "letter"):
        _register("Serif", SERIF)
        _register("Sans", SANS)
        self.ms, self.styles = ms, _styles()
        self.page_width, self.page_height = PAGES[page]
        self.width = self.page_width - 2 * MARGIN
        self.column = (self.width - GUTTER) / 2
        self.floor = BOTTOM
        # invariant gives the same bytes for the same input, with no creation time.
        self.canvas = Canvas(str(output), pagesize=PAGES[page], invariant=1)
        self.canvas.setTitle(ms.title_text)
        self.canvas.setAuthor(unescape(re.sub(r"<super>.*?</super>", "", ms.authors)))
        self.number = 1
        self.warnings: list[str] = []
        self.dpi: dict[int, float] = {}
        self._check_glyphs()

    def _check_glyphs(self) -> None:
        known = pdfmetrics.getFont("Serif").face.charToGlyph
        text = " ".join([self.ms.title, self.ms.authors, *self.ms.affiliations, *self.ms.abstract,
                         *(b.text for b in self.ms.blocks), *(f.legend for f in self.ms.figures.values())])
        if missing := sorted({c for c in text if ord(c) not in known and not c.isspace()}):
            self.warnings.append("the font lacks these characters: " + " ".join(f"{c} (U+{ord(c):04X})" for c in missing))

    def para(self, markup: str, style: str, **kw) -> Paragraph:
        # Small, slightly shifted scripts keep the lines evenly spaced.
        size = self.styles[style].fontSize
        markup = markup.replace("<super>", f'<super rise="{size * .33:.1f}" size="{size * .65:.1f}">')
        markup = markup.replace("<sub>", f'<sub rise="{size * .15:.1f}" size="{size * .65:.1f}">')
        # A citation number never starts a line.
        markup = re.sub(r" (?=<super)", "\u00a0", markup)
        return Paragraph(markup, self.styles[style], **kw)

    def items(self) -> list[Item]:
        out, previous = [], ""
        for b in self.ms.blocks:
            if b.kind == "figure":
                out.append(Item(figure=self.ms.figures[b.figure]))
                continue
            if b.kind in ("section", "heading"):
                out.append(Item(self.para(b.markup, b.kind), True, outline=(b.text, int(b.kind == "heading"))))
            elif b.kind == "reference":
                m = re.match(r"(\d+)\s*[.)]\s*(.*)", b.markup, re.S)
                out.append(Item(self.para(m[2], "reference", bulletText=f"{m[1]}.") if m
                                else self.para(b.markup, "reference")))
            else:
                out.append(Item(self.para(b.markup, "text" if previous == "text" else "first")))
            previous = b.kind
        return out

    def draw(self) -> list[str]:
        items, waiting = self.items(), []
        y = self._front_matter()
        figure_page = False
        while True:
            height = y - self.floor
            if height > 1.2 * INCH and items:
                ends_here = not waiting and not any(i.figure for i in items)
                fitted = balance(items, self.column, height) if ends_here else None
                placed, rest, passed = fill(items, self.column, fitted or height)
                if not placed and not passed and height >= self._full_height() - 1:
                    raise ManuscriptError("a paragraph does not fit on a page")
                self._draw_columns(placed, y)
                items, waiting = rest, waiting + passed
            self._footer()
            self.canvas.showPage()
            if not items and not waiting:
                break
            self.number += 1
            # A page of text follows a page that a figure filled, while there is body text left for it.
            body_left = any(i.outline and i.outline[0].lower().startswith(("references", "bibliography")) for i in items)
            if figure_page and body_left and not items[0].figure:
                y, figure_page = self.page_height - TOP, False
                continue
            if not waiting:
                items, waiting = self._cited_on_this_page(items)
            y = self._figures(waiting)
            figure_page = y - self.floor <= 1.2 * INCH
        self.canvas.save()
        return self.warnings

    def _cited_on_this_page(self, items: list[Item]) -> tuple[list[Item], list[Figure]]:
        """Take out the next figure if it fits above the paragraph that cites it."""
        at = next((i for i, item in enumerate(items) if item.figure), None)
        if at is None:
            return items, []
        _, h, legend_height, _ = self._measure(items[at].figure)
        room = self._full_height() - h - legend_height - FIGURE_SPACE
        rest = items[:at] + items[at + 1:]
        if room > 1.2 * INCH and any(x.item is y for x in fill(rest, self.column, room)[0] for y in rest[at:at + 1]):
            return rest, [items[at].figure]
        return items, []

    def _full_height(self) -> float:
        return self.page_height - TOP - self.floor

    def _front_matter(self) -> float:
        c, y = self.canvas, self.page_height - 0.7 * INCH
        c.setFont("Sans-B", 8)
        c.setFillColor(GRAY)
        c.drawString(MARGIN, y, "PREPRINT")
        c.setStrokeColor(ACCENT)
        c.setLineWidth(1.5)
        c.line(MARGIN, y - 6, MARGIN + self.width, y - 6)
        y -= 20
        for markup, style in [(self.ms.title, "title"), (self.ms.authors, "authors")]:
            if markup:
                y = self._draw_full(self.para(markup, style), y)
        y -= 6
        for a in self.ms.affiliations:
            y = self._draw_full(self.para(a, "affiliation"), y)
        if self.ms.abstract:
            pad = 10
            paras = [self.para("Abstract", "section")] + [self.para(a, "abstract") for a in self.ms.abstract]
            inner = self.width - 2 * pad
            heights = [p.wrap(inner, 1e6)[1] for p in paras]
            box = sum(heights) + 3 * (len(paras) - 1) + 2 * pad
            y -= 12
            c.setFillColor(HexColor("#EEF3F8"))
            c.rect(MARGIN, y - box, self.width, box, stroke=0, fill=1)
            c.bookmarkPage("abstract")
            c.addOutlineEntry("Abstract", "abstract", 0)
            top = y - pad
            for p, h in zip(paras, heights):
                p.drawOn(c, MARGIN + pad, top - h)
                top -= h + 3
            y -= box
        if y < self.floor:
            self.warnings.append("the title, affiliations and abstract do not fit on the first page")
        return y - 14

    def _draw_full(self, p: Paragraph, y: float) -> float:
        _, h = p.wrap(self.width, 1e6)
        y -= p.getSpaceBefore()
        p.drawOn(self.canvas, MARGIN, y - h)
        return y - h

    def _draw_columns(self, placed: list[Placed], top: float) -> None:
        for x in placed:
            _, h = x.item.flowable.wrap(self.column, 1e6)
            y = top - x.offset
            if x.item.outline:
                text, level = x.item.outline
                key = f"h{self.number}-{x.column}-{x.offset:.1f}"
                self.canvas.bookmarkHorizontal(key, 0, y + 6)
                self.canvas.addOutlineEntry(text, key, level)
            x.item.flowable.drawOn(self.canvas, MARGIN + x.column * (self.column + GUTTER), y - h)

    def _measure(self, f: Figure) -> tuple[float, float, float, list[Item]]:
        """Printed width and height, legend height, and the legend itself."""
        legend = [Item(self.para(f.legend, "legend"))]
        text_height = balance(legend, self.column, self._full_height() - 2 * INCH)
        if text_height is None:
            raise ManuscriptError(f"the Figure {f.number} legend leaves no room for the figure on one page")
        w, h = f.image.size
        room = self._full_height() - text_height - 10
        # A tall figure may take the page. Others leave space for text below.
        limit = room if h > 1.2 * w else min(room, 0.56 * self._full_height())
        scale = min(self.width / w, limit / h)
        return w * scale, h * scale, text_height, legend

    def _figures(self, waiting: list[Figure]) -> float:
        """Draw waiting figures at the top of a new page and return where the text starts."""
        y = top = self.page_height - TOP
        while waiting:
            f = waiting[0]
            w, h, text_height, legend = self._measure(f)
            if y - h - text_height - 10 < self.floor - 0.5 and y != top:
                break
            waiting.pop(0)
            self.canvas.drawImage(ImageReader(f.image), MARGIN + (self.width - w) / 2, y - h, w, h)
            self.canvas.bookmarkHorizontal(f"fig{f.number}", 0, y)
            self.canvas.addOutlineEntry(f"Figure {f.number}", f"fig{f.number}", 1)
            dpi = f.image.size[0] / (w / INCH)
            self.dpi[f.number] = dpi
            if dpi < MIN_DPI:
                self.warnings.append(f"Figure {f.number} prints at {dpi:.0f} dpi; use a larger image for {MIN_DPI} dpi")
            y -= h + 10
            self._draw_columns(fill(legend, self.column, text_height)[0], y)
            y -= text_height + FIGURE_SPACE - 24
            self.canvas.setStrokeColor(HexColor("#C5CCD3"))
            self.canvas.setLineWidth(0.5)
            if y - self.floor > 1.2 * INCH:
                self.canvas.line(MARGIN, y, MARGIN + self.width, y)
            y -= 14
        return y

    def _footer(self) -> None:
        c = self.canvas
        c.setFillColor(GRAY)
        c.setFont("Sans", 7)
        c.drawString(MARGIN, 0.45 * INCH, "Preprint, not peer reviewed")
        c.drawRightString(MARGIN + self.width, 0.45 * INCH, str(self.number))
        if self.number > 1:
            title = self.ms.running_title or self.ms.title_text
            while pdfmetrics.stringWidth(title, "Sans", 7) > self.width:
                title = title.rstrip(".").rsplit(" ", 1)[0] + "..."
            c.drawString(MARGIN, self.page_height - 0.5 * INCH, title)
