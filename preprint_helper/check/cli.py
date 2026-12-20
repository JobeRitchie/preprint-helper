"""Command line. Exit codes: 0 clean, 1 findings at or above --fail-on, 2 could not run."""
from __future__ import annotations

import argparse
import sys
import tomllib
import zipfile
from pathlib import Path

from lxml import etree

from .. import __version__
from . import comments, document, report
from .registry import CHECKS, SEVERITIES, Config, run_checks

CONFIG_NAME = "preprint-helper.toml"


class UserError(Exception):
    pass


def load_config(path: Path | None) -> Config:
    if path is None:
        path = Path(CONFIG_NAME)
        if not path.exists():
            return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise UserError(f"cannot read config {path}: {e.strerror}") from e
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise UserError(f"{path} is not valid TOML: {e}") from e
    if unknown := set(data) - {"disable", "fail_on", "severity", "synonyms", "thresholds"}:
        raise UserError(f"{path}: unknown setting {', '.join(sorted(unknown))}")
    cfg = Config(disabled=set(data.get("disable", [])), severity=dict(data.get("severity", {})),
                 synonyms={k.lower(): v.lower() for k, v in data.get("synonyms", {}).items()},
                 fail_on=data.get("fail_on", "error"))
    for key, value in data.get("thresholds", {}).items():
        if key not in ("panel_margin", "reused_panel_margin", "uncited_result_score"):
            raise UserError(f"{path}: unknown threshold {key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise UserError(f"{path}: threshold {key} must be a number")
        setattr(cfg, key, float(value))
    return cfg


def validate(cfg: Config) -> None:
    if unknown := (cfg.disabled | set(cfg.severity)) - set(CHECKS):
        raise UserError(f"unknown check {', '.join(sorted(unknown))}; run with --list-checks to see them")
    if bad := set(cfg.severity.values()) - set(SEVERITIES):
        raise UserError(f"unknown severity {', '.join(sorted(bad))}; use {', '.join(SEVERITIES)}")
    if cfg.fail_on not in (*SEVERITIES, "never"):
        raise UserError(f"fail_on must be {', '.join(SEVERITIES)} or never")


def output_path(source: Path, chosen: Path | None, force: bool) -> Path:
    out = chosen or source.with_name(f"{source.stem}_checked.docx")
    if out.resolve() == source.resolve() or (out.exists() and out.samefile(source)):
        raise UserError("the output path is the input file, which is never modified")
    if out.exists() and not force:
        raise UserError(f"{out} already exists and may hold your replies; use --force to replace it")
    return out


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="preprint-helper check", description="Find figure-reference and consistency errors in "
                                "a manuscript .docx, and write a copy with a Word comment at each one.")
    p.add_argument("manuscript", type=Path, nargs="?", help="the .docx to check; it is never modified")
    p.add_argument("-o", "--output", type=Path, help="where to write the copy (default: <name>_checked.docx)")
    p.add_argument("--force", action="store_true", help="replace the output file if it exists")
    p.add_argument("--no-docx", action="store_true", help="print the report only")
    p.add_argument("--config", type=Path, help=f"settings file (default: {CONFIG_NAME} in the current folder)")
    p.add_argument("--disable", default="", metavar="IDS", help="checks to skip, for example C8,C11")
    p.add_argument("--fail-on", choices=[*SEVERITIES, "never"], help="lowest severity that gives exit code 1 "
                   "(default: error)")
    p.add_argument("--list-checks", action="store_true", help="list the checks and exit")
    p.add_argument("--version", action="version", version=__version__)
    return p


def run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    cfg.disabled |= {x.strip().upper() for x in args.disable.split(",") if x.strip()}
    cfg.fail_on = args.fail_on or cfg.fail_on
    validate(cfg)
    source = args.manuscript
    out = None if args.no_docx else output_path(source, args.output, args.force)
    try:
        doc = document.load(source)
    except (zipfile.BadZipFile, KeyError, etree.XMLSyntaxError) as e:
        raise UserError(f"{source} is not a readable .docx file") from e
    findings = run_checks(doc, cfg)
    print(report.render(doc, findings))
    if out:
        comments.write(doc, findings, out)
        print(f"Wrote {out}")
    if cfg.fail_on == "never":
        return 0
    failing = SEVERITIES[:SEVERITIES.index(cfg.fail_on) + 1]
    return int(any(f.severity in failing for f in findings))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = parser()
    args = p.parse_args(argv)
    if args.list_checks:
        for c in CHECKS.values():
            print(f"{c.id:<4}{c.severity:<9}{c.title}")
        return 0
    if args.manuscript is None:
        p.error("give the path of a .docx to check")
    try:
        return run(args)
    except UserError as e:
        print(f"preprint-helper: {e}", file=sys.stderr)
    except PermissionError as e:
        print(f"preprint-helper: cannot access {e.filename}; close it in Word and try again", file=sys.stderr)
    except OSError as e:
        print(f"preprint-helper: {e.filename}: {e.strerror}", file=sys.stderr)
    return 2
