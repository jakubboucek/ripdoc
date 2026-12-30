"""Analyse a PDF and decide how to get its text: plain | fix | ocr | ocr-force | unpack.

Signals:
  1. fonts: CID fonts (Identity-H) without a ToUnicode map (``pdffonts``),
  2. text quality: stopword ratio of the language profile and ``wordlike``, before and
     after the font repair; text is readable when either passes,
  3. image placement: share of the page body covered by images, from the content stream
     (CTM through ``cm``/``q``/``Q`` and nested Form XObjects),
  4. text outside the text layer: the page is rendered without vector text
     (``gs -dFILTERTEXT``) and tesseract counts confident words; words repeated at the
     same height on several pages (letterheads, logos) do not count,
  5. blacked-out pages: in the same render, the block of near-black rows and columns in the
     page body, its share of the body and how purely black it is (anonymised screenshots).

Placement alone is not enough: letterhead paper is often one full-page image with a logo
at the top, so the OCR of the text-less render always decides.
"""
from __future__ import annotations

import os
import re
import tempfile
from collections import Counter
from pathlib import Path

import pikepdf
from PIL import Image

from . import fix, metrics, tools
from .profiles import Languages

# Raise when signals or thresholds change: cached results of older versions are redone.
PROBE_VERSION = 5

# Page body without margins (shares of page size), where headers, footers, logos and stamps live.
BODY = {"left": 0.08, "right": 0.08, "top": 0.15, "bottom": 0.10}
RENDER_DPI = 100
OCR_WORD_CONF = 70
BLACK_LEVEL = 40      # grey level (0–255) counted as black


def pdf_fonts(path: str) -> tuple[list[dict], list[str]]:
    out = tools.run(["pdffonts", path]).stdout.decode("utf-8", "replace").splitlines()[2:]
    fonts = []
    for line in out:
        parts = line.split()
        if len(parts) < 7:
            continue
        # name type... encoding emb sub uni objnum gen
        fonts.append({"name": parts[0], "encoding": parts[-6], "uni": parts[-3] == "yes"})
    broken = [f["name"] for f in fonts if not f["uni"] and ("Identity" in f["encoding"] or "Identity" in f["name"])]
    return fonts, broken


def _mul(a, b):
    return [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2],
            a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]]


def _bbox(m, w=1.0, h=1.0):
    pts = [(x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]) for x, y in ((0, 0), (w, 0), (0, h), (w, h))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def image_boxes(stream_owner, resources, ctm, depth=0, out=None):
    """Rectangles (page coordinates) of all painted images, inline and inside forms."""
    out = [] if out is None else out
    if depth > 8:
        return out
    stack, m = [], list(ctm)
    xobjs = resources.get("/XObject", {}) if resources is not None else {}
    for operands, op in pikepdf.parse_content_stream(stream_owner):
        op = str(op)
        if op == "q":
            stack.append(m)
        elif op == "Q":
            m = stack.pop() if stack else list(ctm)
        elif op == "cm":
            m = _mul([float(x) for x in operands], m)
        elif op == "INLINE IMAGE":
            out.append(_bbox(m))
        elif op == "Do":
            xo = xobjs.get(operands[0]) if xobjs is not None else None
            if xo is None:
                continue
            sub = xo.get("/Subtype")
            if sub == "/Image":
                out.append(_bbox(m))
            elif sub == "/Form":
                fm = [float(x) for x in xo.get("/Matrix", [1, 0, 0, 1, 0, 0])]
                image_boxes(xo, xo.get("/Resources", resources), _mul(fm, m), depth + 1, out)
    return out


def page_layout(path: str) -> tuple[list[dict], bool]:
    """Per page: share of the body and of the whole page covered by images."""
    res = []
    with pikepdf.open(path) as pdf:
        is_portfolio = "/Collection" in pdf.Root or bool(pdf.attachments)
        for page in pdf.pages:
            x0, y0, x1, y1 = [float(v) for v in page.mediabox]
            pw, ph = x1 - x0, y1 - y0
            try:
                boxes = image_boxes(page.obj, page.obj.get("/Resources"), [1, 0, 0, 1, 0, 0])
            except Exception as e:  # noqa: BLE001 – a broken content stream must not stop the analysis
                res.append({"layout_error": f"{type(e).__name__}: {e}"})
                continue
            bx0, bx1 = x0 + pw * BODY["left"], x1 - pw * BODY["right"]
            by0, by1 = y0 + ph * BODY["bottom"], y1 - ph * BODY["top"]
            barea = (bx1 - bx0) * (by1 - by0)
            # Coverage on a 50×50 grid so that overlapping images do not count twice.
            n = 50
            grid_page, grid_body = set(), set()
            for a0, b0, a1, b1 in boxes:
                for i in range(n):
                    cx = x0 + (i + 0.5) * pw / n
                    if not a0 <= cx <= a1:
                        continue
                    for j in range(n):
                        cy = y0 + (j + 0.5) * ph / n
                        if b0 <= cy <= b1:
                            grid_page.add((i, j))
                            if bx0 <= cx <= bx1 and by0 <= cy <= by1:
                                grid_body.add((i, j))
            body_cells = sum(1 for i in range(n) for j in range(n)
                             if bx0 <= x0 + (i + 0.5) * pw / n <= bx1 and by0 <= y0 + (j + 0.5) * ph / n <= by1)
            res.append({
                "images": len(boxes),
                "img_page": round(len(grid_page) / (n * n), 3),
                "img_body": round(len(grid_body) / max(1, body_cells), 3) if barea > 0 else 0,
            })
    return res, is_portfolio


def ink_ratio(png: str) -> float:
    with Image.open(png) as im:
        g = im.convert("L")
        g.thumbnail((400, 400))
        hist = g.histogram()
        return sum(hist[:200]) / max(1, g.width * g.height)


def black_block(png: str) -> tuple[float, float]:
    """(cover, purity) of the near-black block in the page body: the rows and columns that are
    at least half black bound it; cover is its share of the body, purity the share of black
    pixels inside it. A blacked-out screenshot is ~1.0/1.0, dark-mode text is not pure."""
    with Image.open(png) as im:
        g = im.convert("L")
        g.thumbnail((400, 400))
    w, h = g.size
    x0, x1 = int(w * BODY["left"]), int(w * (1 - BODY["right"]))
    y0, y1 = int(h * BODY["top"]), int(h * (1 - BODY["bottom"]))
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return 0.0, 0.0
    px = g.load()
    black = [[px[x, y] <= BLACK_LEVEL for x in range(x0, x1)] for y in range(y0, y1)]
    rows = [i for i, r in enumerate(black) if sum(r) >= bw / 2]
    cols = [j for j in range(bw) if sum(black[i][j] for i in range(bh)) >= bh / 2]
    if not rows or not cols:
        return 0.0, 0.0
    a, b, c, d = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    area = (b - a) * (d - c)
    inside = sum(black[i][j] for i in range(a, b) for j in range(c, d))
    return round(area / (bw * bh), 3), round(inside / area, 3)


def ocr_words(png: str, lang: str) -> tuple[list[tuple[str, float]], float | None]:
    r = tools.run(["tesseract", png, "-", "-l", lang, "--psm", "3", "tsv"],
                  env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    words, confs = [], []
    with Image.open(png) as im:
        h = im.height
    for line in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        c = line.split("\t")
        if len(c) < 12 or c[0] != "5":
            continue
        try:
            conf = float(c[10])
        except ValueError:
            continue
        w = c[11].strip()
        if conf >= 0 and len(w) >= 2:
            confs.append(conf)
        core = w.strip(".,:;()\"'„“-")
        if conf >= OCR_WORD_CONF and metrics.WORD.fullmatch(core):
            words.append((core.lower(), round(int(c[7]) / h, 2)))
    return words, (round(sum(confs) / len(confs), 1) if confs else None)


def graphics_text(path: str, n_pages: int, tmp: str, layout: list[dict], lang: str) -> list[dict]:
    """Words found in a render without vector text, per page."""
    tools.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-dFILTERTEXT", "-sDEVICE=pnggray",
               f"-r{RENDER_DPI}", f"-sOutputFile={tmp}/g-%03d.png", path])
    pages = []
    for i in range(1, n_pages + 1):
        png = f"{tmp}/g-{i:03d}.png"
        if not os.path.exists(png):
            pages.append({"page": i, "error": "render failed"})
            continue
        ink = ink_ratio(png)
        lay = layout[i - 1] if i - 1 < len(layout) else {}
        entry = {"page": i, "ink": round(ink, 4), **lay}
        if ink >= 0.5:   # mostly dark render: is it one solid black block?
            entry["black_cover"], entry["black_purity"] = black_block(png)
        # Prefilter: tesseract only where an image reaches the body, or where there is strong
        # vector graphics without images (text converted to curves). A header logo is not read.
        if lay.get("img_body", 0) >= 0.02 or (ink >= 0.02 and lay.get("img_page", 0) < 0.02) or "layout_error" in lay:
            entry["_words"], entry["ocr_conf"] = ocr_words(png, lang)
        pages.append(entry)
    # Headers and footers: the same word at a similar height on 2+ pages does not count.
    seen = Counter()
    for p in pages:
        for w, y in set((w, round(y, 1)) for w, y in p.get("_words", [])):
            seen[(w, y)] += 1
    for p in pages:
        ws = p.pop("_words", None)
        if ws is None:
            continue
        body = [(w, y) for w, y in ws if seen[(w, round(y, 1))] < 2 or len(pages) == 1]
        p["ocr_words"] = len(ws)
        p["body_words"] = len(body)
        p["y_span"] = round(max(y for _, y in body) - min(y for _, y in body), 2) if body else 0
        p["sample"] = " ".join(w for w, _ in body[:12])
    return pages


def image_text(p: dict) -> bool:
    """The page carries text in graphics worth OCR."""
    bw, span, body = p.get("body_words", 0), p.get("y_span", 0), p.get("img_body", 0)
    # 40+ words suffice even in a low, wide image (a strip of text across the page)
    return bw >= 40 or (bw >= 20 and span >= 0.15) or (bw >= 5 and body >= 0.25)


def classify(r: dict, langs: Languages) -> dict:
    reasons = []
    if r.get("is_portfolio"):
        r["image_text_pages"], r["grey_pages"], r["action"] = [], [], "unpack"
        r["reasons"] = ["PDF portfolio with embedded files: unpack and process each"]
        return r

    def ok(score_key, wl_key):
        rd = r.get(score_key)
        wl = r.get(wl_key)
        return bool(rd) or (wl is not None and wl >= 0.5)

    text_ok = ok("text_readable", "text_wordlike")
    fixed_ok = ok("text_readable_after_fix", "text_wordlike_after_fix")
    img_pages = [p["page"] for p in r.get("pages", []) if image_text(p)]
    r["image_text_pages"] = img_pages
    # Grey zone: a few words in graphics, not enough for OCR. Quality control flags them.
    r["grey_pages"] = [p["page"] for p in r.get("pages", []) if not image_text(p) and p.get("body_words", 0) >= 5]
    if r["broken_fonts"]:
        reasons.append(f"{len(r['broken_fonts'])} fonts without ToUnicode")
        if not r.get("fix_available"):
            reasons.append("font repair (isirfix) is not installed")
    if r["text_tokens"] < metrics.MIN_TOKENS:
        reasons.append("no text layer")
    if img_pages:
        reasons.append(f"text in graphics on pages {', '.join(map(str, img_pages))}")
    if r["text_tokens"] >= metrics.MIN_TOKENS and not text_ok and not fixed_ok:
        reasons.append("text layer unreadable even after font repair")
        action = "ocr-force"
    elif r["broken_fonts"] and not r.get("fix_available"):
        # Without the repair the text of the broken fonts would be garbage, even when the rest reads fine.
        action = "ocr-force"
    elif img_pages or r["text_tokens"] < metrics.MIN_TOKENS:
        action = "ocr"
    elif r["broken_fonts"] and r.get("fix_available"):
        action = "fix"
        if text_ok:
            reasons.append("the readable part of the text uses other fonts")
    else:
        action = "plain"
    if r.get("graphics_skipped") and action in ("plain", "fix"):
        reasons.append("detection of text in graphics was skipped")
    r["action"], r["reasons"] = action, reasons
    return r


def probe(path: str, langs: Languages, graphics: bool = True) -> dict:
    info = tools.run(["pdfinfo", path]).stdout.decode("utf-8", "replace")
    m = re.search(r"^Pages:\s+(\d+)", info, re.M)
    n_pages = int(m.group(1)) if m else 0
    creator = re.search(r"^(?:Creator|Producer):\s+(.+)$", info, re.M)
    fonts, broken = pdf_fonts(path)
    full = "\n".join(tools.pdftotext_pages(path))
    lang, score, tokens = langs.best(full)
    r = {
        "pages_count": n_pages,
        "creator": creator.group(1).strip() if creator else None,
        "fonts": len(fonts),
        "broken_fonts": broken,
        "fix_available": fix.available(),
        "text_tokens": tokens,
        "text_lang": lang,
        "text_score": score,
        "text_readable": langs.readable(full),
        "text_wordlike": metrics.wordlike(full),
    }
    layout, r["is_portfolio"] = page_layout(path)
    if r["is_portfolio"]:
        return classify(r, langs)
    with tempfile.TemporaryDirectory() as tmp:
        if broken and r["fix_available"]:
            res = fix.fix(Path(path).read_bytes(), Path(path).name)
            ftxt = fix.text(res.pdf)
            _, r["text_score_after_fix"], _ = langs.best(ftxt)
            r["text_readable_after_fix"] = langs.readable(ftxt)
            r["text_wordlike_after_fix"] = metrics.wordlike(ftxt)
            r["fix_stats"] = str(res.stats)
        if graphics and n_pages:
            r["pages"] = graphics_text(path, n_pages, tmp, layout, langs.ocr)
        else:
            r["graphics_skipped"] = True
    return classify(r, langs)
