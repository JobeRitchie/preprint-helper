"""Plain-text summary, grouped by severity."""
from __future__ import annotations

import textwrap

from .document import Document
from .registry import SEVERITIES, Finding

HEADINGS = {
    "error": "ERRORS",
    "warning": "WARNINGS: check the numbers",
    "review": "REVIEW: compare with the figure",
    "note": "NOTES",
}


def _context(doc: Document, f: Finding, before: int = 45, limit: int = 60) -> str:
    text = doc.paragraphs[f.span.para].text
    start = max(0, f.span.start - before)
    if start:
        start = text.find(" ", start, f.span.start) + 1 or f.span.start
    anchor = doc.text(f.span)
    if len(anchor) > limit:
        anchor = anchor[:limit].rsplit(" ", 1)[0] + "..."
    return " ".join(f"{'...' if start else ''}{text[start:f.span.start]}[{anchor}]".split())


def render(doc: Document, findings: list[Finding]) -> str:
    if not findings:
        return "No problems found."
    lines = []
    for severity in SEVERITIES:
        group = [f for f in findings if f.severity == severity]
        if not group:
            continue
        lines += [f"{HEADINGS[severity]} ({len(group)})", ""]
        for f in group:
            body = f.message + (f" Suggested: {f.suggestion}" if f.suggestion else "")
            lines.append(f"  {f.check:<4}{_context(doc, f)}")
            lines += textwrap.wrap(body, 94, initial_indent=" " * 6, subsequent_indent=" " * 6)
        lines.append("")
    counts = ", ".join(f"{n} {s}" for s in SEVERITIES if (n := sum(f.severity == s for f in findings)))
    return "\n".join(lines + [f"{len(findings)} findings: {counts}"])
