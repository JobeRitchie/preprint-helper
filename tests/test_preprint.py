"""The preprint PDF: nothing lost, figures placed after their citation, clear failures."""
import io
import re
import zipfile
from collections import Counter
from xml.sax.saxutils import unescape

import pytest
from helpers import W, make_docx, make_manuscript
from PIL import Image

from preprint_helper.format.cli import main
from preprint_helper.format.reader import cited_figures, read

fitz = pytest.importorskip("fitz")


def squash(text):
    return re.sub(r"[\s­]+", "", text)


@pytest.fixture(scope="module")
def manuscript(tmp_path_factory):
    return make_manuscript(tmp_path_factory.mktemp("docx") / "m.docx", corrected=True)


@pytest.fixture(scope="module")
def pdf(tmp_path_factory, manuscript):
    out = tmp_path_factory.mktemp("pdf") / "out.pdf"
    assert main([str(manuscript), "-o", str(out)]) == 0
    with fitz.open(out) as doc:
        yield doc


def test_reader_structure(manuscript):
    ms = read(manuscript)
    assert ms.title_text.startswith("Lorem ipsum dolor sit amet")
    assert ms.authors_text.startswith("Anna B Lorem") and len(ms.affiliations) == 2
    assert len(ms.abstract) == 1
    assert [b.text for b in ms.blocks if b.kind == "section"] == [
        "INTRODUCTION", "METHODS", "RESULTS", "DISCUSSION", "References"]
    assert sum(b.kind == "heading" for b in ms.blocks) == 5
    assert sum(b.kind == "reference" for b in ms.blocks) == 6
    assert sorted(ms.figures) == [1, 2, 3]


def test_no_character_is_lost(pdf, manuscript):
    """Counts characters, since a paragraph can continue in another column or on another page."""
    ms = read(manuscript)
    marked = [ms.title, ms.authors, *ms.affiliations, *ms.abstract, *(b.markup for b in ms.blocks),
              *(f.legend for f in ms.figures.values())]
    expected = Counter(squash(unescape(re.sub(r"</?(?:b|i|super|sub)>", "", "".join(marked)))).lower())
    running = squash(ms.title_text).lower() * (len(pdf) - 1) + "preprint,notpeerreviewed" * len(pdf)
    running += "preprint" + "abstract" + "".join(str(n + 1) for n in range(len(pdf)))
    printed = Counter(squash("".join(page.get_text() for page in pdf)).lower())
    assert printed == expected + Counter(running)


def test_figures_are_in_order_and_near_their_citation(pdf):
    pages = [p.get_text() for p in pdf]
    shown = [next(i for i, t in enumerate(pages) if f"Figure {n}." in t) for n in range(1, 4)]
    cited = [next(i for i, t in enumerate(pages) if re.search(rf"Fig\.?\s{n}[a-zA-Z]", t)) for n in range(1, 4)]
    assert shown == sorted(shown)
    # Two figures can be cited on one page, and each takes its own page.
    assert all(0 <= s - c <= 2 for s, c in zip(shown, cited))


def test_nothing_runs_off_the_page(pdf):
    for page in pdf:
        for x0, y0, x1, y1, *_ in page.get_text("blocks"):
            assert x0 >= 50 and x1 <= page.rect.width - 50 and y0 >= 20 and y1 <= page.rect.height - 20


def test_metadata_and_outline(pdf):
    assert pdf.metadata["title"].startswith("Lorem ipsum dolor sit amet")
    assert pdf.metadata["author"].startswith("Anna B Lorem1, Carl D Ipsum2,")
    assert [title for _, title, _ in pdf.get_toc() if title.startswith("Figure")] == [f"Figure {n}" for n in range(1, 4)]


BODY = ["A title", "A. Author", "Abstract", "Short.", "Introduction", "We saw it (Fig. 1a)."]


def test_figure_folder(tmp_path, capsys):
    source = make_docx(tmp_path / "m.docx", [*BODY, "Figure 1. A legend."])
    assert main([str(source)]) == 2
    assert "no image for Figure 1" in capsys.readouterr().err
    folder = tmp_path / "figs"
    folder.mkdir()
    Image.new("RGB", (2400, 1200), "navy").save(folder / "Figure 1.png")
    assert main([str(source), "--figures", str(folder), "--page", "a4"]) == 0
    assert "Warning" not in capsys.readouterr().out
    with fitz.open(tmp_path / "m_preprint.pdf") as doc:
        assert sum(len(p.get_images()) for p in doc) == 1
    Image.new("RGB", (10, 10)).save(folder / "fig01.png")
    assert main([str(source), "--figures", str(folder)]) == 2
    assert "two files for Figure 1" in capsys.readouterr().err


def test_low_resolution_is_reported(tmp_path, capsys, manuscript):
    assert main([str(manuscript), "-o", str(tmp_path / "o.pdf")]) == 0
    assert capsys.readouterr().out.count("dpi; use a larger image") == 3


def test_tracked_changes_and_tables_are_reported(tmp_path, capsys):
    cell = "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
    source = make_docx(tmp_path / "m.docx", [
        *BODY[:-1], '<w:r><w:t>Kept.</w:t></w:r><w:del w:id="1" w:author="x"><w:r><w:delText>Gone.</w:delText></w:r></w:del>'])
    with zipfile.ZipFile(source) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["word/document.xml"] = files["word/document.xml"].replace(
        b"</w:body>", f"<w:tbl><w:tr><w:tc>{cell}</w:tc></w:tr></w:tbl></w:body>".encode())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for n, data in files.items():
            z.writestr(n, data)
    source.write_bytes(buffer.getvalue())
    assert W.encode() in files["word/document.xml"]
    assert main([str(source)]) == 0
    printed = capsys.readouterr().out
    assert "tracked changes" in printed and "1 table not supported" in printed
    with fitz.open(tmp_path / "m_preprint.pdf") as doc:
        text = "".join(p.get_text() for p in doc)
    assert "Kept." in text and "Gone." not in text


def test_failures(tmp_path, capsys):
    bad = tmp_path / "bad.docx"
    bad.write_text("no")
    assert main([str(bad)]) == 2
    assert main([str(tmp_path / "missing.docx")]) == 2
    assert main([str(make_docx(tmp_path / "n.docx", ["Only text."]))]) == 2
    source = make_docx(tmp_path / "m.docx", BODY)
    assert main([str(source), "-o", str(source)]) == 2


def test_partial_figure_folder_is_reported(tmp_path, capsys, manuscript):
    Image.new("RGB", (4000, 2000), "navy").save(tmp_path / "Figure 1.tif")
    Image.new("RGB", (4000, 2000), "navy").save(tmp_path / "Supplemental Figure 2.tif")
    assert main([str(manuscript), "-o", str(tmp_path / "o.pdf"), "--figures", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Figure 1: Figure 1.tif" in out and "Figure 2: the document" in out
    assert "no file for Figure 2" in out and "Supplemental Figure 2.tif was not used" in out


@pytest.mark.parametrize("text, figures", [
    ("(Figs. 4A, 5A)", {4, 5}), ("Figs 4B and 5B are", {4, 5}), ("(Figs. 4C-G, 5C-G)", {4, 5}),
    ("(Figs. 3-5).", {3, 4, 5}), ("Fig. 2a-c, n = 12", {2}), ("Figure 1 and in 30 rats", {1}),
])
def test_every_figure_in_a_citation_is_read(text, figures):
    assert cited_figures(text) == figures


def test_each_figure_goes_with_its_own_results(tmp_path):
    """A mention of Figure 3 in the Methods does not bring Figures 2 and 3 forward, and figures cited together are spread out."""
    source = make_docx(tmp_path / "m.docx", [
        "A title", "A. Author", "Abstract", "Short.", "Methods",
        "The design is shown (Fig. 1a).", "Networks were built as before (Fig. 3A).",
        "Results", "The first result (Fig. 2a).", "Both networks agreed (Figs. 2B, 3B).", "The second network (Fig. 3c).",
        "Figure captions", "Figure 1. One.", "Figure 2. Two.", "Figure 3. Three.", "Figure 4. Never cited.",
        "References", "1. A reference."])
    for n in (1, 2, 3, 4):
        Image.new("RGB", (2400, 1200), "navy").save(tmp_path / f"Figure {n}.png")
    ms = read(source, tmp_path)
    order = [b.figure or b.text for b in ms.blocks if b.kind in ("figure", "text")]
    assert order == [1, "The design is shown (Fig. 1a).", "Networks were built as before (Fig. 3A).",
                     2, "The first result (Fig. 2a).", 3, "Both networks agreed (Figs. 2B, 3B).",
                     "The second network (Fig. 3c).", 4]
    assert not any(b.text == "Figure captions" for b in ms.blocks)
    assert "Figure 4 is not cited in the text, so it is placed at the end" in ms.warnings
