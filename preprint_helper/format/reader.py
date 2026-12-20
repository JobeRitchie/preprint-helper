"""Turn a manuscript .docx into title, authors, abstract, sections and figures.

This shares no code with preprint_helper.check. The only link between the two is the .docx.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree
from PIL import Image, ImageChops

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"

SECTION = re.compile(r"(?:\d+\.?\s+)?(introduction|background|(?:materials? and )?methods|results(?: and discussion)?|"
                     r"discussion|conclusions?|references|bibliography|acknowledge?ments?|funding|"
                     r"author contributions|(?:conflicts?|declarations?|competing) .{0,30}interests?|"
                     r"(?:data|code) .{0,30}availability)\s*:?$", re.I)
LEGEND = re.compile(r"Fig(?:ure)?\.?\s*(\d+)\s*[.:|]\s*", re.I)
_ONE = r"\d+[A-Za-z]?(?:\s*[-\u2013]\s*\d*[A-Za-z]?)?"
CITATION = re.compile(rf"\bFig(?:ure)?s?\.?\s*({_ONE}(?:\s*(?:,|,?\s*and\b|&)\s*{_ONE})*)", re.I)
CAPTIONS = re.compile(r"figures?(\s+(captions?|legends?))?\s*:?", re.I)


def cited_figures(text: str) -> set[int]:
    """Every figure number in "Fig. 2", "Figs. 4A, 5A" and "Figs. 3-5"."""
    found = set()
    for group in CITATION.findall(text):
        for first, last in re.findall(r"(\d+)[A-Za-z]?(?:\s*[-\u2013]\s*(\d+)(?![A-Za-z\d]))?", group):
            found.update(range(int(first), int(last or first) + 1))
    return found
IMAGE_TYPES = (".png", ".tif", ".tiff", ".jpg", ".jpeg")


class ManuscriptError(Exception):
    pass


@dataclass
class Block:
    kind: str               # "section", "heading", "text", "reference" or "figure"
    markup: str = ""
    text: str = ""
    figure: int = 0


@dataclass
class Figure:
    number: int
    legend: str
    image: Image.Image
    source: str = "the document"


@dataclass
class Manuscript:
    title: str = ""
    title_text: str = ""
    authors: str = ""
    authors_text: str = ""
    affiliations: list[str] = field(default_factory=list)
    running_title: str = ""
    abstract: list[str] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    figures: dict[int, Figure] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class _Para:
    text: str
    markup: str
    style: str
    images: list[str]


def read(path: Path, figure_dir: Path | None = None) -> Manuscript:
    try:
        with zipfile.ZipFile(path) as z:
            root = etree.fromstring(z.read("word/document.xml"), etree.XMLParser(resolve_entities=False))
            rels = {}
            if "word/_rels/document.xml.rels" in z.namelist():
                for rel in etree.fromstring(z.read("word/_rels/document.xml.rels")):
                    target = posixpath.normpath(posixpath.join("/word", rel.get("Target", ""))).lstrip("/")
                    if rel.get("TargetMode") != "External" and target in z.namelist():
                        rels[rel.get("Id")] = target
            paras = _paragraphs(root)
            images = [z.read(rels[i]) if i in rels else None for p in paras for i in p.images]
    except (zipfile.BadZipFile, KeyError, etree.XMLSyntaxError) as e:
        raise ManuscriptError(f"{path} is not a readable .docx file") from e

    out = Manuscript()
    _warn_about_content(root, out)
    external = _external_figures(figure_dir, out)
    pending: list[bytes | None] = []
    image_iter = iter(images)
    legends: dict[int, tuple[str, bytes | None]] = {}
    body: list[_Para] = []
    for p in paras:
        pending += [next(image_iter) for _ in p.images]
        if not p.text.strip():
            continue
        if (m := LEGEND.match(p.text.strip())) and int(m[1]) not in legends:
            legends[int(m[1])] = (p.markup, pending.pop(0) if pending else None)
        else:
            body.append(p)
    _split(body, out)
    _add_figures(legends, external, out)
    if pending:
        out.warnings.append(f"{len(pending)} image(s) have no legend starting \"Figure N.\" after them and were left out")
    return out


def _warn_about_content(root, out: Manuscript) -> None:
    def count(*tags):
        return sum(1 for _ in root.iter(*tags))
    if count(W + "ins", W + "del", W + "moveFrom"):
        out.warnings.append("the file has tracked changes; the PDF shows them all as accepted")
    for tag, name in ((W + "tbl", "table"), (M + "oMath", "equation"), (W + "footnoteReference", "footnote"),
                      (W + "endnoteReference", "endnote")):
        if n := count(tag):
            out.warnings.append(f"{n} {name}{'s' * (n > 1)} not supported; check the PDF for missing or plain content")


def _paragraphs(root) -> list[_Para]:
    out, text, markup, images = [], "", "", []
    for p in root.iter(W + "p"):
        if any(a.tag in (W + "p", FALLBACK) for a in p.iterancestors()):
            continue
        for r in p.iter(W + "r"):
            if any(a.tag in (W + "del", W + "moveFrom", FALLBACK) for a in r.iterancestors()):
                continue
            images += [b.get(R + "embed") for b in r.iter(A + "blip") if b.get(R + "embed")]
            t = "".join((c.text or "") if c.tag == W + "t" else "-" if c.tag == W + "noBreakHyphen" else " "
                        for c in r if c.tag in (W + "t", W + "noBreakHyphen", W + "tab", W + "br"))
            text += t
            markup += _format(r, escape(t)) if t.strip() else t
        if p.find(f"{W}pPr/{W}rPr/{W}del") is not None:
            continue            # a deleted paragraph mark joins this paragraph to the next
        style = p.find(f"{W}pPr/{W}pStyle")
        out.append(_Para(" ".join(text.split()), " ".join(markup.split()),
                         style.get(W + "val") if style is not None else "", images))
        text, markup, images = "", "", []
    return out


def _format(run, text: str) -> str:
    pr = run.find(W + "rPr")
    if pr is None:
        return text

    def on(tag):
        e = pr.find(W + tag)
        return e is not None and e.get(W + "val") not in ("0", "false", "none")
    for tag in ("b", "i"):
        if on(tag):
            text = f"<{tag}>{text}</{tag}>"
    align = pr.find(W + "vertAlign")
    if align is not None and align.get(W + "val") in ("superscript", "subscript"):
        tag = "super" if align.get(W + "val") == "superscript" else "sub"
        text = f"<{tag}>{text}</{tag}>"
    return text


def plain(markup: str) -> str:
    """Drop bold and italics, for headings that get their own style."""
    return re.sub(r"</?[bi]>", "", markup)


def _split(paras: list[_Para], out: Manuscript) -> None:
    if not paras:
        raise ManuscriptError("the document has no text")
    start = next((i for i, p in enumerate(paras) if re.match(r"(abstract|summary)\b", p.text, re.I)), None)
    first = next((i for i, p in enumerate(paras) if SECTION.match(p.text)), None)
    if first is None:
        raise ManuscriptError("no section heading found (Introduction, Methods, Results...)")
    if start is None or start > first:
        out.warnings.append("no Abstract heading found before the first section")
        start = first
    front = []
    for p in paras[:start]:
        if m := re.match(r"(?:running|short)\s+(?:title|head)\s*[:.]?\s*(.+)", p.text, re.I):
            out.running_title = m[1].strip()        # printed at the top of each page, not on the title page
        else:
            front.append(p)
    # The authors are the first line with affiliation numbers or a list of names. A title that
    # runs over two lines comes before it.
    names = next((i for i, p in enumerate(front) if i and ("<super>" in p.markup or p.text.count(",") >= 2)), 1)
    if front:
        out.title = " ".join(plain(p.markup).strip() for p in front[:names])
        out.title_text = " ".join(p.text.strip() for p in front[:names])
    if len(front) > names:
        out.authors, out.authors_text = plain(front[names].markup), front[names].text
    # The lines of a correspondence address become one line.
    rest = [plain(p.markup).strip() for p in front[names + 1:]]
    at = next((i for i, line in enumerate(rest) if re.match(r"\W*correspond", line, re.I)), len(rest))
    out.affiliations = rest[:at]
    if rest[at:]:
        head, *lines = rest[at:]
        out.affiliations.append(f"{head.rstrip(': ')}: " + ", ".join(x.rstrip(",") for x in lines) if lines else head)
    abstract = paras[start:first]
    if abstract and not re.fullmatch(r"(abstract|summary)\s*:?", abstract[0].text, re.I):
        abstract[0].markup = re.sub(r"^(<b>)?(abstract|summary)\s*[:.]?\s*", r"\1", abstract[0].markup, flags=re.I)
        out.abstract = [p.markup for p in abstract]
    else:
        out.abstract = [p.markup for p in abstract[1:]]

    section = ""
    for p in paras[first:]:
        if m := SECTION.match(p.text):
            section = m[1].lower()
            out.blocks.append(Block("section", escape(p.text.rstrip(":").capitalize()), p.text))
        elif section in ("references", "bibliography"):
            out.blocks.append(Block("reference", p.markup, p.text))
        elif CAPTIONS.fullmatch(p.text.strip()):
            continue                    # the heading over the legends, which are printed with their figures
        elif p.style.lower().startswith("heading") or (len(p.text) < 130 and p.text[-1] not in ".?!:;,"):
            out.blocks.append(Block("heading", plain(p.markup), p.text))
        else:
            out.blocks.append(Block("text", p.markup, p.text))


def _external_figures(folder: Path | None, ms: Manuscript) -> dict[int, Path]:
    if folder is None:
        return {}
    if not folder.is_dir():
        raise ManuscriptError(f"{folder} is not a folder")
    out: dict[int, Path] = {}
    for f in sorted(folder.iterdir()):
        m = re.match(r"fig(?:ure)?[\s._-]*0*(\d+)(?!\d)", f.stem, re.I)
        if m and f.suffix.lower() in IMAGE_TYPES:
            if int(m[1]) in out:
                raise ManuscriptError(f"two files for Figure {m[1]}: {out[int(m[1])].name} and {f.name}")
            out[int(m[1])] = f
        elif f.suffix.lower() in IMAGE_TYPES:
            ms.warnings.append(f"{f.name} was not used: " + (
                "supplementary figures are not laid out" if f.stem.lower().startswith("supp")
                else "its name does not start with Figure and a number"))
    if not out:
        raise ManuscriptError(f"no figure files in {folder}; name them Figure 1.tif, fig2.png and so on")
    return out


def _trim(image: Image.Image) -> Image.Image:
    """Cut the blank white border, which would otherwise shrink the figure."""
    box = ImageChops.invert(image).getbbox()
    return image.crop(box) if box else image


def _add_figures(legends, external, out: Manuscript) -> None:
    for number, (markup, embedded) in sorted(legends.items()):
        source = external.get(number) or (io.BytesIO(embedded) if embedded else None)
        if source is None:
            raise ManuscriptError(f"no image for Figure {number}; put it in the document or use --figures")
        try:
            image = Image.open(source)
            image.load()
        except OSError as e:
            raise ManuscriptError(f"cannot read the image for Figure {number}") from e
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            page = Image.new("RGB", image.size, "white")
            page.paste(image, mask=image.getchannel("A"))
            image = page
        elif image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        out.figures[number] = Figure(number, markup, _trim(image))
        if number in external:
            out.figures[number].source = external[number].name
        elif external:
            out.warnings.append(f"the folder has no file for Figure {number}, so the copy in the document was used")
    for n in sorted(set(external) - set(legends)):
        out.warnings.append(f"{external[n].name} was not used: the manuscript has no Figure {n} legend")

    # Each figure comes with the first paragraph that cites it after the figure before it. A passing
    # mention of Figure 4 in the Methods does not pull Figures 2 and 3 out of the Results. Two figures
    # cited together go to different paragraphs when a later one cites the second again.
    body = next((i for i, b in enumerate(out.blocks)
                 if b.kind == "section" and b.text.lower().startswith(("references", "bibliography"))), len(out.blocks))
    cites = {i: cited_figures(b.text) for i, b in enumerate(out.blocks[:body]) if b.kind == "text"}
    before: dict[int, list[int]] = {}
    at = -1
    for n in sorted(out.figures):
        later = [i for i, found in cites.items() if n in found and i >= at]
        at = next((i for i in later if i > at), later[0] if later else body)
        if not later:
            out.warnings.append(f"Figure {n} is not cited in the text, so it is placed at the end")
        before.setdefault(at, []).append(n)
    placed: list[Block] = []
    for i, b in enumerate(out.blocks):
        placed += [Block("figure", figure=n) for n in before.get(i, [])]
        placed.append(b)
    placed += [Block("figure", figure=n) for n in before.get(len(out.blocks), [])]
    out.blocks = placed
