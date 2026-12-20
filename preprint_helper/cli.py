"""The preprint-helper command, which hands over to one of its two tools."""
from __future__ import annotations

import sys

from . import __version__

USAGE = """usage: preprint-helper check paper.docx     find errors and comment on them in a copy
       preprint-helper format paper.docx    lay the manuscript out as a two-column PDF

Add --help after check or format to see its options."""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else ""
    if command == "check":
        from .check.cli import main as run
        return run(args[1:])
    if command == "format":
        from .format.cli import main as run
        return run(args[1:])
    if command == "--version":
        print(__version__)
        return 0
    if command in ("-h", "--help"):
        print(USAGE)
        return 0
    print(USAGE, file=sys.stderr)
    return 2
