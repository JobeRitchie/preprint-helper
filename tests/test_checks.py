"""Parsing and checks on small documents."""
import pytest
from helpers import check, make_docx, run

from preprint_helper.check import document
from preprint_helper.check.checks_stats import agrees
from preprint_helper.check.figures import compact, expand, find_references

LEGEND = "Figure 1. Title. (a) Experimental timeline. (b) Body weight. (c) Water intake."


@pytest.fixture
def docx(tmp_path):
    return lambda *paragraphs: make_docx(tmp_path / "m.docx", paragraphs)


def refs(text):
    return [(r.figure, "".join(r.panels)) for r in find_references(text, 0)]


@pytest.mark.parametrize("text, expected", [
    ("(Fig. 1a)", [("1", "a")]),
    ("(Fig 3c; t-test)", [("3", "c")]),
    ("Figure 2b shows", [("2", "b")]),
    ("(Fig. 1b-c; t-test)", [("1", "bc")]),
    ("(Fig. 1b–d)", [("1", "bcd")]),
    ("(Fig. S2a)", [("S2", "a")]),
    ("(Supplementary Fig. 2a)", [("S2", "a")]),
    ("(Fig. f-g; total)", [(None, "fg")]),
    ("(Fig. 4d, g; ANOVA)", [("4", "dg")]),
    ("(Fig. 2b, S1a-t)", [("2", "b"), ("S1", "abcdefghijklmnopqrst")]),
    ("(Figs. 1a and 2b)", [("1", "a"), ("2", "b")]),
    ("(Fig. 12)", [("12", "")]),
    # Text after a citation is not a panel letter.
    ("(Fig. 1b, n = 5)", [("1", "b")]),
    ("(Fig. 1b, t(6.13) = 2.53)", [("1", "b")]),
    ("(Fig. 1b, p < 0.05)", [("1", "b")]),
    ("(Fig. 1b, t-test)", [("1", "b")]),
    ("(Fig. 1; 2-way ANOVA)", [("1", "")]),
    ("Fig. 2 and the rest", [("2", "")]),
    ("Fig. 2 a mouse", [("2", "")]),
    ("we configure 2 cages", []),
])
def test_find_references(text, expected):
    assert refs(text) == expected


def test_panel_lists():
    assert expand("b-d") == ["b", "c", "d"]
    assert expand("d, g") == ["d", "g"]
    assert compact("gdef") == "d-g"
    assert compact("dg") == "d, g"


def test_accepted_changes_view(docx):
    move = '<w:moveFrom w:id="3" w:author="x"><w:r><w:t>moved away</w:t></w:r></w:moveFrom>'
    path = docx(run("Keep ") + f'<w:ins w:id="1" w:author="x">{run("new ")}</w:ins>'
                '<w:del w:id="2" w:author="x"><w:r><w:delText>old </w:delText></w:r></w:del>' + move + run("end"),
                f'<w:p><w:pPr><w:rPr><w:del w:id="4" w:author="x"/></w:rPr></w:pPr>{run("joined ")}</w:p>',
                "up")
    assert [p.text for p in document.load(path).paragraphs] == ["Keep new end", "joined up"]


def test_reference_split_across_runs(docx):
    path = docx(run("Weight rose (Fi") + run("g. 1") + run("d)."), LEGEND)
    assert check(path, {"C1"}) == [("C1", "Fig. 1d", "")]


def test_undefined_figure(docx):
    assert check(docx("As shown (Fig. 7a).", LEGEND), {"C1"}) == [("C1", "Fig. 7a", "")]


def test_legend_gap(docx):
    assert check(docx("Text (Fig. 1a-d).", "Figure 1: T. (a) One. (b) Two. (d) Four."), {"C2", "C3"}) == [
        ("C3", "(d)", "")]


def test_range_heading_is_not_a_duplicate(docx):
    legend = "Figure 1. T. (a-b) Correlation of weight with (a) age and (b) length."
    assert check(docx("Text (Fig. 1a-b).", legend), {"C1", "C2", "C3", "C5"}) == []


def test_uncited_panel_and_figure(docx):
    path = docx("Weight rose (Fig. 1a-b).", LEGEND, "Figure 2. T. (a) One.")
    assert check(path, {"C5"}) == [("C5", "(c)", ""), ("C5", "Figure 2", "")]


def test_whole_figure_citation_covers_all_panels(docx):
    assert check(docx("Weight rose (Fig. 1).", LEGEND), {"C5"}) == []


def test_figures_out_of_order(docx):
    path = docx("First (Fig. 2).", "Then (Fig. 1).", LEGEND, "Figure 2. T.")
    assert check(path, {"C6"}) == [("C6", "Fig. 2", "")]


def test_capital_panels_match_a_capital_legend(docx):
    path = docx("One (Fig. 1A). Two (Fig. 1b).", "Figure 1. T. (A) One. (B) Two.")
    assert check(path, {"C8"}) == [("C8", "Fig. 1b", "")]


def test_figure_at_sentence_start_is_not_mixed_style(docx):
    path = docx("One (Fig. 1a). Two (Fig. 1b). Figure 1 shows this. It did, as in Figure 1c.", LEGEND)
    assert check(path, {"C8"}) == [("C8", "Figure 1c", "")]


def test_references_to_other_papers_are_ignored_in_reference_list(docx):
    path = docx("Text (Fig. 1).", "References", "1. Smith, J. See Fig. 9a. J. Test 1, 2–3 (2001).", LEGEND)
    assert check(path, {"C1"}) == []


def test_same_authors_and_title_in_parts_are_different_papers(docx):
    path = docx("References", "1. Smith, J. Atlas of the brain, part I. J. Test 1, 20–30 (2001).",
                "2. Smith, J. Atlas of the brain, part II. J. Test 2, 50–60 (2001).")
    assert check(path, {"C10"}) == []


def test_ordinary_words_are_not_name_variants(docx):
    assert check(docx("The DID test. They did it. Two ANOVAs, ANOVAS. Male and male."), {"C11"}) == []


@pytest.mark.parametrize("text, expected", [
    ("(r = 0.21, p = 0.054, n = 20)", ["r = 0.21, p = 0.054"]),
    ("(r(18) = 0.21, p = 0.37)", []),
    ("(r = 0.21, p = 0.054)", []),          # no n anywhere: skipped, not guessed
    ("(F(1,22) = 7.30, p = 0.01)", []),
    ("(F(1,22) = 7.30, p < 0.001)", ["F(1,22) = 7.30, p < 0.001"]),
    ("(F(1,22) = 7.30, p > 0.05)", ["F(1,22) = 7.30, p > 0.05"]),
])
def test_p_values(docx, text, expected):
    assert [f[1] for f in check(docx(f"It changed {text}."), {"S1", "S2", "S3"})] == expected


def test_rounding_is_allowed():
    assert agrees(0.0246, 0.0246, "=", "0.03")
    assert not agrees(0.37, 0.37, "=", "0.054")


def test_disabled_check_is_not_used_as_evidence(docx):
    path = docx("One (Fig. a-b) and two (Fig. 1c).", LEGEND)
    assert check(path, {"C5", "C7"}) == [("C7", "Fig. a-b", "Fig. 1a-b")]
    assert check(path, {"C5", "C7"}, disabled={"C7"}) == [("C5", "(a)", ""), ("C5", "(b)", "")]
