"""S1-S3: do the reported p values follow from the reported statistics?"""
from __future__ import annotations

import re
from itertools import combinations

from scipy import stats

from .document import Span
from .registry import Context, Finding, check

_NUM = r"(\d*\.?\d+)"
_F = re.compile(rf"\bF\s*\(\s*{_NUM}\s*,\s*{_NUM}\s*\)\s*=\s*{_NUM}")
_R = re.compile(rf"\br\s*(?:\(\s*(\d+)\s*\)\s*)?=\s*([-−–]?){_NUM}")
_P = re.compile(rf"\bp\s*([=<>])\s*{_NUM}", re.I)
_N = re.compile(r"\bn\s*=\s*(\d+)", re.I)
# A recomputed p value within this factor of the printed one is put down to rounding.
TOLERANCE = 1.5


def _half_step(number: str) -> float:
    return 0.5 * 10 ** -len(number.partition(".")[2])


def agrees(low: float, high: float, op: str, reported: str) -> bool:
    """Compare a recomputed p range with the printed one, allowing for rounding in both."""
    p, half = float(reported), _half_step(reported)
    if op == "<":
        return low <= p * TOLERANCE
    if op == ">":
        return high >= p / TOLERANCE
    if low > p + half:
        return low / (p + half) <= TOLERANCE
    if high < p - half:
        return (p - half) / max(high, 1e-300) <= TOLERANCE
    return True


def _f_range(d1: float, d2: float, f: str) -> tuple[float, float]:
    h = _half_step(f)
    return stats.f.sf(float(f) + h, d1, d2), stats.f.sf(max(float(f) - h, 0), d1, d2)


def _r_p(r: float, n: int) -> float:
    r = min(abs(r), 0.999999)
    return 2 * stats.t.sf(r * ((n - 2) / (1 - r * r)) ** 0.5, n - 2)


def _r_range(r: str, n: int) -> tuple[float, float]:
    h = _half_step(r)
    return _r_p(float(r) + h, n), _r_p(max(float(r) - h, 0), n)


def _fmt(p: float) -> str:
    return "< 0.0001" if p < 0.0001 else f"= {p:.2g}"


def _printed(p: re.Match) -> str:
    return p[2] if p[1] == "=" else f"{p[1]} {p[2]}"


def _parentheses(text: str):
    """Outermost parentheses, so that F(1,22) stays inside the one that reports it."""
    depth, start = 0, 0
    for i, c in enumerate(text):
        if c == "(":
            if not depth:
                start = i
            depth += 1
        elif c == ")" and depth:
            depth -= 1
            if not depth:
                yield start, i + 1


def _results(ctx: Context, pattern: re.Pattern) -> list[tuple[re.Match, re.Match, int, int, int]]:
    """Each statistic with the p value that follows it, before the next statistic."""
    out = []
    for para in ctx.figures.body:
        text = ctx.doc.paragraphs[para].text
        for lo, hi in _parentheses(text):
            found = list(pattern.finditer(text, lo, hi))
            for m, following in zip(found, found[1:] + [None]):
                if p := _P.search(text, m.end(), following.start() if following else hi):
                    out.append((m, p, para, lo, hi))
    return out


def _sample_size(ctx: Context, para: int, lo: int, hi: int) -> tuple[int, str] | None:
    """n from the same parenthesis, or the only n in the cited legend. Never a guess."""
    text = ctx.doc.paragraphs[para].text
    if here := set(_N.findall(text, lo, hi)):
        return (int(here.pop()), "") if len(here) == 1 else None
    figs = ctx.figures
    cited = {r.figure or figs.modal_figure(para) for r in figs.in_para(para) if lo <= r.span.start < hi}
    sizes = {(n, f) for f in cited if f in figs.legends for n in _N.findall(figs.legends[f].text)}
    if len({n for n, _ in sizes}) != 1:
        return None
    n, figure = min(sizes)
    return int(n), f" (from the Figure {figure} legend)"


@check("S1", "Correlation and p value disagree", "warning")
def correlation(ctx: Context) -> list[Finding]:
    out = []
    for m, p, para, lo, hi in _results(ctx, _R):
        size = (int(m[1]) + 2, "") if m[1] else _sample_size(ctx, para, lo, hi)
        if not size or size[0] < 4 or float(m[3]) > 1:
            continue
        n, source = size
        if agrees(*_r_range(m[3], n), p[1], p[2]):
            continue
        msg = f"r = {m[3]} with n = {n}{source} gives p {_fmt(_r_p(float(m[3]), n))}, not {_printed(p)}."
        as_r = _r_p(float(m[3]) ** 0.5, n)
        if not m[2] and agrees(as_r, as_r, p[1], p[2]):
            msg += f" If {m[3]} is R² rather than r, the p value is about right."
        out.append(Finding("S1", Span(para, m.start(), p.end()), msg))
    return out


def _swapped_pairs(ctx: Context):
    """Pairs of F tests whose p values only work if their degrees of freedom are exchanged."""
    for a, b in combinations(_results(ctx, _F), 2):
        if a[2:] != b[2:]:
            continue
        (ma, pa, *_), (mb, pb, *_) = a, b
        da, db = (float(ma[1]), float(ma[2])), (float(mb[1]), float(mb[2]))
        if da == db:
            continue
        printed = agrees(*_f_range(*da, ma[3]), pa[1], pa[2]) and agrees(*_f_range(*db, mb[3]), pb[1], pb[2])
        swapped = agrees(*_f_range(*db, ma[3]), pa[1], pa[2]) and agrees(*_f_range(*da, mb[3]), pb[1], pb[2])
        if da == db[::-1] or (swapped and not printed):
            yield a, b


@check("S2", "F statistic and p value disagree", "warning")
def f_test(ctx: Context) -> list[Finding]:
    explained = set()
    if ctx.enabled("S3"):
        explained = {(x[2], x[0].start()) for pair in _swapped_pairs(ctx) for x in pair}
    out = []
    for m, p, para, *_ in _results(ctx, _F):
        d1, d2 = float(m[1]), float(m[2])
        if (para, m.start()) in explained or agrees(*_f_range(d1, d2, m[3]), p[1], p[2]):
            continue
        out.append(Finding("S2", Span(para, m.start(), p.end()),
                           f"F({m[1]},{m[2]}) = {m[3]} gives p {_fmt(stats.f.sf(float(m[3]), d1, d2))}, "
                           f"not {_printed(p)}."))
    return out


@check("S3", "Degrees of freedom are swapped", "warning")
def swapped_df(ctx: Context) -> list[Finding]:
    out = []
    for (ma, _, para, *_), (mb, pb, *_) in _swapped_pairs(ctx):
        out.append(Finding("S3", Span(para, ma.start(), pb.end()),
                           "The degrees of freedom of these two effects look swapped with each other.",
                           f"F({mb[1]},{mb[2]}) = {ma[3]} and F({ma[1]},{ma[2]}) = {mb[3]}"))
    return out
