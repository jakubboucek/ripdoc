"""Command line: ``ripdoc process``, ``ripdoc probe``, ``ripdoc langs``, ``ripdoc version``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, pipeline, probe, profiles, sniff, tools


def _langs(a) -> profiles.Languages:
    try:
        langs = profiles.resolve(a.lang)
    except profiles.ProfileError as e:
        sys.exit(f"ripdoc: {e}")
    missing = set(langs.ocr.split("+")) - tools.tesseract_langs()
    if missing:
        sys.exit(f"ripdoc: tesseract models missing for {langs.codes}: {', '.join(sorted(missing))} "
                 "(install tesseract-ocr-<lang> or mount them, see README)")
    return langs


def cmd_process(a) -> int:
    langs = _langs(a)
    if len(a.inputs) > 1 and not a.output:
        sys.exit("ripdoc: several inputs need -o DIR (each goes to DIR/<name>/)")
    rc = 0
    for src in a.inputs:
        p = Path(src)
        if len(a.inputs) == 1:
            out = Path(a.output) if a.output else Path(p.name + ".ripdoc")
        else:
            out = Path(a.output) / p.name
        r = pipeline.process(p, out, langs, force=a.force, jobs=a.jobs, graphics=not a.no_graphics)
        state = "reused" if r.get("reused") else r["status"]
        check = f", check pages {r['check_pages']}" if r.get("check_pages") else ""
        print(f"{src}: {r.get('action')} ({state}{check}) -> {out}", file=sys.stderr)
        for e in r.get("errors", []):
            print(f"  error: {e}", file=sys.stderr)
        rc = rc or (0 if r["status"] == "ok" else 1)
    return rc


def cmd_probe(a) -> int:
    langs = _langs(a)
    out = []
    for f in a.inputs:
        kind = sniff.sniff(f)
        if kind != sniff.PDF:
            out.append({"file": f, "type": kind, "error": "not a PDF"})
            continue
        try:
            out.append({"file": f, **probe.probe(f, langs, graphics=not a.no_graphics)})
        except Exception as e:  # noqa: BLE001
            out.append({"file": f, "error": f"{type(e).__name__}: {e}"})
        print(f"{f}: {out[-1].get('action', 'error')}", file=sys.stderr)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


def cmd_langs(a) -> int:
    have = tools.tesseract_langs()
    for code, source in sorted(profiles.available().items()):
        try:
            p = profiles.load(code)
            missing = [m for m in p.ocr if m not in have]
            state = "ok" if not missing else f"missing OCR models: {', '.join(missing)}"
            print(f"{code:6} {p.name:12} ocr={'+'.join(p.ocr):10} {state:12} {source}")
        except profiles.ProfileError as e:
            print(f"{code:6} invalid: {e}")
    print(f"default: {profiles.resolve().codes} (RIPDOC_LANG); tesseract models: {' '.join(sorted(have))}")
    return 0


def cmd_version(a) -> int:
    json.dump(tools.versions(), sys.stdout, indent=2)
    print()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ripdoc", description=f"ripdoc {__version__}: rip the text out of documents")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("-l", "--lang", help="language profiles, e.g. cs or cs+en (default: $RIPDOC_LANG or cs)")
        p.add_argument("--no-graphics", action="store_true", help="skip detection of text in graphics (faster)")

    p = sub.add_parser("process", help="extract text with per-page quality into an output directory")
    p.add_argument("inputs", nargs="+")
    p.add_argument("-o", "--output", help="output directory (one input) or parent directory (several)")
    p.add_argument("-f", "--force", action="store_true", help="redo even if a matching result exists")
    p.add_argument("-j", "--jobs", type=int, help="OCR worker processes (default: up to 4)")
    common(p)
    p.set_defaults(fn=cmd_process)

    p = sub.add_parser("probe", help="only analyse PDFs and print the chosen action as JSON")
    p.add_argument("inputs", nargs="+")
    common(p)
    p.set_defaults(fn=cmd_probe)

    sub.add_parser("langs", help="list language profiles and OCR models").set_defaults(fn=cmd_langs)
    sub.add_parser("version", help="versions of ripdoc and the tools it drives").set_defaults(fn=cmd_version)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
