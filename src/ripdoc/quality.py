"""Per-page quality flags: where the extracted text can be trusted and where to look.

``needs_check`` pages should be verified against a rendered image of the page, not
guessed from the text.
"""
from __future__ import annotations

import re

from . import metrics
from .profiles import Languages

MIN_OCR_CONF = 80        # mean tesseract confidence of a page; below it, read the page visually
GARBLED_WORDLIKE = 0.5   # share of word-shaped tokens; below it the text is garbled
GRAPHIC_BODY = 0.25      # share of the page body covered by images where empty text matters
MAX_FFFD = 3             # characters neither the font repair nor OCR resolved

FLAGS = {
    "garbled": "garbled text (word-shaped tokens below 0.5)",
    "unresolved_glyphs": f"more than {MAX_FFFD} U+FFFD characters",
    "few_unresolved_glyphs": f"1–{MAX_FFFD} U+FFFD characters",
    "low_ocr_conf": f"OCR confidence below {MIN_OCR_CONF}",
    "grey_zone_not_ocr": "a few words in graphics, but the page was not OCRed",
    "graphic_without_text": "no text but images over the page body (scan or photo?)",
    "foreign_language": "readable text in none of the selected languages",
    "ocr": "text comes (partly) from OCR",
    "empty": "no text",
}


def page_quality(text: str, probe_page: dict | None, ocr_text: str | None, langs: Languages) -> dict:
    chars = len(re.sub(r"\s+", "", text))
    lang, score, tokens = langs.best(text)
    fffd = text.count("\ufffd")
    pp = probe_page or {}
    img_body = pp.get("img_body")
    ocr_applied = bool(ocr_text and ocr_text.strip())
    flags, check = [], False
    if chars < 20:
        if ocr_applied or (img_body or 0) >= GRAPHIC_BODY:
            flags.append("graphic_without_text")
            check = (img_body or 0) >= 0.5   # a full-page graphic without text: scan or photo?
        else:
            flags.append("empty")
    wl = metrics.wordlike(text)
    if wl is not None and tokens >= 30 and wl < GARBLED_WORDLIKE:
        flags.append("garbled")
        check = True
    elif tokens >= 30 and langs.foreign(text):
        flags.append("foreign_language")   # information only
    if fffd > MAX_FFFD:
        flags.append("unresolved_glyphs")
        check = True
    elif fffd:
        flags.append("few_unresolved_glyphs")
    if ocr_applied:
        flags.append("ocr")
        conf = pp.get("ocr_conf")
        if conf is not None and conf < MIN_OCR_CONF:
            flags.append("low_ocr_conf")
            check = True
    if pp.get("grey") and not ocr_applied:
        flags.append("grey_zone_not_ocr")
        check = True
    return {
        "chars": chars, "tokens": tokens, "lang": lang, "lang_score": score, "wordlike": wl,
        "fffd": fffd, "ocr_applied": ocr_applied, "ocr_conf": pp.get("ocr_conf"), "img_body": img_body,
        "body_words": pp.get("body_words"), "flags": flags, "needs_check": check,
    }
