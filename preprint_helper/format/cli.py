"""Command line. Exit codes: 0 PDF written, 2 could not run."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .layout import PAGES, Renderer
from .reader import ManuscriptError, read


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="preprint-helper format", description="Lay out a manuscript .docx as a two-column "
                                "preprint PDF.")
    p.add_argument("manuscript", type=Path, help="the corrected .docx; it is never modified")
    p.add_argument("-o", "--output", type=Path, help="where to write the PDF (default: <name>_preprint.pdf)")
    p.add_argument("--figures", type=Path, metavar="FOLDER", help="use the image files in this folder (Figure 1.tif, "
                   "fig2.png...) instead of the ones in the document")
    p.add_argument("--page", choices=PAGES, default="letter", help="page size (default: letter)")
    args = p.parse_args(argv)
    out = args.output or args.manuscript.with_name(f"{args.manuscript.stem}_preprint.pdf")
    try:
        if out.resolve() == args.manuscript.resolve():
            raise ManuscriptError("the output path is the input file, which is never modified")
        ms = read(args.manuscript, args.figures)
        renderer = Renderer(ms, out, args.page)
        warnings = ms.warnings + renderer.draw()
    except ManuscriptError as e:
        print(f"preprint-helper: {e}", file=sys.stderr)
        return 2
    except PermissionError as e:
        print(f"preprint-helper: cannot access {e.filename}; close it and try again", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"preprint-helper: {e.filename}: {e.strerror}", file=sys.stderr)
        return 2
    for f in ms.figures.values():
        print(f"Figure {f.number}: {f.source}, {renderer.dpi[f.number]:.0f} dpi")
    for w in warnings:
        print(f"Warning: {w}")
    print(f"Wrote {out} ({renderer.number} pages)")
    return 0
