"""C1-C9: figure numbers, panel letters and citation style."""
from __future__ import annotations

from collections import Counter

from .claims import OVERVIEW, sentence_at
from .document import Span
from .figures import compact
from .registry import Context, Finding, check
from .resolve import label


@check("C1", "Cited panel is not defined in the legend")
def undefined_panel(ctx: Context) -> list[Finding]:
    figs, out = ctx.figures, []
    moved = {id(r) for r, *_ in ctx.resolution.wrong_figure}
    has_main = any(not f.startswith("S") for f in figs.legends)
    for r in figs.refs:
        if not r.figure or id(r) in moved:
            continue
        legend = figs.legends.get(r.figure)
        if legend is None:
            if not r.supplementary and has_main:
                out.append(Finding("C1", r.span, f"There is no legend for Figure {r.figure} in this file."))
            continue
        missing = [p for p in r.panels if p not in legend.panels]
        if missing and legend.panels:
            out.append(Finding("C1", r.span, f"The Figure {r.figure} legend does not define panel {compact(missing)}. "
                                             f"It defines {compact(legend.panels)}."))
    return out


@check("C2", "Legend defines a panel letter twice")
def duplicate_letter(ctx: Context) -> list[Finding]:
    out = []
    for legend in ctx.figures.legends.values():
        for m in legend.markers:
            if not m.duplicate:
                continue
            msg = f"The Figure {legend.figure} legend defines ({compact(m.letters)}) twice."
            fix = f"({compact(m.effective)})" if m.effective != m.letters else ""
            if not fix:
                msg += " Reletter one of them, or make the first a range if it introduces several panels."
            out.append(Finding("C2", m.span, msg, fix))
    return out


@check("C3", "Legend letters are out of sequence")
def letter_sequence(ctx: Context) -> list[Finding]:
    out = []
    for legend in ctx.figures.legends.values():
        if m := legend.restart:
            changed = [x for x in legend.markers if x.effective != x.letters]
            old = compact(c for x in changed for c in x.letters)
            new = {c for x in changed for c in x.effective}
            msg = f"The Figure {legend.figure} lettering restarts here: ({old}) should probably be ({compact(new)})."
            cited = {p for r in ctx.figures.refs if r.figure == legend.figure for p in r.panels}
            if cited & new:
                msg += f" The text already cites {legend.figure}{compact(cited & new)}."
            out.append(Finding("C3", m.span, msg))
        for m, skipped in legend.gaps:
            out.append(Finding("C3", m.span, f"The Figure {legend.figure} legend skips panel {compact(skipped)}."))
    return out


@check("C4", "Figure number does not fit the surrounding text")
def wrong_figure(ctx: Context) -> list[Finding]:
    out = []
    for r, figure, panels in ctx.resolution.wrong_figure:
        where = "the neighboring citations are to" if r.supplementary else "the rest of this paragraph is about"
        out.append(Finding("C4", r.span, f"This cites Figure {r.figure}, but {where} Figure {figure}.",
                           label(figure, panels) if panels else ""))
    return out


@check("C5", "Panel is never cited")
def uncited_panel(ctx: Context) -> list[Finding]:
    # A panel that another finding already suggests citing counts as cited.
    out = []
    for figure, legend in ctx.figures.legends.items():
        printed = [r for r in ctx.figures.refs if r.figure == figure]
        cited = ctx.resolution.cited.get(figure, set()) | {p for r in printed for p in r.panels}
        if not printed and not cited:
            end = min(len(ctx.doc.paragraphs[legend.para].text), len(f"Figure {figure}"))
            out.append(Finding("C5", Span(legend.para, 0, end), f"Figure {figure} is never cited in the text."))
            continue
        for letter, text in legend.panels.items():
            if letter not in cited:
                kind = " (an overview panel)" if OVERVIEW.match(text) else ""
                out.append(Finding("C5", legend.marker_for(letter).span,
                                   f"Panel {figure}{letter}{kind} is never cited in the text."))
    return out


@check("C6", "Figures first cited out of order")
def citation_order(ctx: Context) -> list[Finding]:
    moved = {id(r) for r, *_ in ctx.resolution.wrong_figure}
    out = []
    for supp in (False, True):
        first = {}
        for r in ctx.figures.refs:
            if r.figure and r.supplementary == supp and id(r) not in moved:
                first.setdefault(int(r.figure.lstrip("S")), r)
        order = list(first)
        for i, n in enumerate(order):
            if later := [x for x in order[i + 1:] if x < n]:
                s = "S" if supp else ""
                names = ", ".join(f"{s}{x}" for x in sorted(later))
                out.append(Finding("C6", first[n].span, f"Figure {s}{n} is first cited before Figure {names}."))
    return out


@check("C7", "Figure number is missing")
def missing_number(ctx: Context) -> list[Finding]:
    return [Finding("C7", r.span, "This citation has panel letters but no figure number.",
                    label(figure, r.panels) if figure else "")
            for r, figure in ctx.resolution.no_number]


@check("C8", "Inconsistent citation style")
def style(ctx: Context) -> list[Finding]:
    figs, out = ctx.figures, []
    short, full = [], []
    for r in figs.refs:
        text = ctx.doc.paragraphs[r.span.para].text
        # "Figure 1 shows" is conventional at the start of a sentence, whatever the style elsewhere.
        if not r.continuation and sentence_at(text, r.span.start)[0] != r.span.start:
            (short if r.word.lower() in ("fig", "figs") else full).append(r)
    dots = Counter(r.dot for r in short)
    mostly_dotted = dots[True] >= dots[False]
    minority, usual = (full, "Fig.") if len(full) <= len(short) else (short, "Figure")
    wrong_dot = {id(r) for r in short if r.dot != mostly_dotted}
    wrong_word = {id(r) for r in minority} if short and full else set()
    for r in figs.refs:
        problems = []
        if id(r) in wrong_dot:
            problems.append(f"has {'no' if mostly_dotted else 'a'} period after \"Fig\"")
        if id(r) in wrong_word:
            problems.append(f'uses "{r.word}" where most citations use "{usual}"')
        legend = figs.legends.get(r.figure or "")
        upper = legend.uppercase if legend else False
        if any(c.isupper() != upper for c in r.raw_panels if c.isalpha()):
            problems.append(f"has a {'lowercase' if upper else 'capital'} panel letter")
        if problems:
            out.append(Finding("C8", r.span, f"Style: this citation {' and '.join(problems)}, unlike the rest."))
    return out


@check("C9", "Figure legends are not in this file", "note")
def legends_elsewhere(ctx: Context) -> list[Finding]:
    figs, out = ctx.figures, []
    for supp in (False, True):
        if not supp and any(not f.startswith("S") for f in figs.legends):
            continue        # C1 reports a single missing main figure
        refs = [r for r in figs.refs if r.figure and r.supplementary == supp]
        missing = sorted({r.figure for r in refs} - set(figs.legends), key=lambda f: int(f.lstrip("S")))
        if missing:
            first = next(r for r in refs if r.figure in missing)
            out.append(Finding("C9", first.span, f"This file has no legend for Figure{'s' * (len(missing) > 1)} {', '.join(missing)}, so "
                                                 "the panels cited there were not checked."))
    return out
