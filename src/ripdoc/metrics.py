"""Language-neutral text quality metrics.

Two signals tell readable text from the garbage that PDF fonts without a ToUnicode map
produce:

* ``wordlike`` – share of tokens shaped like words (a word in lower case, optionally
  capitalised, or a short all-caps abbreviation). Garbled text has tokens like ``3UD]H``
  or ``QiPČVWt`` (0.06–0.15); real text, in any language with letter case, and OCR output
  score 0.75–0.9. Numeric tokens are ignored: broken fonts yield letters, not digits, and
  tables of amounts would otherwise look garbled.
* ``stopword_ratio`` – share of tokens that are common words of a language (see
  profiles.py). Needs a language, but separates garbage from text reliably.
"""
from __future__ import annotations

import re

MIN_TOKENS = 20
_STRIP = ".,:;()[]\"'„“”‘’«»-–—#@!?*"
_NUMERIC = re.compile(r"^[\W_]*[\d.,:/%+\-−]*\d[\d.,:/%+\-−]*[\W_]*(?:[^\W\d_]{1,3}|%)?$")
_LETTERS = re.compile(r"[^\W\d_]+", re.UNICODE)
WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def _wordlike_token(tok: str) -> bool:
    core = re.sub(r"^[\W_]+|[\W_]+$", "", tok)
    if len(core) < 2 or not all(c.isalpha() for c in core):
        return False
    if all(c.isupper() for c in core):
        return len(core) <= 5          # abbreviation
    return all(not c.isupper() for c in core[1:])   # word, optionally capitalised


def wordlike(text: str) -> float | None:
    toks = [t for t in text.split() if len(t.strip(_STRIP)) >= 2 and not _NUMERIC.match(t)]
    if len(toks) < MIN_TOKENS:
        return None
    return round(sum(_wordlike_token(t) for t in toks) / len(toks), 3)


def stopword_ratio(text: str, stopwords: frozenset[str]) -> tuple[float | None, int]:
    toks = [t.lower() for t in _LETTERS.findall(text)]
    if len(toks) < MIN_TOKENS:
        return None, len(toks)
    return round(sum(t in stopwords for t in toks) / len(toks), 3), len(toks)
