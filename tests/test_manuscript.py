"""Every seeded error in the filler manuscript is found, and nothing else."""
from helpers import check, make_manuscript

FOUND = [
    ("C1", "Fig. 1e", ""),              # the legend stops at (d)
    ("C11", "Ispm1", ""),               # Ipsm1 everywhere else
    ("S2", "F(1,20) = 1.00, p = 0.001", ""),
    ("C5", "(b)", ""),                  # 1b is never cited, since its citation says 1e
    ("C2", "(a)", "(c)"),               # the second (a) in the legend of Figure 2
    ("C3", "(a)", ""),
    ("C8", "Fig 3a", ""),               # no period
    ("C9", "Fig. S1a", ""),
    ("C10", "5. Dolor C, Amet D. Adipiscing elit sed do eiusmod. Ipsum Rev. 2020;4:22-31.", ""),
]


def test_seeded_errors_are_found(tmp_path):
    assert check(make_manuscript(tmp_path / "m.docx")) == FOUND


def test_corrected_manuscript_is_clean(tmp_path):
    # The supplementary legends are in another file, which is a note and not an error.
    assert check(make_manuscript(tmp_path / "m.docx", corrected=True)) == [("C9", "Fig. S1a", "")]
