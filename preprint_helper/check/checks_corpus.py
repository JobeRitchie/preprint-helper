"""C10-C11: the reference list and the spelling of names."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from .claims import STOPWORDS
from .document import Span
from .registry import Context, Finding, check

_ENTRY = re.compile(r"\s*[\[(]?(\d+)[\])]?\s*[.)]?\s*(.*)", re.S)


def _locator(text: str):
    """Volume, pages and year, which identify a paper whatever the journal abbreviation."""
    m = re.search(r"(\d+)[,:]\s*([\w.]+(?:\s*[-–]\s*[\w.]+)?)\s*\(((?:19|20)\d\d)\)", text)
    return m.groups() if m else None


def _similar(a: str, b: str) -> bool:
    a, b = (" ".join(re.findall(r"\w+", x.lower())) for x in (a, b))
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.93


def same_entry(a: str, b: str) -> bool:
    la, lb = _locator(a), _locator(b)
    if la and lb:
        # Two papers can share a near-identical title, so the volume and pages decide.
        return la == lb and a.split()[:1] == b.split()[:1]
    return _similar(a, b)


@check("C10", "Duplicate entry in the reference list")
def duplicate_references(ctx: Context) -> list[Finding]:
    out, kept = [], []
    for i in ctx.figures.reference_paras:
        text = ctx.doc.paragraphs[i].text
        m = _ENTRY.match(text)
        number, body = (m[1], m[2]) if m else ("", text)
        match = next((n for n, other in kept if same_entry(body, other)), None)
        if match is None:
            kept.append((number, body))
            continue
        name = f"reference {match}" if match else "an earlier entry"
        out.append(Finding("C10", Span(i, 0, len(text.rstrip())), f"This is the same paper as {name}."))
    return out


def _is_name(token: str) -> bool:
    """Gene, protein and construct names: an inner capital, or letters with digits."""
    letters = any(c.isalpha() for c in token)
    inner_capital = any(c.isupper() for c in token[1:]) and any(c.islower() for c in token)
    return len(token) >= 3 and (inner_capital or letters and any(c.isdigit() for c in token))


def _swapped(a: str, b: str) -> bool:
    """True when b is a with two neighboring characters exchanged."""
    if len(a) != len(b):
        return False
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


def _tokens(ctx: Context) -> dict[str, list[Span]]:
    where: dict[str, list[Span]] = defaultdict(list)
    for i in sorted([*ctx.figures.body, *ctx.figures.legend_paras]):
        p = ctx.doc.paragraphs[i]
        cited = [r.span for r in ctx.figures.in_para(i)]
        for m in re.finditer(r"[^\W_]+", p.text):
            # A superscript starts a new token: the KO in gene^KO, or a citation number.
            start = m.start()
            for end in range(m.start() + 1, m.end() + 1):
                if end == m.end() or p.superscript[end] != p.superscript[end - 1]:
                    if not any(s.start <= start < s.end for s in cited):
                        where[p.text[start:end]].append(Span(i, start, end))
                    start = end
    return where


@check("C11", "Name is spelled more than one way")
def name_variants(ctx: Context) -> list[Finding]:
    where = _tokens(ctx)
    groups: dict[str, list[str]] = defaultdict(list)
    for token in where:
        if token not in STOPWORDS:      # "did" is not a spelling of DID
            groups[token.lower()].append(token)
    for key in sorted(groups):
        if key not in groups or not any(c.isalpha() for c in key):
            continue
        for other in [k for k in groups if k > key and _swapped(key, k)]:
            groups[key] += groups.pop(other)

    out = []
    for variants in groups.values():
        # ANOVAs and ANOVAS are plurals of one acronym, not two names.
        if len({re.sub("[sS]$", "", v) for v in variants}) < 2 or not any(_is_name(v) for v in variants):
            continue
        ranked = Counter({v: len(where[v]) for v in variants}).most_common()
        first = min((s for v, _ in ranked[1:] for s in where[v]), key=lambda s: (s.para, s.start))
        listing = ", ".join(f"{v} ({n})" for v, n in ranked)
        out.append(Finding("C11", first, f"This name is spelled {len(ranked)} ways: {listing}."))
    return out
