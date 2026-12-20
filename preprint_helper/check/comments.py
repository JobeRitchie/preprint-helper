"""Write a copy of a .docx with a Word comment anchored at each finding.

Only the comment parts, the two package indexes and word/document.xml change; every
other part is copied byte for byte. The set of parts follows scripts/comment.py in
Anthropic's docx skill.
"""
from __future__ import annotations

import copy
import posixpath
import zipfile
import zlib
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from lxml import etree

from .document import XML_SPACE, Document, Span, parse_xml, w
from .registry import Finding

AUTHOR, INITIALS = "preprint-helper", "PH"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
W16CID = "http://schemas.microsoft.com/office/word/2016/wordml/cid"
W16CEX = "http://schemas.microsoft.com/office/word/2018/wordml/cex"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml."

_W = w("")[1:-1]
# name: (root element, namespace map, relationship type, content type)
PARTS = {
    "comments": (w("comments"), {"w": _W, "w14": W14, "mc": MC},
                 "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"),
    "commentsExtended": (f"{{{W15}}}commentsEx", {"w15": W15, "mc": MC},
                         "http://schemas.microsoft.com/office/2011/relationships/commentsExtended"),
    "commentsIds": (f"{{{W16CID}}}commentsIds", {"w16cid": W16CID, "mc": MC},
                    "http://schemas.microsoft.com/office/2016/09/relationships/commentsIds"),
    "commentsExtensible": (f"{{{W16CEX}}}commentsExtensible", {"w16cex": W16CEX, "mc": MC},
                           "http://schemas.microsoft.com/office/2018/08/relationships/commentsExtensible"),
}


def comment_lines(findings: list[Finding]) -> list[str]:
    return [f"[{f.check}] {f.message}" + (f" Suggested: {f.suggestion}" if f.suggestion else "") for f in findings]


def write(doc: Document, findings: list[Finding], output: Path) -> None:
    """Annotates doc.root in place, so a Document can be written only once."""
    grouped: dict[Span, list[Finding]] = defaultdict(list)
    for f in findings:
        grouped[f.span].append(f)

    with zipfile.ZipFile(doc.path) as z:
        files = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
        order = [i for i in z.infolist() if not i.is_dir()]
    parts = _open_parts(files)
    comments = parts["comments"][1]
    ids = [int(c.get(w("id"))) for c in comments.iter(w("comment"))]
    next_id = max(ids, default=-1) + 1
    used_ids = {e.get(f"{{{W14}}}paraId") for root in (doc.root, comments) for e in root.iter(w("p"))}
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    anchors = []
    for number, (span, items) in enumerate(sorted(grouped.items(), key=lambda x: (x[0].para, x[0].start)), next_id):
        para_id = _add_comment(parts, number, comment_lines(items), stamp, used_ids)
        anchors.append((number, span))
        used_ids.add(para_id)
    _place_anchors(doc, anchors)

    files["word/document.xml"] = _serialize(doc.root)
    for path, root in parts.values():
        files[path] = _serialize(root)
    known = {i.filename for i in order}
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for info in order:
            z.writestr(info, files[info.filename], compress_type=info.compress_type)
        for name in files:
            if name not in known:
                z.writestr(name, files[name])


def _serialize(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _open_parts(files: dict[str, bytes]) -> dict[str, tuple[str, etree._Element]]:
    """Find or create the four comment parts, with their relationships and content types."""
    rels_path = "word/_rels/document.xml.rels"
    rels = parse_xml(files[rels_path]) if rels_path in files else etree.Element(f"{{{RELS}}}Relationships",
                                                                               nsmap={None: RELS})
    types = parse_xml(files["[Content_Types].xml"])
    by_type = {r.get("Type"): r.get("Target") for r in rels}
    rel_ids = {r.get("Id") for r in rels}
    overrides = {o.get("PartName") for o in types.iter(f"{{{TYPES}}}Override")}
    out = {}
    for name, (root_tag, nsmap, rel_type) in PARTS.items():
        target = by_type.get(rel_type)
        if target is None:
            target = f"{name}.xml"
            n = next(i for i in range(1, 10 ** 6) if f"rId{i}" not in rel_ids)
            rel_ids.add(f"rId{n}")
            etree.SubElement(rels, f"{{{RELS}}}Relationship", Id=f"rId{n}", Type=rel_type, Target=target)
        path = posixpath.normpath(posixpath.join("/word", target)).lstrip("/")
        if f"/{path}" not in overrides:
            etree.SubElement(types, f"{{{TYPES}}}Override", PartName=f"/{path}", ContentType=f"{_TYPE}{name}+xml")
        out[name] = (path, parse_xml(files[path]) if path in files else etree.Element(root_tag, nsmap=nsmap))
        if path not in files and name == "comments":
            out[name][1].set(f"{{{MC}}}Ignorable", "w14")
    files[rels_path] = _serialize(rels)
    files["[Content_Types].xml"] = _serialize(types)
    return out


def _new_id(seed: str, used: set) -> str:
    """Word requires these ids to be unique and below 0x7FFFFFFF."""
    n = zlib.crc32(seed.encode()) % 0x7FFFFFFE or 1
    while f"{n:08X}" in used:
        n = n % 0x7FFFFFFD + 1
    return f"{n:08X}"


def _add_comment(parts, number: int, lines: list[str], stamp: str, used: set) -> str:
    comments, extended, ids, extensible = (parts[k][1] for k in PARTS)
    c = etree.SubElement(comments, w("comment"))
    for k, v in (("id", str(number)), ("author", AUTHOR), ("date", stamp), ("initials", INITIALS)):
        c.set(w(k), v)
    para_id = ""
    for i, line in enumerate(lines):
        p = etree.SubElement(c, w("p"))
        para_id = _new_id(f"{number}.{i}", used)
        used.add(para_id)
        p.set(f"{{{W14}}}paraId", para_id)
        p.set(f"{{{W14}}}textId", "77777777")
        if i == 0:
            r = etree.SubElement(p, w("r"))
            etree.SubElement(r, w("annotationRef"))
        r = etree.SubElement(p, w("r"))
        rpr = etree.SubElement(r, w("rPr"))
        etree.SubElement(rpr, w("sz")).set(w("val"), "20")
        t = etree.SubElement(r, w("t"))
        t.text = line
        t.set(XML_SPACE, "preserve")
    # The other parts refer to a comment by the id of its last paragraph.
    etree.SubElement(extended, f"{{{W15}}}commentEx", {f"{{{W15}}}paraId": para_id, f"{{{W15}}}done": "0"})
    taken = {e.get(f"{{{W16CID}}}durableId") for e in ids}
    durable = _new_id(f"durable{number}", taken)
    etree.SubElement(ids, f"{{{W16CID}}}commentId",
                     {f"{{{W16CID}}}paraId": para_id, f"{{{W16CID}}}durableId": durable})
    etree.SubElement(extensible, f"{{{W16CEX}}}commentExtensible",
                     {f"{{{W16CEX}}}durableId": durable, f"{{{W16CEX}}}dateUtc": stamp})
    return para_id


def _place_anchors(doc: Document, anchors: list[tuple[int, Span]]) -> None:
    edges = []      # (comment number, first w:t, offset of its first character, last w:t, offset after the last)
    cuts: dict = defaultdict(set)
    for number, span in anchors:
        chars = [o for o in doc.paragraphs[span.para].origin[span.start:span.end] if o]
        (first, a), (last, b) = chars[0], chars[-1]
        cuts[first].add(a)
        cuts[last].add(b + 1)
        edges.append((number, first, a, last, b + 1))

    pieces = {t: _split_run(t, sorted(at)) for t, at in cuts.items()}
    # Starts are inserted in order and ends in order, so equal positions keep the numbering order.
    for number, first, a, last, b in edges:
        start_run = next(run for lo, _, run in pieces[first] if lo == a)
        end_run = next(run for _, hi, run in pieces[last] if hi == b)
        start_run, end_run = _outside_text_box(start_run), _outside_text_box(end_run)
        marker = etree.Element(w("commentRangeStart"))
        marker.set(w("id"), str(number))
        start_run.addprevious(marker)
        marker = etree.Element(w("commentRangeEnd"))
        marker.set(w("id"), str(number))
        _insert_after(end_run, marker)
        ref = etree.Element(w("r"))
        etree.SubElement(ref, w("commentReference")).set(w("id"), str(number))
        # Inside a tracked insertion the reference mark would itself count as an insertion.
        after = marker
        while after.getparent().tag in (w("ins"), w("moveTo"), w("hyperlink"), w("smartTag")):
            after = after.getparent()
        _insert_after(after, ref)


def _insert_after(node, new) -> None:
    tail, node.tail = node.tail, None
    node.addnext(new)
    new.tail = tail


def _run_of(t):
    return next(a for a in t.iterancestors() if a.tag == w("r"))


def _split_run(t, offsets: list[int]) -> list[tuple[int, int, etree._Element]]:
    """Split the run holding t at raw-text offsets. Returns (from, to, run) for each piece."""
    text = t.text or ""
    bounds = sorted({0, len(text), *offsets})
    out = [(bounds[0], bounds[-1], _run_of(t))]
    for at in reversed(bounds[1:-1]):
        run = _run_of(t)
        tail = etree.Element(run.tag, attrib=dict(run.attrib), nsmap=run.nsmap)
        if (rpr := run.find(w("rPr"))) is not None:
            tail.append(copy.deepcopy(rpr))
        rest = etree.SubElement(tail, w("t"))
        rest.text, t.text = t.text[at:], t.text[:at]
        rest.set(XML_SPACE, "preserve")
        t.set(XML_SPACE, "preserve")
        for sibling in list(t.itersiblings()):
            tail.append(sibling)
        _insert_after(run, tail)
        lo, hi, _ = out.pop(0)
        out[:0] = [(lo, at, run), (at, hi, tail)]
    return out


def _outside_text_box(run):
    """Word does not allow comments in a text box, so anchor to the run that holds the box."""
    boxes = [a for a in run.iterancestors() if a.tag == w("txbxContent")]
    return _run_of(boxes[-1]) if boxes else run
