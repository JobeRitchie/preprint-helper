# Preprint Helper

Checks a Word manuscript for figure-reference errors and lays it out as a two-column
preprint PDF.

**No AI. Nothing leaves your computer.** It reads your `.docx` and writes new files next to
it. Your original file is never changed.

Created by Jobe Ritchie, PhD.

## Setup

You need Python 3.11 or newer. Download this folder. On Windows, the first start offers to
install the packages for you. Anywhere else, open a terminal in the folder and run this once:

```
pip install -e .
```

## Starting it on Windows

Double-click `Preprint Helper.bat`, or drop a `.docx` on it. Pick one of two buttons:

- **Check for errors** writes `paper_checked.docx`, a copy with a Word comment on each
  problem. A second check writes `paper_checked_2.docx` rather than replace the first.
- **Make the preprint PDF** asks for the folder that holds your figure files, then writes
  `paper_preprint.pdf`.

The result opens when it is done. To start it from the Desktop, make a shortcut to the
file instead of moving it.

The rest of this page covers the same two tools on the command line, which also works on
Mac and Linux.

## Checking a manuscript

Reads a manuscript `.docx`, finds figure-reference and consistency errors, and writes a
copy with a Word comment on each one. The input file is never modified, and nothing is
corrected for you.

```
preprint-helper check paper.docx
```

This prints a report and writes `paper_checked.docx`. If that file exists, the tool stops
rather than overwrite it, since it may hold your replies. Use `--force` to replace it.

| option | effect |
|---|---|
| `-o FILE` | write the copy somewhere else |
| `--no-docx` | print the report only |
| `--disable C8,C11` | skip checks |
| `--fail-on warning` | lowest severity that gives exit code 1 (default `error`) |
| `--list-checks` | list every check |

Exit codes: 0 for nothing at or above `--fail-on`, 1 for findings, 2 if it could not run.

## Reading the report

- **Errors** (C1-C8, C10, C11) are mechanical: missing or repeated panel letters, wrong
  figure numbers, duplicate references, names spelled several ways.
- **Warnings** (S1-S3) are p values that do not follow from the printed statistic.
- **Review** (P1, P2) compares the wording of each claim with the legend text of every
  panel. Look at the figure before accepting these. The tool never reads the images.
- **Notes** (C9) say what could not be checked.

## Settings

Put `preprint-helper.toml` in the folder you run from, or pass `--config FILE`.

```toml
disable = ["C8"]
fail_on = "warning"

[severity]
C11 = "note"

[synonyms]              # words that mean the same in your text and legends
licking = "consumption"

[thresholds]
panel_margin = 0.09     # raise for fewer P1 findings, lower for more
```

## Limits

- The P1 and P2 thresholds were tuned on one manuscript, the same one the tests use.
  Expect a different rate of false alarms on other papers.
- Panels must be marked `(a)` or `(A)` in a legend that starts `Figure 1.` or `Fig. 1:`
  and is a single paragraph.
- Footnotes, headers and text inside images are not read.

## Making the preprint

Once the manuscript is corrected, lay it out as a two-column PDF:

```
preprint-helper format paper.docx
```

This writes `paper_preprint.pdf`, replacing any earlier one. Word shrinks the images it
stores, so point the tool at the original files, named `Figure 1.tif`, `fig2.png` and so on:

```
preprint-helper format paper.docx --figures figures
```

Use `--page a4` for A4. Words are not hyphenated, so a line next to a long construct name or web
address may stop short of the margin.

The output lists the source and resolution of every figure. Any figure missing from the
folder comes from the document, with a warning. Supplementary figures are not laid out.

It expects the title, authors, affiliations and abstract in that order, then the usual
section headings, with each image just before its `Figure 1.` legend. A short line with no
final period is treated as a subheading. Tables, equations and footnotes are not laid out,
and the tool warns when it finds them. It also warns about figures that print below 300 dpi.

## Tests

```
pip install -e .[test]
pytest
```

The tests build their own manuscript from filler text.

## License

MIT. See `LICENSE`. `tests/vendor/docx_skill` is the validator from Anthropic's docx skill,
under its own `LICENSE.txt`.
