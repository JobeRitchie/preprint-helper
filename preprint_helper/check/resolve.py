"""Work out what each citation most likely meant.

The panel checks share this step. One wrong citation distorts the evidence for its
neighbors (if 2b should be 2c, then the existing 2c is probably wrong too), so all
citations of a figure are reassigned together rather than one at a time.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations

from .claims import claim_for, content_words, enclosing_parenthesis, scorer_for
from .document import Span
from .figures import Reference, compact

# A clause as thin as "However, in the cortex (Fig. 3i)" says too little to score.
MIN_CLAIM_WORDS = 3
_STATS = re.compile(r"ANOVA|\b[FtrR]\s*(?:\([\d., ]+\))?\s*=|\beffects?\b|\btest\b")
_P_VALUE = re.compile(r"\bp\s*[=<>≤≥]", re.I)
_OMNIBUS = re.compile(r"ANOVA|\bF\s*\(|\beffects?\b")


@dataclass
class UncitedResult:
    span: Span
    figure: str
    panel: str


@dataclass
class Resolution:
    wrong_figure: list[tuple[Reference, str, list[str]]] = field(default_factory=list)
    no_number: list[tuple[Reference, str | None]] = field(default_factory=list)
    wrong_panel: list[tuple[Reference, list[str]]] = field(default_factory=list)
    uncited: list[UncitedResult] = field(default_factory=list)
    cited: dict[str, set[str]] = field(default_factory=dict)


def label(figure: str, panels) -> str:
    return f"Fig. {figure}{compact(panels)}"


def resolve(ctx) -> Resolution:
    figs, out = ctx.figures, Resolution()
    meant: dict[int, tuple[str, set[str]]] = {
        id(r): (r.figure, set(r.panels)) for r in figs.refs if r.figure}

    if ctx.enabled("C7"):
        for r in figs.refs:
            if r.figure is None:
                figure = figs.modal_figure(r.span.para)
                out.no_number.append((r, figure))
                if figure:
                    meant[id(r)] = (figure, set(r.panels))

    outliers = _wrong_figures(ctx) if ctx.enabled("C4") else []
    for r, figure in outliers:
        others = set().union(*(p for f, p in meant.values() if f == figure))
        panels = _best_panels(ctx, r, figure, others)
        out.wrong_figure.append((r, figure, panels))
        meant[id(r)] = (figure, set(panels))

    if ctx.enabled("P1"):
        skip = {id(r) for r, _ in outliers}
        for figure in figs.legends:
            refs = [r for r in figs.refs if r.figure == figure and r.panels and id(r) not in skip]
            for r, panels in _reassign(ctx, figure, refs):
                out.wrong_panel.append((r, panels))
                meant[id(r)] = (figure, set(panels))

    for figure, panels in meant.values():
        legend = figs.legends.get(figure)
        out.cited.setdefault(figure, set()).update(panels or (legend.panels if legend else ()))
    if ctx.enabled("P2"):
        _uncited_results(ctx, out)
    return out


def _wrong_figures(ctx) -> list[tuple[Reference, str]]:
    figs, out = ctx.figures, []
    for para in {r.span.para: None for r in figs.refs}:
        refs = [r for r in figs.in_para(para) if r.figure and not r.supplementary]
        modal = figs.modal_figure(para)
        if modal not in figs.legends or sum(r.figure == modal for r in refs) < 2:
            continue
        for i, r in enumerate(refs):
            legend = figs.legends.get(r.figure)
            near = refs[max(i - 1, 0):i] + refs[i + 1:i + 2]
            if (r.figure != modal and legend and legend.para > figs.legends[modal].para
                    and all(x.figure != r.figure for x in near)):
                out.append((r, modal))
    # "S2a ... S3b-c ... S2d": the odd one fills the gap its neighbors leave.
    supp = [r for r in figs.refs if r.supplementary and r.panels]
    for before, r, after in zip(supp, supp[1:], supp[2:]):
        if before.figure == after.figure != r.figure:
            gap = [chr(c) for c in range(ord(max(before.panels)) + 1, ord(min(after.panels)))]
            if gap == r.panels:
                out.append((r, before.figure))
    return out


def _best_panels(ctx, ref: Reference, figure: str, taken: set[str]) -> list[str]:
    legend = ctx.figures.legends.get(figure)
    if legend is None or not ref.panels:
        return ref.panels
    claim, sentence = claim_for(ctx.doc, ref.span)
    if len(content_words(claim, ctx.synonyms)) < MIN_CLAIM_WORDS:
        return ref.panels if set(ref.panels) <= set(legend.panels) else []
    scores = scorer_for(ctx.figures, figure, ctx.synonyms).scores(claim, sentence)
    ranked = sorted((k for k in scores if scores[k] > 0), key=lambda k: (k in taken, -scores[k]))
    return sorted(ranked[:len(ref.panels)])


def _reassign(ctx, figure: str, refs: list[Reference]) -> list[tuple[Reference, list[str]]]:
    """Find the panel assignment that best fits every claim made about one figure.

    Moving a citation costs `panel_margin`, and moving it to a panel that another
    citation already covers costs `reused_panel_margin` more. Pairs of moves are tried
    so that two citations can trade places.
    """
    cfg = ctx.config
    known = set(ctx.figures.legends[figure].panels)
    scorer = scorer_for(ctx.figures, figure, ctx.synonyms)
    used, fixed = [], []
    for r in refs:
        claim, sentence = claim_for(ctx.doc, r.span)
        if set(r.panels) <= known and len(content_words(claim, ctx.synonyms)) >= MIN_CLAIM_WORDS:
            used.append((r, scorer.scores(claim, sentence)))
        else:
            fixed.append(set(r.panels))
    original = [frozenset(r.panels) for r, _ in used]

    def value(assigned) -> float:
        total = 0.0
        for i, ((_, s), panels, was) in enumerate(zip(used, assigned, original)):
            total += sum(s.get(k, 0.0) for k in panels)
            for k in panels - was:
                reused = any(k in p for p in fixed) or any(k in p for j, p in enumerate(assigned) if j != i)
                total -= cfg.panel_margin + cfg.reused_panel_margin * reused
        return total

    current = list(original)
    while True:
        moves = [(i, panels - {old} | {new})
                 for i, panels in enumerate(current) for old in panels if old not in scorer.overview
                 for new, s in used[i][1].items() if new not in panels and s > used[i][1].get(old, 0.0)]
        best, winner = value(current) + 1e-9, None
        for step in [(m,) for m in moves] + [p for p in combinations(moves, 2) if p[0][0] != p[1][0]]:
            trial = list(current)
            for i, panels in step:
                trial[i] = panels
            if (v := value(trial)) > best:
                best, winner = v, trial
        if winner is None:
            break
        current = winner
    return [(r, sorted(now)) for (r, _), now, was in zip(used, current, original) if now != was]


def _uncited_results(ctx, out: Resolution) -> None:
    """A statistic in parentheses, with no figure, that matches a panel nobody cites."""
    figs = ctx.figures
    for para in figs.body:
        figure = figs.modal_figure(para)
        if figure not in figs.legends:
            continue
        text = ctx.doc.paragraphs[para].text
        scorer = scorer_for(figs, figure, ctx.synonyms)
        pos = 0
        while (pos := text.find("(", pos)) >= 0:
            start, end = enclosing_parenthesis(text, pos) or (pos, pos + 1)
            pos = end
            inside = text[start:end]
            if not (_STATS.search(inside) and _P_VALUE.search(inside)):
                continue
            # Post-hoc tests follow up a result whose figure was already cited.
            if re.search(r"post.?hoc", inside, re.I) and not _OMNIBUS.search(inside):
                continue
            if any(start <= r.span.start < end for r in figs.in_para(para)):
                continue
            span = Span(para, start, end)
            scores = scorer.scores(*claim_for(ctx.doc, span))
            free = {k: s for k, s in scores.items() if k not in out.cited.get(figure, ())}
            panel = max(free, key=free.get, default=None)
            if panel and free[panel] >= ctx.config.uncited_result_score:
                out.uncited.append(UncitedResult(span, figure, panel))
                out.cited.setdefault(figure, set()).add(panel)
