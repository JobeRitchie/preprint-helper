"""Match the sentence making a claim against the legend text of each panel."""
from __future__ import annotations

import math
import re

from .document import Document, Span
from .figures import Figures, Reference

STOPWORDS = set("""
a about across after all also an and any are as at be because been before being both but by can could did do does
during each either for from further had has have here how however if in into is it its may might more most mouse mice
no nor not observed of on only or other our out over own per same shown showed significant significantly similarly
since so some such than that the their them then there these they this those though through thus to too under until up
using versus vs was we well were what when where which while who will with within would yet
effect effects main interaction anova anovas way sidak post hoc hocs tukey bonferroni test pearson spearman
left right middle top bottom data mean sem indicate indicated representative quantification assessment
independent relative result results found find
""".split())

# Words that mean the same thing in a claim and in a legend. Extend it in the config file.
SYNONYMS = {
    "alcohol": "ethanol", "etoh": "ethanol",
    "consumed": "consumption", "consume": "consumption", "consuming": "consumption",
    "drinking": "consumption", "intake": "consumption", "drank": "consumption",
    "traveled": "travel", "travelled": "travel", "traveling": "travel",
    "entry": "entries", "entered": "entries",
    "averaged": "average", "correlated": "correlation", "correlate": "correlation",
}
OVERVIEW = re.compile(r"\W*(experimental|study|behaviou?ral)?\s*(timeline|schematic|design|overview|workflow|diagram)\b", re.I)
_ABBREVIATION = re.compile(r"(?:\b(?:figs?|vs|al|ca|approx|no|dr|eq|ref|refs|resp)|i\.e|e\.g)\.$", re.I)


def normalize(word: str, synonyms: dict[str, str]) -> str:
    word = word.lower()
    if word in synonyms:
        return synonyms[word]
    if len(word) > 3 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return synonyms.get(word, word)


def content_words(text: str, synonyms: dict[str, str]) -> set[str]:
    words = re.findall(r"[^\W\d_][\w]*", text.replace("’", "'"))
    return {normalize(x, synonyms) for x in words if len(x) > 1 and x.lower() not in STOPWORDS}


def sentences(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in re.finditer(r"[.!?]\d*(?:[,–-]\d+)*\s+(?=[A-Z])", text):
        if _ABBREVIATION.search(text[start:m.start() + 1]):
            continue
        out.append((start, m.end()))
        start = m.end()
    out.append((start, len(text)))
    return out


def sentence_at(text: str, pos: int) -> tuple[int, int]:
    return next((s for s in sentences(text) if s[0] <= pos < s[1]), (0, len(text)))


def enclosing_parenthesis(text: str, pos: int) -> tuple[int, int] | None:
    """Start and end of the outermost parenthesis around pos, within its sentence."""
    lo, hi = sentence_at(text, pos)
    depth, start = 0, None
    for i in range(lo, hi):
        if text[i] == "(":
            if depth == 0:
                start = i
            depth += 1
        elif text[i] == ")" and depth:
            depth -= 1
            if depth == 0 and start is not None and start <= pos <= i:
                return start, i + 1
    return None


def claim_for(doc: Document, span: Span) -> tuple[str, str]:
    """The clause a citation or parenthesis supports, and the whole sentence around it.

    The clause starts after the previous statistical or figure parenthesis, so that a
    sentence making several claims is not scored as one.
    """
    text = _without_constructs(doc.paragraphs[span.para])
    lo, hi = sentence_at(text, span.start)
    paren = enclosing_parenthesis(text, span.start)
    end = paren[1] if paren else span.end
    stop = paren[0] if paren else span.start
    start = lo
    for m in re.finditer(r"\((?=[^()]*(?:Fig|\d|ANOVA|effects))", text[lo:stop]):
        prev = enclosing_parenthesis(text, lo + m.start())
        if prev and prev[1] <= stop:
            start = max(start, prev[1])
    return text[start:end], text[lo:hi]


def _without_constructs(para) -> str:
    """Blank names such as Ctx-gene^KO: the "Ctx" in a mouse line is not a claim about Ctx."""
    text = para.text
    for m in re.finditer(r"[^\W_]+(?:-[^\W_]+)*", text):
        if any(para.superscript[i] and text[i].isalpha() for i in range(*m.span())):
            text = text[:m.start()] + " " * len(m[0]) + text[m.end():]
    return text


def panel_text(text: str) -> str:
    """Drop statements about the whole figure, which trail the last panel."""
    return re.split(r"Data (?:are |were )?(?:shown|presented|expressed)", text)[0].strip()


class PanelScorer:
    """Overlap between a claim and every panel of one figure.

    Words are weighted by how few panels use them, so "cortex" separates two panels while
    "signal", which is in all of them, does not.
    """

    def __init__(self, panels: dict[str, str], synonyms: dict[str, str], context_weight: float = 0.3):
        self.synonyms = synonyms
        self.context_weight = context_weight
        self.overview = {k for k, t in panels.items() if OVERVIEW.match(t)}
        self.words = {k: content_words(panel_text(t), synonyms) for k, t in panels.items()}
        scored = [v for k, v in self.words.items() if k not in self.overview]
        n = max(len(scored), 1)
        self.idf = {x: math.log(1 + n / sum(x in p for p in scored)) for x in set().union(*scored)} if scored else {}

    def scores(self, claim: str, sentence: str) -> dict[str, float]:
        near = content_words(claim, self.synonyms)
        far = content_words(sentence, self.synonyms) - near
        out = {}
        for k, words in self.words.items():
            if k in self.overview or not words:
                continue
            hit = sum(self.idf[x] for x in words & near) + self.context_weight * sum(self.idf[x] for x in words & far)
            size = sum(self.idf[x] for x in words)
            out[k] = hit / math.sqrt(size * max(sum(self.idf.get(x, 0) for x in near), 1e-9)) if hit else 0.0
        return out


def scorer_for(figs: Figures, figure: str, synonyms: dict[str, str]) -> PanelScorer:
    return PanelScorer(figs.legends[figure].panels, synonyms)


def claim_scores(doc: Document, figs: Figures, ref: Reference, figure: str, synonyms) -> dict[str, float]:
    return scorer_for(figs, figure, synonyms).scores(*claim_for(doc, ref.span))
