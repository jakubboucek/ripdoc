"""Per-page quality flags: where the extracted text can be trusted and where to look.

``needs_check`` pages should be verified against a rendered image of the page, not
guessed from the text.
"""
from __future__ import annotations

import re

from . import doctypes, metrics
from .profiles import Languages

MIN_OCR_CONF = 80        # mean tesseract confidence of a page; below it, read the page visually
GARBLED_WORDLIKE = 0.5   # share of word-shaped tokens; below it the text is garbled
GRAPHIC_BODY = 0.25      # share of the page body covered by images where empty text matters
MAX_FFFD = 3             # characters neither the font repair nor OCR resolved
REDACTED_COVER = 0.85    # a solid black block over this share of the body: blacked out, nothing to read
REDACTED_PURITY = 0.98   # share of black pixels inside that block (dark-mode screenshots have text there)

FLAGS = {
    "garbled": "garbled text (word-shaped tokens below 0.5)",
    "unresolved_glyphs": f"more than {MAX_FFFD} U+FFFD characters",
    "few_unresolved_glyphs": f"1–{MAX_FFFD} U+FFFD characters",
    "low_ocr_conf": f"OCR confidence below {MIN_OCR_CONF}",
    "grey_zone_not_ocr": "a few words in graphics, but the page was not OCRed",
    "graphic_without_text": "no text but images over the page body (scan or photo?)",
    "redacted": f"no text, a solid black block over ≥ {REDACTED_COVER:.0%} of the page body (blacked out)",
    "ocr_fallback": "the text layer was unreadable; the page was rasterised and OCRed",
    "foreign_language": "readable text in none of the selected languages",
    "ocr": "text comes (partly) from OCR",
    "empty": "no text",
}


def unreadable(text: str) -> bool:
    """The text of a page cannot be used: unresolved glyphs, or garbled text."""
    if text.count("\ufffd") > MAX_FFFD:
        return True
    wl = metrics.wordlike(text)
    return wl is not None and wl < GARBLED_WORDLIKE


def better(new: str, old: str, langs: Languages) -> bool:
    """Is the OCR text ``new`` of a page better than its unreadable text layer ``old``?

    Unresolved glyphs: the OCR text must be free of them and not garbled. Garbled text (no
    unresolved glyphs): the OCR text must read as one of the languages and be clearly more
    word-like, so that tables and lists, which look garbled to the metric, keep their text."""
    if len(re.sub(r"\s+", "", new)) < 20:
        return False
    nf, of = new.count("\ufffd"), old.count("\ufffd")
    nw, ow = metrics.wordlike(new), metrics.wordlike(old)
    if of > MAX_FFFD:
        return nf <= MAX_FFFD and (nw is None or nw >= GARBLED_WORDLIKE)
    return nf <= of and nw is not None and (ow is None or nw >= ow + 0.15) and langs.readable(new) is True


def redacted(probe_page: dict) -> bool:
    return (probe_page.get("black_cover") or 0) >= REDACTED_COVER \
        and (probe_page.get("black_purity") or 0) >= REDACTED_PURITY


def page_quality(text: str, probe_page: dict | None, ocr_text: str | None, langs: Languages, *,
                 fallback: bool = False, types: tuple | None = None) -> dict:
    chars = len(re.sub(r"\s+", "", text))
    lang, score, tokens = langs.best(text)
    fffd = text.count("\ufffd")
    pp = probe_page or {}
    img_body = pp.get("img_body")
    ocr_applied = bool(ocr_text and ocr_text.strip())
    flags, check = [], set()   # check: flags that make the page a page to verify
    if chars < 20:
        if redacted(pp):
            flags.append("redacted")   # blacked out: there is nothing to read
        elif ocr_applied or (img_body or 0) >= GRAPHIC_BODY:
            flags.append("graphic_without_text")
            if (img_body or 0) >= 0.5:   # a full-page graphic without text: scan or photo?
                check.add("graphic_without_text")
        else:
            flags.append("empty")
    wl = metrics.wordlike(text)
    if wl is not None and tokens >= 30 and wl < GARBLED_WORDLIKE:
        flags.append("garbled")
        check.add("garbled")
    elif tokens >= 30 and langs.foreign(text):
        flags.append("foreign_language")   # information only
    if fffd > MAX_FFFD:
        flags.append("unresolved_glyphs")
        check.add("unresolved_glyphs")
    elif fffd:
        flags.append("few_unresolved_glyphs")
    if ocr_applied:
        flags.append("ocr")
        if fallback:
            flags.append("ocr_fallback")
        conf = pp.get("ocr_conf")
        if conf is not None and conf < MIN_OCR_CONF:
            flags.append("low_ocr_conf")
            check.add("low_ocr_conf")
    if pp.get("grey") and not ocr_applied:
        flags.append("grey_zone_not_ocr")
        check.add("grey_zone_not_ocr")
    res = {
        "chars": chars, "tokens": tokens, "lang": lang, "lang_score": score, "wordlike": wl,
        "fffd": fffd, "ocr_applied": ocr_applied, "ocr_conf": pp.get("ocr_conf"), "img_body": img_body,
        "body_words": pp.get("body_words"), "flags": flags,
    }
    if chars >= 20:
        t, s = doctypes.match(text, types)
        if t is not None:
            res["page_type"], res["page_type_score"] = t.id, s
            waived = t.waived(sorted(check), img_body)
            if waived:
                res["check_waived"] = sorted(waived)
                check -= waived
    res["needs_check"] = bool(check)
    return res
