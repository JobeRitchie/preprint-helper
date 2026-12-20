"""P1-P2: does the cited panel show what the sentence claims?"""
from __future__ import annotations

from .claims import panel_text
from .registry import Context, Finding, check
from .resolve import label


def _describe(ctx: Context, figure: str, panels, limit: int = 70) -> str:
    texts = ctx.figures.legends[figure].panels
    parts = []
    for p in panels:
        t = " ".join(panel_text(texts[p]).split()).removesuffix(" and").rstrip(" .,;")
        if len(t) > limit:
            t = t[:limit].rsplit(" ", 1)[0] + "..."
        parts.append(f'{figure}{p} is "{t}"')
    return "; ".join(parts)


@check("P1", "Another panel fits the claim better", "review")
def wrong_panel(ctx: Context) -> list[Finding]:
    out = []
    for r, panels in ctx.resolution.wrong_panel:
        old = [p for p in r.panels if p not in panels]
        new = [p for p in panels if p not in r.panels]
        out.append(Finding("P1", r.span, f"The sentence fits another panel better: {_describe(ctx, r.figure, old)}, "
                                         f"but {_describe(ctx, r.figure, new)}.", label(r.figure, panels)))
    return out


@check("P2", "Result is reported without a figure citation", "review")
def uncited_result(ctx: Context) -> list[Finding]:
    return [Finding("P2", u.span, "This result cites no figure, and no citation covers a panel that matches it: "
                                  f"{_describe(ctx, u.figure, u.panel)}.", f"add {label(u.figure, u.panel)}")
            for u in ctx.resolution.uncited]
