"""Findings, the shared analysis context, and the table of checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from typing import Callable

from . import claims
from .document import Document, Span
from .figures import Figures, analyze

SEVERITIES = ("error", "warning", "review", "note")


@dataclass
class Finding:
    check: str
    span: Span
    message: str
    suggestion: str = ""
    severity: str = ""


@dataclass
class Config:
    disabled: set[str] = field(default_factory=set)
    severity: dict[str, str] = field(default_factory=dict)
    synonyms: dict[str, str] = field(default_factory=dict)
    fail_on: str = "error"
    # Tuned on one manuscript; see README.
    panel_margin: float = 0.09
    reused_panel_margin: float = 0.25
    uncited_result_score: float = 0.3


@dataclass
class Context:
    doc: Document
    config: Config

    @cached_property
    def figures(self) -> Figures:
        return analyze(self.doc)

    @cached_property
    def synonyms(self) -> dict[str, str]:
        return {**claims.SYNONYMS, **self.config.synonyms}

    @cached_property
    def resolution(self):
        from .resolve import resolve
        return resolve(self)

    def enabled(self, check_id: str) -> bool:
        return check_id not in self.config.disabled


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    severity: str
    run: Callable[[Context], list[Finding]]


CHECKS: dict[str, Check] = {}


def check(check_id: str, title: str, severity: str = "error"):
    def register(fn):
        CHECKS[check_id] = Check(check_id, title, severity, fn)
        return fn
    return register


def run_checks(doc: Document, config: Config | None = None) -> list[Finding]:
    ctx = Context(doc, config or Config())
    out = []
    for c in CHECKS.values():
        if ctx.enabled(c.id):
            for f in c.run(ctx):
                f.severity = ctx.config.severity.get(c.id, c.severity)
                out.append(f)
    out.sort(key=lambda f: (f.span.para, f.span.start, f.check))
    return out
