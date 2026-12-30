"""Process one document into OUT_DIR: detect the type, analyse, extract, check quality.

OUT_DIR layout:
  result.json     everything about the run: type, analysis, action, per-page quality, attachments
  text.txt        extracted text, pages separated by form feed (\\f); for a portfolio the text
                  of all embedded files, each under a ``===== <file> =====`` header
  text.md         Markdown of a .docx (mammoth), next to the page-based text
  work/           intermediate files: fixed.pdf (font repair), ocr.pdf (with text layer),
                  ocr-only.txt (OCR text only), ocr-fallback.pdf (pages whose text layer was
                  unreadable, rasterised and OCRed), converted.pdf (Word via LibreOffice), logs
  attachments/    embedded files unchanged (NN-<name>) and NN-<name>/ processed recursively

A finished OUT_DIR is reused when its input, ripdoc and analysis version and languages
match, unless ``force``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import pikepdf

from . import __version__, doctypes, fix, metrics, office, probe, quality, sniff, tools, unpack
from .profiles import Languages

MAX_DEPTH = 5
RESULT = "result.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _reusable(out: Path, sha: str, langs: Languages) -> dict | None:
    f = out / RESULT
    if not f.exists() or not (out / "text.txt").exists():
        return None
    try:
        r = json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        return None
    ok = (r.get("status") == "ok" and r.get("source", {}).get("sha256") == sha
          and r.get("ripdoc") == __version__ and r.get("probe_version") == probe.PROBE_VERSION
          and r.get("languages") == langs.codes)
    return r if ok else None


def strip_forms(src: Path, dst: Path) -> None:
    """Flatten annotations and drop the AcroForm: ``ocrmypdf --redo-ocr`` refuses signed PDFs
    with a form. The appearance (signature stamp) stays; the signature is void in the copy."""
    with pikepdf.open(src) as pdf:
        pdf.flatten_annotations(mode="all")
        if "/AcroForm" in pdf.Root:
            del pdf.Root["/AcroForm"]
        pdf.save(dst)


def run_ocr(src: Path, work: Path, langs: Languages, force: bool, jobs: int) -> tuple[str, str]:
    """OCR into work/ocr.pdf; returns (full text, OCR-only text).

    Default: repair fonts, flatten forms, ``ocrmypdf --redo-ocr`` (OCR only where content is
    in images, vector text stays). ``force`` rasterises whole pages instead (``--force-ocr``):
    for PDFs whose vector text cannot be trusted even after the repair; vector content is lost.
    """
    inp = src
    if fix.available():
        data = src.read_bytes()
        res = fix.fix(data, src.name)
        if res.pdf != data:
            inp = work / "fixed.pdf"
            inp.write_bytes(res.pdf)
    flat = work / "flat.pdf"
    strip_forms(inp, flat)
    # Rotated scans: threshold 8 instead of 14, which left landscape pages unrotated.
    mode = ["--force-ocr", "--rotate-pages", "--deskew"] if force else \
           ["--redo-ocr", "--rotate-pages", "--rotate-pages-threshold", "8"]
    sidecar, out_pdf = work / "ocr-only.txt", work / "ocr.pdf"
    r = tools.run(["ocrmypdf", "-l", langs.ocr, *mode, "--output-type", "pdf", "--optimize", "0",
                   "--oversample", "300", "--jobs", str(jobs), "--invalidate-digital-signatures",
                   "--sidecar", str(sidecar), str(flat), str(out_pdf)])
    (work / "ocr.log").write_bytes(r.stdout + r.stderr)
    flat.unlink(missing_ok=True)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines()[-5:]
        raise RuntimeError(f"ocrmypdf failed (exit {r.returncode}): " + " | ".join(tail))
    ocr_only = sidecar.read_text(encoding="utf-8", errors="replace") if sidecar.exists() else ""
    return tools.pdftotext(str(out_pdf)), ocr_only


FALLBACK_DPI = 200   # render for the confidence of fallback OCR


def ocr_fallback(src: Path, work: Path, langs: Languages, pages: list[int], jobs: int) -> dict[int, tuple[str, float | None]]:
    """Rasterise and OCR only ``pages`` (``--force-ocr --pages``) into work/ocr-fallback.pdf.

    For pages whose text layer stays unreadable after the chosen action (fonts the repair
    could not map, garbage text that ``--redo-ocr`` keeps). Returns page → (text, mean OCR
    confidence of the page)."""
    flat = work / "fallback-flat.pdf"
    strip_forms(src, flat)
    out_pdf = work / "ocr-fallback.pdf"
    r = tools.run(["ocrmypdf", "-l", langs.ocr, "--force-ocr", "--pages", ",".join(map(str, pages)),
                   "--rotate-pages", "--deskew", "--output-type", "pdf", "--optimize", "0",
                   "--oversample", "300", "--jobs", str(jobs), "--invalidate-digital-signatures",
                   str(flat), str(out_pdf)])
    (work / "ocr-fallback.log").write_bytes(r.stdout + r.stderr)
    if r.returncode != 0:
        flat.unlink(missing_ok=True)
        tail = (r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines()[-5:]
        raise RuntimeError(f"ocrmypdf fallback failed (exit {r.returncode}): " + " | ".join(tail))
    texts = tools.pdftotext_pages(str(out_pdf))
    res = {}
    for n in pages:
        prefix = work / f"fallback-{n}"
        tools.run(["pdftoppm", "-r", str(FALLBACK_DPI), "-gray", "-png", "-singlefile", "-f", str(n), "-l", str(n),
                   str(flat), str(prefix)])
        png = Path(f"{prefix}.png")
        conf = probe.ocr_words(str(png), langs.ocr)[1] if png.exists() else None
        png.unlink(missing_ok=True)
        res[n] = (texts[n - 1] if n - 1 < len(texts) else "", conf)
    flat.unlink(missing_ok=True)
    return res


def _attachment_dir(attachments: Path, fname: str) -> Path:
    stem = Path(fname).stem
    return attachments / (stem if stem and stem != fname else f"{fname}.d")


def _process_pdf(src: Path, out: Path, langs: Languages, r: dict, *, force: bool, jobs: int, depth: int,
                 graphics: bool) -> str:
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    pr = probe.probe(str(src), langs, graphics=graphics)
    r["probe"] = pr
    action = r["action"] = pr["action"]
    ocr_only = ""
    if action == "plain":
        text = tools.pdftotext(str(src))
    elif action == "fix":
        res = fix.fix(src.read_bytes(), src.name)
        (work / "fixed.pdf").write_bytes(res.pdf)
        text = fix.text(res.pdf)
        unknown = getattr(res.stats, "unknown", 0) or 0
        if unknown:
            r["flags"].append(f"unresolved_glyphs_after_fix:{unknown}")
    elif action in ("ocr", "ocr-force"):
        text, ocr_only = run_ocr(src, work, langs, action == "ocr-force", jobs)
    elif action == "unpack":
        return _process_portfolio(src, out, langs, r, force=force, jobs=jobs, depth=depth, graphics=graphics)
    else:
        raise RuntimeError(f"unknown action {action}")
    pages = tools.split_pages(text)
    ocr_pages = dict(enumerate(tools.split_pages(ocr_only), 1)) if ocr_only else {}
    probe_pages = {p["page"]: dict(p) for p in pr.get("pages", [])}
    for g in pr.get("grey_pages", []):
        probe_pages.setdefault(g, {})["grey"] = True
    # Pages still unreadable (fonts the repair could not map, garbage kept by --redo-ocr):
    # rasterise and OCR just those, keep the OCR text where it is better.
    fallback = set()
    bad = [i for i, t in enumerate(pages, 1) if quality.unreadable(t)] if action != "ocr-force" else []
    if bad:
        try:
            for i, (t, conf) in ocr_fallback(src, work, langs, bad, jobs).items():
                if quality.better(t, pages[i - 1], langs):
                    pages[i - 1] = t
                    ocr_pages[i] = t
                    probe_pages.setdefault(i, {})["ocr_conf"] = conf
                    fallback.add(i)
        except RuntimeError as e:
            r.setdefault("notes", []).append(str(e))
        r["ocr_fallback_pages"] = sorted(fallback)
        if fallback:
            text = "\f".join(pages) + "\f"
    types = doctypes.load_all()
    r["pages"] = [{"page": i, **quality.page_quality(t, probe_pages.get(i), ocr_pages.get(i), langs,
                                                      fallback=i in fallback, types=types)}
                  for i, t in enumerate(pages, 1)]
    if pr.get("pages_count") and len(pages) != pr["pages_count"]:
        r["flags"].append(f"page_count_mismatch:{len(pages)}/{pr['pages_count']}")
    # The repair's count of unmapped glyphs is a flag only while some page still shows them.
    unmapped = [f for f in r["flags"] if f.startswith("unresolved_glyphs_after_fix:")]
    if unmapped and not any("unresolved_glyphs" in p["flags"] for p in r["pages"]):
        r["flags"] = [f for f in r["flags"] if f not in unmapped]
        r["fix_unresolved_glyphs"] = int(unmapped[0].split(":")[1])
    wl = metrics.wordlike("\n".join(pages))
    if wl is not None and wl < quality.GARBLED_WORDLIKE:
        r["flags"].append("garbled_text")
    return text


def _process_portfolio(src: Path, out: Path, langs: Languages, r: dict, *, force: bool, jobs: int, depth: int,
                       graphics: bool) -> str:
    att = out / "attachments"
    manifest = unpack.unpack(src, att)
    r["attachments"] = []
    parts = []
    for a in manifest["attachments"]:
        if "file" not in a:
            r["attachments"].append({**a, "status": "error"})
            r["errors"].append(f"attachment {a['index']}: {a.get('error')}")
            continue
        sub = _attachment_dir(att, a["file"])
        entry = {k: a.get(k) for k in ("index", "file", "original_name", "size", "sha256", "type",
                                       "creation_date", "mod_date", "md5_matches_declared")}
        entry["result"] = str(sub.relative_to(out))
        if depth >= MAX_DEPTH:
            entry["status"] = "skipped"
            r["errors"].append(f"{a['file']}: nesting deeper than {MAX_DEPTH}")
        else:
            sr = process(att / a["file"], sub, langs, force=force, jobs=jobs, depth=depth + 1, graphics=graphics)
            entry["status"] = sr["status"]
            entry["action"] = sr.get("action")
            if sr["status"] == "ok":
                parts.append(f"===== {a['file']} =====\n{(sub / 'text.txt').read_text(encoding='utf-8')}\n")
            else:
                r["errors"].append(f"{a['file']}: " + "; ".join(sr.get("errors", [])))
        r["attachments"].append(entry)
    return "".join(parts)


def process(src: str | Path, out: str | Path, langs: Languages, *, force: bool = False, jobs: int | None = None,
            depth: int = 0, graphics: bool = True) -> dict:
    """Process ``src`` into directory ``out`` and return the result (also in out/result.json)."""
    src, out = Path(src), Path(out)
    jobs = jobs or min(4, os.cpu_count() or 1)
    sha = _sha256(src)
    if not force and (prev := _reusable(out, sha, langs)):
        prev["reused"] = True
        return prev
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    kind = sniff.sniff(src)
    r: dict = {
        "ripdoc": __version__, "probe_version": probe.PROBE_VERSION, "languages": langs.codes,
        "source": {"name": src.name, "sha256": sha, "size": src.stat().st_size, "type": kind},
        "status": "ok", "action": None, "flags": [], "errors": [], "tools": tools.versions(),
    }
    try:
        if kind == sniff.PDF:
            text = _process_pdf(src, out, langs, r, force=force, jobs=jobs, depth=depth, graphics=graphics)
        elif kind in (sniff.DOCX, sniff.DOC):
            text = _process_word(src, out, kind, langs, r, force=force, jobs=jobs, depth=depth, graphics=graphics)
        else:
            raise RuntimeError(f"unsupported file type: {kind or 'unknown'}")
        (out / "text.txt").write_text(text, encoding="utf-8")
        if r["errors"]:
            r["status"] = "error"
    except Exception as e:  # noqa: BLE001 – recorded in the result; one bad file must not stop a batch
        r["status"] = "error"
        r["errors"].append(f"{type(e).__name__}: {e}")
        (out / "text.txt").unlink(missing_ok=True)
    r["needs_check"] = bool(r["flags"]) or any(p.get("needs_check") for p in r.get("pages", [])) \
        or any(a.get("status") != "ok" for a in r.get("attachments", []))
    r["check_pages"] = [p["page"] for p in r.get("pages", []) if p.get("needs_check")]
    (out / RESULT).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return r


def _process_word(src: Path, out: Path, kind: str, langs: Languages, r: dict, *, force: bool, jobs: int,
                  depth: int, graphics: bool) -> str:
    if kind == sniff.DOCX:
        (out / "text.md").write_text(office.docx_markdown(src), encoding="utf-8")
    if office.can_convert():
        # Page-based like any PDF: the converted PDF goes through the same analysis.
        conv = out / "work" / "converted.pdf"
        office.to_pdf(src, kind, conv)
        r["converted"] = "libreoffice"
        return _process_pdf(conv, out, langs, r, force=force, jobs=jobs, depth=depth, graphics=graphics)
    if kind == sniff.DOC:
        raise RuntimeError("legacy .doc needs LibreOffice (use the :doc image)")
    r["converted"] = "mammoth"
    r["action"] = "docx-text"
    text = office.docx_text(src)
    r["pages"] = [{"page": 1, **quality.page_quality(text, None, None, langs)}]
    r["notes"] = ["no page layout without LibreOffice: the whole document is page 1"]
    return text

