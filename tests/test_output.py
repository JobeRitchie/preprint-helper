"""The annotated copy and the command line."""
import hashlib
import zipfile

import pytest
from helpers import W, make_docx, make_manuscript, run, validate

from preprint_helper.check import comments, document
from preprint_helper.check.cli import main
from preprint_helper.check.document import Span, parse_xml, w
from preprint_helper.check.registry import Finding, run_checks

MAY_CHANGE = {"word/document.xml", "word/_rels/document.xml.rels", "[Content_Types].xml"}


def part(path, name):
    with zipfile.ZipFile(path) as z:
        return parse_xml(z.read(name))


def anchored_text(path):
    """{comment id: text between its markers}, read back from the file."""
    out, active = {}, set()
    for e in part(path, "word/document.xml").iter():
        if e.tag == w("commentRangeStart"):
            active.add(e.get(w("id")))
            out[e.get(w("id"))] = ""
        elif e.tag == w("commentRangeEnd"):
            active.discard(e.get(w("id")))
        elif e.tag == w("t"):
            for i in active:
                out[i] += e.text or ""
    return out


def comment_text(path):
    return {c.get(w("id")): "".join(t.text for t in c.iter(w("t")))
            for c in part(path, "word/comments.xml").iter(w("comment"))}


def annotate(path, out, *targets):
    """Comment on each target string."""
    doc = document.load(path)
    found = []
    for target in targets:
        p = next(p for p in doc.paragraphs if target in p.text)
        at = p.text.index(target)
        found.append(Finding("X1", Span(p.index, at, at + len(target)), target))
    comments.write(doc, found, out)
    return out


@pytest.mark.parametrize("corrected", [False, True])
def test_whole_manuscript(tmp_path, corrected):
    source, out = make_manuscript(tmp_path / "in.docx", corrected), tmp_path / "out.docx"
    before = hashlib.sha256(source.read_bytes()).digest()
    doc = document.load(source)
    findings = run_checks(doc)
    expected = {doc.text(f.span) for f in findings}
    comments.write(doc, findings, out)

    assert hashlib.sha256(source.read_bytes()).digest() == before
    assert set(anchored_text(out).values()) == {"".join(x.split("\t")) for x in expected}
    assert anchored_text(out).keys() == comment_text(out).keys()
    assert [p.text for p in document.load(out).paragraphs] == [p.text for p in document.load(source).paragraphs]
    with zipfile.ZipFile(source) as a, zipfile.ZipFile(out) as b:
        assert all(a.read(n) == b.read(n) for n in set(a.namelist()) - MAY_CHANGE)
    validate(out, source)


def test_findings_on_one_anchor_share_a_comment(tmp_path):
    doc = document.load(make_manuscript(tmp_path / "in.docx"))
    comments.write(doc, run_checks(doc), tmp_path / "out.docx")
    assert any("[C2]" in t and "[C3]" in t for t in comment_text(tmp_path / "out.docx").values())


def test_overlapping_and_adjacent_anchors(tmp_path):
    source = make_docx(tmp_path / "m.docx", [run("alpha be") + run("ta gam") + run("ma delta")])
    out = annotate(source, tmp_path / "out.docx", "beta", "beta gamma", "gamma", "a", "delta")
    assert list(anchored_text(out).values()) == ["a", "beta", "beta gamma", "gamma", "delta"]
    validate(out, source)


def test_tracked_insertion(tmp_path):
    ins = f'<w:ins w:id="1" w:author="x" w:date="2026-01-01T00:00:00Z">{run("see Fig. 1a here")}</w:ins>'
    source = make_docx(tmp_path / "m.docx", [run("Text ") + ins + run(" end")])
    out = annotate(source, tmp_path / "out.docx", "Fig. 1a")
    assert anchored_text(out) == {"0": "Fig. 1a"}
    mark = next(part(out, "word/document.xml").iter(w("commentReference")))
    assert not [a for a in mark.iterancestors() if a.tag == w("ins")]
    validate(out, source)


def test_existing_comments_are_kept(tmp_path):
    source = make_docx(tmp_path / "m.docx", ["one two three"])
    first = annotate(source, tmp_path / "first.docx", "one")
    second = annotate(first, tmp_path / "second.docx", "three")
    assert anchored_text(second) == {"0": "one", "1": "three"}
    assert comment_text(second) == {"0": "[X1] one", "1": "[X1] three"}
    validate(second, first)


def test_text_box_is_anchored_from_outside(tmp_path):
    box = f'<w:r><w:pict><w:txbxContent><w:p>{run("boxed words")}</w:p></w:txbxContent></w:pict></w:r>'
    out = annotate(make_docx(tmp_path / "m.docx", [run("Outside ") + box]), tmp_path / "out.docx", "words")
    start = next(part(out, "word/document.xml").iter(w("commentRangeStart")))
    assert not [a for a in start.iterancestors() if a.tag == f"{{{W}}}txbxContent"]


def test_cli(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = make_docx(tmp_path / "m.docx", ["One (Fig. 1b).", "Figure 1. T. (a) One."])
    assert main(["m.docx"]) == 1
    assert "[Fig. 1b]" in capsys.readouterr().out
    assert (tmp_path / "m_checked.docx").exists()
    assert main(["m.docx"]) == 2                                    # will not replace the copy
    assert "--force" in capsys.readouterr().err
    assert main(["m.docx", "--force", "--fail-on", "never"]) == 0
    assert main(["m.docx", "--no-docx", "--disable", "C1,c5"]) == 0
    assert main(["m.docx", "--force", "-o", "m.docx"]) == 2         # never the input
    assert document.load(source).paragraphs[0].text == "One (Fig. 1b)."


def test_config(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_docx(tmp_path / "m.docx", ["One (Fig. 1b).", "Figure 1. T. (a) One."])
    config = tmp_path / "preprint-helper.toml"
    config.write_text('disable = ["C5"]\n[severity]\nC1 = "note"\n', encoding="utf-8")
    assert main(["m.docx", "--no-docx"]) == 0
    assert main(["m.docx", "--no-docx", "--fail-on", "note"]) == 1
    for bad in ('disable = ["C99"]', '[severity]\nC1 = "loud"', "typo = 1", "not toml", "[thresholds]\npanel_margin = 'a'"):
        config.write_text(bad, encoding="utf-8")
        assert main(["m.docx", "--no-docx"]) == 2


def test_unreadable_input(tmp_path, capsys):
    bad = tmp_path / "bad.docx"
    bad.write_text("not a zip")
    assert main([str(bad), "--no-docx"]) == 2
    assert main([str(tmp_path / "missing.docx"), "--no-docx"]) == 2


def test_top_level_command(tmp_path, capsys):
    from preprint_helper.cli import main as top
    source = make_docx(tmp_path / "m.docx", ["Title", "Author", "Introduction", "Nothing wrong here."])
    assert top(["check", str(source)]) == 0
    assert top(["format", str(source)]) == 0
    assert (tmp_path / "m_checked.docx").exists() and (tmp_path / "m_preprint.pdf").exists()
    assert top(["--help"]) == 0
    assert top([]) == 2 and top(["polish"]) == 2


def test_start_mode(tmp_path, monkeypatch, capsys):
    from preprint_helper import start
    monkeypatch.chdir(tmp_path)
    source = make_docx(tmp_path / "my paper.docx", ["Title", "Author", "Introduction", "See Fig. 1a.", "Figure 1. T. (b) B."])
    opened = []
    monkeypatch.setattr(start.os, "startfile", lambda p: opened.append(p.name), raising=False)

    def answer(*replies):
        replies = iter(replies)
        monkeypatch.setattr("builtins.input", lambda _: next(replies))

    def choose(choice):                             # the button pressed in the landing window
        monkeypatch.setattr(start, "ask_choice", lambda: choice)
    answer("x", "1")
    assert start.ask_choice_in_console() == "1"
    out = capsys.readouterr().out
    assert "No AI" in out and "Jobe Ritchie, PhD" in out
    choose("1")
    assert start.main([str(source)]) == 0
    assert start.main([str(source)]) == 0
    assert opened == ["my paper_checked.docx", "my paper_checked_2.docx"]
    folder = tmp_path / "figs"
    folder.mkdir()
    from PIL import Image
    Image.new("RGB", (2400, 1200), "navy").save(folder / "Figure 1.tif")
    folders = iter(["", str(folder)])               # canceled once, then chosen
    monkeypatch.setattr(start, "pick_folder", lambda _: next(folders))
    choose("2")
    answer("1", "1")
    assert start.main([str(source)]) == 0
    assert opened.pop() == "my paper_preprint.pdf"
    assert "Figure 1: Figure 1.tif," in capsys.readouterr().out
    answer("2")
    assert start.main([str(source)]) == 2           # Figure 1 has no image
    assert start.main([str(tmp_path / "paper.txt")]) == 2
    choose("")                                      # the window was closed
    assert start.main([str(source)]) == 2
    assert len(opened) == 2
